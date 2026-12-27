"""Stage 2, normalization: apply every cleaning rule and count what each one did.

A row that breaks a rule is REJECTED: it goes to the rejects table with one reason.
A row that can be repaired is FIXED: it is kept, and the fixes table counts it.
"""
from clinical import drugs, units

# Dates are used exactly as written: we keep the calendar date and never convert time zones.
VALID_DATE = r"'^\d{4}-\d{2}-\d{2}($|[T ].*)'"


def normalize(con):
    units.load_rules(con)
    drugs.load_names(con)
    _patients(con)
    _conditions(con)
    _medications(con)
    _observations(con)


def _day(column):
    """SQL for the calendar date in a column, or NULL if it is not a real date."""
    return (f"CASE WHEN regexp_matches({column}, {VALID_DATE}) "
            f"THEN TRY_CAST(left({column}, 10) AS DATE) END")


def _blank(column):
    return f"nullif(trim({column}), '')"


def _age_on(date):
    """SQL for the age in whole years on a date. Worked out now, from the real dates, because
    shifting dates later can move an 18th birthday by a day when leap years are crossed."""
    return f"date_sub('year', birth_date, {date})"


def _split(con, table, columns):
    """Send rows with a reason to rejects, and the rest to clean_<table>."""
    con.execute(f"INSERT INTO rejects SELECT '{table}', source_row, reason "
                f"FROM checked_{table} WHERE reason IS NOT NULL")
    con.execute(f"CREATE TABLE clean_{table} AS SELECT {columns} "
                f"FROM checked_{table} WHERE reason IS NULL")
    con.execute(f"DROP TABLE checked_{table}")


def _count_fix(con, table, rule, condition):
    """Count kept rows that a repair rule touched."""
    con.execute(f"INSERT INTO fixes SELECT '{table}', '{rule}', count(*) "
                f"FROM checked_{table} WHERE reason IS NULL AND ({condition})")


def _with_repeats(con, table):
    """SQL for the raw rows plus repeat_no: 1 for the first copy, 2 or more for exact repeats."""
    names = [row[0] for row in con.execute(f"DESCRIBE raw_{table}").fetchall()]
    every_column = ", ".join(f'"{name}"' for name in names if name != "source_row")
    return (f"(SELECT *, row_number() OVER (PARTITION BY {every_column} ORDER BY source_row) "
            f"AS repeat_no FROM raw_{table})")


def _patients(con):
    con.execute(f"""
        CREATE TABLE checked_patients AS
        WITH parsed AS (
            SELECT *, {_blank('Id')} AS patient_id,
                   {_day('BIRTHDATE')} AS birth_date, {_day('DEATHDATE')} AS death_date
            FROM {_with_repeats(con, 'patients')}
        ), checked AS (
            SELECT *, CASE
                WHEN repeat_no > 1 THEN 'exact_repeat'
                WHEN patient_id IS NULL THEN 'blank_patient_id'
                WHEN birth_date IS NULL OR birth_date > current_date THEN 'impossible_date'
            END AS problem FROM parsed
        )
        SELECT *, coalesce(problem, CASE WHEN row_number() OVER (
                      PARTITION BY patient_id, problem IS NULL ORDER BY source_row) > 1
                  THEN 'conflicting_patient_id' END) AS reason
        FROM checked
    """)
    bad_death = f"{_blank('DEATHDATE')} IS NOT NULL AND (death_date IS NULL OR death_date < birth_date)"
    _count_fix(con, "patients", "impossible_death_date_blanked", bad_death)
    _split(con, "patients", """
        source_row, patient_id, birth_date,
        CASE WHEN death_date >= birth_date THEN death_date END AS death_date,
        nullif(trim(GENDER), '') AS gender, nullif(trim(RACE), '') AS race,
        nullif(trim(ETHNICITY), '') AS ethnicity""")


def _event_reasons(date):
    """Checks shared by the three files of dated events. The first match is the reason."""
    return f"""
        WHEN repeat_no > 1 THEN 'exact_repeat'
        WHEN p.patient_id IS NULL THEN 'unknown_patient'
        WHEN {_blank('e.CODE')} IS NULL THEN 'blank_code'
        WHEN {date} IS NULL OR {date} > current_date THEN 'impossible_date'
        WHEN {date} < p.birth_date THEN 'before_birth'"""


def _conditions(con):
    con.execute(f"""
        CREATE TABLE checked_conditions AS
        SELECT e.*, p.patient_id, p.birth_date, p.death_date, {_day('START')} AS start_date,
               {_day('STOP')} AS stop_date,
               CASE {_event_reasons(_day('START'))} END AS reason
        FROM {_with_repeats(con, 'conditions')} e
        LEFT JOIN clean_patients p ON p.patient_id = trim(e.PATIENT)
    """)
    _count_period_fixes(con, "conditions")
    _split(con, "conditions", f"""
        source_row, patient_id, nullif(trim(ENCOUNTER), '') AS encounter_id, trim(CODE) AS code,
        trim(DESCRIPTION) AS description, start_date,
        CASE WHEN stop_date >= start_date THEN stop_date END AS stop_date,
        {_age_on('start_date')} AS age_at_start""")


