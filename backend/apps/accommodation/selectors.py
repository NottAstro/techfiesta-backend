"""Reads of the accommodation booking (plain reads; the views wrap them in `read_snapshot`)."""

from __future__ import annotations

from django.db.models import Exists, OuterRef, Q, QuerySet

from apps.accounts.models import Account
from apps.payments import api as payments_api
from apps.payments.payables import TargetType

from .models import Application, Occupant, ParticipantGender
from .types import REF_PATTERN, UNIQUE_USER_ID_REGEX

# 4.5's payment states, read from its vocabulary (only the payments core names the success state).
PAYMENT_STATES = tuple(state.value for state in payments_api.PayState)


def applications_of(account_id: int) -> list[Application]:
    """Every application the account is on (as applicant or occupant), newest first."""
    ids = Occupant.objects.filter(account_id=account_id).values("application_id")
    return list(
        Application.objects.filter(pk__in=ids).select_related("applicant").order_by("-created_at", "-id")
    )


def current_application(account_id: int) -> Application | None:
    rows = applications_of(account_id)
    return rows[0] if rows else None


def people(application: Application) -> list[Occupant]:
    return list(application.occupants.select_related("account", "account__campus").order_by("position"))


def open_payment(application: Application):
    return payments_api.open_payment(
        target_type=TargetType.ACCOMMODATION_APPLICATION, target_id=application.pk
    )


def paid_payment(application: Application):
    return payments_api.succeeded_payment(
        target_type=TargetType.ACCOMMODATION_APPLICATION, target_id=application.pk
    )


def payments_of(application: Application):
    return payments_api.payments_for_target(
        target_type=TargetType.ACCOMMODATION_APPLICATION, target_id=application.pk
    )


def recorded_genders(account_ids: list[int]) -> dict[int, str]:
    return dict(
        ParticipantGender.objects.filter(account_id__in=account_ids).values_list("account_id", "source")
    )


def admin_applications(*, state: str, payment_state: str, q: str) -> QuerySet[Application]:
    """The Admin list: filter by state and payment state; `q` matches the AC- ref exactly, a Unique User ID
    exactly, an email prefix, or a name fragment of any person on the application."""
    rows = Application.objects.select_related("applicant", "gender").order_by("-created_at", "-id")
    if state:
        rows = rows.filter(state=state)
    if payment_state:
        clause = (
            "EXISTS (SELECT 1 FROM payments_payment p WHERE p.target_type = 'ACCOMMODATION_APPLICATION' "
            "AND p.target_id = accommodation_application.id AND p.state = %s)"
        )
        if payment_state == "NONE":
            rows = rows.extra(  # noqa: S610  (a fixed clause; the state is a bound parameter)
                where=[
                    "NOT EXISTS (SELECT 1 FROM payments_payment p WHERE "
                    "p.target_type = 'ACCOMMODATION_APPLICATION' "
                    "AND p.target_id = accommodation_application.id)"
                ]
            )
        else:
            rows = rows.extra(where=[clause], params=[payment_state])  # noqa: S610
    if q:
        mine = Occupant.objects.filter(application_id=OuterRef("pk"))
        if REF_PATTERN.fullmatch(q.upper()):
            rows = rows.filter(ref=q.upper())
        else:
            text = Q(account__full_name__icontains=q) | Q(account__email__istartswith=q)
            if UNIQUE_USER_ID_REGEX.fullmatch(q.upper()):
                text |= Q(account__unique_user_id=q.upper())
            rows = rows.filter(Exists(mine.filter(text)))
    return rows


def account_by_pk(pk: int) -> Account | None:
    return Account.objects.filter(pk=pk).first()
