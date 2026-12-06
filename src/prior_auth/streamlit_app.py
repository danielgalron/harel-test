"""Streamlit page over the same pipeline. Run with `prior-auth-ui` or `streamlit run src/prior_auth/streamlit_app.py`."""
import tempfile
from pathlib import Path

import os

import anthropic
import streamlit as st

from prior_auth import config, review_case
from prior_auth.documents import list_pdfs
from prior_auth.reviewer import ClaudeReviewer

config.load_dotenv()
CASES = Path("cases")


def run(paths: list[Path], api_key: str) -> None:
    st.session_state.pop("result", None)  # never show a previous case's verdict
    try:
        with st.spinner("Reading, masking and reviewing the documents…"):
            reviewer = ClaudeReviewer(client=anthropic.Anthropic(api_key=api_key))
            st.session_state.result = review_case(paths, reviewer)
    except Exception as e:
        st.error(f"The review could not run: {type(e).__name__}: {e}")


st.set_page_config(page_title="Prior authorization review", layout="wide")
st.title("Prior authorization review")
st.caption(f"Robotic-assisted transbronchial lung biopsy · reviewer model `{config.model()}` · decision rule in Python")

with st.sidebar:
    st.subheader("Anthropic API key")
    typed = st.text_input("Paste your key", type="password", placeholder="sk-ant-…",
                          help="Used only for this browser session. It is never written to disk.")
    api_key = typed.strip() or os.environ.get("ANTHROPIC_API_KEY", "")
    if typed.strip():
        st.success("Using the pasted key.")
    elif api_key:
        st.info("Using the key from the environment or .env.")
    else:
        st.warning("Paste a key, or set ANTHROPIC_API_KEY in .env (see .env.example), to start a review.")
    st.caption("Only masked text is sent to Claude: names, dates of birth, MRNs and other identifiers are replaced first.")

uploads = st.file_uploader("Case PDFs", type="pdf", accept_multiple_files=True, on_change=lambda: st.session_state.pop("result", None))
left, right = st.columns(2)
local = list_pdfs(CASES) if CASES.is_dir() else []
if left.button("Review uploaded PDFs", disabled=not (uploads and api_key), type="primary"):
    with tempfile.TemporaryDirectory() as tmp:
        paths = [Path(tmp) / str(i) / Path(f.name).name for i, f in enumerate(uploads)]  # one folder each: no overwrites
        for path, f in zip(paths, uploads):
            path.parent.mkdir()
            path.write_bytes(f.getvalue())
        run(paths, api_key)
if right.button("Review local cases/ folder", disabled=not (local and api_key)):
    run(local, api_key)

if result := st.session_state.get("result"):
    output, evidence = result.output, result.evidence
    rec = output.recommendation
    (st.success if rec.status == "APPROVE" else st.warning)(f"**{rec.status}** — {rec.reason}")
    st.download_button("Download JSON", result.output_json(), file_name=f"{output.case_id or 'case'}.json",
                       mime="application/json")

    if evidence["criteria"]:
        st.subheader("Criteria")
    for c in evidence["criteria"]:
        ok = c["verdict"] == "SUPPORTED" and c["quotes"] and all(q["verified"] for q in c["quotes"])
        with st.expander(f"{'✅' if ok else '⚠️'} {c['criterion']} — {c['verdict']}"):
            st.write(c["explanation"])
            for q in c["quotes"]:
                st.markdown(f"{'✓' if q['verified'] else '✗ unverified'} *“{q['text']}”* — `{q['doc']}` p.{q['page']}")

    a, b = st.columns(2)
    a.subheader("Clinical summary")
    a.json(output.clinical_summary.model_dump())
    b.subheader("Request")
    b.json(evidence["request_form"] or {})
    if evidence["conflicts"]:
        st.subheader("Conflicts")
        st.json(evidence["conflicts"])
    if evidence["masking"]:
        st.caption(f"Masking: {evidence['masking']['placeholders']} placeholders, "
                   f"{evidence['masking']['leaks']} leaks found before the model call.")
    with st.expander("Full JSON output"):
        st.json(output.model_dump())
