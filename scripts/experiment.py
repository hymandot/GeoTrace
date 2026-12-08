import argparse
import csv
from dataclasses import replace
from itertools import product
from pathlib import Path

import numpy as np

from geotrace.analysis import analyze, prepare
from geotrace.anomalies import Flag, recording_blocks
from geotrace.geo import distances
from geotrace.model import PROFILES
from geotrace.statistics import statistics
from geotrace.synthetic import PATTERNS, simulate

SEEDS = (7, 19, 41)
SETTINGS = ((0.35, 0.6, False), (1.0, 5.0, False), (2.5, 10.0, True), (2.4, 0.2, True))
METHODS = ("raw", "moving_average", "kalman", "rts")


def moving_average(data, profile):
    starts, _ = recording_blocks(data.times, data.segments, data.observed, profile.gap_seconds)
    first = np.flatnonzero(starts)
    values = np.full_like(data.raw_xy, np.nan)
    kernel = np.ones(7)
    for start, end in zip(first, np.r_[first[1:], len(data.times)], strict=True):
        block = data.raw_xy[start:end]
        observed = data.observed[start:end]
        if not observed.any():
            continue
        size = min(len(kernel), len(block))
        window = kernel[:size]
        count = np.convolve(observed, window, mode="same")
        for column in range(2):
            numerator = np.convolve(np.nan_to_num(block[:, column]), window, mode="same")
            np.divide(numerator, count, out=values[start:end, column], where=count > 0)
    lon_lat = np.full_like(values, np.nan)
    valid = np.isfinite(values[:, 0])
    lon_lat[valid] = data.projection.unproject(values[valid])
    return lon_lat


def experiment():
    for pattern, seed, settings, contaminated in product(PATTERNS, SEEDS, SETTINGS, (False, True)):
        dt, sigma, irregular = settings
        track, truth = simulate(
            pattern, seed=seed, dt=dt, sigma=sigma, irregular=irregular, contaminated=contaminated
        )
        data = prepare(track)
        profile = replace(PROFILES["Walking"], measurement_sigma=sigma)
        forward = analyze(data, replace(profile, smooth=False))
        smoothed = analyze(data, profile)
        baseline = moving_average(data, profile)
        series = (data.lon_lat, baseline, forward.corrected_lon_lat, smoothed.corrected_lon_lat)
        common = np.logical_and.reduce([np.isfinite(positions[:, 0]) for positions in series])
        starts = forward.raw_starts | forward.corrected_starts | smoothed.corrected_starts
        comparable_truth = np.where(common[:, None], truth, np.nan)
        truth_distance = statistics(data.times, comparable_truth, starts, profile.stationary_speed)[
            0
        ].distance_m
        near_turn = np.abs((data.times - data.times[0] + 12) % 24 - 12) <= 2 * dt
        turn_region = near_turn[common] & (pattern == "turns")
        scored = np.isfinite(forward.innovation)
        outliers = np.zeros(len(data.times), dtype=bool)
        if contaminated:
            outliers[[len(outliers) // 4, len(outliers) // 3]] = True
        gated = (forward.flags & Flag.INNOVATION) != 0
        for method, positions in zip(METHODS, series, strict=True):
            error = distances(positions[common], truth[common])
            distance = statistics(
                data.times,
                np.where(common[:, None], positions, np.nan),
                starts,
                profile.stationary_speed,
            )[0].distance_m
            yield {
                "motion": pattern,
                "seed": seed,
                "dt_s": dt,
                "sigma_m": sigma,
                "irregular": irregular,
                "contaminated": contaminated,
                "method": method,
                "positions_compared": int(common.sum()),
                "source_samples": len(data.times),
                "position_rmse_m": float(np.sqrt(np.mean(error**2))),
                "distance_m": distance,
                "reference_distance_m": truth_distance,
                "distance_error_m": distance - truth_distance,
                "near_turn_rmse_m": float(np.sqrt(np.mean(error[turn_region] ** 2)))
                if turn_region.any()
                else "",
                "ordinary_scored": int(np.count_nonzero(scored & ~outliers))
                if method == "kalman"
                else "",
                "ordinary_gated": int(np.count_nonzero(gated & ~outliers))
                if method == "kalman"
                else "",
                "outliers_scored": int(np.count_nonzero(scored & outliers))
                if method == "kalman"
                else "",
                "outliers_gated": int(np.count_nonzero(gated & outliers)) if method == "kalman" else "",
            }


def main():
    parser = argparse.ArgumentParser(description="Run the deterministic GeoTrace accuracy matrix.")
    parser.add_argument("--out", type=Path, default=Path("docs/experiment-results.csv"))
    args = parser.parse_args()
    rows = list(experiment())
    with args.out.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"Wrote {len(rows)} method runs across {len(rows) // len(METHODS)} scenarios to {args.out}")
    raw = np.array([row["position_rmse_m"] for row in rows if row["method"] == "raw"])
    for method in METHODS[1:]:
        rmse = np.array([row["position_rmse_m"] for row in rows if row["method"] == method])
        print(
            f"{method:>14}  improved {int(np.count_nonzero(rmse < raw))}/{len(raw)}  "
            f"median RMSE {np.median(rmse):.3f} m"
        )
    scored = [row for row in rows if row["method"] == "kalman"]
    for sample in ("ordinary", "outliers"):
        hits = sum(row[f"{sample}_gated"] for row in scored)
        total = sum(row[f"{sample}_scored"] for row in scored)
        print(f"{sample} observations gated {hits}/{total} ({hits / total:.3%})")


if __name__ == "__main__":
    main()
