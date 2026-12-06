"""The end-to-end review of one case: read, parse, link, screen, mask, one model call, verify, decide."""
from pathlib import Path

from . import config
from .decision import QuoteChecker, decide
from .documents import find_request_form, read_pdfs
from .injection import documents_with_instructions
from .linking import link_documents
from .masking import Masker
from .models import CaseOutput, CaseResult, Page, Patient, Recommendation, Request
from .policy import LUNG_NODULE_BIOPSY, Policy
from .reviewer import ClaudeReviewer, Reviewer, build_prompt


def review_case(paths: list[Path], reviewer: Reviewer | None = None, policy: Policy = LUNG_NODULE_BIOPSY) -> CaseResult:
    pages, gaps = read_pdfs(paths)
    gaps += [f"Unreadable page: {p.doc} page {p.number}" for p in pages if not p.text.strip()]
    form, problems = find_request_form(pages)
    gaps += problems
    if form and form.missing():
        gaps.append("Request form is missing: " + ", ".join(form.missing()))
    elif form and not policy.covers(form):
        gaps.append(f"No review policy covers the requested procedure ({form.procedure}); this reviewer handles: {policy.name}")
    elif form:
        gaps += link_documents(pages, form)
    gaps += [f"{doc} contains text addressed to an AI system" for doc in documents_with_instructions(pages)]

    masked = Masker(form, pages).mask_pages(pages) if form and not form.missing() else None
    if masked and masked.leaks:
        gaps.append("Personal data was still present after masking")

    aliases = {doc: f"D{i}" for i, doc in enumerate(dict.fromkeys(p.doc for p in pages), 1)}  # file names stay local
    prompt_pages = [Page(aliases[p.doc], p.number, p.text) for p in (masked.pages if masked else [])]
    review, error = None, None
    if masked and not gaps:  # any problem so far already means MANUAL_REVIEW, so nothing leaves the machine
        try:
            review = (reviewer or ClaudeReviewer(policy))(build_prompt(prompt_pages))
        except Exception as e:  # the model boundary fails closed: the case goes to a person
            error = f"{type(e).__name__}: {e}"
            gaps.append(f"Automated review failed ({type(e).__name__})")

    checker = QuoteChecker.build(prompt_pages, form.doc if form else None, {v: k for k, v in aliases.items()})
    decision = decide(review, checker, gaps, policy)
    output = CaseOutput(
        case_id=form.case_id if form else None,
        patient=Patient(name=form.patient_name if form else None, date_of_birth=form.date_of_birth if form else None,
                        mrn=form.mrn if form else None),
        request=Request(procedure=form.procedure if form else None, cpt_codes=form.cpt_codes if form else [],
                        requested_date=form.requested_date if form else None),
        clinical_summary=decision.summary,
        recommendation=Recommendation(status=decision.status, reason=decision.reason),
    )
    evidence = {
        "model": config.model(),
        "policy": policy.name,
        "request_form": form.details() if form else None,
        "clinical_facts": review.facts.model_dump(exclude={"sources"}) if review else None,
        "fact_sources": [{"field": s.field, **checker.describe(s.quote)} for s in review.facts.sources] if review else [],
        "fact_checks": decision.fact_checks,
        "criteria": decision.criteria,
        "conflicts": [{"topic": c.topic, "material": c.material, "description": c.description,
                       "quotes": [checker.describe(q) for q in c.quotes]}
                      for c in review.conflicts] if review else [],
        "suspicious_instructions": [checker.describe(q) for q in review.suspicious_instructions] if review else [],
        "manual_review_reasons": decision.gaps,
        "masking": {"placeholders": masked.placeholders, "leaks": masked.leaks} if masked else None,
        "model_called": review is not None or error is not None,
        "error": error,
    }
    return CaseResult(output, evidence)
