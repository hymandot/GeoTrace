from enum import IntFlag

import numpy as np

from geotrace.geo import distances


class Flag(IntFlag):
    HIGH_SPEED = 1
    JUMP = 2
    STATIONARY_JITTER = 4
    INNOVATION = 8
    RECORDING_GAP = 16
    MISSING_POSITION = 32
    ESTIMATE_BREAK = 64


FLAG_LABELS = {
    Flag.HIGH_SPEED: "Unrealistic speed",
    Flag.JUMP: "Suspicious jump",
    Flag.STATIONARY_JITTER: "Stationary jitter",
    Flag.INNOVATION: "Innovation outlier",
    Flag.RECORDING_GAP: "Recording gap",
    Flag.MISSING_POSITION: "Missing position",
    Flag.ESTIMATE_BREAK: "Estimator restart",
}


def recording_blocks(times, segments, observed, gap_seconds):
    starts = np.zeros(len(times), dtype=bool)
    starts[0] = True
    segment_starts = np.flatnonzero(np.r_[True, segments[1:] != segments[:-1]])
    starts[segment_starts] = True
    gaps = {}
    covered_by_gap = np.zeros(len(times) + 1, dtype=np.int32)
    for start, end in zip(segment_starts, np.r_[segment_starts[1:], len(times)], strict=True):
        indexes = np.arange(start, end)
        samples = indexes[observed[start:end]]
        for left, right in zip(samples[:-1], samples[1:], strict=True):
            if times[right] - times[left] > gap_seconds:
                gaps[right] = (left, times[right] - times[left])
                starts[left + 1] = True
                starts[right] = True
                covered_by_gap[left + 1] += 1
                covered_by_gap[right + 1] -= 1
    covered_by_gap = covered_by_gap.cumsum()
    for start, end in zip(segment_starts, np.r_[segment_starts[1:], len(times)], strict=True):
        indexes = np.arange(start, end)
        long_steps = indexes[1:][np.diff(times[start:end]) > gap_seconds]
        for right in long_steps:
            starts[right] = True
            if not covered_by_gap[right]:
                gaps[right] = (right - 1, times[right] - times[right - 1])
    return starts, gaps


def raw_flags(times, lon_lat, starts, speed, profile):
    result = np.zeros(len(times), dtype=np.uint8)
    result[speed > profile.speed_limit] |= int(Flag.HIGH_SPEED)
    middle = (
        np.flatnonzero(
            (speed[1:-1] > profile.speed_limit)
            & (speed[2:] > profile.speed_limit)
            & ~starts[1:-1]
            & ~starts[2:]
        )
        + 1
    )
    bypass = distances(lon_lat[middle - 1], lon_lat[middle + 1])
    plausible = bypass <= profile.speed_limit * (times[middle + 1] - times[middle - 1])
    result[middle[plausible]] |= int(Flag.JUMP)
    return result
