"""Linking every document to the request by MRN. Runs on the original text, locally, before masking."""
import re

from .documents import DATE, doc_texts, name_key, parse_date
from .models import Page, RequestForm

MRN_RE = re.compile(r"\b(?:MRN|Medical\s+Record\s+(?:Number|No\.?))\s*#?\s*:?\s*#?\s*(\d[\d-]*\d)", re.I)
PATIENT_LABEL_RE = re.compile(r"(?i:\b(?:patient(?:\s+name)?|beneficiary\s+name)\b)\s*:[ \t]*([^\n]*)")
NEXT_LABEL_RE = re.compile(  # where a patient-name value ends on a header line
    r"\s+(?i:DOB|D\.O\.B\.?|Date\s+of\s+Birth|Birth\s+Date|MRN|Medical\s+Record|Accession|Age|Sex|Gender|DOS"
    r"|Date\s+of\s+Service|(?:Exam|Collection|Test|Report|Visit|Admit|Service|Study)\s+Date|Account|Acct|Room"
    r"|Location|Encounter)\b"
)
DOB_LABEL = r"(?i:\b(?:DOB|D\.O\.B\.?|Date\s+of\s+Birth|Birth\s+Date))(?:\s*\([^)\n]*\))?\s*:?\s*"
DOB_RE = re.compile(DOB_LABEL + r"(\S[^\n]{0,18})")
DATE_START_RE = re.compile(r"\d|(?i:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)")


def norm_id(s: str) -> str:
    return re.sub(r"\D", "", s).lstrip("0")


def link_documents(pages: list[Page], form: RequestForm) -> list[str]:
    """Each document must carry the form's MRN. A labeled patient name or date of birth must match, or it fails closed."""
    problems = []
    want_mrn, want_name = norm_id(form.mrn or ""), name_key(form.patient_name_raw)
    for doc, text in doc_texts(pages).items():
        mrns = {norm_id(m) for m in MRN_RE.findall(text)}
        if doc == form.doc:
            mrns.add(want_mrn)  # the form links through its tracking number
        if not mrns:
            problems.append(f"{doc} has no MRN, so it cannot be linked to the request")
        elif mrns != {want_mrn}:
            problems.append(f"{doc} has an MRN that does not match the request")
        names = [NEXT_LABEL_RE.split(v, 1)[0] for v in PATIENT_LABEL_RE.findall(text)]
        if any(name_key(n) != want_name for n in names if n.strip()):  # an unreadable name counts as a mismatch
            problems.append(f"{doc} names a different patient than the request")
        for value in DOB_RE.findall(text):
            if not DATE_START_RE.match(value):
                continue  # 'DOB' in prose, not a labeled date
            m = re.match(DATE, value)
            if not m or parse_date(m.group(1)) != form.date_of_birth:
                problems.append(f"{doc} has a date of birth that does not match the request")
                break
    return problems
