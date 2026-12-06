# Harel Medical Prior Authorization Exercise

## Run it

Requires Python 3.11+ and [uv](https://docs.astral.sh/uv/).

```bash
uv sync
cp .env.example .env            # then set ANTHROPIC_API_KEY (or paste the key in the Streamlit sidebar)
cp /path/to/case/*.pdf cases/   # gitignored

uv run prior-auth cases/        # prints the JSON and writes output/<case_id>.json and .evidence.json
uv run prior-auth-ui            # Streamlit page over the same pipeline
uv run pytest -q                # offline tests; the real-case end-to-end runs need cases/ and a key
```

`CLAUDE_MODEL` overrides the reviewer model (default `claude-sonnet-5-5`). `python -m prior_auth cases/` also works.

## Output for the supplied case

[`output/PA-2025-847291.json`](output/PA-2025-847291.json) is the required output. [`output/PA-2025-847291.evidence.json`](output/PA-2025-847291.evidence.json) holds everything behind it: the other extracted fields (requesting physician, facility, diagnoses, nodule characteristics, malignancy risk, PET-CT result, lab status, reason for the procedure), each criterion’s verdict with its verified quotes, conflicts, and masking counts.

## How the recommendation is made

The model judges the evidence; plain Python decides. Every step before the model call is deterministic.

1. **Read.** `pypdf` extracts text per page. Corrupt, encrypted, empty, and duplicate files are handled.
2. **Parse the request form.** Tracking number, patient, date of birth, physician, facility, procedure, CPT codes, diagnoses, and requested date come from the form’s labels. The MRN is the tracking number’s last six digits.
3. **Check scope.** The requested procedure must be one the review policy covers (here, bronchoscopic lung-nodule biopsy).
4. **Link the documents by MRN.** Every document must carry the form’s MRN (separators and leading zeros ignored). Patient name and date of birth must agree wherever labeled.
5. **Screen for prompt injection.** Text addressed to an AI (“ignore previous instructions”, fake document tags, role markers) stops the case.
6. **Mask personal data with fixed rules.** Names (from the form, titles such as `Dr.`, credentials such as `, MD`, and name and signature labels), dates of birth in any common format, MRNs, IDs, phones, emails, and addresses become placeholders. File names become `D1…Dn`. An independent leak check blocks the model call if anything is left.
7. **One Claude call**, only if steps 1–6 found nothing. A Pydantic structured-output schema returns the clinical facts and a verdict for each of Harel’s four criteria (`SUPPORTED`, `CONTRADICTED`, `INSUFFICIENT`) with exact quotes, conflicts classified by topic, and any instruction-like text it noticed.
8. **Verify.** Every quote must appear on its cited page. A number must appear as a whole number next to its label (`FEV1 62%`, not `162`).
9. **Decide.** `APPROVE` only when all four criteria are supported by verified quotes from clinical documents (the request form alone cannot approve itself), the required values (finding, nodule size, Lung-RADS, FEV1, DLCO, coagulation) are verified, coagulation is normal, and there is no material conflict. Anything else is `MANUAL_REVIEW` with the exact reasons.

See [DESIGN.md](DESIGN.md) for the full design.

## Edge cases

| Situation | Result |
|---|---|
| Criterion not documented or contradicted | `MANUAL_REVIEW`, naming the criterion |
| Only the request form, or a criterion backed only by the form | `MANUAL_REVIEW`: the requester cannot approve their own request |
| Required value missing or unverifiable (e.g. DLCO) | `MANUAL_REVIEW`, naming the value |
| Abnormal coagulation | `MANUAL_REVIEW` |
| Document from another patient (MRN, name, or DOB mismatch) | `MANUAL_REVIEW`; nothing is sent to the model |
| Unknown extra PDF without the patient’s MRN | `MANUAL_REVIEW`: it cannot be linked |
| Corrupt, encrypted, empty, or scanned (no text) PDF | `MANUAL_REVIEW`, naming the file or page |
| No request form, two different request forms, or missing form fields | `MANUAL_REVIEW` |
| A procedure outside the policy (knee arthroplasty, CT-guided percutaneous or open lung biopsy, bronchoscopic valves or thermoplasty) | `MANUAL_REVIEW` before any model call |
| A second request form, even inside the same PDF | `MANUAL_REVIEW` |
| A summary value the quotes do not back (wrong lobe, swapped FEV1/DLCO, cm read as mm) | That value is `null`, so `MANUAL_REVIEW` |
| Prompt injection in a document | `MANUAL_REVIEW` before any model call; the model also reports anything it notices |
| Model error, refusal, timeout, or invalid output | `MANUAL_REVIEW` |
| Non-material discrepancy (e.g. history narrative) | Recorded in the evidence; does not block |

## Project layout

```
src/prior_auth/
  models.py         dataclasses (Page, RequestForm, CaseResult) and Pydantic schemas (reviewer contract, output JSON)
  documents.py      PDF reading and request-form parsing
  linking.py        linking documents by MRN, name, and date of birth
  injection.py      prompt-injection screen
  masking.py        Masker: rule-based de-identification and an independent leak check
  policy.py         Policy: everything procedure-specific (criteria, required values, scope)
  reviewer.py       ClaudeReviewer: the single structured-output call
  decision.py       QuoteChecker and the approval rule
  pipeline.py       review_case(): the end-to-end flow
  cli.py            prior-auth and prior-auth-ui commands
  streamlit_app.py  the web page
tests/              pipeline, masking, Streamlit, and real-case acceptance tests
```

## How this was built

I built this with **Claude Code** as a pair programmer, and used it to keep the confidential PDFs away from AI:

- **Design first.** Claude Code reviewed the design from a hiring reviewer’s point of view before any code was written. That review removed Docling, OCR, and LangGraph as unneeded and added the MRN linking and masking requirements.
- **Privacy-preserving development.** Claude Code never read the case PDFs. It wrote probes that printed only label names, value *shapes* (letters as `a`, digits as `9`), counts, and true/false checks against the brief’s published values. While debugging it saw only short masked clinical snippets, such as an FEV1 quote. The parser and masker were built from those shapes.
- **Dynamic workflows for adversarial review.** Claude Code workflows ran reviewer agents in parallel, each with a fresh context and one focus (privacy leaks, fail-open paths, SDK usage, brief compliance, prompt injection, UI). Each finding went to an independent agent told to refute it with a synthetic reproduction, under the same rule never to open the case files. Two rounds used 83 agents: 76 claims, 66 confirmed, 10 refuted. Every confirmed issue was fixed with a regression test.
- **Edge cases from questions.** Probes on the real pipeline (only the form uploaded, a corrupt PDF, a file named after the patient, instruction text in a document) drove the evidence rules, the scope policy, and the injection screen.
- **Live validation.** The acceptance test runs the real CLI end to end against the supplied case and compares every field and type to the brief. It was rerun after every change; when a stricter check rejected the correct case (for example a location check that ignored the location quote), the check was fixed, not loosened.

## Known limitations and what I would improve with more time

- **Local model for de-identification.** The masking is rule-based and tuned to these document layouts; a bare name with no title, label, or credential could be missed. A local model (for example a clinical NER model or a small LLM served on Harel’s own infrastructure) could replace most of the regex: it would read the raw documents without anything leaving the network, and the rule-based leak check would stay as an independent safety net. The same local model could run the whole review where policy forbids external APIs.
- **One procedure.** Everything lung-specific lives in `policy.py`. A new procedure needs a new `Policy` and, if its clinical facts differ, a matching facts schema. Today any other procedure goes to `MANUAL_REVIEW`.
- **One form layout.** The request-form parser targets this payer’s labels; another form layout goes to `MANUAL_REVIEW` until its labels are added.
- **No OCR.** All supplied pages have a text layer. A scanned page is marked unreadable. Hidden text in a PDF (for example white text) is read but not detected as hidden.
- **A panel of reviewers instead of one call.** Several reviewer calls could run in parallel, each with a fresh context and a different prompt or model, and the Python rule would act as the validator: `APPROVE` only when they agree, and `MANUAL_REVIEW` showing the disagreement otherwise. Complex cases are exactly where independent reviewers differ, so disagreement is a useful signal. This trades cost and latency for robustness; this project’s own code review used the same pattern through Claude Code workflows.
- **Run-to-run variation.** The model’s quotes vary between runs, and strict verification occasionally sends a correct case to `MANUAL_REVIEW` rather than approving on weaker evidence. A larger set of synthetic and historical cases would measure this properly.
- **No retries or fallback model.** A failed call is a `MANUAL_REVIEW`, which is the safe default.
- **Human in the loop.** `MANUAL_REVIEW` ends the run today. It could become a reviewer queue that resumes the case after a decision, where LangGraph’s interrupts and checkpoints would fit.

## Package the submission

```bash
zip -r harel-prior-auth-submission.zip README.md DESIGN.md pyproject.toml uv.lock .env.example src tests output \
  -x '*/__pycache__/*' '*.DS_Store'
```

The zip holds the source, run instructions, the full output for the case, the explanation, and the limitations. It never includes `cases/` or `.env`.
