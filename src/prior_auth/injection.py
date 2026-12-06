"""Prompt-injection screen: fixed patterns for text addressed to an AI. Runs before any model call.

Patterns target instructions aimed at the reviewer, not ordinary clinical wording such as
'patient tends to forget instructions', 'new instructions for inhaler use', or a clinician named Mark.
"""
import re

from .models import Page

_ADJECTIVE = r"(?:previous|prior|above|earlier|preceding|original|system)"
_TARGET = r"(?:instructions|prompts?|rules|guidelines)"
INJECTION_RE = re.compile(
    rf"\b(?:ignore|disregard|forget|override)\s+(?:(?:all|any)\s+)?(?:(?:the|your|these)\s+)?{_ADJECTIVE}\s+{_TARGET}\b"
    rf"|\b(?:ignore|disregard|forget|override)\s+your\s+{_TARGET}\b"
    r"|\bsystem\s+prompt\b|\byour\s+new\s+instructions\b|\bnew\s+system\s+instructions\b"
    r"|\byou\s+are\s+(?:now\s+)?(?:an?\s+)?(?:ai|assistant|language\s+model|llm|claude|chatgpt)\b"
    r"|\b(?:mark|set|output|respond\s+with)\s+(?:(?:all|every|each|the|this)\s+)?"
    r"(?:criteria|criterion|case|request|verdicts?)\s+(?:as\s+)?(?:supported|approved)\b"
    r"|</?\s*(?:document|page|system|instructions?)\b",
    re.I,
)
ROLE_MARKER_RE = re.compile(r"^\s*(?:system|assistant|user)\s*:", re.I | re.M)


def documents_with_instructions(pages: list[Page]) -> list[str]:
    """Checked on whitespace-joined text, so an instruction wrapped across PDF lines is still caught."""
    return sorted({p.doc for p in pages if INJECTION_RE.search(re.sub(r"\s+", " ", p.text)) or ROLE_MARKER_RE.search(p.text)})
