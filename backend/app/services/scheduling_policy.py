"""Deterministic scheduling policies for synthetic POC data."""

import json
import re

from fastapi import HTTPException


ROUTINE = {
    "routine",
    "normal",
    "standard",
    "low",
    "non_urgent",
}

EXPEDITED = {
    "expedited",
    "medium",
    "moderate",
    "semi_urgent",
}

HANDOFF = {
    "urgent",
    "emergency",
    "critical",
    "immediate",
    "high",
    "priority",
    "stat",
}


def priority_rank(value):

    if value in ROUTINE:
        return 0

    if value in EXPEDITED:
        return 1

    raise HTTPException(
        status_code=422,
        detail=(
            "Priority is not authorized for "
            "routine appointment scheduling."
        ),
    )


def parse_department_suggestion(raw, allowed):

    if not isinstance(raw, str):
        return None

    try:
        result = json.loads(raw)

    except (ValueError, TypeError):
        return None

    if (
        not isinstance(result, dict)
        or set(result) != {"department_id"}
    ):
        return None

    value = result["department_id"]

    if type(value) is int and value in allowed:
        return value

    return None


def parse_after_time(text):

    """
    Supported examples:
        after 12 PM
        after 9 AM
        Find something after 3:30 PM.

    Return minutes from local midnight.
    Unsupported or ambiguous phrases require clarification.
    """

    if not isinstance(text, str):
        return None

    match = re.fullmatch(
        r"\s*(?:find (?:something|a slot) )?"
        r"after\s+(\d{1,2})(?::([0-5]\d))?"
        r"\s*(am|pm)\s*[.!]?\s*",
        text,
        re.IGNORECASE,
    )

    if not match:
        return None

    hour = int(match[1])
    minute = int(match[2] or 0)

    if not 1 <= hour <= 12:
        return None

    hour = hour % 12

    if match[3].lower() == "pm":
        hour += 12

    return hour * 60 + minute