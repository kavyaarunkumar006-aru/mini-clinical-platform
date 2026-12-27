"""The demo page. Run the pipeline and the bad input tests first, then:

    streamlit run demo.py
"""
import json
import os
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st
from pydantic import ValidationError

from clinical.query import REFUSED, RESEARCH, Filters, QueryService

HIGHLIGHT, PLAIN = "#2a78d6", "#8a94a0"
OUTPUT = Path(os.getenv("CLINICAL_OUTPUT", "output"))


def read_results(name):
    path = OUTPUT / name
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def table(rows):
    frame = pd.DataFrame(rows)
    frame.columns = [name.replace("_", " ").capitalize() for name in frame.columns]
    st.dataframe(frame, hide_index=True)


def bar_chart(counts, highlight):
    """Draw labelled horizontal bars, in the order given, with one bar highlighted."""
    frame = pd.DataFrame({"group": list(counts), "patients": list(counts.values())})
    base = alt.Chart(frame).encode(
        y=alt.Y("group", sort=None, title=None, axis=alt.Axis(labelLimit=320, labelFontSize=14)),
        x=alt.X("patients", title=None, axis=None),
    )
    bars = base.mark_bar(size=26, cornerRadiusEnd=4).encode(
        color=alt.condition(alt.datum.group == highlight, alt.value(HIGHLIGHT), alt.value(PLAIN)),
        tooltip=["group", "patients"])
    labels = base.mark_text(align="left", dx=6, fontSize=16, color=PLAIN).encode(text="patients")
    st.altair_chart((bars + labels).properties(height=44 * len(frame)))


@st.cache_resource
def query_service():
    return QueryService(OUTPUT)


def show_answer(results):
    st.subheader("Adults with type 2 diabetes on metformin: how many had an HbA1c above 5.7% afterwards?")
    steps = results["answer"]
    steps = {step[0].upper() + step[1:]: count for step, count in steps.items()}
    last = list(steps)[-1]
    st.metric("Answer", f"{steps[last]:,} patients")
    bar_chart(steps, highlight=last)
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


def fill_form(lab_above):
    """Put the research question in the boxes, with the chosen lab limit."""
    st.session_state.update({**RESEARCH, "lab_above": lab_above})


def show_queries():
    st.subheader("Count patients without seeing any of them")
    if "diagnosis" not in st.session_state:
        fill_form(RESEARCH["lab_above"])
    first, second, _ = st.columns([1, 1, 2])
    first.button("Fill in: research question", on_click=fill_form, args=[RESEARCH["lab_above"]])
    second.button("Fill in: snooping test", on_click=fill_form, args=[RESEARCH["lab_above"] - 0.1])
    with st.form("query"):
        left, middle, right = st.columns(3)
        diagnosis = left.text_input("Diagnosis (SNOMED code)", key="diagnosis")
        drug = middle.text_input("Drug (generic name)", key="drug")
        lab = right.text_input("Lab test (LOINC code)", key="lab")
        age = left.number_input("Minimum age at first dose", 0, 89, key="min_age_at_drug_start")
        above = middle.number_input("Lab value above", step=0.1, format="%.2f", key="lab_above")
        after = right.checkbox("Only tests after the first dose", key="lab_after_drug")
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
    st.caption("The snooping test asks for a slightly lower lab limit. If only a few people are added, the count "
               "is refused, because next to the published answer it would expose them.")


def show_attacks():
    results = read_results("bad_input_results.json")
    if not results:
        st.info("Run this first: python run_bad_inputs.py --data PATH_TO_CSV_FOLDER")
        return
    tests = results["data"] + results["queries"]
    st.metric("Attacks handled", f"{sum(t['passed'] for t in tests)} of {len(tests)}")
    if isinstance(results["unprotected_answer"], int):
        st.subheader("The research answer, after we added bad rows")
        bar_chart({"Trusting every row": results["unprotected_answer"],
                   "Our pipeline": results["protected_answer"]}, highlight="Our pipeline")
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
