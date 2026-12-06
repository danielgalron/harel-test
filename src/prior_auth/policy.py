"""What a reviewable procedure requires. Everything procedure-specific lives here, so a request outside it is caught early.

Adding a procedure means adding a Policy (and, if its clinical facts differ, a matching ClinicalFacts schema).
"""
import re
from dataclasses import dataclass

from .models import Criteria, RequestForm


@dataclass(frozen=True)
class Criterion:
    label: str
    evidence: str  # what the documents must show; goes into the reviewer's instructions


@dataclass(frozen=True)
class Policy:
    name: str
    procedure_pattern: str  # the requested procedure must match this, case-insensitive
    criteria: dict[str, Criterion]  # keyed like the reviewer's Criteria schema
    required_facts: tuple[str, ...]  # clinical summary fields that must be verified before APPROVE
    finding_format: str

    def __post_init__(self):
        assert set(self.criteria) == set(Criteria.model_fields), "policy criteria must match the reviewer schema"

    def covers(self, form: RequestForm) -> bool:
        return bool(form.procedure and re.search(self.procedure_pattern, form.procedure, re.I))


LUNG_NODULE_BIOPSY = Policy(
    name="Bronchoscopic biopsy of a pulmonary nodule",
    # A bronchoscopic approach and a biopsy, and none of the other routes or bronchoscopic treatments.
    procedure_pattern=r"^(?=.*\b(?:transbronchial|bronchoscop\w*|navigational|robotic)\b)(?=.*\bbiops\w*)"
                      r"(?!.*\b(?:percutaneous|ct-guided|transthoracic|open|thoracotomy|vats|thoracoscop\w*|wedge"
                      r"|volume\s+reduction|valves?|thermoplasty)\b)",
    criteria={
        "suspicious_nodule": Criterion(
            "Suspicious nodule needs further investigation",
            "the imaging report or a clinical note documents a suspicious finding and the need to investigate it"),
        "tissue_sampling_recommended": Criterion(
            "Tissue sampling is recommended",
            "a clinician explicitly recommends obtaining a tissue sample"),
        "procedure_fits": Criterion(
            "Requested procedure fits the case",
            "the records explain why the requested procedure suits the findings and the patient's condition"),
        "no_clear_barrier": Criterion(
            "Pre-procedure findings show no clear barrier",
            "the pre-procedure findings (lung function, labs, coagulation) and documented assessments show no "
            "contraindication"),
    },
    required_facts=("finding", "nodule_size", "lung_rads", "fev1_percent", "dlco_percent", "coagulation_status"),
    finding_format='"<Suspicious or Indeterminate> <location> pulmonary nodule", for example '
                   '"Suspicious left lower lobe pulmonary nodule"',
)
