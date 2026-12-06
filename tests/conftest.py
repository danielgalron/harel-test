"""Shared fixtures: a synthetic case written as real PDFs, and a fake reviewer. Nothing here needs an API key."""
from pathlib import Path

import pytest

from prior_auth.models import ClinicalFacts, Criteria, Criterion, FactSource, Quote, Review

FORM = [
    "Date Submitted: November 20, 2024",
    "Tracking #: PA-2024-123456",
    "Beneficiary Name: DOE, JANE Q. Date of Birth: 07/04/1950",
    "Medicare ID (MBI): 1AB2-CD3-EF45 Gender: Female",
    "Address: 12 Elm Street City/State/ZIP: Springfield, IL 62701",
    "Phone: (555) 123-4567",
    "Provider Name: Alan Brooks, MD Specialty: Pulmonology",
    "NPI: 1234567890",
    "Contact Person: Ellen Stone, RN Email: ellen@example.com",
    "Procedure/Service: Robotic-Assisted Transbronchial Lung Biopsy",
    "CPT Code(s): 31629 - First code description",
    "31632 - Second code description",
    "77012 - Third code description",
    "ICD-10 Diagnosis: R91.1 - Solitary pulmonary nodule",
    "Place of Service: Outpatient hospital",
    "Facility: General Hospital, Springfield, IL",
    "Facility NPI: 9876543210",
    "Requested DOS: December 1, 2024",
    "Medical Necessity: Tissue diagnosis is needed before treatment planning.",
]
CT = [
    "Patient: DOE, JANE Q. Accession #: CT-2024-555555",
    "DOB: 07/04/1950 Exam Date: 10/01/2024",
    "MRN: 123456",
    "Ordering MD: Alan Brooks, MD Radiologist: Ian Price, MD",
    "FINDINGS: Spiculated 20 x 16 mm nodule in the left lower lobe.",
    "IMPRESSION: Suspicious left lower lobe nodule, Lung-RADS 4B.",
    "Recommendation: Tissue sampling is recommended.",
    "Electronically Signed By:",
    "Ian Price, MD",
    "Findings communicated to Dr. Alan Brooks about Ms. Doe.",
]
NOTES = [
    "Patient: DOE, JANE Q. DOB: 07/04/1950 MRN: 123456",
    "DOS: 11/10/2024 Provider:Alan Brooks, MD",
    "Mrs. Doe is a 74-year-old former smoker with COPD.",
    "PET-CT showed SUVmax 3.9 in the nodule.",
    "Robotic bronchoscopy is preferred given the peripheral location and COPD.",
]
LABS = [
    "Patient: DOE, JANE Q.",
    "DOB: 07/04/1950 Collection Date: 11/08/2024",
    "MRN: 123456",
    "PT 12.1 sec INR 1.0 PTT 30 sec",
    "INTERPRETATION: Coagulation studies within normal limits.",
    "Reviewed and Released By: Laboratory Medical Director",
]
PFT = [
    "Patient: DOE, JANE Q.",
    "DOB: 07/04/1950 (Age: 74)",
    "MRN: 00123456",
    "Technician: Robert Hale, RRT",
    "FEV1 65% predicted, DLCO 60% predicted.",
    "INTERPRETATION: Moderate obstruction, acceptable for bronchoscopy.",
    "Interpreting Physician:",
    "Alan Brooks, MD",
]
DOCS = {"01_form.pdf": [FORM], "02_notes.pdf": [NOTES], "03_ct.pdf": [CT], "04_labs.pdf": [LABS], "05_pft.pdf": [PFT]}
IDENTIFIERS = ["DOE", "Doe", "JANE", "Jane", "Brooks", "Price", "Stone", "Hale", "123456", "07/04/1950", "555", "ellen@",
               "1234567890", "9876543210", "1AB2-CD3-EF45", "12 Elm Street", "PA-2024", "Springfield, IL 62701"]


