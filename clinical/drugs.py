"""Turn a prescription name into its generic ingredient names.

"24 HR Metformin hydrochloride 500 MG Extended Release Oral Tablet" -> "metformin"
"Acetaminophen 325 MG / oxyCODONE Hydrochloride 5 MG Oral Tablet"   -> "acetaminophen / oxycodone"
"""
import re

# Brand-only names carry no ingredient, so no text rule can work them out.
BRANDS = {
    "camila": "norethindrone",
    "errin": "norethindrone",
    "jolivette": "norethindrone",
    "estrostep fe": "ethinyl estradiol / ferrous fumarate / norethindrone",
    "kyleena": "levonorgestrel",
    "liletta": "levonorgestrel",
    "mirena": "levonorgestrel",
    "levora": "ethinyl estradiol / levonorgestrel",
    "seasonique": "ethinyl estradiol / levonorgestrel",
    "natazia": "dienogest / estradiol",
    "norinyl": "mestranol / norethindrone",
    "nuvaring": "ethinyl estradiol / etonogestrel",
    "ortho tri-cyclen": "ethinyl estradiol / norgestimate",
    "trinessa": "ethinyl estradiol / norgestimate",
    "yaz": "drospirenone / ethinyl estradiol",
    "verzenio": "abemaciclib",
    "pulmozyme": "dornase alfa",
}

# Spellings and names that mean the same ingredient.
SAME_DRUG = {
    "alendronic acid": "alendronate",
    "regular insulin human": "insulin human",
    "insulin human isophane": "insulin human",
    "vitamin b 12": "vitamin b12",
    "nitrofurantoin macrocrystals": "nitrofurantoin",
    "cyclosporine modified": "cyclosporine",
    "heparin porcine": "heparin",
}

UNIT = r"(?:mg|mcg|g|ml|unt|actuat|hr|meq)"
STRENGTH = re.compile(rf"\b\d[\d.,]*\s*{UNIT}(?:/{UNIT})?\b")
NOISE = re.compile(
    r"\[.*?\]|\bnda\d+\b|\babuse-deterrent\b|"
    r"\b(?:extended|delayed) release\b|"
    r"\b(?:oral|chewable|injectable|topical|mucosal|inhalant|inhalation|transdermal|vaginal|"
    r"drug|dry powder|metered dose|prefilled|pen|auto-injector|intrauterine)\b|"
    r"\b(?:tablet|capsule|injection|injector|solution|suspension|spray|cream|implant|patch|"
    r"inhaler|syringe|system|pack|ring)\b"
)
SALT = re.compile(
    r"\b(?:hydrochloride|hydrocholoride|hydrobromide|sodium|potassium|sulfate|succinate|"
    r"bitartrate|maleate|acetate|propionate|monohydrate|bromide)\b"
)
# Here the "salt" word is part of the drug's own name.
KEEP_WHOLE = {"sodium chloride", "ferrous sulfate", "calcium carbonate"}


def generic_name(description):
    """Return the ingredients in lower case, alphabetical order, joined by ' / '."""
    text = re.sub(r"\s+", " ", (description or "").lower()).strip()
    for brand, ingredients in BRANDS.items():
        if re.match(rf"{re.escape(brand)}\b", text):
            return ingredients
    text = NOISE.sub(" ", STRENGTH.sub(" ", text))
    text = re.sub(r"\b\d+hr\b", " ", text)
    ingredients = {_clean_ingredient(part) for part in text.split("/")}
    return " / ".join(sorted(ingredients - {""}))


def _clean_ingredient(text):
    text = re.sub(r"\s+", " ", text).strip(" -,")
    if text not in KEEP_WHOLE:
        text = re.sub(r"\s+", " ", SALT.sub(" ", text)).strip(" -,")
    return SAME_DRUG.get(text, text)


def load_names(con):
    """Create drug_names: one generic name for every description in the raw data."""
    names = con.execute("SELECT DISTINCT DESCRIPTION FROM raw_medications").fetchall()
    con.execute("CREATE TABLE drug_names (description VARCHAR, generic VARCHAR)")
    if names:
        con.executemany(
            "INSERT INTO drug_names VALUES (?, ?)",
            [(name, generic_name(name) or None) for (name,) in names],
        )
