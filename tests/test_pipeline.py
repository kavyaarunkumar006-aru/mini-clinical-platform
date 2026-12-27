"""Tests on tiny made-up patients, where the right answer can be worked out by hand."""
import csv
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from clinical.drugs import generic_name  # noqa: E402
from clinical.report import reconcile  # noqa: E402
from run_pipeline import run  # noqa: E402

METFORMIN = "24 HR Metformin hydrochloride 500 MG Extended Release Oral Tablet"
HEADERS = {
    "patients": "Id,BIRTHDATE,DEATHDATE,FIRST,LAST,GENDER,RACE,ETHNICITY",
    "conditions": "START,STOP,PATIENT,ENCOUNTER,CODE,DESCRIPTION",
    "medications": "START,STOP,PATIENT,ENCOUNTER,CODE,DESCRIPTION",
    "observations": "DATE,PATIENT,ENCOUNTER,CODE,DESCRIPTION,VALUE,UNITS,TYPE",
}


def patient(pid, born="1960-01-01", died=""):
    return [pid, born, died, "Secretfirst", "Secretlast", "F", "white", "nonhispanic"]


def diabetes(pid):
    return ["2001-01-01", "", pid, "e", "44054006", "Diabetes"]


def metformin(pid, start="2010-05-01T23:30:00Z", stop=""):
    return [start, stop, pid, "e", "860975", METFORMIN]


def lab(pid, value, day="2011-01-01T08:00:00Z", unit="%", code="4548-4"):
    return [day, pid, "e", code, "Lab test", value, unit, "numeric"]


@pytest.fixture
def pipeline(tmp_path):
    """Return a function that writes four small CSV files and runs the pipeline on them."""
    def build(patients, conditions=(), medications=(), observations=(), extra_line=None):
        data = tmp_path / "data"
        data.mkdir()
        tables = dict(patients=patients, conditions=conditions,
                      medications=medications, observations=observations)
        for name, rows in tables.items():
            with open(data / f"{name}.csv", "w", newline="") as file:
                writer = csv.writer(file, lineterminator="\n")
                writer.writerow(HEADERS[name].split(","))
                writer.writerows(rows)
                if extra_line and name == "observations":
                    file.write(extra_line + "\n")
        con, answer, _ = run(data, tmp_path / "out")
        return con, list(answer.values())[-1]
    return build


def reasons(con):
    return dict(con.execute("SELECT reason, count(*) FROM rejects GROUP BY 1").fetchall())


def test_only_patients_meeting_every_condition_are_counted(pipeline):
    ids = ["yes", "same_day", "exactly_5_7", "no_diabetes", "before", "child"]
    _, answer = pipeline(
        patients=[patient(i, born="2000-01-01" if i == "child" else "1960-01-01") for i in ids],
        conditions=[diabetes(i) for i in ids if i != "no_diabetes"],
        medications=[metformin(i) for i in ids] + [metformin("yes", "2015-01-01T00:00:00Z")],
        observations=[
            lab("yes", 6.1), lab("yes", 5.0),
            lab("same_day", 9.0, "2010-05-01T23:59:00Z"),
            lab("exactly_5_7", 5.7),
            lab("no_diabetes", 9.0),
            lab("before", 9.0, "2009-01-01T08:00:00Z"),
            lab("child", 9.0),
        ],
    )
    assert answer == 1


def test_age_18_starts_on_the_birthday(pipeline):
    _, answer = pipeline(
        patients=[patient("birthday", "1992-05-01"), patient("day_before", "1992-05-02")],
        conditions=[diabetes("birthday"), diabetes("day_before")],
        medications=[metformin("birthday"), metformin("day_before")],
        observations=[lab("birthday", 8), lab("day_before", 8)],
    )
    assert answer == 1


def test_bad_rows_are_rejected_with_a_reason(pipeline):
    con, _ = pipeline(
        patients=[patient("a"), patient("a"), patient("", "1970-01-01"), patient("b", "1980-13-45")],
        conditions=[diabetes("stranger")],
        medications=[metformin("a", "2010-02-30T00:00:00Z"), metformin("a", "1950-01-01T00:00:00Z")],
        observations=[lab("a", 6), lab("a", 6), lab("a", ""), lab("a", "high"),
                      lab("a", 44), lab("a", 6.5, unit="stones"), lab("a", 6.5, unit="")],
        extra_line="2011-01-01T08:00:00Z,a",
    )
    assert reasons(con) == {
        "exact_repeat": 2, "blank_patient_id": 1, "impossible_date": 2, "unknown_patient": 1,
        "before_birth": 1, "blank_value": 1, "not_a_number": 1, "impossible_value": 1,
        "unknown_unit": 1, "missing_unit": 1, "unreadable_line": 1,
    }
    reconcile(con)  # raises an error if any row is unaccounted for


def test_units_are_converted_or_relabelled(pipeline):
    con, _ = pipeline(
        patients=[patient("a")],
        observations=[lab("a", 53, unit="mmol/mol"), lab("a", 2.7, unit="g/L", code="10834-0"),
                      lab("a", 28, unit="g/L", code="10834-0")],
    )
    values = con.execute("SELECT round(value_number, 1), unit FROM clean_observations "
                         "ORDER BY source_row").fetchall()
    assert values == [(7.0, "%"), (2.7, "g/dL"), (2.8, "g/dL")]


def test_impossible_stop_is_blanked_but_the_row_is_kept(pipeline):
    con, _ = pipeline(patients=[patient("a")],
                      medications=[metformin("a", stop="2010-04-01T00:00:00Z")])
    assert con.execute("SELECT stop_date FROM clean_medications").fetchall() == [(None,)]


def test_reports_hold_no_patient_details(pipeline, tmp_path):
    pipeline(patients=[patient("secret-id"), patient("secret-id")], conditions=[diabetes("secret-stranger")])
    text = "".join(f.read_text().lower() for f in (tmp_path / "out").iterdir())
    assert "secret" not in text


@pytest.mark.parametrize("name, expected", [
    (METFORMIN, "metformin"),
    ("amLODIPine 2.5 MG Oral Tablet", "amlodipine"),
    ("Acetaminophen 325 MG / oxyCODONE Hydrochloride 5 MG Oral Tablet", "acetaminophen / oxycodone"),
    ("Sodium Chloride 9 MG/ML Injectable Solution", "sodium chloride"),
    ("Mirena 52 MG Intrauterine System", "levonorgestrel"),
])
def test_generic_drug_names(name, expected):
    assert generic_name(name) == expected
