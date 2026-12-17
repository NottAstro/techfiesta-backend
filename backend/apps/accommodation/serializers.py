"""Response shapes of the booking routes (plan section 8.2; coordinator contract notes).

PARTICIPANT bodies never carry anyone's gender, identity key, email, mobile or college (FR-ACM-9, ED-32), and
never welfare data. `people` shows names only (FR-TEAM-25, ED-07). ADMIN detail carries the group gender and
whether each person's gender is a profile value or declared on the application; welfare is on its own audited
endpoint, never here.
"""

from __future__ import annotations

from datetime import date, datetime, time
from typing import Any

from apps.payments.payables import PaymentView

from . import selectors
from .models import Application, Occupant
from .texts import fee_notice
from .types import MyState

CURRENCY = "INR"


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def stay_days(arrival: date, departure: date) -> int:
    """4.13c A2: the calendar days of a stay, both ends counted (a same-day stay is 1). Never priced."""
    return (departure - arrival).days + 1


def _clock(value: time | None) -> str | None:
    return value.strftime("%H:%M") if value is not None else None


def stay_of(application: Application) -> dict[str, Any]:
    return {
        "arrival_date": application.arrival_date.isoformat(),
        "arrival_time": _clock(application.arrival_time),
        "departure_date": application.departure_date.isoformat(),
        "departure_time": _clock(application.departure_time),
        "days": stay_days(application.arrival_date, application.departure_date),
    }


def covered_of(application: Application) -> dict[str, Any]:
    return {
        "first_night": application.covered_first_night.isoformat(),
        "last_night": application.covered_last_night.isoformat(),
        "nights": (application.covered_last_night - application.covered_first_night).days + 1,
    }


def _payment_stub(view: PaymentView | None) -> dict[str, str] | None:
    return None if view is None else {"ref": view.ref, "state": view.state}


def lifecycle(
    application: Application, *, now: datetime, open_payment: PaymentView | None
) -> tuple[str, str | None]:
    """(my-accommodation state, next step) of an application for its participant (design section 1).

    PENDING_PAYMENT is not stored (adoption M-1): while the hold lives, "awaiting payment" is SUBMITTED, and a
    payment the gateway has an order for (PENDING) is "payment verification pending", never "confirmed"."""
    state = application.state
    if state == "SUBMITTED" and application.total_paise is None:  # 4.13d: waiting for staff
        return MyState.UNDER_REVIEW, "UNDER_REVIEW"
    if state == "SUBMITTED":
        if now >= application.hold_expires_at:
            return MyState.PAYMENT_NOT_COMPLETED, None
        if open_payment is not None and open_payment.state == "PENDING":
            return MyState.PAYMENT_VERIFICATION_PENDING, "PAYMENT_IN_PROGRESS"
        return MyState.AWAITING_PAYMENT, None  # historic: no payment can be started (4.13d)
    if state == "PAID":
        return MyState.UNDER_REVIEW, "UNDER_REVIEW"
    if state in ("CONFIRMED", "COMPLETED"):
        return MyState.CONFIRMED, None
    if state == "EXPIRED":
        return MyState.PAYMENT_NOT_COMPLETED, None
    return MyState.REJECTED, None


def participant_application(application: Application, *, viewer_id: int, now: datetime) -> dict[str, Any]:
    is_applicant = application.applicant_id == viewer_id
    open_payment = selectors.open_payment(application) if application.state == "SUBMITTED" else None
    my_state, next_step = lifecycle(application, now=now, open_payment=open_payment)
    paid = (
        selectors.paid_payment(application)
        if application.state in ("PAID", "CONFIRMED", "COMPLETED")
        else None
    )
    holding_unpaid = (
        application.state == "SUBMITTED"
        and application.hold_expires_at is not None
        and now < application.hold_expires_at
    )
    people = selectors.people(application)
    viewer = next((o.account for o in people if o.account_id == viewer_id), None)
    body: dict[str, Any] = {
        "ref": application.ref,
        "state": application.state,
        "my_state": my_state,
        "role": "APPLICANT" if is_applicant else "OCCUPANT",
        "people": [
            {"name": occupant.account.full_name, "is_applicant": occupant.is_applicant} for occupant in people
        ],
        "fee_notice": fee_notice(viewer.participant_type if viewer else None),
        "occupant_count": application.occupant_count,
        "charge_per_person_paise": application.charge_per_person_paise,
        "total_paise": application.total_paise,
        "currency": CURRENCY,
        **stay_of(application),
        "nights": application.nights,
        "covered": covered_of(application),
        "hold_expires_at": _iso(application.hold_expires_at) if holding_unpaid else None,
        "payment": _payment_stub(open_payment or paid) if is_applicant else None,
        "created_at": _iso(application.created_at),
        "paid_at": _iso(application.paid_at),
        "confirmed_at": _iso(application.confirmed_at),
        "rejected_at": _iso(application.rejected_at),
        "rejection_reason": application.rejection_reason if is_applicant else None,
        "expired_at": _iso(application.expired_at),
        "next_step": next_step if is_applicant else None,
    }
    return body


