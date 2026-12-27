"""Tests of the two refusal rules, on 60 made-up patients."""
import pytest
from helpers import diabetes, lab, metformin, patient, write_csvs
from pydantic import ValidationError

from clinical.query import RESEARCH, Filters, QueryService
from run_pipeline import run

IDS = [f"id{i:02}" for i in range(60)]


@pytest.fixture
def output(tmp_path):
    """60 patients: 40 have diabetes; 30 of those take metformin, with HbA1c from 5.0 to 7.9."""
    write_csvs(tmp_path / "data", patients=[patient(i) for i in IDS],
               conditions=[diabetes(i) for i in IDS[:40]],
               medications=[metformin(i) for i in IDS[:30]],
               observations=[lab(i, 5 + n / 10) for n, i in enumerate(IDS[:30])])
    con, _, _ = run(tmp_path / "data", tmp_path / "out", tmp_path / "secret.key")
    con.close()
    return tmp_path / "out"


def test_counts_by_diagnosis_drug_and_lab(output):
    service = QueryService(output)
    assert service.count(Filters(diagnosis="44054006")) == 40
    assert service.count(Filters(drug="Metformin")) == 30
    assert service.count(Filters(lab="4548-4", lab_above=6.95)) == 10


def test_small_and_empty_groups_are_refused(output):
    service = QueryService(output)
    assert service.count(Filters(lab="4548-4", lab_above=7.65)) is None  # 3 patients
    assert service.count(Filters(diagnosis="0")) is None  # nobody


def test_a_group_almost_the_same_as_an_earlier_one_is_refused(output):
    service = QueryService(output)
    assert service.count(Filters(drug="metformin")) == 30
    almost = Filters(drug="metformin", lab="4548-4", lab_above=5.05)  # 29 of those 30
    assert service.count(almost) is None
    assert service.count(Filters(drug="metformin")) == 30  # asking the same thing again is fine


def test_order_does_not_matter_next_to_the_published_answer(output):
    service = QueryService(output)
    lower = Filters(**{**RESEARCH, "lab_above": 5.6})  # 23 patients; the published answer is 22
    assert service.count(lower) is None
    assert service.count(Filters(**RESEARCH)) == 22


def test_restarting_does_not_forget_earlier_answers(output):
    ten, eleven = Filters(lab="4548-4", lab_above=6.95), Filters(lab="4548-4", lab_above=6.85)
    assert QueryService(output).count(ten) == 10
    assert QueryService(output).count(eleven) is None


def test_almost_everyone_is_refused(tmp_path):
    write_csvs(tmp_path / "data", patients=[patient(i) for i in IDS],
               conditions=[diabetes(i) for i in IDS[:59]])
    con, _, _ = run(tmp_path / "data", tmp_path / "out", tmp_path / "secret.key")
    con.close()
    assert QueryService(tmp_path / "out").count(Filters(diagnosis="44054006")) is None


@pytest.mark.parametrize("bad", [
    {"patient_id": "P-1"}, {"lab_above": 5}, {"min_age_at_drug_start": 18},
    {"lab": "4548-4", "lab_after_drug": True}, {"lab": "4548-4", "lab_above": float("nan")},
])
def test_filters_that_make_no_sense_are_errors(bad):
    with pytest.raises(ValidationError):
        Filters(**bad)


def test_sql_in_a_filter_is_only_text(output):
    assert QueryService(output).count(Filters(diagnosis="x' OR '1'='1")) is None
