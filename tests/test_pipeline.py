"""Tests on tiny made-up patients, where the right answer can be worked out by hand."""
import csv
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from clinical.drugs import generic_name  # noqa: E402
from clinical.privacy import _hmac  # noqa: E402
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
        con, answer, _ = run(data, tmp_path / "out", tmp_path / "secret.key")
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
    for file in (tmp_path / "out").iterdir():
        assert b"secret" not in file.read_bytes().lower(), file.name


def test_same_key_gives_same_ids_and_another_key_does_not():
    assert _hmac(b"key one", "patient", "a") == _hmac(b"key one", "patient", "a")
    assert _hmac(b"key one", "patient", "a") != _hmac(b"key two", "patient", "a")


def test_date_shift_keeps_every_gap(pipeline):
    con, _ = pipeline(patients=[patient("a", "1960-01-01", "2020-01-01")], conditions=[diabetes("a")],
                      medications=[metformin("a")], observations=[lab("a", 6)])
    gaps = """SELECT p.death_date - p.birth_date, c.start_date - p.birth_date,
                     m.start_date - p.birth_date, o.observed_date - m.start_date
              FROM {0}patients p, {0}conditions c, {0}medications m, {0}observations o"""
    assert con.execute(gaps.format("private.")).fetchall() == con.execute(gaps.format("clean_")).fetchall()
    real, shifted = (con.execute(f"SELECT birth_date FROM {t}patients").fetchone()[0]
                     for t in ("clean_", "private."))
    assert 1 <= (real - shifted).days <= 365


def test_ages_of_90_and_over_are_hidden(pipeline):
    con, _ = pipeline(patients=[patient("a", "1915-01-01")], observations=[lab("a", 6)])
    assert con.execute("SELECT birth_date FROM private.patients").fetchall() == [(None,)]
    assert con.execute("SELECT age_at_test FROM private.observations").fetchall() == [(90,)]


def test_text_shared_by_few_patients_is_removed(pipeline):
    ids = [f"id{i}" for i in range(12)]
    rows = [["2011-01-01T08:00:00Z", i, "e", "72166-2", "Smoking", "Never smoker", "", "text"] for i in ids]
    rows.append(["2011-01-02T08:00:00Z", "id0", "e", "72166-2", "Smoking", "Seen with Secretlast", "", "text"])
    con, _ = pipeline(patients=[patient(i) for i in ids], observations=rows)
    texts = con.execute("SELECT value_text, count(*) FROM private.observations GROUP BY 1 ORDER BY 2").fetchall()
    assert texts == [(None, 1), ("Never smoker", 12)]


def test_run_stops_if_an_original_id_would_leak(pipeline, tmp_path):
    row = ["2001-01-01", "", "patient-77", "e", "1", "Referred as patient-77"]
    with pytest.raises(RuntimeError, match="original ID"):
        pipeline(patients=[patient("patient-77")], conditions=[row])
    assert not list((tmp_path / "out").iterdir())  # nothing was saved


@pytest.mark.parametrize("name, expected", [
    (METFORMIN, "metformin"),
    ("amLODIPine 2.5 MG Oral Tablet", "amlodipine"),
    ("Acetaminophen 325 MG / oxyCODONE Hydrochloride 5 MG Oral Tablet", "acetaminophen / oxycodone"),
    ("Sodium Chloride 9 MG/ML Injectable Solution", "sodium chloride"),
    ("Mirena 52 MG Intrauterine System", "levonorgestrel"),
])
def test_generic_drug_names(name, expected):
    assert generic_name(name) == expected
