"""The accommodation side of the purge (ED-36, B-4, PG-26). The booking tables, their guards and their gender
columns are NOT touched (ED-C22 is open). This module is the one writer 4.13a reserved for deleting a recorded
gender."""

from __future__ import annotations

from datetime import datetime, timedelta

from django.db.models import Q

from .models import (
    AccommodationPreference,
    Application,
    HostelRequest,
    OccupantWelfare,
    ParticipantGender,
    Settings,
    WelfareAccessNote,
)

REQUEST_TEXT = (
    "gender",
    "travelling_from",
    "emergency_name",
    "emergency_relation",
    "emergency_phone",
    "food",
    "medical",
    "accessibility",
    "roommates",
    "arrival",
    "travel_mode",
    "decision_note",
)


def _uncleared() -> Q:
    condition = Q()
    for name in REQUEST_TEXT:
        condition |= ~Q(**{name: ""})
    return condition


def has_residue(account_id: int) -> bool:
    return (
        HostelRequest.objects.filter(account_id=account_id).filter(_uncleared()).exists()
        or ParticipantGender.objects.filter(account_id=account_id).exists()
        or AccommodationPreference.objects.filter(account_id=account_id).exists()
        or OccupantWelfare.objects.filter(occupant__account_id=account_id).exists()
    )


def purge_account(account_id: int, *, now: datetime) -> dict[str, int]:
    """G2 order: the hostel request, the recorded gender and preference, then the welfare declarations."""
    requests = (
        HostelRequest.objects.filter(account_id=account_id)
        .filter(_uncleared())
        .update(
            gender="",
            travelling_from="",
            emergency_name="",
            emergency_relation="",
            emergency_phone="",
            food="",
            medical="",
            accessibility="",
            roommates="",
            arrival="",
            travel_mode="",
            decision_note="",
            updated_at=now,
        )
    )
    return {
        "hostel_requests": requests,
        "genders": ParticipantGender.objects.filter(account_id=account_id).delete()[0],
        "preferences": AccommodationPreference.objects.filter(account_id=account_id).delete()[0],
        "welfare": OccupantWelfare.objects.filter(occupant__account_id=account_id).delete()[0],
    }


def delete_access_notes() -> int:
    return WelfareAccessNote.objects.all().delete()[0]


def retention_pending(today) -> int | None:
    """G-7 (PG-26): None when the welfare retention period is unset; else the applications still inside it."""
    days = Settings.objects.values_list("welfare_retention_days", flat=True).get(pk=1)
    if days is None:
        return None
    return Application.objects.filter(covered_last_night__gte=today - timedelta(days=days)).count()


def count(account_ids) -> dict[str, int]:
    return {
        "hostel_request": HostelRequest.objects.filter(account_id__in=account_ids).count(),
        "participant_gender": ParticipantGender.objects.filter(account_id__in=account_ids).count(),
        "accommodation_preference": AccommodationPreference.objects.filter(
            account_id__in=account_ids
        ).count(),
        "occupant_welfare": OccupantWelfare.objects.filter(occupant__account_id__in=account_ids).count(),
        "welfare_access_note": WelfareAccessNote.objects.count(),
    }
