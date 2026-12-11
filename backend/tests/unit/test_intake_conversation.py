from types import SimpleNamespace

from app.services.intake_service import (
    explicitly_unknown_allergies,
    present_draft,
)


def make_session(messages, **overrides):

    suggested = {
        "complaint": "knee pain",
        "symptom_duration": "5 days",
        "medical_history": ["diabetes"],
        "medications": ["metformin"],
        "allergies": None,
    }

    suggested.update(overrides)

    return SimpleNamespace(
        session_code="TEST-INTAKE",
        status="in_progress",
        draft_data={
            "version": 2,
            "messages": messages,
            "suggested": suggested,
            "extraction_pending": False,
        },
    )


# TEST 1: Unreported allergies

def test_unreported_allergies_require_question():

    session = make_session([
        "I have knee pain for 5 days.",
        "I have diabetes and take metformin.",
    ])

    result = present_draft(session)

    assert "allergies" in result["next_question"].lower()

    assert result["explicitly_unknown_fields"] == []


# TEST 2: Explicitly unknown allergies

def test_unknown_allergies_advance_to_confirmation():

    session = make_session([
        "I have knee pain for 5 days.",
        "I have diabetes and take metformin. "
        "I do not know whether I have any allergies.",
    ])

    result = present_draft(session)

    assert "confirm" in result["next_question"].lower()

    assert result["suggested"]["allergies"] is None

    assert result["explicitly_unknown_fields"] == [
        "allergies"
    ]


# TEST 3: No known allergies

def test_no_known_allergies_advance_to_confirmation():

    session = make_session(
        ["I have no known allergies."],
        allergies=[],
    )

    result = present_draft(session)

    assert "confirm" in result["next_question"].lower()

    assert result["suggested"]["allergies"] == []

    assert result["explicitly_unknown_fields"] == []


# TEST 4: Known allergies

def test_reported_allergies_preserved():

    session = make_session(
        [
            "I do not know whether I have any allergies.",
            "Actually, I am allergic to penicillin.",
        ],
        allergies=["penicillin"],
    )

    result = present_draft(session)

    assert "confirm" in result["next_question"].lower()

    assert result["suggested"]["allergies"] == [
        "penicillin"
    ]

    assert result["explicitly_unknown_fields"] == []


# TEST 5: Unknown allergies must not skip
# other missing medical information.

def test_missing_medications_still_require_question():

    session = make_session(
        ["I do not know whether I have any allergies."],
        medications=None,
    )

    result = present_draft(session)

    assert "medicines" in result["next_question"].lower()


# TEST 6: Contradictory information

def test_contradictory_allergy_statement():

    result = explicitly_unknown_allergies([
        "I am allergic to penicillin. "
        "I do not know whether I have any allergies."
    ])

    assert result is False


# TEST 7: Recent allergy information
# takes precedence over earlier unknown status.

def test_later_allergy_statement_invalidates_unknown():

    result = explicitly_unknown_allergies([
        "I do not know whether I have any allergies.",
        "Actually, I am allergic to penicillin.",
    ])

    assert result is False