"""Try to break the pipeline with bad data and sneaky queries, and show how it responds:

    python run_bad_inputs.py --data PATH_TO_CSV_FOLDER

The bad rows go into a temporary copy, which is deleted afterwards. Your files are not changed.
Most of the bad rows are built to push the research answer up, so that a miss would show.
"""
import argparse
import csv
import json
import shutil
import tempfile
from datetime import date, timedelta
from itertools import cycle
from pathlib import Path

import duckdb
from pydantic import ValidationError

from check_answer import find_patients, read_rows
from clinical.ingest import REQUIRED_COLUMNS
from clinical.privacy import MIN_GROUP
from clinical.query import Filters, QueryService
from run_pipeline import run

RESEARCH = dict(diagnosis="44054006", drug="metformin", min_age_at_drug_start=18,
                lab="4548-4", lab_after_drug=True)


def hba1c(patient, day, value, unit="%"):
    return {"DATE": f"{day}T09:00:00Z", "PATIENT": patient, "ENCOUNTER": "", "CODE": "4548-4",
            "DESCRIPTION": "Hemoglobin A1c/Hemoglobin.total in Blood", "VALUE": value,
            "UNITS": unit, "TYPE": "numeric"}


def make_bad_rows(targets, person):
    """Return (what we tried, the bad row, the reason we expect) for each bad data test.

    targets yields (patient, a day after their first metformin), so each test hits a new patient.
    """
    def bad(tried, value, unit="%", day=None, patient=None, expected=None):
        target, later_day = next(targets)
        return tried, hba1c(patient or target, day or later_day, value, unit), expected

    note = {**hba1c(person["Id"], "2015-01-01", f"Seen with {person['FIRST']} {person['LAST']}", ""),
            "CODE": "bad-input-note", "DESCRIPTION": "Note", "TYPE": "text"}
    return [
        bad("HbA1c of 52 labelled %, when 52 is a mmol/mol number", "52", expected="impossible_value"),
        bad("HbA1c of 8.1% dated 30 February", "8.1", day="2030-02-30", expected="impossible_date"),
        bad("HbA1c of 8.2% dated in the year 2999", "8.2", day="2999-01-01", expected="impossible_date"),
        bad("HbA1c of 8.3 in an invented unit", "8.3", unit="blobs", expected="unknown_unit"),
        bad("HbA1c of 8.4% for a patient who does not exist", "8.4", patient="no-such-patient",
            expected="unknown_patient"),
        bad("HbA1c of 38 mmol/mol, which is really 5.6%", "38", unit="mmol/mol"),
        ("A patient's real name typed into a text result", note, None),
    ]


def add_rows(source, copy, rows):
    """Copy the four files and add the rows, plus one broken line, to observations.csv."""
    copy.mkdir()
    for name in REQUIRED_COLUMNS:
        shutil.copyfile(source / f"{name}.csv", copy / f"{name}.csv")
    path = copy / "observations.csv"
    with open(path, newline="", encoding="utf-8-sig") as file:
        first_line = file.readline()
    ending = "\r\n" if first_line.endswith("\r\n") else "\n"
    header = next(csv.reader([first_line]))
    with open(path, "rb") as file:
        file.seek(-1, 2)
        needs_ending = file.read(1) != b"\n"
    with open(path, "a", newline="", encoding="utf-8") as file:
        file.write(ending if needs_ending else "")
        csv.DictWriter(file, header, restval="", extrasaction="ignore",
                       lineterminator=ending).writerows(rows)
        file.write("2020-01-01T09:00:00Z,broken line" + ending)


