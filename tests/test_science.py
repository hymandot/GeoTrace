import unittest
from dataclasses import replace

import numpy as np
from pyproj import Geod

from geotrace.analysis import analyze, prepare
from geotrace.anomalies import Flag
from geotrace.geo import distances
from geotrace.kalman import estimate, measurement_update, motion_matrices
from geotrace.model import PROFILES, Cancelled, Sample, Track, TrackError
from geotrace.synthetic import START, make_track, simulate

WALK = PROFILES["Walking"]


class ProjectionTests(unittest.TestCase):
    def test_round_trip_and_radial_distance_across_dateline(self):
        track = Track("Dateline", (Sample(0, 63, 179.99, 0, 1), Sample(1, 63.01, -179.99, 0, 2)))
        data = prepare(track)
        actual = data.projection.unproject(data.raw_xy)
        np.testing.assert_allclose(actual, data.lon_lat, atol=1e-10, rtol=0)
        length = Geod(ellps="WGS84").inv(179.99, 63, -179.99, 63.01)[2]
        self.assertAlmostEqual(np.linalg.norm(data.raw_xy[1]), length, places=6)

    def test_regional_extent_rejected(self):
        track = Track("Too wide", (Sample(0, 10, 0, 0, 1), Sample(1, 10, 10, 0, 2)))
        with self.assertRaisesRegex(TrackError, "250 km"):
            prepare(track)


