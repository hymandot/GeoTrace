import csv
import json
import tempfile
from contextlib import contextmanager
from dataclasses import asdict
from io import BytesIO, StringIO
from pathlib import Path
from xml.etree import ElementTree as ET

import numpy as np
from defusedxml.common import DefusedXmlException
from defusedxml.ElementTree import iterparse

from geotrace import __version__
from geotrace.anomalies import FLAG_LABELS
from geotrace.model import (
    MAX_FILE_BYTES,
    MAX_SAMPLES,
    Sample,
    Track,
    TrackError,
    check_cancel,
    parse_time,
    time_iso,
    validate_track,
)

GPX = "http://www.topografix.com/GPX/1/1"
GPX_10 = "http://www.topografix.com/GPX/1/0"
META = "urn:geotrace:correction:1"
ET.register_namespace("", GPX)
ET.register_namespace("gt", META)


def coordinates(lat, lon):
    if lat == lon == "":
        return None, None
    try:
        return float(lat), float(lon)
    except (ValueError, TypeError) as error:
        raise TrackError("Latitude and longitude must both be numeric or both be blank.") from error


def read_csv(path, payload, cancelled):
    samples = []
    with StringIO(payload.decode("utf-8-sig"), newline="") as stream:
        rows = csv.DictReader(stream, strict=True)
        if rows.fieldnames is None:
            raise TrackError("CSV file is empty.")
        names = [name.strip().lower() for name in rows.fieldnames]
        if "" in names or len(set(names)) != len(names):
            raise TrackError("CSV column names must be nonempty and unique.")
        rows.fieldnames = names
        latitude = next((name for name in ("latitude", "lat") if name in names), None)
        longitude = next((name for name in ("longitude", "lon", "lng") if name in names), None)
        time = next((name for name in ("timestamp", "time") if name in names), None)
        if not (latitude and longitude and time):
            raise TrackError("CSV requires latitude, longitude and timestamp columns.")
        seen_segments = set()
        previous_segment = None
        segment = -1
        for row in rows:
            number = rows.line_num
            if len(samples) % 512 == 0:
                check_cancel(cancelled)
            if len(samples) == MAX_SAMPLES:
                raise TrackError(f"Tracks are limited to {MAX_SAMPLES:,} samples.")
            if None in row or None in row.values():
                raise TrackError(f"CSV line {number} has the wrong number of fields.")
            label = row.get("segment", "1").strip()
            if not label:
                raise TrackError(f"CSV line {number} has an empty segment identifier.")
            if label != previous_segment:
                if label in seen_segments:
                    raise TrackError(f"CSV line {number} repeats a noncontiguous segment identifier.")
                seen_segments.add(label)
                previous_segment = label
                segment += 1
            try:
                lat, lon = coordinates(row[latitude].strip(), row[longitude].strip())
                stamp = parse_time(row[time].strip())
            except TrackError as error:
                raise TrackError(f"CSV line {number}. {error}") from error
            samples.append(Sample(stamp, lat, lon, segment, number))
    return Track(path.name, tuple(samples))


def read_gpx(path, payload, cancelled):
    stack = []
    samples = []
    segment = -1
    point_time = None
    gpx, trk, trkseg, trkpt, time = ("",) * 5
    events = iterparse(BytesIO(payload), ("start", "end"), forbid_dtd=True, forbid_entities=True)
    for index, (event, node) in enumerate(events):
        if index % 512 == 0:
            check_cancel(cancelled)
        if event == "start":
            if not stack:
                namespace = node.tag.split("}")[0] + "}" if node.tag.startswith("{") else ""
                gpx, trk, trkseg, trkpt, time = (
                    namespace + name for name in ("gpx", "trk", "trkseg", "trkpt", "time")
                )
                if node.tag != gpx or namespace not in ("", f"{{{GPX}}}", f"{{{GPX_10}}}"):
                    raise TrackError("Expected a GPX 1.0 or 1.1 document.")
            stack.append(node)
            if len(stack) > 32:
                raise TrackError("GPX element nesting exceeds 32 levels.")
            if len(stack) == 3 and node.tag == trkseg and stack[1].tag == trk:
                segment += 1
            if len(stack) == 4 and node.tag == trkpt:
                point_time = None
            continue

        parents = tuple(parent.tag for parent in stack[1:-1]) if len(stack) in (4, 5) else ()
        if node.tag == time and parents == (trk, trkseg, trkpt):
            if point_time is not None:
                raise TrackError("A GPX track point specifies its timestamp more than once.")
            point_time = (node.text or "").strip()
        if node.tag == trkpt and parents == (trk, trkseg):
            if len(samples) == MAX_SAMPLES:
                raise TrackError(f"Tracks are limited to {MAX_SAMPLES:,} samples.")
            number = len(samples) + 1
            try:
                lat, lon = coordinates(node.get("lat"), node.get("lon"))
                if lat is None:
                    raise TrackError("GPX track points require latitude and longitude.")
                samples.append(Sample(parse_time(point_time or ""), lat, lon, segment, number))
            except TrackError as error:
                raise TrackError(f"GPX track point {number}. {error}") from error
        stack.pop()
        if stack:
            stack[-1].remove(node)
    return Track(path.name, tuple(samples))


