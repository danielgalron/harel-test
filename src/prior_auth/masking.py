"""Masking personal data with fixed rules, no model, plus an independent leak check that blocks the model call."""
import re
from collections import defaultdict
from dataclasses import dataclass

from .documents import DATE, date_variants, fold, name_key, name_words
from .linking import DOB_LABEL, MRN_RE, norm_id
from .models import Page, RequestForm

PLACEHOLDER_RE = re.compile(r"\[(?:PATIENT|NAME|ID|DOB|MRN|CASE_ID|PHONE|EMAIL|ADDRESS)\]")

CAP, LOW = "A-ZÀ-ÖØ-Þ", "a-zß-öø-ÿ"
W = rf"[{CAP}][{CAP}{LOW}'’-]+"  # a capitalized or upper-case name word
# A title-case name word ('Chen', 'McKay', 'O’Neil', 'Mary-Jane'); 'PET-CT', 'X-Ray', 'Lung-RADS' are not.
WT = rf"[{CAP}](?:[{LOW}]+|['’][{CAP}])[{CAP}{LOW}'’]*(?:-[{CAP}][{LOW}]+)?(?![\w-])"
PERSON = rf"{W}(?:[ \t]+[A-Z]\.)*(?:[ \t]+{W}){{0,2}}"  # 'Alan Brooks', 'ROBERT J. HALE'

# Credentials that also mean something clinical (PA view, MA, RT side) are left out; DO needs a strict name.
STRONG_CREDENTIALS = ("MD", "PA-C", "PhD", "RN", "NP", "FNP-BC", "FNP", "RRT", "CRT", "CPFT", "RPFT", "LPN", "APRN", "CNP",
                      "DNP", "MBBS", "FCCP", "FACP", "FACR", "CMA", "MLS", "ASCP", "PharmD", "BSN", "MSN", "CRNA", "DPM", "RCP")
CRED = "(?:" + "|".join(sorted(map(re.escape, STRONG_CREDENTIALS), key=len, reverse=True)) + r")(?![\w-])"
DOTTED = r"(?:M\.D\.|D\.O\.|Ph\.D\.)"
ANY_CRED = rf"(?:{CRED}|{DOTTED})"
LAST_FIRST_CRED_RE = re.compile(rf"\b({W}),[ \t]*({W})(?:[ \t]+[A-Z]\.?)?,[ \t]*{ANY_CRED}")  # 'GREEN, PAUL, MD'
CRED_RE = re.compile(rf"\b({PERSON})(?:,[ \t]*{ANY_CRED}|[ \t]+{DOTTED})(?:,[ \t]*{ANY_CRED})*")  # 'Paul Green, MD'
CRED_NO_COMMA_RE = re.compile(  # 'Paul Green MD' at the end of a line or before punctuation; 'Ordering MD:' is not
    rf"\b({W}(?:[ \t]+[A-Z]\.?)?[ \t]+{W})[ \t]+{CRED}(?=[ \t]*(?:$|[,;.)|]))", re.M)
DO_RE = re.compile(rf"\b({WT}(?:[ \t]+[A-Z]\.)?[ \t]+{WT}),[ \t]*DO\b(?![ \t]+(?i:not)\b)")
TITLE_RE = re.compile(rf"\b(?:Dr|Mr|Mrs|Ms|Miss|Mx|Prof)\.?[ \t]*((?:[A-Z]\.[ \t]*)*{WT}(?:[ \t]+{WT})?)")
TITLE_UPPER_RE = re.compile(r"\b(?:DR|MR|MRS|MS|PROF)\.[ \t]*((?:[A-Z]\.[ \t]*)*[A-Z][A-Z'’-]+(?:[ \t]+[A-Z][A-Z'’-]+)?)(?![\w-])")
PEOPLE_RULES = (LAST_FIRST_CRED_RE, CRED_RE, CRED_NO_COMMA_RE, DO_RE, TITLE_RE, TITLE_UPPER_RE)

NAME_LABELS = ("Beneficiary Name", "Patient Name", "Patient", "Provider Name", "Provider", "Contact Person", "Ordering MD",
               "Ordering Physician", "Ordering Provider", "Referring Physician", "Referring Provider", "Referring MD",
               "Primary Care Physician", "PCP", "Radiologist", "Pathologist", "Surgeon", "Nurse", "Technician",
               "Technologist", "Attending", "Attending MD")
SIGNATURE_LABELS = ("Electronically Signed By", "Signed By", "Reviewed By", "Reviewed and Released By", "Verified By",
                    "Approved By", "Performed By", "Dictated By", "Transcribed By", "Interpreting Physician",
                    "Printed Name", "Physician Signature", "Attending Physician")
RELATIVE_LABELS = ("Emergency Contact", "Next of Kin", "Spouse", "Guardian", "Caregiver")  # masked everywhere, like the patient
LABEL_VALUE = rf"({W}(?:[ \t]+{W})*,[ \t]*{W}(?:[ \t]+[A-Z]\.)?|{PERSON})"


