"""The look of the demo page: styles, and small pieces of HTML. No data logic lives here."""
from html import escape
from math import ceil

import streamlit as st

VIOLET, PALE, RED = "#5B3FA6", "#DDD4F0", "#C4283F"
MOST_DOTS = 400

STYLE = """<style>
.block-container { max-width: 1080px; padding-top: 2.5rem; }
.stTabs [data-baseweb="tab"] p { font-size: 1.05rem; font-weight: 600; }
.masthead h1 { font-size: 2.1rem; font-weight: 800; letter-spacing: -.02em; line-height: 1.15;
  padding: 0; margin: 0; }
.masthead p { font-size: 1.1rem; color: #5C5275; margin: .35rem 0 .75rem; }
.finding { display: grid; grid-template-columns: 5fr 6fr; gap: 3rem; align-items: center; margin: 1.25rem 0 1.5rem; }
.finding strong { display: block; font-size: 6.5rem; line-height: .95; font-weight: 850; letter-spacing: -.05em; }
.finding p { font-size: 1.3rem; line-height: 1.45; margin: .9rem 0 0; }
.people { display: grid; gap: 5px; }
.people i { aspect-ratio: 1; border-radius: 50%; animation: fill .5s ease-out backwards; }
.finding .key { font-size: .95rem; color: #5C5275; line-height: 1.7; }
.key i { display: inline-block; width: .7em; height: .7em; border-radius: 50%; margin: 0 .35em 0 0; }
.key span { margin-right: 1.2em; white-space: nowrap; }
.steps { width: 100%; border-collapse: collapse; margin-bottom: 1rem; }
.steps td { border: 0; border-top: 1px solid #D9D1EC; padding: .6rem 0; font-size: 1.05rem; }
.steps td:last-child { text-align: right; font-weight: 700; font-variant-numeric: tabular-nums; }
.verdict { border-radius: 6px; padding: 1.1rem 1.4rem; margin: .25rem 0 1rem; }
.verdict b { display: block; font-size: 1.9rem; line-height: 1.2; font-weight: 800; }
.verdict.given { background: #EDE8F8; color: #3B2580; }
.verdict.refused { background: #FBE9EC; color: #94182D; }
@keyframes fill { from { background: #DDD4F0; } }
@media (prefers-reduced-motion: reduce) { .people i { animation: none; } }
@media (max-width: 760px) {
  .finding { grid-template-columns: 1fr; gap: 1.25rem; }
  .finding strong { font-size: 4.5rem; }
}
</style>"""


def masthead(title, line):
    st.html(STYLE)
    st.html(f'<header class="masthead"><h1>{escape(title)}</h1><p>{escape(line)}</p></header>')


def dots(groups, columns=25):
    """Draw people as dots. groups is a list of (number of patients, colour, meaning)."""
    each = max(1, ceil(sum(count for count, _, _ in groups) / MOST_DOTS))  # patients per dot
    colours = [colour for count, colour, _ in groups for _ in range(round(count / each))]
    people = "".join(f'<i style="background:{colour};animation-delay:{number * 6}ms"></i>'
                     for number, colour in enumerate(colours))
    meaning = "; ".join(f"{count:,} {text}" for count, _, text in groups)
    key = "".join(f'<span><i style="background:{colour}"></i>{count:,} {escape(text)}</span>'
                  for count, colour, text in groups)
    scale = "One dot is one patient." if each == 1 else f"One dot is about {each} patients."
    return (f'<div><div class="people" role="img" aria-label="{escape(meaning)}" '
            f'style="grid-template-columns:repeat({columns},1fr)">{people}</div>'
            f'<p class="key">{key}<br>{scale}</p></div>')


def finding(number, sentence, picture):
    """A large number with a sentence on the left, and the people it counts on the right."""
    st.html(f'<section class="finding"><div><strong>{escape(number)}</strong><p>{escape(sentence)}</p></div>'
            f'{picture}</section>')


def steps(rows):
    body = "".join(f"<tr><td>{escape(name)}</td><td>{count:,}</td></tr>" for name, count in rows.items())
    st.html(f'<table class="steps">{body}</table>')


def verdict(kind, headline, detail):
    st.html(f'<div class="verdict {kind}" role="status"><b>{escape(headline)}</b>{escape(detail)}</div>')
