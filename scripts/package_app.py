import argparse
import importlib.metadata
import shutil
import subprocess
import sys
from pathlib import Path

RUNTIME_DISTRIBUTIONS = (
    "numpy",
    "scipy",
    "pyproj",
    "PySide6-Essentials",
    "shiboken6",
    "pyqtgraph",
    "defusedxml",
    "certifi",
    "pyinstaller",
)


def copy_notices(root, bundle):
    destination = bundle / "third-party-licenses"
    shutil.copytree(root / "licenses", destination, dirs_exist_ok=True)
    for project in RUNTIME_DISTRIBUTIONS:
        package = importlib.metadata.distribution(project)
        for file in package.files or ():
            filename = file.name.casefold()
            is_notice = filename.startswith(("license", "copying", "notice", "copyright"))
            if is_notice and any(part.endswith(".dist-info") for part in file.parts):
                folder = destination / project
                folder.mkdir(exist_ok=True)
                shutil.copyfile(package.locate_file(file), folder / file.name)
    shutil.copytree(root / "docs", bundle / "docs", dirs_exist_ok=True)
    for filename in ("LICENSE", "THIRD_PARTY_NOTICES.md", "README.md", "TECHNICAL_PAPER.md"):
        shutil.copyfile(root / filename, bundle / filename)


def main():
    parser = argparse.ArgumentParser(description="Build a native GeoTrace on-directory bundle.")
    parser.add_argument("--out", type=Path, default=Path("dist"))
    parser.add_argument("--work", type=Path, default=Path("build"))
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    out, work = args.out.resolve(), args.work.resolve()
    out.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    args = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--onedir",
        "--windowed",
        "--noupx",
        "--name",
        "GeoTrace",
        "--paths",
        str(root),
        "--distpath",
        str(out),
        "--workpath",
        str(work),
        "--specpath",
        str(work),
        "--add-data",
        f"{root / 'geotrace' / 'theme.qss'}:geotrace",
        "--add-data",
        f"{root / 'examples'}:examples",
        "--exclude-module",
        "matplotlib",
        "--exclude-module",
        "IPython",
        str(root / "geotrace" / "__main__.py"),
    ]
    subprocess.run(args, cwd=root, check=True)
    bundle = out / "GeoTrace"
    copy_notices(root, bundle)
    print(f"Native bundle written to {bundle}")


if __name__ == "__main__":
    main()
