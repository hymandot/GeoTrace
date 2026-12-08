from dataclasses import dataclass

import numpy as np

from geotrace.geo import distances


@dataclass(frozen=True, slots=True)
class Statistics:
    distance_m: float
    duration_s: float
    average_mps: float | None
    maximum_mps: float | None
    stationary_s: float
    interval_count: int


def statistics(times, lon_lat, starts, stationary_speed):
    observed = np.isfinite(lon_lat[:, 0])
    ends = np.flatnonzero(observed[:-1] & observed[1:] & ~starts[1:]) + 1
    elapsed = times[ends] - times[ends - 1]
    lengths = distances(lon_lat[ends - 1], lon_lat[ends])
    speeds = lengths / elapsed
    series = np.full(len(times), np.nan)
    series[ends] = speeds
    distance, duration = float(lengths.sum()), float(elapsed.sum())
    return Statistics(
        distance,
        duration,
        distance / duration if duration else None,
        float(speeds.max()) if len(speeds) else None,
        float(elapsed[speeds <= stationary_speed].sum()),
        len(ends),
    ), series
