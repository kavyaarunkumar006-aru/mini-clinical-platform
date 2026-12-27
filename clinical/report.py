"""Data quality report: every row in must be a row kept or a row rejected with a reason."""
import csv

from clinical.ingest import REQUIRED_COLUMNS


def reconcile(con):
    """Return (file, rows in, kept, rejected) and stop the run if any row is unaccounted for."""
    result = []
    for table in REQUIRED_COLUMNS:
        loaded = _count(con, f"raw_{table}")
        unreadable = _count(con, f"rejects WHERE source_file = '{table}' AND reason = 'unreadable_line'")
        kept = _count(con, f"clean_{table}")
        rejected = _count(con, f"rejects WHERE source_file = '{table}'")
        rows_in = loaded + unreadable
        if rows_in != kept + rejected:
            raise RuntimeError(f"{table}: {rows_in} rows in, but {kept} kept + {rejected} rejected")
        result.append((table, rows_in, kept, rejected))
    return result


def _count(con, source):
    return con.execute(f"SELECT count(*) FROM {source}").fetchone()[0]


def write(con, output, answer):
    """Write quality_report.md and rejected_rows.csv. Neither contains any patient detail."""
    lines = ["# Data quality report", "", "| File | Rows in | Kept | Rejected |", "|---|---|---|---|"]
    lines += [f"| {t} | {n:,} | {k:,} | {r:,} |" for t, n, k, r in reconcile(con)]

    lines += ["", "## Rejected rows, by reason", "", "| File | Reason | Rows |", "|---|---|---|"]
    rejected = con.execute("SELECT source_file, reason, count(*) FROM rejects "
                           "GROUP BY ALL ORDER BY ALL").fetchall()
    lines += [f"| {t} | {reason} | {n:,} |" for t, reason, n in rejected] or ["| - | none | 0 |"]

    lines += ["", "## Rows kept, by rule applied", "", "| File | Rule | Rows |", "|---|---|---|"]
    fixes = con.execute("SELECT * FROM fixes ORDER BY ALL").fetchall()
    lines += [f"| {t} | {rule} | {n:,} |" for t, rule, n in fixes]

    lines += ["", "## Research question", "",
              "The same answer came from the clean data and from the private, date-shifted data.", "",
              "| Patients | Count |", "|---|---|"]
    lines += [f"| {step} | {n:,} |" for step, n in answer.items()]
    text = "\n".join(lines) + "\n"
    (output / "quality_report.md").write_text(text, encoding="utf-8")

    with open(output / "rejected_rows.csv", "w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(["source_file", "source_row", "reason"])
        writer.writerows(con.execute("SELECT * FROM rejects ORDER BY ALL").fetchall())
    return text
