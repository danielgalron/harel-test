"""Data shapes: domain dataclasses, the reviewer's structured-output contract, and the required output JSON."""
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import ClassVar, Literal

from pydantic import BaseModel


# ---------------------------------------------------------------- domain

@dataclass(frozen=True)
class Page:
    doc: str
    number: int
    text: str


@dataclass
class RequestForm:
    doc: str
    case_id: str | None = None
    mrn: str | None = None  # the tracking number's last six digits
    patient_name_raw: str | None = None  # as printed, e.g. 'JOHNSON, MARGARET A.'; never leaves the machine
    patient_name: str | None = None  # display form, e.g. 'Margaret A. Johnson'
    date_of_birth: str | None = None
    requesting_physician: str | None = None
    facility: str | None = None
    procedure: str | None = None
    cpt_codes: list[str] = field(default_factory=list)
    diagnoses: list[str] = field(default_factory=list)
    requested_date: str | None = None
    date_submitted: str | None = None

    REQUIRED: ClassVar[tuple[str, ...]] = ("case_id", "patient_name", "date_of_birth", "procedure", "cpt_codes",
                                           "requested_date")

    def missing(self) -> list[str]:
        return [name for name in self.REQUIRED if not getattr(self, name)]

    def details(self) -> dict:
        """Everything the evidence file shows about the request."""
        return {k: v for k, v in vars(self).items() if k != "patient_name_raw"}


# ---------------------------------------------------------------- reviewer contract (Claude structured output)

class Quote(BaseModel):
    doc: str
    page: int
    text: str


FactName = Literal["finding", "nodule_location", "nodule_size", "nodule_characteristics", "lung_rads", "pet_ct_result",
                   "suv_max", "malignancy_risk", "fev1_percent", "dlco_percent", "lab_status", "coagulation_status",
                   "procedure_rationale"]


class FactSource(BaseModel):
    field: FactName
    quote: Quote


class ClinicalFacts(BaseModel):
    finding: str
    nodule_location: str
    nodule_size: str
    nodule_characteristics: str
    lung_rads: str
    pet_ct_result: str
    suv_max: float | None
    malignancy_risk: str
    fev1_percent: int | None
    dlco_percent: int | None
    lab_status: str
    coagulation_status: Literal["Normal", "Abnormal", "Not documented"]
    procedure_rationale: str
    sources: list[FactSource]


class Criterion(BaseModel):
    verdict: Literal["SUPPORTED", "CONTRADICTED", "INSUFFICIENT"]
    explanation: str
    quotes: list[Quote]


class Criteria(BaseModel):
    suspicious_nodule: Criterion
    tissue_sampling_recommended: Criterion
    procedure_fits: Criterion
    no_clear_barrier: Criterion


ConflictTopic = Literal["patient_identity", "lesion", "procedure", "pre_procedure_results", "other"]
MATERIAL_TOPICS = ("patient_identity", "lesion", "procedure", "pre_procedure_results")


class Conflict(BaseModel):
    topic: ConflictTopic
    description: str
    quotes: list[Quote]

    @property
    def material(self) -> bool:
        return self.topic in MATERIAL_TOPICS


class Review(BaseModel):
    facts: ClinicalFacts
    criteria: Criteria
    conflicts: list[Conflict]
    suspicious_instructions: list[Quote]
    reason: str


# ---------------------------------------------------------------- required output (the brief's JSON)

Status = Literal["APPROVE", "MANUAL_REVIEW"]


class Patient(BaseModel):
    name: str | None
    date_of_birth: str | None
    mrn: str | None


class Request(BaseModel):
    procedure: str | None
    cpt_codes: list[str]
    requested_date: str | None


class ClinicalSummary(BaseModel):
    finding: str | None = None
    nodule_size: str | None = None
    lung_rads: str | None = None
    suv_max: float | None = None
    fev1_percent: int | None = None
    dlco_percent: int | None = None
    coagulation_status: str | None = None


class Recommendation(BaseModel):
    status: Status
    reason: str


class CaseOutput(BaseModel):
    case_id: str | None
    patient: Patient
    request: Request
    clinical_summary: ClinicalSummary
    recommendation: Recommendation


@dataclass
class CaseResult:
    output: CaseOutput  # the brief's JSON
    evidence: dict  # everything behind it: extra fields, verdicts, verified quotes, reasons

    def output_json(self) -> str:
        return json.dumps(self.output.model_dump(), indent=2) + "\n"

    def save(self, folder: Path) -> Path:
        """Write <case_id>.json and <case_id>.evidence.json; return the first."""
        folder.mkdir(parents=True, exist_ok=True)
        name = self.output.case_id or "unknown-case"
        (folder / f"{name}.evidence.json").write_text(json.dumps(self.evidence, indent=2) + "\n")
        path = folder / f"{name}.json"
        path.write_text(self.output_json())
        return path