def _medications(con):
    con.execute(f"""
        CREATE TABLE checked_medications AS
        SELECT e.*, p.patient_id, p.birth_date, p.death_date, d.generic,
               {_day('START')} AS start_date,
               {_day('STOP')} AS stop_date,
               CASE {_event_reasons(_day('START'))}
                    WHEN d.generic IS NULL THEN 'unknown_drug' END AS reason
        FROM {_with_repeats(con, 'medications')} e
        LEFT JOIN clean_patients p ON p.patient_id = trim(e.PATIENT)
        LEFT JOIN drug_names d ON d.description = e.DESCRIPTION
    """)
    _count_period_fixes(con, "medications")
    _count_fix(con, "medications", "drug_name_made_generic", "DESCRIPTION <> generic")
    _split(con, "medications", f"""
        source_row, patient_id, nullif(trim(ENCOUNTER), '') AS encounter_id, trim(CODE) AS code,
        generic AS drug, start_date,
        CASE WHEN stop_date >= start_date THEN stop_date END AS stop_date,
        {_age_on('start_date')} AS age_at_start""")


def _count_period_fixes(con, table):
    _count_fix(con, table, "blank_stop_kept_as_ongoing", f"{_blank('STOP')} IS NULL")
    _count_fix(con, table, "stop_before_start_blanked", "stop_date < start_date")
    _count_fix(con, table, "impossible_stop_blanked",
               f"{_blank('STOP')} IS NOT NULL AND stop_date IS NULL")
    _count_fix(con, table, "dated_after_death_kept", "start_date > death_date")


def _observations(con):
    # Tidy unit spellings first, then find the most common unit for each test.
    con.execute(f"""
        CREATE TABLE parsed_observations AS
        SELECT e.*, {_day('DATE')} AS observed_date, lower(trim(TYPE)) = 'numeric' AS is_number,
               TRY_CAST(VALUE AS DOUBLE) AS number,
               CASE WHEN s.found IS NOT NULL THEN s.wanted ELSE {_blank('UNITS')} END AS found_unit
        FROM {_with_repeats(con, 'observations')} e
        LEFT JOIN same_unit s ON s.found = trim(e.UNITS)
    """)
    con.execute("""
        INSERT INTO wanted_unit
        SELECT CODE, arg_max(found_unit, (n, found_unit)) FROM (
            SELECT CODE, found_unit, count(*) AS n FROM parsed_observations
            WHERE is_number AND found_unit IS NOT NULL GROUP BY ALL)
        WHERE CODE NOT IN (SELECT code FROM wanted_unit) GROUP BY CODE
    """)
    # At most one conversion applies to a row: the first rule that matches it.
    con.execute("""
        CREATE TABLE converted AS
        SELECT o.source_row, arg_min(c.wanted, c.priority) AS unit,
               arg_min(o.number * c.factor + c.plus, c.priority) AS number,
               arg_min(c.factor = 1 AND c.plus = 0, c.priority) AS label_only
        FROM parsed_observations o JOIN conversions c
          ON c.code = o.CODE AND c.found = o.found_unit
         AND (c.only_below IS NULL OR o.number < c.only_below)
        WHERE o.is_number AND o.number IS NOT NULL GROUP BY o.source_row
    """)
    con.execute(f"""
        CREATE TABLE checked_observations AS
        WITH joined AS (
            SELECT o.* EXCLUDE (number), p.patient_id, p.birth_date, p.death_date, c.label_only,
                   coalesce(c.number, o.number) AS number, coalesce(c.unit, o.found_unit) AS unit,
                   w.unit AS wanted_unit, r.low, r.high
            FROM parsed_observations o
            LEFT JOIN clean_patients p ON p.patient_id = trim(o.PATIENT)
            LEFT JOIN converted c ON c.source_row = o.source_row
            LEFT JOIN wanted_unit w ON w.code = o.CODE
            LEFT JOIN possible_range r ON r.code = o.CODE
        )
        SELECT e.*, CASE {_event_reasons('observed_date').replace('p.', 'e.')}
            WHEN {_blank('VALUE')} IS NULL THEN 'blank_value'
            WHEN is_number AND (number IS NULL OR NOT isfinite(number)) THEN 'not_a_number'
            WHEN is_number AND unit IS NULL AND wanted_unit IS NOT NULL THEN 'missing_unit'
            WHEN is_number AND unit <> wanted_unit THEN 'unknown_unit'
            WHEN is_number AND (number < low OR number > high) THEN 'impossible_value'
        END AS reason FROM joined e
    """)
    _count_fix(con, "observations", "unit_spelling_unified", "is_number AND found_unit <> trim(UNITS)")
    _count_fix(con, "observations", "unit_label_corrected", "label_only")
    _count_fix(con, "observations", "unit_converted", "NOT label_only")
    _count_fix(con, "observations", "blank_encounter_kept", f"{_blank('ENCOUNTER')} IS NULL")
    _count_fix(con, "observations", "text_result_without_unit_kept", "NOT is_number AND found_unit IS NULL")
    _count_fix(con, "observations", "dated_after_death_kept", "observed_date > death_date")
    _split(con, "observations", f"""
        source_row, patient_id, nullif(trim(ENCOUNTER), '') AS encounter_id, trim(CODE) AS code,
        trim(DESCRIPTION) AS description, observed_date,
        CASE WHEN is_number THEN number END AS value_number,
        CASE WHEN NOT is_number THEN trim(VALUE) END AS value_text, unit,
        {_age_on('observed_date')} AS age_at_test""")
    con.execute("DROP TABLE parsed_observations; DROP TABLE converted")
