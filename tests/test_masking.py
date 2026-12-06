"""Masking rules on synthetic text: names and identifiers go, clinical content stays, the leak check agrees."""
import pytest

from prior_auth.decision import QuoteChecker, has_number
from prior_auth.documents import display_name, name_key
from prior_auth.linking import norm_id
from prior_auth.masking import Masker
from prior_auth.models import Page, Quote, RequestForm

FORM = RequestForm(doc="form.pdf", case_id="PA-2024-123456", mrn="123456", patient_name_raw="MCDONALD, JANE Q.",
                   date_of_birth="1950-07-04")


def mask(text: str) -> tuple[str, Masker]:
    masker = Masker(FORM, [Page("a.pdf", 1, text)])
    return masker.mask(text), masker


@pytest.mark.parametrize("text, gone", [
    ("Findings discussed with Dr. Robert Chen today.", ["Robert", "Chen"]),
    ("Dr. J. Chen reviewed the images.", ["Chen"]),
    ("Robert Chen, MD, FCCP", ["Robert", "Chen"]),
    ("Robert Chen M.D.", ["Robert", "Chen"]),
    ("Carla Diaz, DO", ["Carla", "Diaz"]),
    ("JOHN SMITH, RRT", ["JOHN", "SMITH"]),
    ("Electronically Signed By:\nSarah Lee, MD", ["Sarah", "Lee"]),
    ("Electronically Signed By:\nSarah Lee", ["Sarah", "Lee"]),
    ("Signed by: Sarah Lee", ["Sarah", "Lee"]),
    ("Patient Name: McDonald, Jane", ["McDonald", "Jane"]),
    ("Mrs. McDonald returned. Later McDonald was seen.", ["McDonald"]),
    ("DOB: Jul 4, 1950", ["Jul 4, 1950"]),
    ("Date of Birth: 07-04-1950", ["07-04-1950"]),
    ("D.O.B.: 7/4/50", ["7/4/50"]),
    ("Born July 4, 1950.", ["July 4, 1950"]),
    ("MRN #: 123-456", ["123-456"]),
    ("Chart 00123456 and record 123-456.", ["00123456", "123-456"]),
    ("Call 555.123.4567 or 555 123 4567 or (555) 123-4567.", ["555"]),
    ("Fax: 1-800-med-auth", ["1-800-med-auth"]),
    ("Email: jane@example.com", ["jane@example.com"]),
    ("Address:\n12 Elm Street\nCity/State/ZIP: Springfield, IL 62701", ["Elm Street", "Springfield", "62701"]),
    ("Medicare ID: 1AB2-CD3-EF45 and MBI 1AB2CD3EF45", ["1AB2"]),
    ("Member ID #: XYZ12345", ["XYZ12345"]),
    ("Tracking #: PA-2024-123456", ["PA-2024"]),
    ("Seen with Paul Green MD", ["Paul", "Green"]),
    ("GREEN, PAUL, MD", ["GREEN", "PAUL"]),
    ("Note by Sarah Lee RN.", ["Sarah", "Lee"]),
    ("Discussed with Dr. McKay and Dr. O’Neil.", ["McKay", "Neil"]),
    ("CALL DR. GREEN WITH RESULTS", ["GREEN"]),
    ("SSN: 123-45-6789", ["123-45-6789"]),
    ("Account #: 998877A and Subscriber ID: QZ12", ["998877A", "QZ12"]),
    ("Dictated By: Paul Green", ["Paul", "Green"]),
    ("Emergency Contact: Mary Hill (daughter). Mary Hill was informed.", ["Mary", "Hill"]),
    ("Address: 12 Elm Street\nSpringfield, IL 62701", ["Elm", "62701"]),
    ("Born 04-Jul-1950 and July 4 1950", ["04-Jul-1950", "July 4 1950"]),
])
def test_personal_data_is_masked(text, gone):
    masked, masker = mask(text)
    for s in gone:
        assert s not in masked, (s, masked)
    assert masker.leaks(masked) == 0, masked


