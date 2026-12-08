# GeoTrace

GeoTrace is a desktop app for inspecting noisy or incomplete GPS tracks. It compares the recorded path with a constant-velocity Kalman estimate, optionally smooths the estimate with Rauch–Tung–Striebel (RTS), and lets you inspect outliers and gaps before exporting. Processing stays on your computer.

[Download for Windows](https://github.com/hymandot/GeoTrace/releases/latest) · [Sample tracks](examples) · [Validation results](docs/VALIDATION.md)

![Original and estimated paths with flagged samples on the synthetic Harbor loop](docs/geotrace.png)

## Inspect a track

1. Extract `GeoTrace-Windows-x64.zip` and open `GeoTrace/GeoTrace.exe`. Keep the supporting files beside it. The bundle includes Python and Qt.
2. Try the built-in Harbor loop or drop in a GPX or CSV. Choose a motion profile, then select **Run correction**.
3. Toggle the original and corrected layers to compare them. Use the anomaly table or plot markers to inspect individual observations.
4. Select **Export results** for GPX, CSV, or a standalone HTML report you can print.

The portable bundle targets Windows x86-64. Use the [workflow artifacts](https://github.com/hymandot/GeoTrace/actions/workflows/ci.yml) for development builds or run from source on Linux.

## Import formats

- **GPX** supports timestamped track points in GPX 1.0 or 1.1 track segments. GeoTrace preserves segment boundaries across tracks and skips empty segments. Every track point needs coordinates and a timestamp. Analysis uses horizontal position.
- **CSV** must be comma-delimited UTF-8 with headers `timestamp,latitude,longitude`. The app also accepts `time`, `lat`, `lon`, or `lng` as aliases. Add an optional `segment` column to divide the file into contiguous groups. Leave both coordinate fields blank for a known timestamp without a fix.
- Enter ISO 8601 timestamps with an explicit UTC offset or `Z`. Unix seconds are also supported. GeoTrace normalizes times to UTC at microsecond precision and requires strictly increasing timestamps within each source segment. The same timestamp can appear in separate segments.
- Input is limited to 60,000 samples and 32 MiB. All positions must fit within 250 km of the first observed position. Invalid rows are reported without replacing a track already open in the app.

```csv
timestamp,latitude,longitude,segment
2025-04-11T12:00:00Z,37.807000,-122.427000,A
2025-04-11T12:00:01Z,,,A
2025-04-11T12:00:02Z,37.807026,-122.426982,A
2025-04-11T12:00:50Z,37.807080,-122.426920,B
```

## Read the estimates

A high original interval speed can arise from measurement noise, especially at short sampling intervals. The displayed anomaly labels distinguish high speed, an isolated jump, stationary jitter, innovation rejection, a recording gap, a missing position, and an estimator restart. A sample can have several labels. The trajectory view shows flags on available positions and diamonds at recording gap endpoints. The anomaly table also includes observations without coordinates.

`corrected` means an accepted observation moved by more than 1 mm in the local plane. `unchanged` means an accepted position moved at most 1 mm. `rejected` means the estimator excluded the position observation after innovation gating. A rejected observation can still have a model estimate at its timestamp. `estimated` denotes a position inferred at a timestamp with missing coordinates. `missing` denotes a timestamp without a usable observation or estimate.

CSV export includes every timestamp, source segment and row number, original coordinates, analysis segment, sample status, flags, squared innovation distance, and east/north estimated state velocities where available. Settings and version are in the first data row. GPX 1.1 exports available estimates as track points, breaks segments at discontinuities, and uses extensions in `urn:geotrace:correction:1` for settings and per-point metadata. A timestamp with no estimate has no GPX point. GPX readers normally display the track even if they ignore extensions. GeoTrace imports the canonical coordinates of a reimported export. Keep the original file if you want to rerun analysis on its original coordinates.

On the [96 synthetic scenarios](docs/VALIDATION.md), median position RMSE was 8.112 m for raw samples and 1.310 m after smoothing. Some clean, sharp turns got worse. The [technical paper](TECHNICAL_PAPER.md) describes the test conditions and limits. Real-world accuracy requires an independent reference track.

## Architecture

[`geotrace/files.py`](geotrace/files.py) reads tracks and writes exports. [`geotrace/geo.py`](geotrace/geo.py) maps WGS 84 positions into a local plane. [`geotrace/kalman.py`](geotrace/kalman.py) implements the estimator. [`geotrace/analysis.py`](geotrace/analysis.py) connects it to gap handling, anomaly classification, and optional smoothing. The PySide6 desktop in [`geotrace/gui.py`](geotrace/gui.py) displays the results.

## Run or build from source

Use CPython 3.12 x86-64. The workflow uses 3.12.10 and the requirement files pin Python packages and build tooling. Linux source runs require Qt’s usual platform libraries for an X11 or Wayland desktop. Headless checks use Qt’s offscreen plugin.

**Windows PowerShell**

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\.venv\Scripts\python.exe -m geotrace
```

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m scripts.package_app
$p = Start-Process ".\dist\GeoTrace\GeoTrace.exe" -ArgumentList "--smoke-test" -Wait -PassThru
if ($p.ExitCode -ne 0) { throw "GeoTrace startup check failed." }
Compress-Archive -Path dist/GeoTrace -DestinationPath dist/GeoTrace-Windows-x64.zip
```

**Linux shell**

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m geotrace
```

```sh
ruff check .
ruff format --check .
QT_QPA_PLATFORM=offscreen python -m unittest discover -s tests -v
python -m scripts.generate_examples
OPENBLAS_NUM_THREADS=1 python -m scripts.experiment
OPENBLAS_NUM_THREADS=1 python -m scripts.benchmark --out docs/benchmark-rts.json
OPENBLAS_NUM_THREADS=1 python -m scripts.benchmark --no-smoothing --out docs/benchmark-kalman.json
```

Run these commands from the repository root. You can pass a track as a command-line argument, for example `python -m geotrace examples/straight-2mps.gpx`. For a native Linux bundle, install `requirements-build.txt` and run `python -m scripts.package_app` on Linux. For Windows packaging, run the same script on Windows or use the included workflow.
[MIT license](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)
