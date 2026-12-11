from datetime import date
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    StringConstraints,
    model_validator,
)


CleanItem = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=200,
    ),
]


class StrictRequest(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )


class StaffLogin(StrictRequest):
    username: str = Field(
        min_length=1,
        max_length=100,
    )

    password: SecretStr = Field(
        min_length=1,
        max_length=128,
    )


class KioskLogin(StrictRequest):
    kiosk_code: str = Field(
        min_length=1,
        max_length=30,
    )

    password: SecretStr = Field(
        min_length=1,
        max_length=128,
    )


class RefreshRequest(StrictRequest):
    refresh_token: SecretStr = Field(
        min_length=32,
        max_length=200,
    )


class StartIntakeRequest(StrictRequest):
    mode: Literal["new", "returning"]

    synthetic: Literal[True]

    patient_code: str | None = Field(
        default=None,
        max_length=30,
    )

    date_of_birth: date

    language: Literal["en", "ta"] = "en"

    @model_validator(mode="after")
    def validate_registration(self):
        if (
            self.date_of_birth < date(1900, 1, 1)
            or self.date_of_birth > date.today()
        ):
            raise ValueError(
                "Invalid synthetic date of birth."
            )

        if (
            self.mode == "returning"
            and not self.patient_code
        ):
            raise ValueError(
                "Patient code is required."
            )

        if (
            self.mode == "new"
            and self.patient_code is not None
        ):
            raise ValueError(
                "New patients cannot specify an existing code."
            )

        return self


class IntakeMessageRequest(StrictRequest):
    version: int = Field(ge=0)

    message: str = Field(
        min_length=1,
        max_length=1200,
    )


class MedicalCategory(StrictRequest):
    status: Literal[
        "unknown",
        "none_reported",
        "present",
        "requires_clarification",
    ]

    items: list[CleanItem] = Field(
        default_factory=list,
        max_length=20,
    )

    @model_validator(mode="after")
    def validate_status(self):
        if self.status == "present" and not self.items:
            raise ValueError(
                "Reported items are required."
            )

        if (
            self.status in {"unknown", "none_reported"}
            and self.items
        ):
            raise ValueError(
                "Items conflict with the selected status."
            )

        normalized = [
            item.casefold()
            for item in self.items
        ]

        if len(normalized) != len(set(normalized)):
            raise ValueError(
                "Duplicate medical items are not allowed."
            )

        return self


class ConfirmIntakeRequest(StrictRequest):
    version: int = Field(ge=0)

    confirmed: Literal[True]

    complaint: str = Field(
        min_length=1,
        max_length=1000,
    )

    symptom_duration: str | None = Field(
        default=None,
        max_length=100,
    )

    medical_history: MedicalCategory
    medications: MedicalCategory
    allergies: MedicalCategory