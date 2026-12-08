from pathlib import Path
from xml.etree import ElementTree as ET

import numpy as np
from scipy.interpolate import CubicSpline

from geotrace.files import GPX, element
from geotrace.geo import LocalProjection
from geotrace.model import Sample, Track, time_iso

ORIGIN = (37.807, -122.427)
START = 1_744_380_000.0
PATTERNS = ("stationary", "straight", "circle", "turns")


def truth_path(pattern, times):
    if pattern == "stationary":
        return np.zeros((len(times), 2))
    if pattern == "straight":
        return np.column_stack((2 * times, np.zeros(len(times))))
    if pattern == "circle":
        angle = times / 14
        return np.column_stack((28 * np.sin(angle), 28 * (1 - np.cos(angle))))
    if pattern == "turns":
        leg = (times // 24).astype(int) % 4
        progress = (times % 24) / 24
        corners = np.array([[0, 0], [48, 0], [48, 48], [0, 48]])
        return (1 - progress[:, None]) * corners[leg] + progress[:, None] * corners[(leg + 1) % 4]
    raise ValueError(f"Unknown synthetic motion pattern {pattern!r}.")


def local_to_wgs84(position):
    anchor = Track("origin", (Sample(START, *ORIGIN, 0, 1),))
    return LocalProjection.from_track(anchor).unproject(position)


def make_track(times, positions, missing=(), segments=None, name="Synthetic track"):
    observed = np.ones(len(times), dtype=bool)
    observed[list(missing)] = False
    coordinates = np.full((len(times), 2), np.nan)
    coordinates[observed] = local_to_wgs84(positions[observed])
    if segments is None:
        segments = np.zeros(len(times), dtype=int)
    return Track(
        name,
        tuple(
            Sample(
                START + float(stamp),
                float(lat) if present else None,
                float(lon) if present else None,
                int(segment),
                index + 1,
            )
            for index, (stamp, (lon, lat), present, segment) in enumerate(
                zip(times, coordinates, observed, segments, strict=True)
            )
        ),
    )


def simulate(pattern, seed=7, count=240, dt=1.0, sigma=5.0, irregular=False, contaminated=False):
    rng = np.random.default_rng(seed)
    steps = dt * rng.uniform(0.55, 1.45, count - 1) if irregular else np.full(count - 1, dt)
    times = np.r_[0.0, steps.cumsum()]
    missing = ()
    if contaminated:
        times[count * 3 // 4 :] += 65
        missing = range(count // 2, count // 2 + 3)
    truth = truth_path(pattern, times)
    positions = truth + rng.normal(0, sigma, truth.shape)
    if contaminated:
        positions[[count // 4, count // 3]] += [[50, -65], [-72, 60]]
    return make_track(times, positions, missing), local_to_wgs84(truth)


def harbor_loop():
    rng = np.random.default_rng(42)
    times = np.arange(0, 530, 3, dtype=float)
    times = times[(times < 318) | (times > 353)]
    anchors = 0.55 * np.array(
        [
            [-287, -102],
            [-370, -48],
            [-376, 53],
            [-330, 141],
            [-219, 160],
            [-165, 125],
            [-85, 138],
            [18, 195],
            [142, 214],
            [237, 177],
            [278, 119],
            [246, 61],
            [191, 28],
            [139, -18],
            [68, -64],
            [11, -78],
            [-55, -42],
            [-115, -73],
            [-183, -124],
            [-247, -129],
            [-287, -102],
        ]
    )
    knots = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(anchors, axis=0), axis=1))]
    spline = CubicSpline(knots, anchors, bc_type="periodic")
    truth = spline(knots[-1] * times / times[-1])
    positions = truth + rng.normal(0, 2.2, truth.shape)
    positions[[24, 82, 129, 145]] += [[-29, 34], [39, 43], [48, -28], [16, -45]]
    return make_track(times, positions, name="Harbor loop · synthetic")


def write_example(path: Path, track: Track):
    root = ET.Element(f"{{{GPX}}}gpx", {"version": "1.1", "creator": "GeoTrace synthetic generator"})
    trk = element(root, f"{{{GPX}}}trk")
    element(trk, f"{{{GPX}}}name", track.name)
    element(trk, f"{{{GPX}}}desc", "Deterministic synthetic measurements with known construction.")
    segment = None
    last_segment = None
    for sample in track.samples:
        if not sample.observed:
            continue
        if sample.segment != last_segment:
            segment = element(trk, f"{{{GPX}}}trkseg")
            last_segment = sample.segment
        point = element(
            segment,
            f"{{{GPX}}}trkpt",
            attributes={"lat": f"{sample.lat:.9f}", "lon": f"{sample.lon:.9f}"},
        )
        element(point, f"{{{GPX}}}time", time_iso(sample.time))
    ET.indent(root, space="  ")
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)
