"""Reading PDFs and parsing the request form. Deterministic; nothing here calls a model."""
import re
import unicodedata
from datetime import date, datetime
from pathlib import Path

from pypdf import PdfReader

from .models import Page, RequestForm

DATE = r"(\d{1,2}[/-]\d{1,2}[/-]\d{4}|[A-Z][a-z]{2,8}\.? \d{1,2},? \d{4}|\d{4}[-/]\d{2}[-/]\d{2}|\d{1,2}-[A-Z][a-z]{2}-\d{4})"
DATE_FORMATS = ("%m/%d/%Y", "%m-%d-%Y", "%B %d, %Y", "%B %d %Y", "%b %d, %Y", "%b. %d, %Y", "%b %d %Y", "%Y-%m-%d",
                "%d-%b-%Y", "%Y/%m/%d")
TRACKING_RE = re.compile(r"Tracking\s*#\s*:\s*([A-Z]+-\d{4}-\d{6})\b")
TITLES = ("Dr", "Mr", "Mrs", "Ms", "Miss", "Mx", "Prof")
NAME_WORD = r"[^\W\d_]+(?:['’-][^\W\d_]+)*"  # letters, any script, with inner apostrophes or hyphens


def fold(s: str) -> str:
    """Strip accents: 'Muñoz' -> 'Munoz'."""
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def list_pdfs(folder: Path) -> list[Path]:
    return sorted(p for p in Path(folder).iterdir() if p.is_file() and p.suffix.lower() == ".pdf")


def read_pdfs(paths) -> tuple[list[Page], list[str]]:
    """Pages of every readable PDF, and one problem per file that could not be read. Exact duplicates are skipped."""
    pages, problems, seen = [], [], set()
    for path in sorted(map(Path, paths), key=lambda p: p.name):
        try:
            data = path.read_bytes()
            if data in seen:
                continue
            seen.add(data)
            doc_pages = [Page(path.name, n, page.extract_text() or "") for n, page in enumerate(PdfReader(path).pages, 1)]
        except Exception as e:  # unreadable, corrupt, encrypted, or not a PDF
            problems.append(f"{path.name} could not be read ({type(e).__name__})")
            continue
        if not doc_pages:
            problems.append(f"{path.name} has no pages")
        pages += doc_pages
    return pages, problems


def doc_texts(pages: list[Page]) -> dict[str, str]:
    docs: dict[str, str] = {}
    for p in pages:
        docs[p.doc] = docs.get(p.doc, "") + "\n" + p.text
    return docs


def parse_date(s: str | None) -> str | None:
    s = re.sub(r"\s+", " ", (s or "").strip())
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            pass
    return None


def date_variants(iso: str | None) -> list[str]:
    """How a date may be printed, e.g. for masking a date of birth."""
    if not iso:
        return []
    d = date.fromisoformat(iso)
    return [iso, f"{d:%m/%d/%Y}", f"{d.month}/{d.day}/{d.year}", f"{d:%m-%d-%Y}", f"{d.month}-{d.day}-{d.year}",
            f"{d:%m/%d/%y}", f"{d.month}/{d.day}/{d:%y}", f"{d:%d/%m/%Y}", f"{d:%Y/%m/%d}",
            f"{d:%B} {d.day}, {d.year}", f"{d:%B %d, %Y}", f"{d:%B} {d.day} {d.year}",
            f"{d:%b} {d.day}, {d.year}", f"{d:%b}. {d.day}, {d.year}", f"{d:%b %d, %Y}", f"{d:%b} {d.day} {d.year}",
            f"{d.day} {d:%B} {d.year}", f"{d.day} {d:%b} {d.year}", f"{d:%d-%b-%Y}", f"{d.day}-{d:%b}-{d.year}"]


def display_name(raw: str | None) -> str | None:
    """'JOHNSON, MARGARET A.' -> 'Margaret A. Johnson'."""
    if not raw:
        return None
    last, _, rest = raw.partition(",") if "," in raw else ("", "", raw)
    return " ".join(w.title() for w in rest.split() + last.split())


def name_words(s: str) -> list[str]:
    """Name words without titles or single-letter initials, accents folded."""
    s = re.sub(rf"(?i)\b(?:{'|'.join(TITLES)})\b\.?", " ", s)
    return [w for w in re.findall(NAME_WORD, fold(s)) if len(w) > 1]


def name_key(raw: str | None) -> tuple[str, str] | None:
    """(LAST, FIRST) in upper case, ignoring titles, middle names, initials, and accents. None if it is not a name."""
    if not raw:
        return None
    if "," in raw:
        last, rest = raw.split(",", 1)
        last_words, first_words = name_words(last), name_words(rest)
        return (" ".join(last_words).upper(), first_words[0].upper()) if last_words and first_words else None
    words = name_words(raw)
    return (words[-1].upper(), words[0].upper()) if len(words) >= 2 else None


def _find(pattern: str, text: str, flags=0) -> str | None:
    m = re.search(pattern, text, flags)
    return m.group(1).strip() if m else None


def parse_form(doc: str, text: str) -> RequestForm:
    tracking = _find(TRACKING_RE.pattern, text)
    cpt_block = _find(r"CPT Code\(s\)\s*:(.*?)ICD-10", text, re.S) or ""
    icd_block = _find(r"ICD-10 Diagnosis\s*:(.*?)(?:Place of Service|Facility|$)", text, re.S) or ""
    raw_name = _find(r"Beneficiary Name\s*:\s*(.+?)\s+(?:Date of Birth|DOB)\s*:", text)
    return RequestForm(
        doc=doc,
        case_id=tracking,
        mrn=tracking[-6:] if tracking else None,
        patient_name_raw=raw_name,
        patient_name=display_name(raw_name),
        date_of_birth=parse_date(_find(rf"(?:Date of Birth|DOB)\s*:\s*{DATE}", text)),
        requesting_physician=_find(r"Provider Name\s*:\s*(.+?,\s*(?:MD|DO|M\.D\.|D\.O\.))", text),
        facility=_find(r"(?m)^\s*Facility\s*:\s*(.+)$", text),
        procedure=_find(r"(?m)Procedure/Service\s*:\s*(.+)$", text),
        cpt_codes=list(dict.fromkeys(re.findall(r"\b(\d{5})\s*[-–]", cpt_block))),
        diagnoses=[f"{code} - {desc.strip()}" for code, desc in
                   re.findall(r"\b([A-Z]\d{2}(?:\.[0-9A-Z]{1,4})?)\s*[-–]\s*(.+)", icd_block)],
        requested_date=parse_date(_find(rf"Requested DOS\s*:\s*{DATE}", text)),
        date_submitted=parse_date(_find(rf"Date Submitted\s*:\s*{DATE}", text)),
    )


def find_request_form(pages: list[Page]) -> tuple[RequestForm | None, list[str]]:
    """The document with a tracking number and the most complete request fields. Two different requests is a problem."""
    if len({t for p in pages for t in TRACKING_RE.findall(p.text)}) > 1:  # also within one PDF
        return None, ["More than one request form with different tracking numbers"]
    forms = [parse_form(doc, text) for doc, text in doc_texts(pages).items() if re.search(r"Tracking\s*#\s*:", text)]
    forms = [f for f in forms if f.case_id]
    if not forms:
        return None, ["Request form not found"]
    return min(forms, key=lambda f: len(f.missing())), []
