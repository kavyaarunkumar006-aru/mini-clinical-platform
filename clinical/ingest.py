"""Stage 1, ingestion: load the four CSV files into one DuckDB store, as text.

Nothing is interpreted here. Every row gets a source_row number, so later stages can
say exactly which row of which file they rejected, without naming a patient.
Row 1 is the first row after the header. For an unreadable line it is the line number instead,
and later rows in that file are then numbered without it.
"""
import csv
from pathlib import Path

REQUIRED_COLUMNS = {
    "patients": ["Id", "BIRTHDATE", "DEATHDATE", "GENDER", "RACE", "ETHNICITY"],
    "conditions": ["START", "STOP", "PATIENT", "ENCOUNTER", "CODE", "DESCRIPTION"],
    "medications": ["START", "STOP", "PATIENT", "ENCOUNTER", "CODE", "DESCRIPTION"],
    "observations": ["DATE", "PATIENT", "ENCOUNTER", "CODE", "DESCRIPTION", "VALUE", "UNITS", "TYPE"],
}


def load(con, folder):
    """Create raw_<table> for each file, and a rejects table holding any unreadable lines."""
    con.execute("CREATE TABLE rejects (source_file VARCHAR, source_row BIGINT, reason VARCHAR)")
    con.execute("CREATE TABLE fixes (source_file VARCHAR, rule VARCHAR, rows_affected BIGINT)")
    for table, required in REQUIRED_COLUMNS.items():
        path = Path(folder) / f"{table}.csv"
        columns = _read_header(path, required)
        _load_file(con, table, path, columns)


def _read_header(path, required):
    if not path.exists():
        raise FileNotFoundError(f"Missing file: {path}")
    with open(path, newline="", encoding="utf-8-sig") as file:
        header = next(csv.reader(file), [])
    missing = [name for name in required if name not in header]
    if missing:
        raise ValueError(f"{path.name} is missing columns: {', '.join(missing)}")
    return header


def _load_file(con, table, path, columns):
    con.execute(
        f"""
        CREATE TABLE raw_{table} AS
        SELECT row_number() OVER () AS source_row, *
        FROM read_csv(?, columns = ?, header = true, delim = ',', quote = '"', escape = '"',
                      auto_detect = false, store_rejects = true,
                      rejects_table = 'bad_lines_{table}', rejects_scan = 'bad_scan_{table}')
        """,
        [str(path), {name: "VARCHAR" for name in columns}],
    )
    # A line with the wrong number of fields cannot be loaded, but it must still be logged.
    con.execute(
        f"""
        INSERT INTO rejects
        SELECT DISTINCT '{table}', line, 'unreadable_line' FROM bad_lines_{table}
        """
    )
