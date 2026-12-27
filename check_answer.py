"""Work out the research answer a second way: plain Python, no database, none of our cleaning code.

    python check_answer.py --data PATH_TO_CSV_FOLDER

If this and run_pipeline.py agree, a mistake would have to be made twice, in two different ways.
It trusts every row, so it is only right when the data is clean. run_bad_inputs.py uses that to
show what bad rows would do to an unprotected count.
"""
import argparse
import csv
from pathlib import Path


def read_rows(folder, name):
    csv.field_size_limit(2**30)  # some observations hold very long heart recordings
    with open(Path(folder) / f"{name}.csv", newline="", encoding="utf-8-sig") as file:
        for row in csv.DictReader(file):
            if None not in row.values():  # skip lines with missing fields
                yield row


def find_patients(folder):
    """Return (patients who could count, those who do count, each one's first metformin day)."""
    # ISO dates sort correctly as text, so no date library is needed.
    started = {}
    for row in read_rows(folder, "medications"):
        if "metformin" in row["DESCRIPTION"].lower():
            day = row["START"][:10]
            started[row["PATIENT"]] = min(day, started.get(row["PATIENT"], day))

    diabetic = {row["PATIENT"] for row in read_rows(folder, "conditions") if row["CODE"] == "44054006"}
    adult = {row["Id"] for row in read_rows(folder, "patients")
             if row["Id"] in started and _is_adult(row["BIRTHDATE"], started[row["Id"]])}
    high_after = {row["PATIENT"] for row in read_rows(folder, "observations")
                  if row["CODE"] == "4548-4" and row["PATIENT"] in started
                  and row["DATE"][:10] > started[row["PATIENT"]] and float(row["VALUE"]) > 5.7}
    return adult & diabetic, adult & diabetic & high_after, started


def _is_adult(birth, day):
    birthday_18 = f"{int(birth[:4]) + 18}{birth[4:]}"
    return day >= birthday_18


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--data", required=True, type=Path)
    print("Answer:", len(find_patients(parser.parse_args().data)[1]))


if __name__ == "__main__":
    main()