def receipt(application: Application, *, viewer_id: int) -> dict[str, Any] | None:
    """ED-30: the printable receipt of a confirmed booking, from stored records only (no PDF)."""
    if application.state not in ("CONFIRMED", "COMPLETED") or application.applicant_id != viewer_id:
        return None
    paid = selectors.paid_payment(application)
    return {
        "booking_ref": application.ref,
        "transaction_ref": paid.ref if paid else None,
        "amount_paid_paise": paid.amount_paise if paid else None,
        "currency": CURRENCY,
        "paid_at": _iso(application.paid_at),
        "people": [o.account.full_name for o in selectors.people(application)],
        "covered": covered_of(application),
        **stay_of(application),
    }


# --- Admin
# -----------------------------------------------------------------------------------------------------


def _person_ref(account) -> dict[str, Any]:
    return {"id": account.pk, "full_name": account.full_name, "unique_user_id": account.unique_user_id}


def admin_row(application: Application, *, payment_state: str) -> dict[str, Any]:
    return {
        "ref": application.ref,
        "state": application.state,
        "applicant": _person_ref(application.applicant),
        "occupant_count": application.occupant_count,
        "total_paise": application.total_paise,
        **stay_of(application),
        "created_at": _iso(application.created_at),
        "paid_at": _iso(application.paid_at),
        "confirmed_at": _iso(application.confirmed_at),
        "hold_expires_at": _iso(application.hold_expires_at) if application.state == "SUBMITTED" else None,
        "payment_state": payment_state,
    }


def college_of(account) -> str | None:
    if account.participant_type == "NMIMS":
        return account.campus.name if account.campus_id else (account.campus_other or None)
    return account.institution_name or None


def admin_person(occupant: Occupant, profile_sources: dict[int, str]) -> dict[str, Any]:
    account = occupant.account
    body: dict[str, Any] = {
        "account_id": account.pk,
        "full_name": account.full_name,
        "unique_user_id": account.unique_user_id,
        "sap_id": account.sap_id,
        "participant_type": account.participant_type,
        "college": college_of(account),
        "mobile": account.mobile or None,
        "email": account.email,
        "is_applicant": occupant.is_applicant,
        "identity_kind": occupant.identity_kind,
        # ED-32: a profile value (its source) or the gender declared on this application only.
        "recorded_gender_source": profile_sources.get(account.pk, "DECLARED_ON_APPLICATION"),
    }
    if account.participant_type == "EXTERNAL":
        body["id_document"] = {"available": bool(account.id_document_ref)}
    return body


def admin_detail(application: Application, *, review_required: bool) -> dict[str, Any]:
    occupants = selectors.people(application)
    sources = selectors.recorded_genders([o.account_id for o in occupants])
    payments = selectors.payments_of(application)
    row = admin_row(application, payment_state=payments[0].state if payments else "NONE")
    rejected_by = application.rejected_by
    confirmed_by = None
    if application.confirmed_at:
        confirmed_by = application.confirmed_by.full_name if application.confirmed_by_id else "System"
    return {
        **row,
        # Security review M-2: gender is never in a bulk list; only this per-record detail (and the audited
        # welfare read) carries it.
        "gender": {"code": application.gender_id, "label": application.gender.label},
        "people": [admin_person(o, sources) for o in occupants],
        "charge_per_person_paise": application.charge_per_person_paise,
        "nights": application.nights,
        "covered": covered_of(application),
        "settings_version": application.settings_version,
        "consent": {
            "notice_version": application.consent_notice_version,
            "consented_at": _iso(application.consented_at),
        },
        "payments": [
            {
                "ref": p.ref,
                "state": p.state,
                "amount_paise": p.amount_paise,
                "terminal_reason": p.terminal_reason,
                "applied_outcome": p.applied_outcome,
                "created_at": _iso(p.created_at),
            }
            for p in payments
        ],
        "confirmed_by": confirmed_by,
        "rejection": (
            {
                "reason": application.rejection_reason,
                "by": rejected_by.full_name if rejected_by else None,
                "at": _iso(application.rejected_at),
            }
            if application.rejected_at
            else None
        ),
        "review_required": review_required,
        "expired_at": _iso(application.expired_at),
        "completed_at": _iso(application.completed_at),
        "group_no": application.group_no,  # 4.13b WX-6: permanent, set when first confirmed
    }
