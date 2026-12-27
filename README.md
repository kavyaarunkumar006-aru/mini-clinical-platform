# Mini Clinical Data Platform

Turns raw patient records into one clean, private dataset, and lets researchers count patients
without ever seeing one. Built for the Dumroo Hackathon 2026, Problem 3.

**Research question:** how many patients aged 18 or over when they started metformin, with type 2
diabetes, had at least one HbA1c above 5.7% after their first metformin date? **Answer: 66.**

## Set up

Needs Python 3.11 or newer.

```
python -m venv .venv
.venv\Scripts\activate          # Windows. On Mac or Linux: source .venv/bin/activate
python -m pip install -r requirements.txt
```

## Run

`DATA` is any folder holding `patients.csv`, `conditions.csv`, `medications.csv` and `observations.csv`.

| Command | What it does |
|---|---|
| `python run_pipeline.py --data DATA` | **The whole pipeline.** Prints the answer and the data quality report |
| `python check_answer.py --data DATA` | Works out the answer a second, independent way |
| `python run_bad_inputs.py --data DATA` | Attacks the pipeline with bad rows and sneaky queries |
| `python run_api.py` | Starts the query API at http://127.0.0.1:8000/docs |
| `streamlit run demo.py` | Opens the demo page |
| `python -m pytest` | Runs the tests, on tiny made-up patients |

Stop the API and the demo page before running the pipeline again.

## How it works

```
4 CSV files -> ingest -> normalize -> privacy -> private_dataset.duckdb -> query rules -> API, demo
                  |          |
                  +----------+--> rejected_rows.csv and quality_report.md
```

| File | Job |
|---|---|
| `clinical/ingest.py` | Loads the files as text and logs unreadable lines |
| `clinical/normalize.py` | Applies the cleaning rules and counts what each one did |
| `clinical/units.py`, `clinical/drugs.py` | One unit per lab test, generic drug names |
| `clinical/privacy.py` | New IDs, shifted dates, no identifying details |
| `clinical/query.py` | Counts patients and refuses unsafe answers |
| `clinical/research.py` | The research question, asked before and after privacy |
| `demo.py`, `demo_design.py` | The demo page, and its look |

## Cleaning rules

| Problem | What we do | Why |
|---|---|---|
| Exact repeat of a row | Reject | It is the same record twice |
| Unknown patient, blank code or blank value | Reject | It cannot be used safely |
| Impossible date, or before birth | Reject | Any order of events would be a guess |
| Lab value with an unknown unit, or outside what is possible | Reject | A wrong number is worse than none |
| Dates and full timestamps mixed | Keep the calendar date as written | No time zone conversion, as the brief asks |
| Stop date before start date | Keep the row, blank the stop | The start is still useful |
| Blank stop date | Keep | The condition or drug is ongoing |
| Dated after death | Keep and count | Often paperwork, such as a death certificate |
| Globulin labelled g/L but near 2.7 | Relabel as g/dL | 2.7 g/L is not possible; 2.7 g/dL is normal |

## Privacy

- **IDs:** HMAC-SHA256 with a secret key kept in `secret.key`. Never share or upload that file.
- **Dates:** all of a patient's dates move back by the same 1 to 365 days.
- **Left out:** names, addresses, ID numbers and every column we do not need.
- **Ages:** 90 and over are stored as 90, with the birth date blank.
- **Text:** results shared by fewer than 10 patients are removed, since they could hide a name.
- **Counts under 10** are refused.
- **Snooping blocker (our own feature):** a count is refused if it would differ from an earlier answer
  by 1 to 9 patients in a way that exposes them.

### Limits

- The blocker compares a new query with earlier ones one at a time. Three or more queries combined
  could still reveal someone. The next step would be small random noise and a query limit per person.
- It protects one running service at a time. The API and the demo page only share answers on restart.
- Anyone holding the dataset file itself could estimate the birth year of a patient over 90 from an
  earlier age and date. Researchers should be given the API, not the file.

Font: Schibsted Grotesk, SIL Open Font License (`static/FONT-LICENSE.txt`).
Data: Coherent Data Set, MITRE, CC BY 4.0. All patients are synthetic.
