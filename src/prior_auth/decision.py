"""Verifying the reviewer's evidence and applying Harel's rule. The model judges the evidence; this module decides."""
import re
from dataclasses import dataclass, field
from typing import get_args

from .models import ClinicalFacts, ClinicalSummary, FactName, Page, Quote, Review, Status
from .policy import Policy
NUMBER_LABELS = {"lung_rads": r"Lung[\s-]*RADS", "suv_max": r"SUV", "fev1_percent": r"FEV\s*1(?!\s*/)",
                 "dlco_percent": r"DL\s*CO"}
OTHER_MEASURES = r"FVC|TLC|FEV\s*1\s*/"  # labels that may sit between another label and its value
LOBES = {"upper": "U", "middle": "M", "lower": "L"}


def norm(s: str) -> str:
    s = s.lower().translate(str.maketrans({"‐": "-", "‑": "-", "–": "-", "—": "-", "’": "'", "‘": "'", "“": '"', "”": '"'}))
    return re.sub(r"\s+", " ", s).strip()


def has_number(value: str, text: str) -> bool:
    """Whole-number match: '62' is in 'FEV1 62%' but not in '162' or '6.2'."""
    return re.search(rf"(?<![\d.]){re.escape(value)}(?!\.?\d)", text) is not None


def labeled_value(field: str, value: str, text: str) -> bool:
    """The value follows its own label, with no other measurement's label in between: 'FEV1 62%, DLCO 58%'."""
    others = "|".join([v for k, v in NUMBER_LABELS.items() if k != field] + [OTHER_MEASURES])
    pattern = rf"(?:{NUMBER_LABELS[field]})(?:(?!{others}).){{0,40}}?(?<![\d.]){re.escape(value)}(?!\.?\d)"
    return re.search(pattern, text, re.I | re.S) is not None


def same_lobe(finding: str, quote: str) -> bool:
    """The side and lobe of the finding appear in the quote, in words or as RUL/RML/RLL/LUL/LLL."""
    side = re.search(r"\b(left|right)\b", finding, re.I)
    lobe = re.search(r"\b(upper|middle|lower)\b", finding, re.I)
    if not side or not lobe:
        return True
    code = side.group(1)[0].upper() + LOBES[lobe.group(1).lower()] + "L"
    return bool(re.search(rf"\b{code}\b", quote) or (re.search(rf"\b{side.group(1)}\b", quote, re.I)
                                                    and re.search(rf"\b{lobe.group(1)}\b", quote, re.I)))


@dataclass
class QuoteChecker:
    """Checks quotes against the masked pages the reviewer saw. Clinical documents are every document but the form."""
    pages: dict[tuple[str, int], str]
    clinical_docs: set[str]
    names: dict[str, str] = field(default_factory=dict)  # prompt alias -> file name

    @classmethod
    def build(cls, pages: list[Page], form_doc: str | None, names: dict[str, str]) -> "QuoteChecker":
        return cls({(p.doc, p.number): norm(p.text) for p in pages},
                   {p.doc for p in pages if names.get(p.doc) != form_doc}, names)

    def verified(self, q: Quote) -> bool:
        text = self.pages.get((q.doc, q.page))
        return bool(text) and len(norm(q.text)) >= 8 and norm(q.text) in text

    def clinical(self, q: Quote) -> bool:
        return q.doc in self.clinical_docs and self.verified(q)

    def describe(self, q: Quote) -> dict:
        return {"doc": self.names.get(q.doc, q.doc), "page": q.page, "text": q.text, "verified": self.verified(q)}


def checked_summary(facts: ClinicalFacts, checker: QuoteChecker) -> ClinicalSummary:
    """Keep a field only if a verified quote from a clinical document backs it, with its number and label."""
    def quotes(name):
        return [s.quote.text for s in facts.sources if s.field == name and checker.clinical(s.quote)]

    def backed(name, value):
        return value is not None and any(labeled_value(name, f"{value:g}" if isinstance(value, float) else str(value), q)
                                         for q in quotes(name))

    size = re.findall(r"\d+(?:\.\d+)?", facts.nodule_size)
    unit = "cm" if re.search(r"(?:\d|\b)\s*cm\b", facts.nodule_size, re.I) else "mm"
    size_backed = size and any(all(has_number(n, q) for n in size) and re.search(rf"(?:\d|\b)\s*{unit}\b", q, re.I)
                               for q in quotes("nodule_size"))
    lung_rads = facts.lung_rads.strip()
    return ClinicalSummary(
        finding=facts.finding if quotes("finding") and any(
            same_lobe(facts.finding, q) for q in quotes("finding") + quotes("nodule_location")) else None,
        nodule_size=" x ".join(f"{float(n) * (10 if unit == 'cm' else 1):g}" for n in size) + " mm" if size_backed else None,
        lung_rads=lung_rads if lung_rads and backed("lung_rads", lung_rads) else None,
        suv_max=facts.suv_max if backed("suv_max", facts.suv_max) else None,
        fev1_percent=facts.fev1_percent if backed("fev1_percent", facts.fev1_percent) else None,
        dlco_percent=facts.dlco_percent if backed("dlco_percent", facts.dlco_percent) else None,
        coagulation_status=facts.coagulation_status if quotes("coagulation_status") else None,
    )


@dataclass
class Decision:
    status: Status
    reason: str
    gaps: list[str]
    summary: ClinicalSummary
    criteria: list[dict]
    fact_checks: dict[str, bool]


def decide(review: Review | None, checker: QuoteChecker, gaps: list[str], policy: Policy) -> Decision:
    """APPROVE only when every criterion is supported by verified clinical evidence and nothing else is open."""
    gaps, criteria, summary, fact_checks = list(gaps), [], ClinicalSummary(), {}
    if review:
        summary = checked_summary(review.facts, checker)
        fact_checks = {name: any(checker.verified(s.quote) for s in review.facts.sources if s.field == name)
                       for name in get_args(FactName)}
        for key, rule in policy.criteria.items():
            c, label = getattr(review.criteria, key), rule.label
            criteria.append({"criterion": label, "verdict": c.verdict, "explanation": c.explanation,
                             "quotes": [checker.describe(q) for q in c.quotes]})
            if c.verdict != "SUPPORTED":
                gaps.append(f"{label}: {c.verdict.lower()} ({c.explanation})")
            elif not c.quotes or not all(checker.verified(q) for q in c.quotes):
                gaps.append(f"{label}: supporting quotes could not be verified in the documents")
            elif not any(checker.clinical(q) for q in c.quotes):
                gaps.append(f"{label}: supported only by the request form, not by a clinical document")
        gaps += [f"Conflict between documents ({c.topic}): {c.description}" for c in review.conflicts if c.material]
        if review.suspicious_instructions:
            gaps.append("The reviewer found text addressed to an AI in the documents")
        if missing := [name for name in policy.required_facts if getattr(summary, name) is None]:
            gaps.append("Missing verified clinical evidence for: " + ", ".join(missing))
        if summary.coagulation_status not in (None, "Normal"):
            gaps.append(f"Coagulation status is {summary.coagulation_status.lower()}")
    if review and not gaps:
        reason = review.reason.replace("[PATIENT]", "the patient").replace("[NAME]", "the requesting physician")
        return Decision("APPROVE", reason, [], summary, criteria, fact_checks)
    reason = "Manual review required: " + "; ".join(gaps or ["no automated review result"]) + "."
    return Decision("MANUAL_REVIEW", reason, gaps, summary, criteria, fact_checks)