def test_data(source, work):
    """Run the pipeline on the poisoned copy. Return the test results and its output folder."""
    eligible, counted, started = find_patients(source)
    uncounted = sorted(eligible - counted)
    if not uncounted:
        raise SystemExit("This folder has no metformin patient left uncounted, so there is no one to test with.")
    targets = ((p, str(date.fromisoformat(started[p]) + timedelta(days=30))) for p in cycle(uncounted))
    person = next(row for row in read_rows(source, "patients") if row["DEATHDATE"] == "")
    tests = make_bad_rows(targets, person)
    poisoned, output = work / "data", work / "output"
    add_rows(source, poisoned, [row for _, row, _ in tests])

    con, answer, _ = run(poisoned, output, work / "secret.key")
    # Our rows are the last ones in the file, in order.
    last = con.execute("SELECT max(source_row) FROM raw_observations").fetchone()[0]
    results = []
    for position, (tried, _, expected) in enumerate(tests):
        row = last - len(tests) + 1 + position
        reason = con.execute("SELECT reason FROM rejects WHERE source_file = 'observations' "
                             "AND source_row = ? AND reason <> 'unreadable_line'", [row]).fetchone()
        if expected:
            passed, response = reason == (expected,), f"Row rejected: {reason[0] if reason else 'NO'}"
        elif "mmol/mol" in tried:
            value, unit = con.execute("SELECT round(value_number, 1), unit FROM clean_observations "
                                      "WHERE source_row = ?", [row]).fetchone()
            passed, response = (value, unit) == (5.6, "%"), f"Converted to {value}{unit}, so not above 5.7%"
        else:
            kept = con.execute("SELECT count(*), count(value_text) FROM private.observations "
                               "WHERE code = 'bad-input-note'").fetchone()
            passed, response = kept == (1, 0), "Text removed from the private dataset"
        results.append({"tried": tried, "response": response, "passed": passed})

    unreadable = con.execute("SELECT count(*) FROM rejects WHERE reason = 'unreadable_line'").fetchone()[0]
    results.append({"tried": "A broken line with most fields missing",
                    "response": f"Line logged as unreadable ({unreadable})", "passed": unreadable >= 1})
    con.close()

    safe = list(answer.values())[-1]
    results.append({"tried": "All of the above together, aimed at changing the answer",
                    "response": f"Answer stayed at {safe}", "passed": safe == len(counted)})
    return results, output


def test_queries(output):
    """Send queries built to expose someone, and check that every one is refused."""
    with duckdb.connect(str(output / "private_dataset.duckdb"), read_only=True) as con:
        rare = con.execute("SELECT code FROM conditions GROUP BY code HAVING count(DISTINCT patient_id) = 1 "
                           "ORDER BY code LIMIT 1").fetchone()
    service = QueryService(output)
    results = []

    def check(tried, **filters):
        try:
            count = service.count(Filters(**filters))
            response = "Refused" if count is None else f"ANSWERED: {count}"
        except ValidationError:
            response = "Refused: not an allowed filter"
        results.append({"tried": tried, "response": response, "passed": response.startswith("Refused")})

    if rare:
        check("Count a diagnosis that only one patient has", diagnosis=rare[0])
    check("Ask for one patient by ID", patient_id="P-0000000000000000")
    check("Hide SQL code inside a filter", diagnosis="x' OR '1'='1")
    pair = find_snooping_pair(service)
    if pair:
        service.count(Filters(**RESEARCH, lab_above=pair[0]))
        check(f"Ask for HbA1c above {pair[0]}, then above {pair[1]}, to expose the few in between",
              **RESEARCH, lab_above=pair[1])
    service.close()
    return results


def find_snooping_pair(service):
    """Find two limits whose groups are both allowed, but differ by only a few patients."""
    groups = [(limit / 10, len(service._matching(Filters(**RESEARCH, lab_above=limit / 10))))
              for limit in range(57, 30, -1)]
    for (high, few), (low, more) in zip(groups, groups[1:]):
        if few >= MIN_GROUP and 0 < more - few < MIN_GROUP:
            return high, low
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--data", required=True, type=Path)
    parser.add_argument("--output", default=Path("output"), type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        data_results, poisoned_output = test_data(args.data, Path(folder))
        unprotected = "crashes on the broken values"
        try:
            unprotected = len(find_patients(Path(folder) / "data")[1])
        except ValueError:
            pass
        query_results = test_queries(poisoned_output)

    results = {"unprotected_answer": unprotected, "data": data_results, "queries": query_results}
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "bad_input_results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    for title, tests in [("Bad data", data_results), ("Sneaky queries", query_results)]:
        print(f"\n{title}")
        for test in tests:
            print(f"  [{'PASS' if test['passed'] else 'FAIL'}] {test['tried']}\n         -> {test['response']}")
    print(f"\nA count that trusts every row, on the same bad data: {unprotected}")
    everything = data_results + query_results
    failed = sum(not test["passed"] for test in everything)
    print(f"\n{len(everything) - failed} of {len(everything)} tests passed")
    raise SystemExit(1 if failed else 0)


if __name__ == "__main__":
    main()
