# GeoTrace validation

## Accuracy on synthetic tracks

The matrix contains 96 deterministic scenarios and 384 method runs. Position errors are geodesic and use a common valid position mask. Distance errors use common usable intervals. All four methods retained 237 to 240 comparable positions per scenario.

| Method | Lower position RMSE than raw | Median position RMSE | Median absolute distance error | Median RMSE near sharp turns |
| --- | ---: | ---: | ---: | ---: |
| Raw | Reference | 8.112 m | 1,071.557 m | 6.549 m |
| Seven-sample moving average | 87 / 96 | 3.083 m | 56.111 m | 3.658 m |
| Kalman | 93 / 96 | 3.527 m | 200.722 m | 3.913 m |
| Kalman + RTS | 93 / 96 | 1.310 m | 8.330 m | 2.029 m |

### Required straight-line regression

A 2 m/s trajectory with 240 measurements at 1 Hz, 5 m per-axis Gaussian noise, and seed 7 produced the following position RMSE values.

| Raw | Moving average | Kalman | Kalman + RTS |
| ---: | ---: | ---: | ---: |
| 6.609 m | 2.605 m | 3.518 m | 1.998 m |

The automated regression also requires both Kalman modes to beat raw for seeds 19 and 41.

### Sharp turns and innovation gating

Both Kalman modes increased position RMSE on all three seeds of the clean 90° turn scenario with 0.2 m noise and approximately 2.4 s irregular sampling. At seed 7, position RMSE was **0.269 m raw**, **6.206 m Kalman**, and **1.045 m RTS**. Near turns, the same scenario produced **0.283 m raw**, **4.239 m Kalman**, and **1.349 m RTS**. A fixed acceleration density and gate can reject accurate observations when the actual motion changes abruptly.

The gate flagged 212 of 22,656 scored ordinary observations (0.936%) and all 96 scored injected outliers. The ordinary rate includes model-mismatch cases, especially low-noise turns. Gate performance in this experiment does not establish an operational false-positive or detection rate for real GPS tracks.

The full values, including signed distance error and evaluated sample counts, are in [experiment-results.csv](experiment-results.csv). See [the technical paper](../TECHNICAL_PAPER.md) for formulas, test conditions and real-world limitations.

## Linux performance measurements

Measured with CPython 3.12.14 on Linux x86-64 on an Intel Xeon Platinum 8370C Cloud instance. Each row reflects three runs in one process with `OPENBLAS_NUM_THREADS=1` and a 4 GiB process virtual-memory limit. Runtime covers projection preparation, estimation and statistics on 60,000 irregular observations. Peak RSS includes the Python process and synthetic data generation. These measurements exclude the GUI and file I/O.

| Mode | Median runtime | Peak process RSS |
| --- | ---: | ---: |
| Forward Kalman | 3.43 s | 130.2 MiB |
| Kalman + RTS | 6.16 s | 135.7 MiB |

See [forward benchmark JSON](benchmark-kalman.json) and [RTS benchmark JSON](benchmark-rts.json). In a separate file I/O check, corrected 60,000-point tracks exported and reimported as 19,634,813-byte GPX and 9,923,031-byte CSV. Both the large GPX and the corrected Harbor loop passed validation against the [GPX 1.1 schema](https://www.topografix.com/GPX/1/1/gpx.xsd).

## Acceptance criteria

| Acceptance criterion | Status | Evidence |
| --- | --- | --- |
| Offline single-window workflow | Passed | Linux headless Qt checks exercised drag-and-drop, correction, overlays, anomaly navigation, preset changes, cancellation and three export types. |
| Track validation, WGS84 and regional bounds | Passed | Malformed files, duplicate timestamps, missing positions, segment restarts, projection round trips and antimeridian cases covered. |
| Estimation, segmentation and stats | Passed | Variable time steps, Joseph updates, positive covariance eigenvalues, innovation rejection, gap handling, short missing runs and estimator restarts covered. |
| Scientific regression and method comparison | Passed | Straight-line regression succeeded for three seeds. Experiment contains 96 scenarios, including worsened sharp-turn cases. |
| Formatting, lint and automated tests | Passed | Ruff lint and format checks, dependency consistency and all 19 tests passed on Linux. |
| Bounded workload and valid exports | Passed | 60,000-point benchmark ran with a 4 GiB process limit. Maximum-count exported GPX and CSV reimported. GPX passed schema validation. |
| Source, examples, papers, license and workflow | Passed | Source tree contains pinned requirements, synthetic datasets and generator, README, technical paper, MIT license, dependency notices and Linux/Windows jobs. Workflow passed actionlint. |
| Frozen Linux application startup | Passed | Native PyInstaller bundle started with the offscreen Qt plugin and corrected its bundled Harbor loop. |
| Native Windows tests and portable ZIP | Passed | The Windows Server 2022 x86-64 runner passed the test suite, packaged GeoTrace and smoke-tested the executable after ZIP extraction. [GitHub Actions run](https://github.com/hymandot/GeoTrace/actions/runs/47888530698) |
| End-to-end operation on a 4 GB Windows PC | Unverified | Linux numerical performance was measured under a per-process limit. A Windows hardware run is still needed. |
| Real GPS accuracy against an independent reference | Unverified | Validation used synthetic ground truth. |

## Screenshot

![GeoTrace showing the synthetic Harbor loop and its GPS anomalies](geotrace.png)
