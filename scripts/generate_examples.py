from pathlib import Path

from geotrace.synthetic import harbor_loop, simulate, write_example


def main():
    directory = Path(__file__).resolve().parents[1] / "examples"
    directory.mkdir(exist_ok=True)
    write_example(directory / "harbor-loop.gpx", harbor_loop())
    write_example(directory / "straight-2mps.gpx", simulate("straight", seed=7, contaminated=False)[0])
    write_example(
        directory / "sharp-turns.gpx", simulate("turns", seed=19, irregular=True, contaminated=True)[0]
    )


if __name__ == "__main__":
    main()
