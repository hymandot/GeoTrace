import csv
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

import numpy as np

from geotrace.analysis import analyze, prepare
from geotrace.files import GPX, META, export_csv, export_gpx, read_track
from geotrace.model import PROFILES, Cancelled, Track, TrackError
from geotrace.report import export_report
from geotrace.synthetic import simulate

CSV = "timestamp,latitude,longitude,segment\n"


class FileTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.folder = Path(self.temporary.name)

    def put(self, name, text):
        path = self.folder / name
        path.write_text(text, encoding="utf-8")
        return path

    def test_csv_accepts_offsets_missing_epoch_and_segment_restarts(self):
        path = self.put("track.csv", CSV + "2025-01-01T04:30:00+04:30,1,2,a\n1735689601,,,a\n0,2,3,b\n")
        samples = read_track(path).samples
        self.assertEqual(samples[0].time, 1735689600)
        self.assertIsNone(samples[1].lat)
        self.assertEqual([sample.segment for sample in samples], [0, 0, 1])

    def test_csv_rejects_bad_rows(self):
        rows = (
            ("0,1,2,a\n0,1,2,a\n", "duplicates a timestamp"),
            ("2,1,2,a\n1,1,2,a\n", "out of time order"),
            ("0,NaN,2,a\n", "outside WGS84"),
            ("0,91,2,a\n", "outside WGS84"),
            ("0,1,,a\n", "both be blank"),
            ("2025-01-01T12:00:00,1,2,a\n", "with a time zone"),
            ("0,,,a\n", "no valid position"),
            ("0,1,2,a,extra\n", "wrong number"),
            ("0,1,2,a\n1,2,3,b\n2,2,3,a\n", "noncontiguous"),
            ("0,1,2,a\n0.0000001,1,2,a\n", "duplicates a timestamp"),
        )
        for body, message in rows:
            with self.subTest(body=body), self.assertRaisesRegex(TrackError, message):
                read_track(self.put("invalid.csv", CSV + body))

    def test_bounded_and_defensive_gpx_parser(self):
        path = self.put("bad.gpx", '<!DOCTYPE gpx [<!ENTITY x "a">]><gpx/>')
        with self.assertRaisesRegex(TrackError, "DTDForbidden"):
            read_track(path)
        path = self.put("bad.gpx", "<gpx><trk>")
        with self.assertRaises(TrackError):
            read_track(path)
        path = self.put("bad.gpx", "<gpx><trk><trkseg><trkpt lat='1' lon='2'/></trkseg></trk></gpx>")
        with self.assertRaisesRegex(TrackError, "track point 1"):
            read_track(path)
        with patch("geotrace.files.MAX_FILE_BYTES", 10), self.assertRaisesRegex(TrackError, "at most"):
            read_track(path)

    def test_gpx_10_multiple_tracks_and_empty_segment(self):
        path = self.put(
            "old.gpx",
            """
<gpx version="1.0" xmlns="http://www.topografix.com/GPX/1/0">
<trk><trkseg/><trkseg><trkpt lat="1" lon="2"><time>2025-01-01T00:00:00Z</time></trkpt></trkseg></trk>
<trk><trkseg><trkpt lat="1" lon="2"><time>2025-01-01T00:00:00Z</time></trkpt></trkseg></trk>
</gpx>""".strip(),
        )
        self.assertEqual([sample.segment for sample in read_track(path).samples], [1, 2])

    def test_csv_gpx_and_html_exports(self):
        track, _ = simulate("straight", contaminated=True)
        track = Track("<unsafe>&.gpx", track.samples)
        result = analyze(prepare(track), PROFILES["Walking"])
        csv_path = self.folder / "result.csv"
        gpx_path = self.folder / "result.gpx"
        report_path = self.folder / "result.html"
        export_csv(csv_path, result)
        export_gpx(gpx_path, result)
        export_report(report_path, result)
        with csv_path.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(rows[60]["status"], "rejected")
        self.assertIn("Innovation outlier", rows[60]["anomalies"])
        self.assertTrue(rows[60]["original_latitude"])
        self.assertEqual(rows[120]["status"], "estimated")
        self.assertFalse(rows[120]["original_latitude"])
        self.assertIn("measurement_sigma", rows[0]["settings_json"])
        data = prepare(read_track(csv_path))
        np.testing.assert_allclose(data.lon_lat, result.corrected_lon_lat, atol=1e-9, rtol=0)
        root = ET.parse(gpx_path).getroot()
        self.assertEqual(root.tag, f"{{{GPX}}}gpx")
        self.assertEqual(len(root.findall(f".//{{{GPX}}}trkseg")), 2)
        observations = root.findall(f".//{{{META}}}observation")
        self.assertEqual(observations[60].get("status"), "rejected")
        self.assertEqual(len(read_track(gpx_path).samples), len(rows))
        report = report_path.read_text(encoding="utf-8")
        self.assertIn("&lt;unsafe&gt;&amp;.gpx", report)
        self.assertIn("independent reference", report)
        self.assertIn("Showing 1 of 1 recording gaps", report)

    def test_cancelled_export_preserves_existing_file(self):
        path = self.put("existing.csv", "prior contents")
        track, _ = simulate("straight")
        with self.assertRaises(Cancelled):
            export_csv(path, analyze(prepare(track), PROFILES["Walking"]), cancelled=lambda: True)
        self.assertEqual(path.read_text(encoding="utf-8"), "prior contents")
        self.assertEqual(list(self.folder.iterdir()), [path])
