"""
app.py — the public Streamlit app.

It holds NO API key and makes NO model calls. Every answer was written by Claude in the monthly
batch step (cwt_batch.py) and saved to a file; this app just resolves the trust the visitor asked
about and shows the matching precomputed answer. That is why it is free to run, instant, and safe
to expose publicly.

Run locally:   streamlit run app.py

Yusuf Ismail | NHS Data Engineering Portfolio | Project 4
"""
from __future__ import annotations

import json
import re
import sys
import pathlib
from datetime import datetime

import streamlit as st

# set_page_config must be the FIRST Streamlit command in the script — even a cached loader
# counts as one — so it lives here, directly after the import.
st.set_page_config(page_title="NHS Cancer Waiting Times", page_icon="🩺")

# My python modules live in notebooks/; I add that folder to the path so the app reuses the exact
# same resolving logic instead of duplicating it. (These modules are pandas-only, so they deploy
# fine on Streamlit Cloud.)
HERE = pathlib.Path(__file__).parent
sys.path.append(str(HERE / "notebooks"))
import cwt_query as q          # noqa: E402
import cwt_serve as serve      # noqa: E402

DATA = HERE / "data" / "gold"
GITHUB_URL = "https://github.com/YusufIsmailayo/nhs-cancer-waiting-times-pipeline"
LOW_VOLUME = 25   # below this many patients in a month, the percentage is noisy — I flag it.

EXAMPLES = [
    "How is Shrewsbury and Telford doing?",
    "How long will I wait at Leeds?",
    "How is Liverpool doing?",
]


_DATA_FILES = ("gold_62d_trust_month.parquet", "answers_62d.json", "gold_62d_provenance.json")


def _data_stamp() -> tuple:
    """When each data file last changed. st.cache_data keys on the function's code and its
    arguments, never on the files it reads, so a push that only changed the answers kept the old
    answers live until the app restarted. Passing this stamp in makes a changed file a new key."""
    return tuple((DATA / f).stat().st_mtime_ns if (DATA / f).exists() else 0 for f in _DATA_FILES)


@st.cache_data
def load(stamp: tuple):
    """I load the trust table (for resolving names), the precomputed answers, and the list of
    provisional months, once per version of the data files (see _data_stamp)."""
    df = q.load_gold_table(DATA / "gold_62d_trust_month.parquet")
    answers = json.loads((DATA / "answers_62d.json").read_text())
    # Notebook 06 writes this sidecar from the NHS file names. If it's missing I show no
    # provisional notice rather than fail: the answers themselves don't depend on it.
    prov_path = DATA / "gold_62d_provenance.json"
    provisional = (set(json.loads(prov_path.read_text()).get("provisional_months", []))
                   if prov_path.exists() else set())
    return df, answers, provisional


def month_words(month: str) -> str:
    """'2026-09' -> 'September 2026'. Anything else comes back unchanged."""
    try:
        return datetime.strptime(month, "%Y-%m").strftime("%B %Y")
    except ValueError:
        return month


def month_span(months: set[str]) -> str:
    """The provisional months as a short phrase: 'September 2026', 'April to September 2026',
    or 'November 2026 to February 2027' when the span crosses a year."""
    first, last = min(months), max(months)
    if first == last:
        return month_words(first)
    if first[:4] == last[:4]:
        return f"{month_words(first).split()[0]} to {month_words(last)}"
    return f"{month_words(first)} to {month_words(last)}"


df, answers, provisional_months = load(_data_stamp())
data_month = answers.get("data_month", "")
source_url = answers.get("source_url", "")
# The first month in the Gold table, in words, so the caption shows the whole window. Read from
# the data, never typed in, so it stays right after each refresh.
first_month = month_words(str(df["period_month"].min()))


def _strip_source(text: str) -> str:
    """I remove the stamped 'Source:' line from the answer for display — the app shows its own
    single source caption. The line stays in the saved answer so a copied answer keeps its
    citation; I just don't show it three times on one screen."""
    return re.sub(r"\n+\s*source:.*$", "", text, flags=re.IGNORECASE | re.DOTALL).strip()


def latest_row(code: str):
    rows = df[df["org_code"] == code].sort_values("period_date")
    return None if rows.empty else rows.iloc[-1]


def trust_month_label(code: str) -> str:
    """The trust's OWN latest reported month, in words — e.g. 'October 2024'. This is the honest
    date for the source line, since some trusts stopped reporting before the dataset's latest month."""
    row = latest_row(code)
    if row is None:
        return data_month
    return month_words(str(row["period_month"]))


