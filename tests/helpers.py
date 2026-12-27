"""Builds tiny made-up patients and writes them as the four CSV files."""
import csv

METFORMIN = "24 HR Metformin hydrochloride 500 MG Extended Release Oral Tablet"
HEADERS = {
    "patients": "Id,BIRTHDATE,DEATHDATE,FIRST,LAST,GENDER,RACE,ETHNICITY",
    "conditions": "START,STOP,PATIENT,ENCOUNTER,CODE,DESCRIPTION",
    "medications": "START,STOP,PATIENT,ENCOUNTER,CODE,DESCRIPTION",
    "observations": "DATE,PATIENT,ENCOUNTER,CODE,DESCRIPTION,VALUE,UNITS,TYPE",
}


def patient(pid, born="1960-01-01", died=""):
    return [pid, born, died, "Secretfirst", "Secretlast", "F", "white", "nonhispanic"]


def diabetes(pid):
    return ["2001-01-01", "", pid, "e", "44054006", "Diabetes"]


def metformin(pid, start="2010-05-01T23:30:00Z", stop=""):
    return [start, stop, pid, "e", "860975", METFORMIN]


def lab(pid, value, day="2011-01-01T08:00:00Z", unit="%", code="4548-4"):
    return [day, pid, "e", code, "Lab test", value, unit, "numeric"]


def write_csvs(folder, extra_line=None, **tables):
    folder.mkdir()
    for name, header in HEADERS.items():
        with open(folder / f"{name}.csv", "w", newline="") as file:
            writer = csv.writer(file, lineterminator="\n")
            writer.writerow(header.split(","))
            writer.writerows(tables.get(name, ()))
            if extra_line and name == "observations":
                file.write(extra_line + "\n")