class EstimationTests(unittest.TestCase):
    def test_transition_and_process_noise(self):
        transition, process = motion_matrices(2, 0.75)
        np.testing.assert_allclose(transition @ [2, -3, 5, 6], [12, 9, 5, 6])
        np.testing.assert_allclose(process[0], [2, 0, 1.5, 0])
        self.assertGreater(np.linalg.eigvalsh(process).min(), 0)

    def test_joseph_update_and_gate(self):
        state = np.array([3, 5, 0, 0], dtype=float)
        covariance = np.diag([4, 4, 1, 1])
        new_state, updated, score, rejected = measurement_update(state, covariance, [5, 5], 4, 12)
        np.testing.assert_allclose(new_state, [4, 5, 0, 0])
        np.testing.assert_allclose(updated, np.diag([2, 2, 1, 1]))
        self.assertAlmostEqual(score, 0.5)
        self.assertFalse(rejected)
        gated, unmodified, score, rejected = measurement_update(state, covariance, [50, 50], 4, 12)
        self.assertGreater(score, 12)
        self.assertTrue(rejected)
        np.testing.assert_array_equal(gated, state)
        np.testing.assert_array_equal(unmodified, covariance)

    def test_covariance_stability_for_irregular_times(self):
        times = np.r_[0, np.cumsum(np.resize([0.001, 0.1, 4.2, 0.4, 1.6], 499))]
        position = np.column_stack((2 * times, np.zeros(len(times))))
        rng = np.random.default_rng(16)
        position += rng.normal(0, 5, position.shape)
        position[23:28] = np.nan
        for smooth in (False, True):
            with self.subTest(smooth=smooth):
                solution = estimate(times, position, replace(WALK, smooth=smooth))
                self.assertTrue(np.all(np.isfinite(solution.state)))
                np.testing.assert_allclose(solution.covariance, solution.covariance.transpose(0, 2, 1))
                self.assertGreater(np.linalg.eigvalsh(solution.covariance).min(), 0)
                self.assertAlmostEqual(float(np.median(solution.state[40:, 2])), 2, delta=0.25)

    def test_clean_straight_regression_multiple_seeds(self):
        for seed in (7, 19, 41):
            with self.subTest(seed=seed):
                track, truth = simulate("straight", seed=seed, sigma=5, dt=1)
                data = prepare(track)
                raw = np.sqrt(np.mean(distances(data.lon_lat, truth) ** 2))
                for smooth in (False, True):
                    result = analyze(data, replace(WALK, smooth=smooth))
                    corrected = np.sqrt(np.mean(distances(result.corrected_lon_lat, truth) ** 2))
                    self.assertLess(corrected, raw)

    def test_clean_innovation_gate_empirical_rate(self):
        count = 0
        total = 0
        for seed in range(10):
            data = prepare(simulate("straight", seed=seed, count=500)[0])
            result = analyze(data, replace(WALK, gate_probability=0.99, smooth=False))
            count += int(np.count_nonzero(result.flags & Flag.INNOVATION))
            total += int(np.count_nonzero(np.isfinite(result.innovation)))
        self.assertLess(count / total, 0.025)
        self.assertGreater(count, 0)

    def test_noisy_stationary_circle_and_turns(self):
        for pattern in ("stationary", "circle", "turns"):
            with self.subTest(motion=pattern):
                track, truth = simulate(pattern, seed=19, irregular=True, contaminated=True)
                data = prepare(track)
                result = analyze(data, WALK)
                common = data.observed & np.isfinite(result.corrected_xy[:, 0])
                raw = np.sqrt(np.mean(distances(data.lon_lat[common], truth[common]) ** 2))
                corrected = np.sqrt(
                    np.mean(distances(result.corrected_lon_lat[common], truth[common]) ** 2)
                )
                self.assertLess(corrected, raw)
                self.assertEqual(len(result.gaps), 1)
                self.assertEqual(tuple(result.status[[60, 80]]), ("rejected", "rejected"))
                if pattern == "stationary":
                    self.assertGreater(
                        result.corrected_stats.stationary_s, result.raw_stats.stationary_s
                    )

    def test_long_rejection_run_splits_output_and_does_not_smooth_across_restart(self):
        times = np.arange(19, dtype=float)
        measurements = np.column_stack((np.where(times >= 7, 300.0, 0.0), np.zeros_like(times)))
        data = prepare(make_track(times, measurements))
        result = analyze(data, replace(WALK, gap_seconds=5))
        self.assertTrue(all(result.status[7:12] == "rejected"))
        self.assertTrue(np.isnan(result.corrected_xy[7:12]).all())
        self.assertTrue(result.corrected_starts[12])
        self.assertTrue(result.flags[12] & Flag.ESTIMATE_BREAK)
        np.testing.assert_allclose(result.corrected_xy[:7], 0, atol=1e-6)

    def test_gaps_segments_and_missing_do_not_bridge(self):
        times = np.array([0, 1, 2, 3, 13, 30, 45, 50, 51, 52, 0, 1], dtype=float)
        ground = np.column_stack((2 * times, np.zeros(len(times))))
        data = prepare(make_track(times, ground, missing=[0, 2, 5, 6, 9], segments=[0] * 10 + [1, 1]))
        result = analyze(data, replace(WALK, gap_seconds=15))
        self.assertEqual(result.status[0], "missing")
        self.assertEqual(result.status[2], "estimated")
        self.assertEqual(result.status[5], "missing")
        self.assertEqual(result.status[6], "missing")
        self.assertEqual(result.status[9], "missing")
        self.assertEqual(result.gaps, {7: (4, 37.0)})
        self.assertTrue(result.corrected_starts[7])
        self.assertTrue(result.corrected_starts[10])
        self.assertEqual(result.raw_stats.duration_s, 12)
        self.assertEqual(result.corrected_stats.duration_s, 14)
        self.assertTrue(np.isnan(result.corrected_speed[7]))

    def test_single_point_unobserved_source_segment_and_cancellation(self):
        data = prepare(Track("Single", (Sample(START, 1, 2, 0, 1), Sample(START, None, None, 1, 2))))
        result = analyze(data, WALK)
        self.assertEqual(result.status.tolist(), ["unchanged", "missing"])
        self.assertIsNone(result.corrected_stats.maximum_mps)
        with self.assertRaises(Cancelled):
            analyze(data, WALK, cancelled=lambda: True)