def _labels(names) -> str:
    return "(?i:" + "|".join(sorted((re.escape(n).replace(r"\ ", r"\s+") for n in names), key=len, reverse=True)) + ")"


NAME_LABEL_RE = re.compile(rf"\b({_labels(NAME_LABELS)})\s*:[ \t]*{LABEL_VALUE}")
SIGNATURE_LABEL_RE = re.compile(rf"\b({_labels(SIGNATURE_LABELS)})\s*:[ \t]*(?:\n[ \t]*)?{LABEL_VALUE}")
RELATIVE_LABEL_RE = re.compile(rf"\b({_labels(RELATIVE_LABELS)})\s*:[ \t]*{LABEL_VALUE}")
ADDRESS_RE = re.compile(r"(?m)^[ \t]*((?:(?:Home|Mailing|Patient|Street)\s+)?(?:Address|ADDRESS)|City/State/ZIP)\s*:[ \t]*"
                        r"(?:\n[ \t]*)?[^\n]*")
CITY_ZIP_RE = re.compile(rf"\b[{CAP}][{CAP}{LOW} .'-]*,[ \t]*[A-Z]{{2}}[ \t]+\d{{5}}(?:-\d{{4}})?\b")
ID_LABEL_RE = re.compile(r"\b(Facility NPI|NPI|Tax ID|Medicare ID(?: \(MBI\))?|MBI|Member ID|Medicaid ID|Subscriber ID"
                         r"|Insurance ID|Policy(?: Number)?|Group(?: Number)?|SSN|Social Security(?: Number)?"
                         r"|Account(?: Number)?|Acct|Encounter|CLIA|CAP|Accession|Report ID|Document ID)\s*#?\s*:\s*\S+", re.I)
MBI_RE = re.compile(r"\b\d[A-Z][A-Z\d]\d-?[A-Z][A-Z\d]\d-?[A-Z]{2}\d{2}\b")
SSN_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
PHONE_RE = re.compile(r"\(?\b\d{3}\)?[ .-]?\d{3}[ .-]\d{4}\b|\b1-\d{3}-[A-Za-z0-9]{3}-[A-Za-z0-9]{4}\b")
LONG_NUMBER_RE = re.compile(r"\b\d{6,}\b")
DOB_VALUE_RE = re.compile(rf"({DOB_LABEL})(?:{DATE[1:-1]}|\d{{1,2}}/\d{{1,2}}/\d{{2}}\b)")  # any date after a DOB label

# Independent leak check: contexts that must hold a placeholder after masking.
GUARD_LABEL_RE = re.compile(
    r"(?i:\b(?:patient(?:\s+name)?|beneficiary\s+name|dob|d\.o\.b\.?|date\s+of\s+birth|birth\s+date|mrn"
    r"|medical\s+record\s+(?:number|no\.?)|member\s+id|medicare\s+id(?:\s+\(mbi\))?|medicaid\s+id|subscriber\s+id"
    r"|ssn|social\s+security(?:\s+number)?|address|phone|fax|e-?mail))\s*#?\s*:[ \t]*(?=[A-Za-z0-9])"
)
GUARD_PATTERNS = (GUARD_LABEL_RE, re.compile(DOB_LABEL + r"(?=\d)"), MRN_RE, LONG_NUMBER_RE, EMAIL_RE, PHONE_RE, MBI_RE,
                  SSN_RE, re.compile(r",[ \t]*[A-Z]{2}[ \t]+\d{5}\b"))

_ACCENTS: dict[str, str] = defaultdict(str)  # 'n' -> 'ñÑń…': accented letters by their plain letter
for _cp in range(0xC0, 0x250):
    _base = fold(chr(_cp))
    if len(_base) == 1 and _base.isascii() and _base.isalpha():
        _ACCENTS[_base.lower()] += chr(_cp)


def _accent_insensitive(word: str) -> str:
    return "".join(f"[{re.escape(c)}{_ACCENTS[c.lower()]}]" if _ACCENTS.get(c.lower()) else re.escape(c) for c in fold(word))


def _word_pattern(words: set[str], ignore_case: bool) -> re.Pattern | None:
    if not words:
        return None
    if ignore_case:  # the patient: any case, with or without accents
        body = "|".join(sorted(map(_accent_insensitive, words), key=len, reverse=True))
        return re.compile(rf"(?<![\w'’])(?:{body})(?![\w])", re.I)
    forms = {v for w in words for v in (w, w.upper(), w.title())}
    body = "|".join(sorted(map(re.escape, forms), key=len, reverse=True))
    return re.compile(rf"(?<![\w'’])(?:{body})(?![\w])")


@dataclass
class MaskedCase:
    pages: list[Page]
    placeholders: int
    leaks: int


