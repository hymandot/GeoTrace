import argparse
import json
import platform
import sys
from dataclasses import replace
from pathlib import Path
from statistics import median
from time import perf_counter

from geotrace.analysis import analyze, prepare
from geotrace.model import MAX_SAMPLES, PROFILES
from geotrace.synthetic import simulate


def peak_rss_mib():
    if sys.platform == "win32":
        from ctypes import Structure, WinDLL, byref, c_size_t, sizeof, wintypes

        class Counters(Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("page_faults", wintypes.DWORD),
                ("peak_working_set", c_size_t),
                ("working_set", c_size_t),
                ("fields", c_size_t * 6),
            ]

        counters = Counters()
        counters.cb = sizeof(counters)
        process = WinDLL("kernel32").GetCurrentProcess
        process.restype = wintypes.HANDLE
        get_info = WinDLL("psapi").GetProcessMemoryInfo
        get_info.argtypes = [wintypes.HANDLE, wintypes.LPVOID, wintypes.DWORD]
        get_info.restype = wintypes.BOOL
        if not get_info(process(), byref(counters), counters.cb):
            raise OSError("Windows could not read process memory counters.")
        return counters.peak_working_set / 1024**2

    from resource import RUSAGE_SELF, getrusage

    peak = getrusage(RUSAGE_SELF).ru_maxrss
    return peak / (1024**2 if sys.platform == "darwin" else 1024)


def main():
    parser = argparse.ArgumentParser(description="Benchmark the numerical pipeline in one process.")
    parser.add_argument("--samples", type=int, default=MAX_SAMPLES)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--no-smoothing", action="store_true")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if not 240 <= args.samples <= MAX_SAMPLES or not 1 <= args.repeats <= 10:
        parser.error(f"Use 240–{MAX_SAMPLES:,} samples and 1–10 repeats.")
    track, _ = simulate("turns", count=args.samples, seed=41, dt=0.7, irregular=True, contaminated=True)
    profile = replace(PROFILES["Walking"], smooth=not args.no_smoothing)
    timings = []
    for _ in range(args.repeats):
        start = perf_counter()
        data = prepare(track)
        projected = perf_counter()
        result = analyze(data, profile)
        end = perf_counter()
        timings.append(
            {
                "prepare_s": projected - start,
                "analyze_s": end - projected,
                "total_s": end - start,
            }
        )
        del data, result
    summary = {
        "platform": platform.platform(),
        "machine": platform.machine(),
        "python": platform.python_version(),
        "samples": args.samples,
        "rts": profile.smooth,
        "repeats": timings,
        "median_total_s": median(run["total_s"] for run in timings),
        "peak_process_rss_mib": peak_rss_mib(),
    }
    text = json.dumps(summary, indent=2) + "\n"
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    print(text, end="")


if __name__ == "__main__":
    main()