@pytest.mark.parametrize("text", [
    "Chest X-Ray, PA and lateral views.",
    "Lung-RADS 4B, SUVmax 4.2, CPT 31629, PET-CT positive.",
    "Medical Necessity: tissue diagnosis needed. Reviewed and approved by the tumor board.",
    "Right upper lobe nodule, 18 x 15 mm, on 10/15/2025.",
    "Hold aspirin, DO NOT resume until cleared.",
    "Dr. Smith Lung-RADS 4B noted.",
    "Exam Name: CT Chest without contrast",
    "Hold Eliquis, DO NOT resume until cleared.",
    "Plan to address: smoking cessation and inhaler technique.",
])
def test_clinical_text_survives(text):
    masked, _ = mask(text)
    for token in ["X-Ray", "PA", "Lung-RADS", "4B", "SUVmax", "4.2", "31629", "PET-CT", "Medical", "approved", "Right",
                  "upper", "18 x 15 mm", "10/15/2025", "aspirin", "DO NOT", "CT Chest", "Eliquis", "smoking cessation"]:
        if token in text:
            assert token in masked, (token, masked)


def test_label_role_does_not_mask_the_word_everywhere():
    text = "Reviewed and Released By: Laboratory Medical Director\nMedical Necessity: yes"
    masked, _ = mask(text)
    assert "Medical Necessity" in masked


def test_leak_check_catches_what_masking_missed():
    _, masker = mask("Ordering MD: Alan Brooks, MD")
    assert masker.leaks("Patient: Jane McDonald") > 0
    assert masker.leaks("MRN: 123456") > 0
    assert masker.leaks("DOB: 07/04/1950") > 0
    assert masker.leaks("seen by Alan Brooks") > 0


def test_quote_matching_normalizes_whitespace_and_dashes():
    checker = QuoteChecker.build([Page("D1", 1, "Robotic–assisted   bronchoscopy\nis preferred")], "x.pdf", {"D1": "a.pdf"})
    assert checker.verified(Quote(doc="D1", page=1, text="robotic-assisted bronchoscopy is preferred"))
    assert not checker.verified(Quote(doc="D1", page=1, text="robotic surgery is preferred"))
    assert not checker.verified(Quote(doc="D1", page=2, text="robotic-assisted bronchoscopy is preferred"))


@pytest.mark.parametrize("value, text, found", [
    ("62", "FEV1 62% predicted", True), ("62", "FEV1 162%", False), ("6", "FEV1 62%", False),
    ("4.2", "SUVmax 4.2.", True), ("4.2", "SUVmax 14.25", False),
])
def test_has_number(value, text, found):
    assert has_number(value, text) is found


@pytest.mark.parametrize("value", ["847291", "847-291", "00847291"])
def test_mrn_normalization(value):
    assert norm_id(value) == "847291"


def test_names():
    assert display_name("JOHNSON, MARGARET A.") == "Margaret A. Johnson"
    assert name_key("JOHNSON, MARY ANN") == name_key("Johnson, Mary") == ("JOHNSON", "MARY")
    assert name_key("Margaret A. Johnson") == ("JOHNSON", "MARGARET")


def test_accented_patient_name_in_any_spelling():
    form = RequestForm(doc="form.pdf", case_id="PA-2024-123456", mrn="123456", patient_name_raw="MUNOZ, JOSE",
                       date_of_birth="1950-07-04")
    text = "Patient: MUÑOZ, JOSÉ. Mr. Muñoz is stable. José Muñoz consented."
    masker = Masker(form, [Page("a.pdf", 1, text)])
    masked = masker.mask(text)
    assert "Mu" not in masked and "Jos" not in masked and masker.leaks(masked) == 0, masked
    assert name_key("MUÑOZ, JOSÉ") == name_key("Munoz, Jose")
