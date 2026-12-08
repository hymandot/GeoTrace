# GeoTrace

GeoTrace is an offline desktop application for inspecting and correcting regional GPS tracks. It plots original and estimated trajectories in a local metric coordinate system, flags suspect observations and recording gaps, and exports estimates with their correction metadata. It uses a constant-velocity Kalman filter and optional Rauch–Tung–Striebel (RTS) smoothing. Corrected positions are estimates. Measuring real-world accuracy requires independent reference data.

Maintained by [HymanCodes](https://github.com/hymandot).

## Start on Windows

1. Download `GeoTrace-Windows-x64.zip` from [GitHub Releases](https://github.com/hymandot/GeoTrace/releases) and extract it completely. For a development build, download the `GeoTrace-Windows-x64` artifact from a successful [workflow run](https://github.com/hymandot/GeoTrace/actions) and extract the enclosed ZIP.
2. Open the `GeoTrace` folder and run `GeoTrace.exe`. Keep the executable and its supporting files together.
3. Inspect the built-in synthetic Harbor loop, or drop in a GPX or CSV track. Choose a motion profile, adjust the settings if needed, and select **Run correction**.
4. Use the layer toggles and **Fit view** to compare paths. Scroll to zoom or drag to pan. To inspect an observation, select a plotted marker or use the arrow keys to move through the **Anomalies** table.
5. Select **Export results** to save GPX, CSV, or a printable HTML report. Open the HTML with a local browser to print or save to PDF.

The extracted bundle runs on Windows x86-64 with no Python installation, developer tools, account, or internet connection. Windows 10/11 x86-64 is the primary target. The workflow tests Windows on the native GitHub Actions runner. Check [the build and validation status](docs/VALIDATION.md) before relying on a particular build.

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

## Interpret and export results

A high original interval speed can arise from measurement noise, especially at short sampling intervals. The displayed anomaly labels distinguish high speed, an isolated jump, stationary jitter, innovation rejection, a recording gap, a missing position, and an estimator restart. A sample can have several labels. The trajectory view shows flags on available positions and diamonds at recording gap endpoints. The anomaly table also includes observations without coordinates.

`corrected` means an accepted observation moved by more than 1 mm in the local plane. `unchanged` means an accepted position moved at most 1 mm. `rejected` means the estimator excluded the position observation after innovation gating. A rejected observation can still have a model estimate at its timestamp. `estimated` denotes a position inferred at a timestamp with missing coordinates. `missing` denotes a timestamp without a usable observation or estimate.

CSV export includes every timestamp, source segment and row number, original coordinates, analysis segment, sample status, flags, squared innovation distance, and east/north estimated state velocities where available. Settings and version are in the first data row. GPX 1.1 exports available estimates as track points, breaks segments at discontinuities, and uses extensions in `urn:geotrace:correction:1` for settings and per-point metadata. A timestamp with no estimate has no GPX point. GPX readers normally display the track even if they ignore extensions. GeoTrace imports the canonical coordinates of a reimported export. Keep the original file if you want to rerun analysis on its original coordinates.

See [the technical paper](TECHNICAL_PAPER.md) for formulas, experimental results and limits. [Validation details](docs/VALIDATION.md) include acceptance criteria and measurements.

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

Run these commands from the repository root. You can pass a track as a command-line argument, for example `python -m geotrace examples/straight-2mps.gpx`. For a native Linux bundle, install `requirements-build.txt` and run `python -m scripts.package_app` on Linux. For Windows packaging, run the same script on Windows or use the included workflow. See [the MIT license](LICENSE) and [third-party notices](THIRD_PARTY_NOTICES.md).
