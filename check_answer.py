"""Work out the research answer a second way: plain Python, no database, none of our cleaning code.

    python check_answer.py --data PATH_TO_CSV_FOLDER

If this and run_pipeline.py agree, a mistake would have to be made twice, in two different ways.
"""
import argparse
import csv
from pathlib import Path


def rows(folder, name):
    with open(folder / f"{name}.csv", newline="", encoding="utf-8-sig") as file:
        yield from csv.DictReader(file)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", required=True, type=Path)
    folder = parser.parse_args().data
    csv.field_size_limit(2**30)  # some observations hold very long ECG recordings

    # ISO dates sort correctly as text, so no date library is needed.
    started = {}
    for row in rows(folder, "medications"):
        if "metformin" in row["DESCRIPTION"].lower():
            day = row["START"][:10]
            started[row["PATIENT"]] = min(day, started.get(row["PATIENT"], day))

    diabetic = {row["PATIENT"] for row in rows(folder, "conditions") if row["CODE"] == "44054006"}

    def is_adult(birth, day):
        birthday_18 = f"{int(birth[:4]) + 18}{birth[4:]}"
        return day >= birthday_18

    adult = {row["Id"] for row in rows(folder, "patients")
             if row["Id"] in started and is_adult(row["BIRTHDATE"], started[row["Id"]])}

    high_after = {row["PATIENT"] for row in rows(folder, "observations")
                  if row["CODE"] == "4548-4" and row["PATIENT"] in started
                  and row["DATE"][:10] > started[row["PATIENT"]] and float(row["VALUE"]) > 5.7}

    print("Answer:", len(adult & diabetic & high_after))


if __name__ == "__main__":
    main()
