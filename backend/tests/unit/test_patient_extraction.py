from unittest.mock import patch

import pytest

from app.services.patient_extraction import (
    PatientExtraction,
    extract_patient,
    guard_allergies,
    guard_medical_history,
    guard_medications,
    validate_patient_extraction,
)


# ==================================================
# ALLERGY GUARDRAIL TESTS
# ==================================================

@pytest.mark.parametrize(
    "statement, extracted, expected",
    [
        (
            "I do not know whether I have any allergies.",
            [],
            None,
        ),
        (
            "I am not sure about my allergies.",
            [],
            None,
        ),
        (
            "I have knee pain for five days.",
            [],
            None,
        ),
        (
            "I have knee pain. I have no known allergies.",
            [],
            [],
        ),
        (
            "I am allergic to penicillin.",
            ["penicillin"],
            ["penicillin"],
        ),
        (
            "I have stomach pain.",
            None,
            None,
        ),
        (
            "I have no known allergies. "
            "I am not sure about penicillin allergies.",
            [],
            None,
        ),
        (
            "I have no known allergies?",
            [],
            None,
        ),
        (
            "I have no known allergies.",
            None,
            [],
        ),
    ],
)
def test_allergy_guardrail(
    statement,
    extracted,
    expected,
):

    result = guard_allergies(
        patient_statement=statement,
        extracted_allergies=extracted,
    )

    assert result == expected


# ==================================================
# MEDICAL HISTORY GUARDRAIL TESTS
# ==================================================

@pytest.mark.parametrize(
    "statement, extracted, expected",
    [
        (
            "I have knee pain for 5 days.",
            [],
            None,
        ),
        (
            "I have no known medical conditions.",
            [],
            [],
        ),
        (
            "I do not know my medical history.",
            [],
            None,
        ),
        (
            "I have no known medical conditions. "
            "I have diabetes.",
            [],
            None,
        ),
        (
            "I have diabetes and hypertension.",
            ["diabetes", "hypertension"],
            ["diabetes", "hypertension"],
        ),
    ],
)
def test_medical_history_guardrail(
    statement,
    extracted,
    expected,
):

    result = guard_medical_history(
        patient_statement=statement,
        extracted_history=extracted,
    )

    assert result == expected


# ==================================================
# MEDICATION GUARDRAIL TESTS
# ==================================================

@pytest.mark.parametrize(
    "statement, extracted, expected",
    [
        (
            "I have neck pain for 7 days.",
            [],
            None,
        ),
        (
            "I do not take any medications.",
            [],
            [],
        ),
        (
            "I do not know which medications I take.",
            [],
            None,
        ),
        (
            "I do not take any medications. "
            "I take metformin.",
            [],
            None,
        ),
        (
            "I take metformin.",
            ["metformin"],
            ["metformin"],
        ),
    ],
)
def test_medication_guardrail(
    statement,
    extracted,
    expected,
):

    result = guard_medications(
        patient_statement=statement,
        extracted_medications=extracted,
    )

    assert result == expected


# ==================================================
# CROSS-FIELD CONTAMINATION REGRESSION TEST
# ==================================================

def test_no_known_allergies_does_not_imply_other_fields():

    raw_extraction = PatientExtraction(
        name="Suresh",
        age=42,
        complaint="neck pain",
        symptom_duration="7 days",
        medical_history=[],
        medications=[],
        allergies=[],
    )

    result = validate_patient_extraction(
        patient_statement=(
            "My name is Suresh. I am 42 years old. "
            "I have neck pain for 7 days. "
            "I have no known allergies."
        ),
        extraction=raw_extraction,
    )

    assert result.name == "Suresh"
    assert result.age == 42
    assert result.complaint == "neck pain"
    assert result.symptom_duration == "7 days"

    assert result.medical_history is None
    assert result.medications is None
    assert result.allergies == []

    # Original extraction must remain unchanged.

    assert raw_extraction.medical_history == []
    assert raw_extraction.medications == []


# ==================================================
# EXTRACTION SERVICE REGRESSION TEST
# ==================================================

def test_extraction_service_applies_guardrails():

    raw_extraction = PatientExtraction(
        name="Suresh",
        age=42,
        complaint="neck pain",
        symptom_duration="7 days",
        medical_history=[],
        medications=[],
        allergies=[],
    )

    statement = (
        "My name is Suresh. I am 42 years old. "
        "I have neck pain for 7 days. "
        "I have no known allergies."
    )

    with patch(
        "app.services.patient_extraction."
        "llm_service.generate_structured",
        return_value=raw_extraction,
    ) as mock_generate:

        result = extract_patient(statement)

        mock_generate.assert_called_once()

    assert result.medical_history is None
    assert result.medications is None
    assert result.allergies == []


# ==================================================
# EMPTY INPUT VALIDATION
# ==================================================

def test_empty_patient_statement():

    with pytest.raises(
        ValueError,
        match="Patient statement cannot be empty",
    ):

        extract_patient("   ")