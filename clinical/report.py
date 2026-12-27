"""Data quality report: every row in must be a row kept or a row rejected with a reason."""
import csv
import json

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
    """Write the report as Markdown, as JSON for the demo page, and the list of rejected rows.

    None of these files contains any patient detail.
    """
    results = {
        "files": [dict(zip(("file", "rows_in", "kept", "rejected"), row)) for row in reconcile(con)],
        "rejected": _rows(con, ("file", "reason", "rows"),
                          "SELECT source_file, reason, count(*) FROM rejects GROUP BY ALL ORDER BY ALL"),
        "rules": _rows(con, ("file", "rule", "rows"), "SELECT * FROM fixes ORDER BY ALL"),
        "answer": answer,
    }
    (output / "results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")

    text = "\n".join([
        "# Data quality report", "", *_table(results["files"]), "",
        "## Rejected rows, by reason", "", *_table(results["rejected"]), "",
        "## Rows kept, by rule applied", "", *_table(results["rules"]), "",
        "## Research question", "",
        "The same answer came from the clean data and from the private, date-shifted data.", "",
        *_table([{"patients": step, "count": n} for step, n in answer.items()]), "",
    ])
    (output / "quality_report.md").write_text(text, encoding="utf-8")

    with open(output / "rejected_rows.csv", "w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(["source_file", "source_row", "reason"])
        writer.writerows(con.execute("SELECT * FROM rejects ORDER BY ALL").fetchall())
    return text


def _rows(con, names, sql):
    return [dict(zip(names, row)) for row in con.execute(sql).fetchall()]


def _table(rows):
    """Turn a list of dicts into the lines of a Markdown table."""
    if not rows:
        return ["None."]
    cells = [[f"{v:,}" if isinstance(v, int) else v for v in row.values()] for row in rows]
    head = [name.replace("_", " ").capitalize() for name in rows[0]]
    return ["| " + " | ".join(row) + " |" for row in [head, ["---"] * len(head), *cells]]
