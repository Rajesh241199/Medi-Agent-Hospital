import pytest

from fastapi import HTTPException

from pydantic import ValidationError

from app.schemas.scheduling import (
    ClinicalDecision,
    DoctorDecision,
    SlotRequest,
    ProposalDecision,
    PatientDecision,
    CalendarBlock,
    PreferenceUpdate,
    ConsultationStart,
)

from app.services.scheduling_policy import (
    parse_department_suggestion,
    priority_rank,
    parse_after_time,
)


@pytest.mark.parametrize(
    "raw",
    [
        '{"department_id": 999}',
        '{"department_id": true}',
        '{"department_id": "1"}',
        '{"department_id": 1, "priority": "urgent"}',
        "not json",
        "[]",
        '{"department_id": null}',
    ],
)
def test_invalid_model_suggestion(raw):

    assert parse_department_suggestion(
        raw,
        {1, 2},
    ) is None


def test_valid_model_suggestion():

    assert parse_department_suggestion(
        '{"department_id": 2}',
        {1, 2},
    ) == 2


def test_human_review_required():

    with pytest.raises(ValidationError):

        ClinicalDecision(
            disposition="appointment",
            priority="routine",
            department_id=1,
            review_notes="Synthetic review",
            human_reviewed=False,
        )


def test_department_required_for_booking():

    with pytest.raises(ValidationError):

        ClinicalDecision(
            disposition="appointment",
            priority="routine",
            review_notes="Synthetic review",
            human_reviewed=True,
        )


def test_handoff_has_no_department():

    with pytest.raises(ValidationError):

        ClinicalDecision(
            disposition="urgent_handoff",
            priority="urgent",
            department_id=1,
            review_notes="Synthetic review",
            human_reviewed=True,
        )


def test_urgent_priority_not_schedulable():

    with pytest.raises(
        HTTPException
    ) as error:

        priority_rank("urgent")

    assert error.value.status_code == 422


def test_demo_priority_order():

    assert priority_rank(
        "expedited"
    ) > priority_rank(
        "routine"
    )


def test_model_cannot_inject_priority_into_request():

    with pytest.raises(ValidationError):

        SlotRequest(
            slot_id=1,
            priority="urgent",
        )


def test_doctor_decision_cannot_be_pending():

    with pytest.raises(ValidationError):

        DoctorDecision(
            decision="pending",
            notes="Synthetic decision",
        )


@pytest.mark.parametrize(
    "phrase, minutes",
    [
        ("after 12 PM", 720),
        ("after 12 am", 0),
        ("Find something after 3:30 PM.", 930),
        ("after 9 AM", 540),
    ],
)
def test_parse_doctor_preference(
    phrase,
    minutes,
):

    assert parse_after_time(
        phrase
    ) == minutes


@pytest.mark.parametrize(
    "phrase",
    [
        "after lunch",
        "after 14 PM",
        "tomorrow after 12 PM",
        "after 12 PM or 3 PM",
    ],
)
def test_ambiguous_preference(phrase):

    assert parse_after_time(
        phrase
    ) is None

    with pytest.raises(ValidationError):

        ProposalDecision(
            decision="rejected",
            notes="Demo",
            time_preference=phrase,
        )


def test_approval_cannot_change_time():

    with pytest.raises(ValidationError):

        ProposalDecision(
            decision="accepted",
            notes="Demo",
            time_preference="after 12 PM",
        )


def test_patient_contact_required():

    with pytest.raises(ValidationError):

        PatientDecision(
            decision="accepted",
            notes="Demo",
            patient_contact_confirmed=False,
        )


def test_patient_cannot_bypass_with_extra_fields():

    with pytest.raises(ValidationError):

        PatientDecision(
            decision="accepted",
            notes="Demo",
            patient_contact_confirmed=True,
            doctor_user_id=1,
        )


def test_time_must_have_timezone():

    with pytest.raises(ValidationError):

        ConsultationStart(
            doctor_id=1,
            earliest_at="2026-12-07T12:00:00",
        )


def test_invalid_block():

    with pytest.raises(ValidationError):

        CalendarBlock(
            starts_at="2026-12-07T12:00:00+05:30",
            ends_at="2026-12-07T11:00:00+05:30",
            kind="meeting",
        )


def test_invalid_preferences():

    with pytest.raises(ValidationError):

        PreferenceUpdate(
            preferred_start_minute=900,
            preferred_end_minute=800,
            max_daily=10,
            buffer_minutes=5,
        )


@pytest.mark.parametrize(
    "priority",
    [
        "urgent",
        "emergency",
        "critical",
        "high",
        "priority",
    ],
)
def test_ambiguous_or_urgent_priorities_fail_closed(
    priority,
):

    with pytest.raises(HTTPException):

        priority_rank(priority)