from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from math import isfinite

MAX_SAMPLES = 60_000
MAX_FILE_BYTES = 32 * 1024 * 1024
EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


class TrackError(ValueError):
    pass


class Cancelled(Exception):
    pass


def check_cancel(cancelled):
    if cancelled():
        raise Cancelled


def parse_time(value: str) -> float:
    try:
        try:
            seconds = float(value)
        except ValueError:
            stamp = datetime.fromisoformat(value)
            if stamp.utcoffset() is None:
                raise ValueError
            seconds = (stamp - EPOCH).total_seconds()
        if not isfinite(seconds):
            raise ValueError
        delta = timedelta(seconds=seconds)
        EPOCH + delta
        return delta.total_seconds()
    except (ValueError, OverflowError) as error:
        raise TrackError("Timestamp must be ISO 8601 with a time zone or Unix seconds.") from error


def time_iso(seconds: float) -> str:
    return (EPOCH + timedelta(seconds=seconds)).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True, slots=True)
class Sample:
    time: float
    lat: float | None
    lon: float | None
    segment: int
    source_row: int

    @property
    def observed(self) -> bool:
        return self.lat is not None


@dataclass(frozen=True, slots=True)
class Track:
    name: str
    samples: tuple[Sample, ...]


def validate_track(track: Track) -> Track:
    if not track.samples:
        raise TrackError("The file contains no track samples.")
    if len(track.samples) > MAX_SAMPLES:
        raise TrackError(f"Tracks are limited to {MAX_SAMPLES:,} samples.")
    previous = None
    observed = False
    for sample in track.samples:
        row = f"Sample {sample.source_row}"
        if not isfinite(sample.time):
            raise TrackError(f"{row} has an invalid timestamp.")
        if (sample.lat is None) != (sample.lon is None):
            raise TrackError(f"{row} must supply both coordinates or leave both blank.")
        if sample.observed:
            if not (-90 <= sample.lat <= 90 and -180 <= sample.lon <= 180):
                raise TrackError(f"{row} has coordinates outside WGS84 bounds.")
            observed = True
        if previous is not None:
            if sample.segment < previous.segment:
                raise TrackError(f"{row} has an invalid segment order.")
            if sample.segment == previous.segment and sample.time <= previous.time:
                issue = (
                    "duplicates a timestamp" if sample.time == previous.time else "is out of time order"
                )
                raise TrackError(f"{row} {issue} in its segment.")
        previous = sample
    if not observed:
        raise TrackError("The file contains no valid position observations.")
    return track


@dataclass(frozen=True, slots=True)
class Profile:
    measurement_sigma: float
    acceleration_density: float
    gate_probability: float
    speed_limit: float
    stationary_speed: float
    gap_seconds: float
    smooth: bool = True

    def validate(self):
        for value, minimum, maximum in (
            (self.measurement_sigma, 0.1, 1000),
            (self.acceleration_density, 0.0001, 1000),
            (self.gate_probability, 0.90, 0.99999),
            (self.speed_limit, 0.1, 150),
            (self.stationary_speed, 0.01, 20),
            (self.gap_seconds, 0.1, 3600),
        ):
            if not isfinite(value) or not minimum <= value <= maximum:
                raise TrackError("One or more analysis settings are out of range.")
        if self.stationary_speed >= self.speed_limit:
            raise TrackError("The stationary threshold must be below the speed limit.")


PROFILES = {
    "Walking": Profile(5, 0.18, 0.997, 4, 0.45, 30),
    "Cycling": Profile(5, 0.8, 0.997, 18, 0.65, 30),
    "Vehicle": Profile(5, 2.5, 0.997, 65, 1, 30),
}
