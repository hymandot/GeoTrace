from dataclasses import dataclass

import numpy as np

from geotrace.anomalies import Flag, raw_flags, recording_blocks
from geotrace.geo import LocalProjection
from geotrace.kalman import estimate
from geotrace.model import Profile, Track, check_cancel, validate_track
from geotrace.statistics import Statistics, statistics


@dataclass(frozen=True, slots=True)
class Analysis:
    track: Track
    profile: Profile
    projection: LocalProjection
    times: np.ndarray
    raw_xy: np.ndarray
    corrected_xy: np.ndarray
    corrected_lon_lat: np.ndarray
    velocity: np.ndarray
    innovation: np.ndarray
    flags: np.ndarray
    status: np.ndarray
    raw_starts: np.ndarray
    corrected_starts: np.ndarray
    gaps: dict[int, tuple[int, float]]
    raw_stats: Statistics
    corrected_stats: Statistics
    raw_speed: np.ndarray
    corrected_speed: np.ndarray


@dataclass(frozen=True, slots=True)
class PreparedTrack:
    track: Track
    projection: LocalProjection
    times: np.ndarray
    segments: np.ndarray
    lon_lat: np.ndarray
    raw_xy: np.ndarray
    observed: np.ndarray


def prepare(track: Track, cancelled=lambda: False):
    check_cancel(cancelled)
    validate_track(track)
    times = np.array([sample.time for sample in track.samples])
    segments = np.array([sample.segment for sample in track.samples])
    lon_lat = np.array([(sample.lon, sample.lat) for sample in track.samples], dtype=float)
    observed = np.isfinite(lon_lat[:, 0])
    projection = LocalProjection.from_track(track)
    raw_xy = np.full_like(lon_lat, np.nan)
    raw_xy[observed] = projection.project(lon_lat[observed])
    check_cancel(cancelled)
    return PreparedTrack(track, projection, times, segments, lon_lat, raw_xy, observed)


def analyze(data: PreparedTrack, profile: Profile, cancelled=lambda: False, progress=lambda p, m: None):
    check_cancel(cancelled)
    profile.validate()
    times, segments, observed = data.times, data.segments, data.observed
    lon_lat, raw_xy = data.lon_lat, data.raw_xy
    progress(6, "Checking track segments")
    starts, gaps = recording_blocks(times, segments, observed, profile.gap_seconds)
    first = np.flatnonzero(starts)
    blocks = list(zip(first, np.r_[first[1:], len(times)], strict=True))
    corrected_starts = starts.copy()
    state = np.full((len(times), 4), np.nan)
    innovation = np.full(len(times), np.nan)
    rejected = np.zeros(len(times), dtype=bool)
    restarted = np.zeros(len(times), dtype=bool)
    progress(12, "Estimating position and velocity")
    passes = 2 if profile.smooth else 1

    last_progress = 12

    def report(position):
        nonlocal last_progress
        value = 12 + int(76 * position / (passes * len(times)))
        if value > last_progress:
            last_progress = value
            progress(value, "Estimating position and velocity")

    for start, end in blocks:
        check_cancel(cancelled)
        selection = slice(start, end)
        indexes = np.flatnonzero(observed[selection])
        if len(indexes) == 1:
            state[start + indexes[0]] = [*raw_xy[start + indexes[0]], 0, 0]
        if len(indexes) > 1:
            active = slice(start + indexes[0], start + indexes[-1] + 1)
            solution = estimate(
                times[active],
                raw_xy[active],
                profile,
                cancelled,
                lambda step: report(passes * active.start + step),
            )
            state[active] = solution.state
            rejected[active] = solution.rejected
            innovation[active] = solution.score
            resets = np.flatnonzero(solution.reset)[1:] + active.start
            corrected_starts[resets] = True
            restarted[resets] = True
        report(passes * end)

    check_cancel(cancelled)
    progress(90, "Comparing trajectories")
    corrected_xy = state[:, :2]
    available = np.isfinite(corrected_xy[:, 0])
    corrected_lon_lat = np.full_like(lon_lat, np.nan)
    corrected_lon_lat[available] = data.projection.unproject(corrected_xy[available])
    raw_stats, raw_speed = statistics(times, lon_lat, starts, profile.stationary_speed)
    corrected_stats, corrected_speed = statistics(
        times, corrected_lon_lat, corrected_starts, profile.stationary_speed
    )
    flags = raw_flags(times, lon_lat, starts, raw_speed, profile)
    flags[~observed] |= int(Flag.MISSING_POSITION)
    flags[rejected] |= int(Flag.INNOVATION)
    flags[restarted] |= int(Flag.ESTIMATE_BREAK)
    flags[list(gaps)] |= int(Flag.RECORDING_GAP)
    jitter = (corrected_speed[1:] <= profile.stationary_speed) & (
        (raw_speed[1:] - profile.stationary_speed) * np.diff(times) > profile.measurement_sigma
    )
    flags[np.flatnonzero(jitter) + 1] |= int(Flag.STATIONARY_JITTER)
    status = np.full(len(times), "unchanged", dtype="<U9")
    status[observed & (np.linalg.norm(corrected_xy - raw_xy, axis=1) > 0.001)] = "corrected"
    status[~observed & available] = "estimated"
    status[~observed & ~available] = "missing"
    status[rejected] = "rejected"
    check_cancel(cancelled)
    progress(100, "Analysis complete")
    return Analysis(
        data.track,
        profile,
        data.projection,
        times,
        raw_xy,
        corrected_xy,
        corrected_lon_lat,
        state[:, 2:],
        innovation,
        flags,
        status,
        starts,
        corrected_starts,
        gaps,
        raw_stats,
        corrected_stats,
        raw_speed,
        corrected_speed,
    )