def make_pdf(path: Path, pages: list[list[str]]) -> Path:
    """Write a minimal text PDF: Helvetica, one line per entry. A page with no lines has no text."""
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", "", "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for lines in pages:
        esc = [line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") for line in lines]
        stream = "BT /F1 10 Tf 14 TL 40 760 Td " + " ".join(f"({line}) Tj T*" for line in esc) + " ET"
        objs.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                    f"/Resources << /Font << /F1 3 0 R >> >> /Contents {len(objs)} 0 R >>")
        kids.append(f"{len(objs)} 0 R")
    objs[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"
    out, offsets = "%PDF-1.4\n", []
    for i, obj in enumerate(objs, 1):
        offsets.append(len(out.encode("latin-1")))
        out += f"{i} 0 obj\n{obj}\nendobj\n"
    xref = len(out.encode("latin-1"))
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n" + "".join(f"{o:010d} 00000 n \n" for o in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    path.write_bytes(out.encode("latin-1"))
    return path


@pytest.fixture
def write_case(tmp_path):
    """write_case(**{"03_ct.pdf": [[...lines...]], "04_labs.pdf": None}) -> sorted PDF paths. None drops a document."""
    def write(**overrides):
        for name, pages in (DOCS | overrides).items():
            if pages is not None:
                make_pdf(tmp_path / name, pages)
        return sorted(tmp_path.glob("*.pdf"))
    return write


def q(doc: str, text: str, page: int = 1) -> Quote:
    return Quote(doc=doc, page=page, text=text)


# Prompt aliases follow file order: D1 form, D2 notes, D3 ct, D4 labs, D5 pft.
def good_review(**changes) -> Review:
    ok = lambda *quotes: Criterion(verdict="SUPPORTED", explanation="Documented.", quotes=list(quotes))
    facts = ClinicalFacts(
        finding="Suspicious left lower lobe pulmonary nodule", nodule_location="Left lower lobe",
        nodule_size="20 x 16 mm", nodule_characteristics="Spiculated", lung_rads="4B", pet_ct_result="Avid",
        suv_max=3.9, malignancy_risk="High", fev1_percent=65, dlco_percent=60, lab_status="Normal",
        coagulation_status="Normal", procedure_rationale="Peripheral lesion and COPD.",
        sources=[
            FactSource(field="finding", quote=q("D3", "Suspicious left lower lobe nodule")),
            FactSource(field="nodule_size", quote=q("D3", "Spiculated 20 x 16 mm nodule")),
            FactSource(field="lung_rads", quote=q("D3", "nodule, Lung-RADS 4B")),
            FactSource(field="suv_max", quote=q("D2", "PET-CT showed SUVmax 3.9")),
            FactSource(field="fev1_percent", quote=q("D5", "FEV1 65% predicted")),
            FactSource(field="dlco_percent", quote=q("D5", "DLCO 60% predicted")),
            FactSource(field="coagulation_status", quote=q("D4", "Coagulation studies within normal limits")),
        ])
    criteria = Criteria(
        suspicious_nodule=ok(q("D3", "Suspicious left lower lobe nodule, Lung-RADS 4B")),
        tissue_sampling_recommended=ok(q("D3", "Tissue sampling is recommended")),
        procedure_fits=ok(q("D2", "Robotic bronchoscopy is preferred given the peripheral location")),
        no_clear_barrier=ok(q("D5", "Moderate obstruction, acceptable for bronchoscopy")),
    )
    base = Review(facts=facts, criteria=criteria, conflicts=[], suspicious_instructions=[],
                  reason="The documents support tissue sampling.")
    return base.model_copy(update=changes)


class FakeReviewer:
    """Returns a fixed Review (or raises) and records the prompt it was given."""

    def __init__(self, result=None):
        self.result = good_review() if result is None else result
        self.prompt = None

    def __call__(self, prompt):
        self.prompt = prompt
        if isinstance(self.result, Exception):
            raise self.result
        return self.result
