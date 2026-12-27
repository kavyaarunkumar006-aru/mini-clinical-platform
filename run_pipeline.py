"""Run the whole pipeline with one command:

    python run_pipeline.py --data PATH_TO_CSV_FOLDER
"""
import argparse
from pathlib import Path

import duckdb

from clinical import ingest, normalize, privacy, report, research


def run(data, output, key_file):
    """Run every stage. Returns the database connection, the answer and the report text."""
    # Raw patient details stay in memory. Only the private dataset and totals reach the disk.
    con = duckdb.connect()
    output.mkdir(parents=True, exist_ok=True)
    ingest.load(con, data)
    normalize.normalize(con)
    before = research.answer(con, "clean_")
    privacy.protect(con, privacy.read_or_create_key(key_file), output / "private_dataset.duckdb")
    after = research.answer(con, "private.")
    if before != after:
        raise RuntimeError(f"Privacy changed the answer: {before} became {after}")
    return con, after, report.write(con, output, after)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--data", required=True, type=Path, help="folder holding the four CSV files")
    parser.add_argument("--output", default=Path("output"), type=Path, help="where to write results")
    parser.add_argument("--key", default=Path("secret.key"), type=Path,
                        help="secret key file, created on the first run; never share it")
    args = parser.parse_args()
    try:
        _, _, text = run(args.data, args.output, args.key)
    except (FileNotFoundError, ValueError, duckdb.InvalidInputException) as error:
        raise SystemExit(f"Error: {error}")
    except PermissionError:
        raise SystemExit("Error: the old dataset is in use. Stop run_api.py and the demo page, then retry.")
    print(text)
    print(f"Saved to {args.output.resolve()}")


if __name__ == "__main__":
    main()
