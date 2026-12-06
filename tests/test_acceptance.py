"""Acceptance on the supplied case: the full CLI run must reproduce the brief's expected JSON.

Needs the case PDFs in cases/ (gitignored). The end-to-end runs also need ANTHROPIC_API_KEY (env or .env).
Mismatches name the field; only clinical values are printed, never patient identifiers.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from prior_auth import config
from prior_auth.documents import find_request_form, list_pdfs, read_pdfs
from prior_auth.injection import documents_with_instructions
from prior_auth.linking import link_documents
from prior_auth.masking import Masker

ROOT = Path(__file__).parent.parent
CASES = ROOT / "cases"
EXPECTED = {
    "case_id": "PA-2025-847291",
    "patient": {"name": "Margaret A. Johnson", "date_of_birth": "1952-03-15", "mrn": "847291"},
    "request": {"procedure": "Robotic-Assisted Transbronchial Lung Biopsy", "cpt_codes": ["31629", "31632", "77012"],
                "requested_date": "2025-12-10"},
    "clinical_summary": {"finding": "Suspicious right upper lobe pulmonary nodule", "nodule_size": "18 x 15 mm",
                         "lung_rads": "4B", "suv_max": 4.2, "fev1_percent": 62, "dlco_percent": 58,
                         "coagulation_status": "Normal"},
}

pytestmark = pytest.mark.skipif(not CASES.is_dir() or not list_pdfs(CASES), reason="case PDFs not present in cases/")
config.load_dotenv(ROOT / ".env")


def same(a, b):
    return a == b and type(a) is type(b)


def mismatches(out: dict) -> list[str]:
    bad = [] if same(out["case_id"], EXPECTED["case_id"]) else ["case_id"]
    bad += [f"{s}.{k}" for s in ("patient", "request") for k, v in EXPECTED[s].items() if not same(out[s][k], v)]
    bad += [f"clinical_summary.{k}: got {out['clinical_summary'][k]!r}"
            for k, v in EXPECTED["clinical_summary"].items() if not same(out["clinical_summary"][k], v)]
    if out["recommendation"]["status"] != "APPROVE":
        bad.append(f"status MANUAL_REVIEW: {out['recommendation']['reason']}")
    if set(out) != {"case_id", "patient", "request", "clinical_summary", "recommendation"}:
        bad.append(f"top-level keys: {sorted(out)}")
    return bad


def test_real_case_passes_every_deterministic_check():
    pages, problems = read_pdfs(list_pdfs(CASES))
    form, form_problems = find_request_form(pages)
    assert problems == [] and form_problems == [] and form.missing() == []
    assert link_documents(pages, form) == []
    assert documents_with_instructions(pages) == []
    masked = Masker(form, pages).mask_pages(pages)
    assert masked.leaks == 0
    text = "\n".join(p.text for p in masked.pages)
    leaks = [i for i, s in enumerate(["JOHNSON", "Johnson", "MARGARET", "Margaret", "847291", "03/15/1952",
                                       "PA-2025-847291"]) if s in text]
    assert not leaks, f"identifier #{leaks} survived masking"


@pytest.mark.skipif(not os.environ.get("ANTHROPIC_API_KEY"), reason="ANTHROPIC_API_KEY not set")
@pytest.mark.parametrize("run", [1, 2, 3])
def test_cli_end_to_end_matches_brief(run, tmp_path):
    proc = subprocess.run([sys.executable, "-m", "prior_auth", str(CASES), "-o", str(tmp_path)], cwd=ROOT,
                          capture_output=True, text=True, timeout=900)
    assert proc.returncode == 0, proc.stderr[-2000:]
    out = json.loads((tmp_path / "PA-2025-847291.json").read_text())
    evidence = json.loads((tmp_path / "PA-2025-847291.evidence.json").read_text())
    assert evidence["error"] is None, evidence["error"]
    bad = mismatches(out)
    assert not bad, bad
