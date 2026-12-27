"""Stage 3, privacy: turn the clean tables into a dataset that is safe to share.

- Only the columns listed here are copied. Names, addresses, ID numbers and everything else
  are left behind, including any column we did not expect.
- Patient and visit IDs become made-up IDs. They come from HMAC-SHA256 with a secret key, so
  the same patient always gets the same ID, but nobody can work backwards without the key.
- Every date of one patient moves back by the same 1 to 365 days, so gaps between events
  stay exactly right while the real dates are hidden.
"""
import hashlib
import hmac
import secrets
from pathlib import Path

import pandas as pd

MIN_GROUP = 10  # the smallest group of patients we are willing to describe
OLDEST_AGE = 90  # ages above 89 can identify someone, so they are all stored as 90
MAX_SHIFT_DAYS = 365


def read_or_create_key(path):
    """Keep the key outside the output folder. Anyone holding it could re-link patients."""
    path = Path(path)
    if not path.exists():
        path.write_text(secrets.token_hex(32), encoding="ascii")
    key = path.read_text(encoding="ascii").strip()
    if len(key) < 32:
        raise ValueError(f"The key in {path} is too short. Delete the file to make a new one.")
    return key.encode()


def _hmac(key, purpose, value):
    # The purpose keeps patient IDs, visit IDs and date shifts unrelated to each other.
    return hmac.new(key, f"{purpose}:{value}".encode(), hashlib.sha256).hexdigest()


def _shift_days(key, patient_id):
    return 1 + int(_hmac(key, "shift", patient_id), 16) % MAX_SHIFT_DAYS


def protect(con, key, store):
    """Write the private dataset to a new DuckDB file, and count what was changed."""
    _make_lookup_tables(con, key)
    store = Path(store)
    store.unlink(missing_ok=True)
    location = str(store).replace("'", "''")
    con.execute(f"ATTACH '{location}' AS private")
    _write_patients(con)
    _write_periods(con, "conditions", "code, description")
    _write_periods(con, "medications", "code, drug")
    _write_observations(con)
    con.execute("DROP TABLE new_patient; DROP TABLE new_encounter")
    leak = _find_leaked_id(con)
    if leak:
        con.execute("DETACH private")
        store.unlink()  # dropping a table could leave its data in the file, so delete the file
        raise RuntimeError(f"Stopped: an original ID was found in {leak}. No dataset was saved.")


def _make_lookup_tables(con, key):
    """These tables link old IDs to new ones. They exist only in memory and are then deleted."""
    patients = [row[0] for row in con.execute("SELECT patient_id FROM clean_patients").fetchall()]
    new_patient = pd.DataFrame({
        "old_id": pd.Series(patients, dtype="object"),
        "new_id": pd.Series(["P-" + _hmac(key, "patient", p)[:16] for p in patients], dtype="object"),
        "shift": pd.Series([_shift_days(key, p) for p in patients], dtype="int64"),
    })
    encounters = [row[0] for row in con.execute("""
        SELECT encounter_id FROM clean_conditions UNION SELECT encounter_id FROM clean_medications
        UNION SELECT encounter_id FROM clean_observations""").fetchall() if row[0]]
    new_encounter = pd.DataFrame({
        "old_id": pd.Series(encounters, dtype="object"),
        "new_id": pd.Series(["E-" + _hmac(key, "encounter", e)[:16] for e in encounters], dtype="object"),
    })
    for name, frame in [("new_patient", new_patient), ("new_encounter", new_encounter)]:
        if frame["new_id"].duplicated().any():
            raise RuntimeError("Two IDs became the same made-up ID. Use a different key.")
        con.register("frame", frame)
        con.execute(f"CREATE TABLE {name} AS SELECT * REPLACE (old_id::VARCHAR AS old_id, "
                    "new_id::VARCHAR AS new_id) FROM frame")
        con.unregister("frame")