class Masker:
    """Masks the patient, their relatives, every clinician, and every identifier in a case's pages."""

    def __init__(self, form: RequestForm, pages: list[Page]):
        self.form = form
        self.patient_words = set(name_words(form.patient_name_raw or ""))
        patient = {w.upper() for w in self.patient_words}
        others = self._collect(pages, PEOPLE_RULES, 1) | self._collect(pages, (RELATIVE_LABEL_RE,), 2)
        self.people_words = {w for w in others if fold(w).upper() not in patient}
        self._patient = _word_pattern(self.patient_words, ignore_case=True)
        self._people = _word_pattern(self.people_words, ignore_case=False)

    def _collect(self, pages: list[Page], rules, group: int) -> set[str]:
        """First and last names found by the given rules. Earlier words may be a heading, so only the last two count."""
        skip = {c.upper() for c in STRONG_CREDENTIALS} | {"DO", "DR", "MR", "MRS", "MS", "MISS", "MX", "PROF"}
        found = set()
        for page in pages:
            for regex in rules:
                for m in regex.finditer(page.text):
                    words = name_words(" ".join(g for g in m.groups() if g) if regex is LAST_FIRST_CRED_RE else m.group(group))
                    found |= {w for w in words[-2:] if w.upper() not in skip}
        return found

    def mask(self, text: str) -> str:
        f = self.form
        if f.case_id:
            text = text.replace(f.case_id, "[CASE_ID]")
        text = DOB_VALUE_RE.sub(lambda m: m.group(1) + "[DOB]", text)
        for v in sorted(date_variants(f.date_of_birth), key=len, reverse=True):
            text = re.sub(rf"(?<![\w/-]){re.escape(v)}(?![\w/-])", "[DOB]", text, flags=re.I)
        text = EMAIL_RE.sub("[EMAIL]", text)
        text = SSN_RE.sub("[ID]", text)
        text = PHONE_RE.sub("[PHONE]", text)
        text = ADDRESS_RE.sub(lambda m: f"{m.group(1)}: [ADDRESS]", text)
        text = CITY_ZIP_RE.sub("[ADDRESS]", text)
        text = ID_LABEL_RE.sub(lambda m: f"{m.group(1)}: [ID]", text)
        text = MBI_RE.sub("[ID]", text)
        text = MRN_RE.sub(lambda m: m.group(0)[: m.start(1) - m.start(0)] + "[MRN]", text)
        mrn = norm_id(f.mrn or "")
        if len(mrn) >= 5:  # the MRN printed elsewhere with separators or leading zeros
            text = re.sub(r"(?<![\w-])\d[\d-]*\d(?![\w-])", lambda m: "[MRN]" if norm_id(m.group(0)) == mrn else m.group(0), text)
        if (key := name_key(f.patient_name_raw)):  # full-name forms first, so a middle initial goes with them
            last, first = map(_accent_insensitive, key)
            initial = r"(?:\s+[A-Z]\b\.?)?"  # one letter, so 'Johnson, Margaret presented' keeps 'presented'
            text = re.sub(rf"\b{last},\s*{first}{initial}|\b{first}{initial}\s+{last}\b", "[PATIENT]", text, flags=re.I)
        if self._patient:
            # ponytail: a patient name that is also a common word (e.g. 'May') is masked everywhere; privacy wins
            text = self._patient.sub("[PATIENT]", text)
        for regex in (SIGNATURE_LABEL_RE, NAME_LABEL_RE, RELATIVE_LABEL_RE):
            text = regex.sub(lambda m: f"{m.group(1)}: [NAME]", text)
        text = LAST_FIRST_CRED_RE.sub(lambda m: "[NAME]" + m.group(0)[m.end(2) - m.start(0):], text)
        for regex in (CRED_RE, CRED_NO_COMMA_RE, DO_RE):
            text = regex.sub(lambda m: "[NAME]" + m.group(0)[m.end(1) - m.start(0):], text)
        for regex in (TITLE_RE, TITLE_UPPER_RE):
            text = regex.sub(lambda m: m.group(0)[: m.start(1) - m.start(0)] + "[NAME]", text)
        if self._people:
            text = self._people.sub("[NAME]", text)
        return LONG_NUMBER_RE.sub("[ID]", text)

    def leaks(self, text: str) -> int:
        """Personal data left in masked text, found by checks independent of the masking rules."""
        f = self.form
        mrn = norm_id(f.mrn or "")
        count = sum(len(p.findall(text)) for p in (*GUARD_PATTERNS, self._patient, self._people) if p)
        count += sum(len(re.findall(re.escape(v), text, re.I)) for v in date_variants(f.date_of_birth))
        count += sum(norm_id(n) == mrn for n in re.findall(r"\d[\d -]*\d", text)) if len(mrn) >= 5 else 0
        return count + (text.count(f.case_id) if f.case_id else 0)

    def mask_pages(self, pages: list[Page]) -> MaskedCase:
        masked = [Page(p.doc, p.number, self.mask(p.text)) for p in pages]
        return MaskedCase(masked, sum(len(PLACEHOLDER_RE.findall(p.text)) for p in masked),
                          sum(self.leaks(p.text) for p in masked))