def show_answer(code: str, personal: bool) -> None:
    """I show one trust's precomputed answer, with volume context and the other angle a click away."""
    rec = answers["trusts"].get(code)
    if not rec:
        st.warning("I don't have an answer for that trust this month.")
        return
    st.subheader(rec["org_name"])
    st.write(_strip_source(rec["personal"] if personal else rec["general"]))

    # Volume context — how many patients the percentage is based on, read straight from the Gold
    # table (not the AI), with a caution for small numbers.
    row = latest_row(code)
    if row is not None:
        n = round(float(row["total_patients"]))
        # If the trust's latest month came from NHS England's provisional file, I say so on the
        # same line: the figure may still be revised when the final file is published.
        provisional_note = (" These are provisional figures, so NHS England may still revise them."
                            if str(row["period_month"]) in provisional_months else "")
        if n == 0:
            st.caption("No patients were recorded at this trust for this measure that month."
                       + provisional_note)
        else:
            st.caption(f"Based on {n:,} patients treated that month." + provisional_note)
            if n < LOW_VOLUME:
                st.warning("These are small patient numbers, so a single case can move the "
                           "percentage a lot — read it with caution.")

    other = "What about my own wait?" if not personal else "How is the trust performing overall?"
    with st.expander(other):
        st.write(_strip_source(rec["general"] if personal else rec["personal"]))

    # ONE source line per answer, carrying THIS trust's data month.
    st.caption(f"[Source: NHS England Cancer Waiting Times]({source_url}) "
               f"· data to {trust_month_label(code)}")


st.title("How is my hospital doing on cancer waits?")
# answers_62d.json stores the month as '2026-09'; I show it in words like first_month.
last_month = month_words(data_month)
header = f"England NHS trusts · data from {first_month} to {last_month}"
if provisional_months:
    header += f" · {month_span(provisional_months)} provisional"
st.caption(header)
st.write(
    "The NHS aims for 85% of people to start cancer treatment within **62 days of an urgent "
    "referral**. This tool shows how any English NHS trust is doing against that standard — "
    "in plain English, from official NHS England figures."
)
st.caption("Official statistics about trusts, not personal medical advice.")

# Example questions — one tap fills the box, so nobody faces an empty field.
cols = st.columns(len(EXAMPLES))
for col, ex in zip(cols, EXAMPLES):
    if col.button(ex, use_container_width=True):
        st.session_state["question"] = ex

question = st.text_input("Your question", key="question",
                         placeholder="how is Shrewsbury doing?")

if question:
    personal = serve.looks_personal(question)
    hits = serve.resolve_from_question(df, question)

    if len(hits) == 1:
        show_answer(hits[0]["org_code"], personal)

    elif len(hits) > 1:
        st.info(f"More than one NHS trust matches your question — {len(hits)} possibilities. "
                f"Which did you mean?")
        names = {answers["trusts"].get(h["org_code"], {}).get("org_name", h["org_name"]):
                 h["org_code"] for h in hits}
        choice = st.radio("Trust", list(names), index=None)
        if choice:
            show_answer(names[choice], personal)

    else:
        st.info(
            "I couldn't match that to an English NHS trust. Two things that usually help:\n\n"
            "- This tool covers **England only** — Wales, Scotland and Northern Ireland publish "
            "their cancer figures separately, so a town outside England won't appear here.\n"
            "- Try a **hospital or trust name** (for example \"Leeds\" or \"Shrewsbury and "
            "Telford\") rather than just a town — or pick one from the full list below."
        )
        all_names = {rec["org_name"]: code
                     for code, rec in sorted(answers["trusts"].items(),
                                             key=lambda kv: kv[1]["org_name"])}
        choice = st.selectbox("Choose a trust", [""] + list(all_names))
        if choice:
            show_answer(all_names[choice], personal)

with st.expander("About this tool"):
    st.write(
        "These figures are official NHS England statistics for the combined 62-day cancer "
        "standard, covering England's NHS trusts. Every month the answers are generated from "
        "validated trust-level data and automatically checked against the source figures before "
        "publication — so the numbers you read always reconcile with the official data.\n\n"
        "The tool reports how a trust performed; it cannot predict how long any individual will "
        "wait, because the data does not measure that. Each answer is written by an AI model from "
        "figures computed in advance — the AI never invents or changes a number."
    )
    if provisional_months:
        st.write(
            f"NHS England publishes the newest months as provisional figures first, and revises "
            f"them when it publishes the final data. Here, {month_span(provisional_months)} is "
            f"provisional. This tool switches to the final figures at its next update."
        )

st.link_button("View the project on GitHub", GITHUB_URL)
