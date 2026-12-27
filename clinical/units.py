"""One unit per lab test: the rules, kept in one place so they are easy to review."""

# Different spellings of the same unit. The number does not change.
SAME_UNIT = {
    "[iU]/L": "U/L",
    "K/uL": "10*3/uL",
    "ng/dl": "ng/dL",
    "null": None,  # the text "null" is a blank, not a unit
}

# (LOINC code, unit found, unit wanted, multiply by, then add, only if value is below)
# The first matching row wins.
CONVERSIONS = [
    # HbA1c: IFCC mmol/mol to NGSP %, using the published NGSP master equation.
    ("4548-4", "mmol/mol", "%", 0.09148, 2.152, None),
    # Globulin: 12,773 rows say g/L but hold values of 2.0 to 3.5. Real g/L values are
    # around 20 to 35, so the label is wrong and the number is already in g/dL.
    ("10834-0", "g/L", "g/dL", 1, 0, 10),
    ("10834-0", "g/L", "g/dL", 0.1, 0, None),
    # eGFR: LOINC 33914-3 is defined per 1.73 m2, so "mL/min" is only a short label.
    ("33914-3", "mL/min", "mL/min/{1.73_m2}", 1, 0, None),
]

# The unit each of these tests must end up in. Any other test uses its most common unit.
WANTED_UNIT = {"4548-4": "%", "10834-0": "g/dL", "33914-3": "mL/min/{1.73_m2}"}

# Values outside these limits cannot be real, so they are rejected (LOINC code, low, high).
POSSIBLE_RANGE = [("4548-4", 2, 20)]


def load_rules(con):
    """Copy the rules into small tables, so SQL can join to them."""
    con.execute("CREATE TABLE same_unit (found VARCHAR, wanted VARCHAR)")
    con.executemany("INSERT INTO same_unit VALUES (?, ?)", list(SAME_UNIT.items()))
    con.execute(
        "CREATE TABLE conversions (code VARCHAR, found VARCHAR, wanted VARCHAR, "
        "factor DOUBLE, plus DOUBLE, only_below DOUBLE, priority INTEGER)"
    )
    con.executemany(
        "INSERT INTO conversions VALUES (?, ?, ?, ?, ?, ?, ?)",
        [(*rule, priority) for priority, rule in enumerate(CONVERSIONS)],
    )
    con.execute("CREATE TABLE wanted_unit (code VARCHAR, unit VARCHAR)")
    con.executemany("INSERT INTO wanted_unit VALUES (?, ?)", list(WANTED_UNIT.items()))
    con.execute("CREATE TABLE possible_range (code VARCHAR, low DOUBLE, high DOUBLE)")
    con.executemany("INSERT INTO possible_range VALUES (?, ?, ?)", POSSIBLE_RANGE)
