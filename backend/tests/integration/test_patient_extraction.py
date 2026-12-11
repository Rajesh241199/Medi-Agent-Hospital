from time import perf_counter

import pytest

from app.services.llm_service import llm_service

from app.services.patient_extraction import (
    PatientExtraction,
    extract_patient,
)


# ==================================================
# LIVE MODEL AVAILABILITY
# ==================================================

@pytest.fixture(scope="module", autouse=True)
def verify_local_model():

    assert llm_service.health_check(), (
        "The configured local Ollama model "
        "is unavailable."
    )


# ==================================================
# EXTRACTION TEST HELPER
# ==================================================

def run_extraction(
    patient_statement: str,
) -> PatientExtraction:

    start = perf_counter()

    result = extract_patient(patient_statement)

    elapsed = perf_counter() - start

    print("\nExtracted patient information:")

    print(result.model_dump_json(indent=2))

    print(f"\nExecution time: {elapsed:.2f} seconds")

    return result


# ==================================================
# NORMALIZATION HELPERS
# ==================================================

def normalize(value: str) -> str:

    return " ".join(
        value.lower().strip().split()
    )


def normalize_list(
    values: list[str] | None,
) -> set[str] | None:

    if values is None:
        return None

    return {
        normalize(value)
        for value in values
    }


# ==================================================
# TEST 1 - COMPLETE PATIENT INFORMATION
# ==================================================

def test_complete_patient_information():

    result = run_extraction(
        "My name is Arun. I am 45 years old. "
        "I have knee pain for the past 5 days. "
        "I have diabetes and take metformin. "
        "I am allergic to penicillin."
    )

    assert result.name == "Arun"

    assert result.age == 45

    assert result.complaint is not None

    assert normalize(result.complaint) == "knee pain"

    assert result.symptom_duration is not None

    assert normalize(result.symptom_duration) == "5 days"

    assert normalize_list(
        result.medical_history
    ) == {"diabetes"}

    assert normalize_list(
        result.medications
    ) == {"metformin"}

    assert normalize_list(
        result.allergies
    ) == {"penicillin"}


# ==================================================
# TEST 2 - MISSING PATIENT INFORMATION
# ==================================================

def test_missing_patient_information():

    result = run_extraction(
        "My name is Ravi. I am 38 years old. "
        "I have back pain."
    )

    assert result.name == "Ravi"

    assert result.age == 38

    assert result.complaint is not None

    assert normalize(result.complaint) == "back pain"

    assert result.symptom_duration is None

    assert result.medical_history is None

    assert result.medications is None

    assert result.allergies is None


# ==================================================
# TEST 3 - EXPLICIT NO KNOWN ALLERGIES
# ==================================================

def test_no_known_allergies():

    result = run_extraction(
        "My name is Suresh. I am 42 years old. "
        "I have neck pain for 7 days. "
        "I have no known allergies."
    )

    assert result.name == "Suresh"

    assert result.age == 42

    assert result.symptom_duration is not None

    assert normalize(result.symptom_duration) == "7 days"

    assert result.allergies == []

    assert result.medical_history is None

    assert result.medications is None


# ==================================================
# TEST 4 - MULTIPLE MEDICAL CONDITIONS
# ==================================================

def test_multiple_medical_conditions():

    result = run_extraction(
        "My name is Lakshmi. I am 58 years old. "
        "I have fatigue for 2 weeks. "
        "I have diabetes and hypertension. "
        "I take metformin and amlodipine. "
        "I am allergic to penicillin and latex."
    )

    assert result.name == "Lakshmi"

    assert result.age == 58

    assert result.symptom_duration is not None

    assert normalize(result.symptom_duration) == "2 weeks"

    assert normalize_list(
        result.medical_history
    ) == {
        "diabetes",
        "hypertension",
    }

    assert normalize_list(
        result.medications
    ) == {
        "metformin",
        "amlodipine",
    }

    assert normalize_list(
        result.allergies
    ) == {
        "penicillin",
        "latex",
    }


# ==================================================
# TEST 5 - UNKNOWN ALLERGY STATUS
# ==================================================

def test_unknown_allergy_status():

    result = run_extraction(
        "My name is Karthik. I am 35 years old. "
        "I have stomach pain for 2 days. "
        "I do not know whether I have any allergies."
    )

    assert result.name == "Karthik"

    assert result.age == 35

    assert result.symptom_duration is not None

    assert normalize(result.symptom_duration) == "2 days"

    assert result.allergies is None

    assert result.medical_history is None

    assert result.medications is None