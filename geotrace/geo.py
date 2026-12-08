from dataclasses import dataclass

import numpy as np
from pyproj import CRS, Geod, Transformer, network
from pyproj.exceptions import ProjError

from geotrace.model import Track, TrackError

MAX_RADIUS_M = 250_000
WGS84 = CRS.from_epsg(4326)
GEOD = Geod(ellps="WGS84")
network.set_network_enabled(False)


def transform(transformer, points):
    if len(points) == 1:
        return np.array([transformer.transform(*map(float, points[0]), errcheck=True)])
    return np.column_stack(transformer.transform(*points.T, errcheck=True))


@dataclass(frozen=True, slots=True)
class LocalProjection:
    latitude: float
    longitude: float
    forward: Transformer
    reverse: Transformer

    @classmethod
    def from_track(cls, track: Track):
        anchor = next(sample for sample in track.samples if sample.observed)
        try:
            local = CRS.from_proj4(
                f"+proj=aeqd +lat_0={anchor.lat:.16g} +lon_0={anchor.lon:.16g} "
                "+ellps=WGS84 +units=m +no_defs"
            )
            return cls(
                anchor.lat,
                anchor.lon,
                Transformer.from_crs(WGS84, local, always_xy=True),
                Transformer.from_crs(local, WGS84, always_xy=True),
            )
        except ProjError as error:
            raise TrackError("Could not construct a local WGS84 projection.") from error

    def project(self, lon_lat: np.ndarray) -> np.ndarray:
        try:
            result = transform(self.forward, lon_lat)
        except ProjError as error:
            raise TrackError("Could not project the supplied coordinates.") from error
        if not np.all(np.isfinite(result)):
            raise TrackError("The local projection produced non-finite coordinates.")
        if np.any(np.linalg.norm(result, axis=1) > MAX_RADIUS_M):
            raise TrackError("Regional tracks must fit within 250 km of their first position.")
        return result

    def unproject(self, east_north: np.ndarray) -> np.ndarray:
        try:
            result = transform(self.reverse, east_north)
        except ProjError as error:
            raise TrackError("Could not recover WGS84 coordinates from the estimates.") from error
        if not np.all(np.isfinite(result)) or np.any(np.abs(result) > [180, 90]):
            raise TrackError("The correction produced invalid WGS84 coordinates.")
        if np.any(np.linalg.norm(east_north, axis=1) > MAX_RADIUS_M):
            raise TrackError("Corrected positions exceed the supported 250 km projection radius.")
        return result


def distances(lon_lat_a: np.ndarray, lon_lat_b: np.ndarray) -> np.ndarray:
    if len(lon_lat_a) == 1:
        return np.array([GEOD.inv(*map(float, lon_lat_a[0]), *map(float, lon_lat_b[0]))[2]])
    return np.asarray(GEOD.inv(lon_lat_a[:, 0], lon_lat_a[:, 1], lon_lat_b[:, 0], lon_lat_b[:, 1])[2])
