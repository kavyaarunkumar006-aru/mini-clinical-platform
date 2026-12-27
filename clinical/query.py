"""Stage 4, queries: count patients without ever showing one.

Two rules decide whether a count is given:

1. Small groups. A count under 10 is refused.
2. Snooping. Two harmless counts can reveal a small group when one group sits inside the other:
   50 patients, then 49 of the same patients, says something about the 1 left out. So a count is
   refused if its group contains, or is contained in, an earlier answered group and the two
   differ by 1 to 9 patients. Counts we publish ourselves, which are the total number of patients
   and each step of the research question, are treated as answered from the start.

Both refusals give the same message, so the refusal does not say which rule was hit.
"""
import json
import threading
from datetime import datetime, timezone
from pathlib import Path

import duckdb
from pydantic import BaseModel, ConfigDict, Field, model_validator

from clinical.privacy import MIN_GROUP
from clinical.research import HBA1C, TYPE_2_DIABETES

REFUSED = "Refused: this answer could reveal details about a small group of patients."


class Filters(BaseModel):
    """What to count. Every filter given must match. Unknown filters are an error, not ignored."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    diagnosis: str | None = Field(None, min_length=1, description="SNOMED code, such as 44054006")
    drug: str | None = Field(None, min_length=1, description="Generic ingredient, such as metformin")
    min_age_at_drug_start: int | None = Field(None, ge=0, le=89)
    lab: str | None = Field(None, min_length=1, description="LOINC code, such as 4548-4")
    lab_above: float | None = Field(None, allow_inf_nan=False)
    lab_below: float | None = Field(None, allow_inf_nan=False)
    lab_after_drug: bool = Field(False, description="Only tests on a later day than the first dose")

    @model_validator(mode="after")
    def check_combinations(self):
        if self.lab is None and (self.lab_above is not None or self.lab_below is not None):
            raise ValueError("lab_above and lab_below need a lab")
        if self.drug is None and self.min_age_at_drug_start is not None:
            raise ValueError("min_age_at_drug_start needs a drug")
        if self.lab_after_drug and (self.lab is None or self.drug is None):
            raise ValueError("lab_after_drug needs a lab and a drug")
        return self


RESEARCH = {"diagnosis": TYPE_2_DIABETES, "drug": "metformin", "min_age_at_drug_start": 18,
            "lab": HBA1C, "lab_above": 5.7, "lab_after_drug": True}

PUBLISHED = [
    Filters(),
    Filters(drug="metformin"),
    Filters(drug="metformin", min_age_at_drug_start=18),
    Filters(drug="metformin", min_age_at_drug_start=18, diagnosis=TYPE_2_DIABETES),
    Filters(**RESEARCH),
]


class QueryService:
    """Answers or refuses counts, and remembers every answer so that it can spot snooping."""

    def __init__(self, output):
        store = Path(output) / "private_dataset.duckdb"
        if not store.exists():
            raise FileNotFoundError(f"No dataset at {store}. Run run_pipeline.py first.")
        self._con = duckdb.connect(str(store), read_only=True)
        self._lock = threading.Lock()
        self._log = Path(output) / "query_log.jsonl"
        self._answered = {self._matching(filters) for filters in PUBLISHED}
        self._replay_log()

    def count(self, filters):
        """Return the number of matching patients, or None if the count is refused."""
        with self._lock:
            group = self._matching(filters)
            reason = self._reason_to_refuse(group)
            self._write_log(filters, reason)
            if reason:
                return None
            self._answered.add(group)
            return len(group)

    def close(self):
        self._con.close()

    def codes(self, search):
        """Find codes by name. Codes seen in fewer than 10 patients are left out."""
        with self._lock:
            rows = self._con.execute(f"""
                SELECT kind, code, name FROM (
                    SELECT 'diagnosis' AS kind, code, min(description) AS name, patient_id
                    FROM conditions GROUP BY code, patient_id
                    UNION ALL SELECT 'lab', code, min(description), patient_id
                    FROM observations GROUP BY code, patient_id
                    UNION ALL SELECT DISTINCT 'drug', drug, drug, patient_id FROM medications)
                WHERE contains(lower(name), lower(?))
                GROUP BY ALL HAVING count(DISTINCT patient_id) >= {MIN_GROUP}
                ORDER BY ALL LIMIT 50""", [search.strip()]).fetchall()
        return [dict(zip(("kind", "code", "name"), row)) for row in rows]

    def _reason_to_refuse(self, group):
        if len(group) < MIN_GROUP:
            return "small_group"
        if group in self._answered:
            return None  # repeating an answer reveals nothing new
        for earlier in self._answered:
            nested = group < earlier or earlier < group
            if nested and abs(len(group) - len(earlier)) < MIN_GROUP:
                return "snooping"
        return None

    def _matching(self, filters):
        """Return the set of patients who match every filter. It never leaves this class."""
        tests, values = [], filters.model_dump()
        if filters.diagnosis is not None:
            tests.append("EXISTS (SELECT 1 FROM conditions c "
                         "WHERE c.patient_id = p.patient_id AND c.code = $diagnosis)")
        if filters.drug is not None:
            tests.append("d.started IS NOT NULL")
        if filters.min_age_at_drug_start is not None:
            tests.append("d.age >= $min_age_at_drug_start")
        if filters.lab is not None:
            lab = "o.patient_id = p.patient_id AND o.code = $lab"
            if filters.lab_above is not None:
                lab += " AND o.value_number > $lab_above"
            if filters.lab_below is not None:
                lab += " AND o.value_number < $lab_below"
            if filters.lab_after_drug:
                lab += " AND o.observed_date > d.started"
            tests.append(f"EXISTS (SELECT 1 FROM observations o WHERE {lab})")
        # Values are always passed separately from the SQL text, so they cannot change the query.
        sql = f"""
            WITH d AS (
                SELECT patient_id, min(start_date) AS started, min(age_at_start) AS age
                FROM medications WHERE list_contains(string_split(drug, ' / '), lower($drug))
                GROUP BY patient_id)
            SELECT p.patient_id FROM patients p LEFT JOIN d USING (patient_id)
            WHERE {' AND '.join(tests) or 'true'}"""
        used = {name: value for name, value in values.items() if f"${name}" in sql}
        return frozenset(row[0] for row in self._con.execute(sql, used).fetchall())

    def _write_log(self, filters, reason):
        entry = {"time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                 "filters": filters.model_dump(exclude_defaults=True),
                 "outcome": reason or "answered"}
        with open(self._log, "a", encoding="utf-8") as file:
            file.write(json.dumps(entry) + "\n")

    def _replay_log(self):
        """Remember earlier answers after a restart, so restarting cannot reset the protection."""
        if self._log.exists():
            for line in self._log.read_text(encoding="utf-8").splitlines():
                entry = json.loads(line)
                if entry["outcome"] == "answered":
                    self._answered.add(self._matching(Filters(**entry["filters"])))
