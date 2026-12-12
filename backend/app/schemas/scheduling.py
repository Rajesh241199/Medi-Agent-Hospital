from typing import Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    model_validator,
)

from app.services.scheduling_policy import (
    parse_after_time,
)


class StrictRequest(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )


class ClinicalDecision(StrictRequest):

    disposition: Literal[
        "appointment",
        "urgent_handoff",
    ]

    priority: str = Field(
        min_length=1,
        max_length=40,
    )

    department_id: int | None = Field(
        default=None,
        gt=0,
    )

    review_notes: str = Field(
        min_length=1,
        max_length=500,
    )

    human_reviewed: Literal[True]

    @model_validator(mode="after")
    def department_required(self):

        if (
            self.disposition == "appointment"
        ) != (
            self.department_id is not None
        ):
            raise ValueError(
                "Only appointment reviews require a department."
            )

        return self


# Legacy request types retained for compatibility.
# No single-stage booking endpoint uses them.

class SlotRequest(StrictRequest):

    slot_id: int = Field(gt=0)


class DoctorDecision(StrictRequest):

    decision: Literal[
        "approved",
        "rejected",
    ]

    notes: str = Field(
        min_length=1,
        max_length=500,
    )


class CancelRequest(StrictRequest):

    reason: str = Field(
        min_length=1,
        max_length=500,
    )


class DoctorRescheduleRequest(StrictRequest):

    slot_id: int = Field(gt=0)


class ConsultationStart(StrictRequest):

    doctor_id: int = Field(gt=0)

    earliest_at: AwareDatetime | None = None

    latest_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def window(self):

        if (
            self.earliest_at
            and self.latest_at
            and self.earliest_at >= self.latest_at
        ):
            raise ValueError(
                "Invalid scheduling window."
            )

        return self


class ConsultationDecision(StrictRequest):

    decision: Literal[
        "accepted",
        "rejected",
    ]

    notes: str = Field(
        min_length=1,
        max_length=500,
    )


class ProposalDecision(StrictRequest):

    decision: Literal[
        "accepted",
        "rejected",
    ]

    notes: str = Field(
        min_length=1,
        max_length=500,
    )

    earliest_at: AwareDatetime | None = None

    time_preference: str | None = Field(
        default=None,
        min_length=1,
        max_length=100,
    )

    @model_validator(mode="after")
    def preferences(self):

        if (
            self.decision == "accepted"
            and (
                self.earliest_at is not None
                or self.time_preference is not None
            )
        ):
            raise ValueError(
                "New timing preference requires rejection."
            )

        if (
            self.earliest_at is not None
            and self.time_preference is not None
        ):
            raise ValueError(
                "Supply one timing preference only."
            )

        if self.time_preference is not None:

            if parse_after_time(
                self.time_preference
            ) is None:
                raise ValueError(
                    "Unsupported or ambiguous time. "
                    "Provide earliest_at with timezone."
                )

        return self


class PatientDecision(ProposalDecision):

    patient_contact_confirmed: Literal[True]


class CalendarBlock(StrictRequest):

    starts_at: AwareDatetime

    ends_at: AwareDatetime

    kind: Literal[
        "surgery",
        "ward_round",
        "meeting",
        "leave",
        "break",
        "other",
    ]

    @model_validator(mode="after")
    def interval(self):

        if self.ends_at <= self.starts_at:

            raise ValueError(
                "Invalid calendar interval."
            )

        return self


class PreferenceUpdate(StrictRequest):

    preferred_start_minute: int = Field(
        ge=0,
        lt=1440,
    )

    preferred_end_minute: int = Field(
        gt=0,
        le=1440,
    )

    max_daily: int = Field(
        ge=1,
        le=100,
    )

    buffer_minutes: int = Field(
        ge=0,
        le=60,
    )

    @model_validator(mode="after")
    def interval(self):

        if (
            self.preferred_end_minute
            <= self.preferred_start_minute
        ):
            raise ValueError(
                "Invalid preference window."
            )

        return self