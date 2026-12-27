"""The demo page. Run the pipeline and the bad input tests first, then:

    streamlit run demo.py
"""
import json
import os
from pathlib import Path

import pandas as pd
import streamlit as st
from pydantic import ValidationError

import demo_design as design
from clinical.query import REFUSED, RESEARCH, Filters, QueryService

OUTPUT = Path(os.getenv("CLINICAL_OUTPUT", "output"))


def read_results(name):
    path = OUTPUT / name
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def table(rows):
    frame = pd.DataFrame(rows)
    frame.columns = [name.replace("_", " ").capitalize() for name in frame.columns]
    for name in frame.select_dtypes(exclude="number"):  # "exact_repeat" reads better as "exact repeat"
        frame[name] = frame[name].str.replace("_", " ")
    commas = {name: st.column_config.NumberColumn(format="localized") for name in frame.select_dtypes("number")}
    st.dataframe(frame, hide_index=True, width="stretch", column_config=commas)


@st.cache_resource(show_spinner="Opening the private dataset")
def query_service():
    return QueryService(OUTPUT)


def show_answer(results):
    steps = {step[0].upper() + step[1:]: count for step, count in results["answer"].items()}
    counts = list(steps.values())
    started, answer = counts[0], counts[-1]
    design.finding(
        f"{answer:,}",
        "adults with type 2 diabetes had an HbA1c above 5.7% after they started metformin.",
        design.dots([(answer, design.VIOLET, "in the answer"),
                     (started - answer, design.PALE, "others who started metformin")]))
    st.subheader("How we got there")
    design.steps(steps)
    st.write("The answer is the same before and after privacy, so new IDs and shifted dates did not change it. "
             "`check_answer.py` also works it out a second way, in plain Python that shares none of this code.")


def show_quality(results):
    total = sum(file["rows_in"] for file in results["files"])
    st.subheader(f"All {total:,} rows are accounted for")
    st.write("Each one is either kept, or rejected with a reason.")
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
    st.subheader("How many patients match?")
    if "diagnosis" not in st.session_state:
        fill_form(RESEARCH["lab_above"])
    quick = st.container(horizontal=True)
    quick.button("Use the research question", on_click=fill_form, args=[RESEARCH["lab_above"]])
    quick.button("Try the snooping test", on_click=fill_form, args=[RESEARCH["lab_above"] - 0.1])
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
        asked_for = f"You asked for: {describe(filters)}."
        if count is None:
            headline, reason = REFUSED.split(": ")
            design.verdict("refused", headline, f"{reason[0].upper()}{reason[1:]} {asked_for}")
        else:
            design.verdict("given", f"{count:,} patients", asked_for)
    st.caption("The snooping test asks for a slightly lower lab limit. If only a few people are added, the count "
               "is refused, because next to the published answer it would expose them.")


def show_attacks():
    results = read_results("bad_input_results.json")
    if not results:
        st.info("Run this first: python run_bad_inputs.py --data PATH_TO_CSV_FOLDER")
        return
    tests = results["data"] + results["queries"]
    handled = f"{sum(test['passed'] for test in tests)} of {len(tests)}"
    trusted, ours = results["unprotected_answer"], results["protected_answer"]
    if isinstance(trusted, int) and trusted >= ours:
        design.finding(
            handled, f"attacks handled. Trusting every bad row would have given {trusted:,}. "
                     f"Our answer stayed at {ours:,}.",
            design.dots([(ours, design.VIOLET, "real patients in the answer"),
                         (trusted - ours, design.RED, "wrongly added by bad rows")], columns=18))
    else:
        st.subheader(f"{handled} attacks handled")
    for title, group in [("Bad data", results["data"]), ("Sneaky queries", results["queries"])]:
        st.subheader(title)
        table([{"What we tried": t["tried"], "What happened": t["response"],
                "Handled": "Yes" if t["passed"] else "NO"} for t in group])


st.set_page_config(page_title="Mini Clinical Data Platform", layout="wide")
design.masthead("Mini Clinical Data Platform",
                "Count patients without seeing any of them. All patients are synthetic.")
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
