"""The research question, answered from the clean tables.

How many patients aged 18 or over when they started metformin, with type 2 diabetes,
had at least one HbA1c above 5.7% after their first metformin date?
"""
TYPE_2_DIABETES = "44054006"  # SNOMED
HBA1C = "4548-4"  # LOINC, in %

STEPS = """
    WITH first_metformin AS (
        SELECT patient_id, min(start_date) AS started FROM clean_medications
        WHERE list_contains(string_split(drug, ' / '), 'metformin') GROUP BY patient_id
    ), cohort AS (
        SELECT m.patient_id,
               m.started >= p.birth_date + INTERVAL 18 YEAR AS adult,
               EXISTS (SELECT 1 FROM clean_conditions c
                       WHERE c.patient_id = m.patient_id AND c.code = $diabetes) AS diabetic,
               EXISTS (SELECT 1 FROM clean_observations o
                       WHERE o.patient_id = m.patient_id AND o.code = $hba1c
                         AND o.observed_date > m.started AND o.value_number > 5.7) AS high_after
        FROM first_metformin m JOIN clean_patients p USING (patient_id)
    )
    SELECT count(*) AS on_metformin,
           count(*) FILTER (adult) AS and_adult,
           count(*) FILTER (adult AND diabetic) AS and_diabetic,
           count(*) FILTER (adult AND diabetic AND high_after) AS answer
    FROM cohort
"""


def answer(con):
    """Return the number of patients left after each step; the last one is the answer."""
    row = con.execute(STEPS, {"diabetes": TYPE_2_DIABETES, "hba1c": HBA1C}).fetchone()
    return dict(zip(["on metformin", "and aged 18 or over", "and type 2 diabetes",
                     "and HbA1c above 5.7% on a later day"], row))