def read_track(path, cancelled=lambda: False):
    path = Path(path)
    try:
        with path.open("rb") as stream:
            payload = stream.read(MAX_FILE_BYTES + 1)
        if len(payload) > MAX_FILE_BYTES:
            raise TrackError(f"Track files must be at most {MAX_FILE_BYTES // 1024**2} MiB.")
        match path.suffix.lower():
            case ".csv":
                track = read_csv(path, payload, cancelled)
            case ".gpx":
                track = read_gpx(path, payload, cancelled)
            case _:
                raise TrackError("Choose a GPX or CSV track file.")
        check_cancel(cancelled)
        return validate_track(track)
    except (
        OSError,
        UnicodeError,
        ET.ParseError,
        DefusedXmlException,
        csv.Error,
        RecursionError,
    ) as error:
        raise TrackError(f"Could not read {path.name}. {error}") from error


@contextmanager
def atomic_file(path, mode):
    path = Path(path)
    temporary = None
    options = {"encoding": "utf-8", "newline": ""} if mode == "w" else {}
    try:
        with tempfile.NamedTemporaryFile(mode, dir=path.parent, delete=False, **options) as stream:
            temporary = Path(stream.name)
            yield stream
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def flag_text(bits):
    return " | ".join(label for flag, label in FLAG_LABELS.items() if int(bits) & flag)


def number(value, digits):
    return f"{value:.{digits}f}" if value is not None and np.isfinite(value) else ""


def export_csv(path, result, cancelled=lambda: False):
    parameters = json.dumps(asdict(result.profile), separators=(",", ":"), sort_keys=True)
    with atomic_file(path, "w") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            [
                "timestamp",
                "latitude",
                "longitude",
                "segment",
                "source_segment",
                "source_row",
                "status",
                "anomalies",
                "original_latitude",
                "original_longitude",
                "innovation_d2",
                "estimated_vx_mps",
                "estimated_vy_mps",
                "settings_json",
                "geotrace_version",
            ]
        )
        blocks = np.cumsum(result.corrected_starts)
        for i, sample in enumerate(result.track.samples):
            if i % 512 == 0:
                check_cancel(cancelled)
            lon, lat = result.corrected_lon_lat[i]
            vx, vy = result.velocity[i]
            writer.writerow(
                [
                    time_iso(sample.time),
                    number(lat, 9),
                    number(lon, 9),
                    blocks[i],
                    sample.segment + 1,
                    sample.source_row,
                    result.status[i],
                    flag_text(result.flags[i]),
                    repr(sample.lat) if sample.observed else "",
                    repr(sample.lon) if sample.observed else "",
                    number(result.innovation[i], 6),
                    number(vx, 6),
                    number(vy, 6),
                    parameters if i == 0 else "",
                    __version__ if i == 0 else "",
                ]
            )
        check_cancel(cancelled)


def element(parent, name, value=None, attributes=None):
    child = ET.SubElement(parent, name, attributes or {})
    child.text = value
    return child


def export_gpx(path, result, cancelled=lambda: False):
    root = ET.Element(f"{{{GPX}}}gpx", {"version": "1.1", "creator": f"GeoTrace {__version__}"})
    track = element(root, f"{{{GPX}}}trk")
    element(track, f"{{{GPX}}}name", Path(result.track.name).stem + " (corrected)")
    element(track, f"{{{GPX}}}desc", "Model-based estimates from the supplied GPS observations.")
    settings = element(track, f"{{{GPX}}}extensions")
    element(settings, f"{{{META}}}settings", json.dumps(asdict(result.profile), sort_keys=True))
    segment = None
    for i, sample in enumerate(result.track.samples):
        if i % 512 == 0:
            check_cancel(cancelled)
        lon, lat = result.corrected_lon_lat[i]
        if result.corrected_starts[i] or not np.isfinite(lat):
            segment = None
        if not np.isfinite(lat):
            continue
        if segment is None:
            segment = element(track, f"{{{GPX}}}trkseg")
        longitude = "-180.000000000" if round(lon, 9) == 180 else number(lon, 9)
        point = element(
            segment, f"{{{GPX}}}trkpt", attributes={"lat": number(lat, 9), "lon": longitude}
        )
        element(point, f"{{{GPX}}}time", time_iso(sample.time))
        extensions = element(point, f"{{{GPX}}}extensions")
        attributes = {
            "status": str(result.status[i]),
            "sourceSegment": str(sample.segment + 1),
            "sourceRow": str(sample.source_row),
        }
        if sample.observed:
            attributes.update(originalLatitude=repr(sample.lat), originalLongitude=repr(sample.lon))
        if np.isfinite(result.innovation[i]):
            attributes["innovationD2"] = number(result.innovation[i], 6)
        element(extensions, f"{{{META}}}observation", flag_text(result.flags[i]), attributes)
    with atomic_file(path, "wb") as stream:
        check_cancel(cancelled)
        ET.ElementTree(root).write(stream, encoding="utf-8", xml_declaration=True)
        check_cancel(cancelled)