def _write_patients(con):
    # An exact birth date would reveal ages above 89, so it is blanked for those patients.
    # Limit: someone holding the whole file could still estimate a birth year from an earlier
    # age and date, so researchers should use the query API and not the file itself.
    con.execute(f"""
        CREATE TEMP TABLE very_old AS
        SELECT patient_id FROM (
            SELECT patient_id, age_at_start AS age FROM clean_conditions
            UNION ALL SELECT patient_id, age_at_start FROM clean_medications
            UNION ALL SELECT patient_id, age_at_test FROM clean_observations
            UNION ALL SELECT patient_id, date_sub('year', birth_date, death_date) FROM clean_patients)
        GROUP BY patient_id HAVING max(age) >= {OLDEST_AGE}
    """)
    # ORDER BY the new ID, so the row order does not match the original file.
    con.execute("""
        CREATE TABLE private.patients AS
        SELECT n.new_id AS patient_id,
               CASE WHEN v.patient_id IS NULL THEN p.birth_date - n.shift::INTEGER END AS birth_date,
               p.death_date - n.shift::INTEGER AS death_date, p.gender, p.race, p.ethnicity
        FROM clean_patients p JOIN new_patient n ON n.old_id = p.patient_id
        LEFT JOIN very_old v ON v.patient_id = p.patient_id ORDER BY 1
    """)
    con.execute("INSERT INTO fixes SELECT 'patients', 'privacy_birth_date_hidden_age_90_plus', "
                "count(*) FROM very_old")
    con.execute("INSERT INTO fixes SELECT 'patients', 'privacy_new_id_and_dates_shifted', "
                "count(*) FROM private.patients")
    con.execute("DROP TABLE very_old")


def _write_periods(con, table, columns):
    con.execute(f"""
        CREATE TABLE private.{table} AS
        SELECT n.new_id AS patient_id, e.new_id AS encounter_id, {columns},
               t.start_date - n.shift::INTEGER AS start_date,
               t.stop_date - n.shift::INTEGER AS stop_date,
               least(t.age_at_start, {OLDEST_AGE}) AS age_at_start
        FROM clean_{table} t JOIN new_patient n ON n.old_id = t.patient_id
        LEFT JOIN new_encounter e ON e.old_id = t.encounter_id ORDER BY 1, start_date, code
    """)


def _write_observations(con):
    # Free text can hide a name, and heart recordings can identify a person. Any text result
    # shared by fewer than MIN_GROUP patients is removed; the API would refuse to count it anyway.
    con.execute(f"""
        CREATE TEMP TABLE common_text AS
        SELECT code, value_text FROM clean_observations WHERE value_text IS NOT NULL
        GROUP BY ALL HAVING count(DISTINCT patient_id) >= {MIN_GROUP}
    """)
    con.execute("""
        INSERT INTO fixes SELECT 'observations', 'privacy_rare_text_or_recording_removed', count(*)
        FROM clean_observations o LEFT JOIN common_text c USING (code, value_text)
        WHERE o.value_text IS NOT NULL AND c.code IS NULL
    """)
    con.execute(f"""
        CREATE TABLE private.observations AS
        SELECT n.new_id AS patient_id, e.new_id AS encounter_id, o.code, o.description,
               o.observed_date - n.shift::INTEGER AS observed_date,
               least(o.age_at_test, {OLDEST_AGE}) AS age_at_test,
               o.value_number, c.value_text, o.unit
        FROM clean_observations o JOIN new_patient n ON n.old_id = o.patient_id
        LEFT JOIN new_encounter e ON e.old_id = o.encounter_id
        LEFT JOIN common_text c ON c.code = o.code AND c.value_text = o.value_text
        ORDER BY 1, observed_date, code
    """)
    con.execute("DROP TABLE common_text")


def _find_leaked_id(con):
    """Last safety net: search every text column for any original ID or ID number.

    Returns the table and column where one was found, or None."""
    present = {row[0] for row in con.execute("DESCRIBE raw_patients").fetchall()}
    id_columns = [c for c in ("Id", "SSN", "DRIVERS", "PASSPORT") if c in present]
    originals = " UNION ".join(f"SELECT trim({c}) AS secret FROM raw_patients" for c in id_columns)
    con.execute(f"CREATE TEMP TABLE secrets AS SELECT * FROM ({originals}) WHERE length(secret) >= 5")
    columns = con.execute("""
        SELECT table_name, column_name FROM duckdb_columns()
        WHERE database_name = 'private' AND data_type = 'VARCHAR'""").fetchall()
    for table, column in columns:
        joined = "v.text = s.secret" if column.endswith("_id") else "contains(v.text, s.secret)"
        found = con.execute(f"""
            SELECT count(*) FROM (SELECT DISTINCT {column} AS text FROM private.{table}) v
            JOIN secrets s ON {joined}""").fetchone()[0]
        if found:
            return f"{table}.{column}"
    con.execute("DROP TABLE secrets")
    return None
