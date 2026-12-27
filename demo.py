"""The demo page. Run the pipeline and the bad input tests first, then:

    streamlit run demo.py
"""
import json
import os
from pathlib import Path

import pandas as pd
import streamlit as st
from pydantic import ValidationError

from clinical.query import REFUSED, Filters, QueryService

OUTPUT = Path(os.getenv("CLINICAL_OUTPUT", "output"))


def read_results(name):
    path = OUTPUT / name
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def table(rows):
    frame = pd.DataFrame(rows)
    frame.columns = [name.replace("_", " ").capitalize() for name in frame.columns]
    st.dataframe(frame, hide_index=True)


@st.cache_resource
def query_service():
    return QueryService(OUTPUT)


def show_answer(results):
    st.subheader("Adults with type 2 diabetes on metformin: how many had an HbA1c above 5.7% afterwards?")
    steps = results["answer"]
    st.metric("Answer", f"{list(steps.values())[-1]:,} patients")
    for column, (step, count) in zip(st.columns(len(steps)), steps.items()):
        column.metric(step[0].upper() + step[1:], f"{count:,}")
    st.success("Same answer before and after privacy: new IDs and shifted dates did not change it.")
    st.caption("check_answer.py works it out a second way, in plain Python that shares none of this code.")


def show_quality(results):
    st.subheader("Every row is either kept, or rejected with a reason")
    table(results["files"])
    st.subheader("Rejected rows")
    if results["rejected"]:
        table(results["rejected"])
    else:
        st.write("None.")
    st.subheader("What each cleaning and privacy rule did")
    table([rule for rule in results["rules"] if rule["rows"]])


def describe(filters):
    """List the filters that were used, such as 'drug metformin, lab above 5.7'."""
    used = filters.model_dump(exclude_defaults=True)
    parts = [name.replace("_", " ") + ("" if value is True else f" {value}") for name, value in used.items()]
    return ", ".join(parts) or "all patients"


def show_queries():
    st.subheader("Count patients without seeing any of them")
    with st.form("query"):
        left, middle, right = st.columns(3)
        diagnosis = left.text_input("Diagnosis (SNOMED code)", "44054006")
        drug = middle.text_input("Drug (generic name)", "metformin")
        lab = right.text_input("Lab test (LOINC code)", "4548-4")
        age = left.number_input("Minimum age at first dose", 0, 89, 18)
        above = middle.number_input("Lab value above", value=5.7, step=0.1, format="%.2f")
        after = right.checkbox("Only tests after the first dose", value=True)
        asked = st.form_submit_button("Count patients", type="primary")
    if asked:
        try:
            filters = Filters(
                diagnosis=diagnosis or None, drug=drug or None, lab=lab or None,
                min_age_at_drug_start=age if drug else None,
                lab_above=round(above, 4) if lab else None, lab_after_drug=after and bool(lab and drug))
        except ValidationError as error:
            st.error(error.errors()[0]["msg"])
            return
        count = query_service().count(filters)
        # Say what was counted: this result stays on screen while the boxes above are being changed.
        st.write("**You asked for:** " + describe(filters))
        if count is None:
            st.error(REFUSED)
        else:
            st.success(f"{count:,} patients")
    st.caption("Snooping test: count with a lab value above 5.7, then above 5.6. If the two groups differ by "
               "only a few people, the second count is refused, because together they would expose them.")


def show_attacks():
    results = read_results("bad_input_results.json")
    if not results:
        st.info("Run this first: python run_bad_inputs.py --data PATH_TO_CSV_FOLDER")
        return
    tests = results["data"] + results["queries"]
    passed, unprotected = st.columns(2)
    passed.metric("Attacks handled", f"{sum(t['passed'] for t in tests)} of {len(tests)}")
    unprotected.metric("Answer if every bad row were trusted", results["unprotected_answer"])
    for title, group in [("Bad data", results["data"]), ("Sneaky queries", results["queries"])]:
        st.subheader(title)
        table([{"What we tried": t["tried"], "What happened": t["response"],
                "Handled": "Yes" if t["passed"] else "NO"} for t in group])


st.set_page_config(page_title="Mini Clinical Data Platform", layout="wide")
st.title("Mini Clinical Data Platform")
st.caption("Raw patient records in. Clean, private, countable data out. All patients are synthetic.")
pipeline_results = read_results("results.json")
if not pipeline_results:
    st.error("No results yet. Run this first: python run_pipeline.py --data PATH_TO_CSV_FOLDER")
    st.stop()
answer, quality, queries, attacks = st.tabs(["Answer", "Data quality", "Ask a question", "Attacks"])
with answer:
    show_answer(pipeline_results)
with quality:
    show_quality(pipeline_results)
with queries:
    show_queries()
with attacks:
    show_attacks()
