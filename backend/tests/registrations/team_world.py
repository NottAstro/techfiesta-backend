# ruff: noqa: E501  (long lines in test data and SQL text)
"""TEST-ONLY builders for the 4.6c1 team tests (absolute imports, like `helpers`). Worlds are built through
the real routes where the route is what is under test, and through the ORM otherwise."""

from __future__ import annotations

import itertools
from datetime import timedelta

from django.utils import timezone

from apps.accounts.models import ParticipantType
from apps.registrations.models import Registration, RegistrationOrder, Team, TeamMembership
from tests.registrations.helpers import (
    CHECKOUT,
    VALIDATE,
    client_for,
    make_event,
    make_participant,
    send,
)

_sap = itertools.count(10_000_001)


def new_sap() -> str:
    return str(next(_sap))


def person(*, external: bool = False, sap: bool = True, **kw):
    """A participant with a SAP ID (NMIMS) or a Unique User ID only (external)."""
    if external:
        return make_participant(participant_type=ParticipantType.EXTERNAL, **kw)
    return make_participant(sap_id=new_sap() if sap else None, **kw)


def team_event(*, fee: int = 10000, min_size: int = 2, max_size: int = 4, lock_in=timedelta(days=3), **kw):
    return make_event(
        participation_mode="TEAM",
        min_team_size=min_size,
        max_team_size=max_size,
        roster_lock_at=timezone.now() + lock_in,
        fee=fee,
        **kw,
    )


def team_body(event, keys, name="Null Pointers", total=None):
    entry = {"event": event.slug, "team": {"name": name, "members": [{"key": k} for k in keys]}}
    body = {"events": [entry]}
    if total is not None:
        body["expected_total_amount"] = total
    return body


def submit_team(client, event, keys, *, name="Null Pointers", total=None, key=None):
    return send(
        client,
        "POST",
        CHECKOUT,
        team_body(event, keys, name, event.fee_amount if total is None else total),
        key=key or f"tk-{next(_sap)}",
    )


def validate_team(client, event, keys, *, name="Null Pointers"):
    return send(client, "POST", VALIDATE, team_body(event, keys, name))


def make_team(leader, event, member_keys=(), **kw):
    """A team created through the real checkout; returns (Team, client)."""
    client = client_for(leader)
    response = submit_team(client, event, list(member_keys), **kw)
    assert response.status_code == 201, response.content
    return Team.objects.get(ref=response.json()["order"]["line_items"][0]["team_id"]), client


def slot_of(team, account=None, *, held=None) -> TeamMembership:
    rows = TeamMembership.objects.filter(team=team)
    if account is not None:
        return rows.get(account=account)
    return rows.get(held_sap_id=held)


def mark_paid(team) -> None:
    """The order is PAID and the team's rows paid and waiting, as 4.6b leaves them before a confirmation
    (direct writes through the owner role, inside the test's rolled-back transaction)."""
    from tests.registrations.helpers import planted

    order = RegistrationOrder.objects.get(pk=team.order_id)
    planted(
        [
            (
                "UPDATE registrations_registrationorder SET state = 'PAID', paid_at = created_at + interval '1 minute' WHERE id = %s",
                [order.pk],
            ),
            (
                "UPDATE registrations_registration SET state = 'PENDING_TEAM_CONFIRMATION', is_paid = true, "
                "paid_at = statement_timestamp(), held_reason = 'OUTSTANDING_INVITATIONS' WHERE order_id = %s",
                [order.pk],
            ),
            (
                "UPDATE registrations_capacityreservation SET state = 'CONVERTED', resolved_at = created_at + interval '1 minute' WHERE order_id = %s",
                [order.pk],
            ),
        ]
    )


def rows_of(team):
    return Registration.objects.filter(team=team).order_by("id")
