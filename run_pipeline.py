"""Run the whole pipeline with one command:

    python run_pipeline.py --data PATH_TO_CSV_FOLDER
"""
import argparse
from pathlib import Path

import duckdb

from clinical import ingest, normalize, report, research


def run(data, output):
    # Raw patient details stay in memory. Only results without them are written to disk.
    con = duckdb.connect()
    ingest.load(con, data)
    normalize.normalize(con)
    answer = research.answer(con)
    output.mkdir(parents=True, exist_ok=True)
    return con, answer, report.write(con, output, answer)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--data", required=True, type=Path, help="folder holding the four CSV files")
    parser.add_argument("--output", default=Path("output"), type=Path, help="where to write results")
    args = parser.parse_args()
    try:
        _, _, text = run(args.data, args.output)
    except (FileNotFoundError, ValueError, duckdb.InvalidInputException) as error:
        raise SystemExit(f"Error: {error}")
    print(text)
    print(f"Saved to {args.output.resolve()}")


if __name__ == "__main__":
    main()
