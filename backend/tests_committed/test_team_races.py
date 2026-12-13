# ruff: noqa: S101, S608, E501  (test assertions; fixed SQL text; long lines)
"""Teams under concurrency, on real worker connections that commit (4.6c1 plan 13.1; CP-2 set: T1, T2, T4, T5, T8,
T12). Run as its own session: `pytest tests_committed`. New participants and events per race (the registration
rows can never be deleted).

MUTATIONS. Every mutation named below is "expected" until it is run; the slice record says which were run.
  T1  pre-check removed: the partial unique indexes map to MEMBER_ALREADY_ON_TEAM (still 409); pre-check and the
      mapping removed: a 500.
  T2  G8 lock and capacity pre-check removed: the deferred trigger fails the second commit.
  T4  binding without the order lock: the slot guard refuses INVITED -> REMOVED with the stale key.
  T5  re-resolution removed: a held row for an ACTIVE account remains; `registrations_verify` reports it and the
      next sweep binds it.
  T8  lapse check removed: a member row on a lapsed order; the job still voids it; verify clean."""

from __future__ import annotations

import secrets
import uuid

import pytest
from django.db import connection, transaction

from apps.accounts.models import Account, AccountState
from apps.core.errors import ApiError
from apps.registrations import (
    binding,
    checkout,
    expiry,
    features,
    invitations,
    keys,
    locks,
    roster,
    selection,
    verify,
)
from tests.registrations.helpers import make_event, make_participant
from tests_committed.race import committed, pause_race
from tests_committed.test_registration_races import _backdate, counters, run_pair, scalar

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.srs("FR-TEAM-32", "FR-DATA-3", "FR-REG-9", scope="infrastructure"),
]


@pytest.fixture(autouse=True)
def _team_on(monkeypatch):
    monkeypatch.setattr(features, "TEAM_CHECKOUT_ENABLED", True)


def sap() -> str:
    # random, not a counter: this module is imported under two names (pytest's and `tests_committed.`), each
    # with its own state, and every race commits its accounts
    return str(10_000_000 + secrets.randbelow(89_000_000))


def person(**kw) -> int:
    return committed(lambda: make_participant(sap_id=sap(), **kw).pk)


def team_event(**kw) -> tuple[int, str]:
    from datetime import timedelta

    from django.utils import timezone

    def make():
        columns = {
            "participation_mode": "TEAM",
            "min_team_size": 2,
            "max_team_size": 4,
            "roster_lock_at": timezone.now() + timedelta(days=3),
            **kw,
        }
        with transaction.atomic():
            e = make_event(**columns)
        return e.pk, e.slug

    return committed(make)


def sap_of(pk: int) -> str:
    return committed(lambda: Account.objects.get(pk=pk).sap_id)


def team_checkout(leader: int, slug: str, member_keys: list[str], key: str | None = None):
    spec = selection.TeamSpec("Race Team", tuple(keys.parse(k) for k in member_keys))
    entries = selection.Selection((selection.Entry(slug, None, spec),), 10000)

    def run():
        try:
            outcome = checkout.submit(
                payer_id=leader,
                entries=entries,
                request_key=key or f"race-{uuid.uuid4().hex[:20]}",
                correlation_id=uuid.uuid4(),
            )
        except ApiError as refused:
            return ("refused", str(refused.code), [b["code"] for b in refused.extra.get("blocking", [])])
        return ("created", outcome.order.ref)

    return run


def slot_ref(team_leader: int, account: int | None = None, held: str | None = None) -> str:
    from apps.registrations.models import TeamMembership

    def get():
        rows = TeamMembership.objects.filter(team__leader_id=team_leader)
        return (rows.get(account_id=account) if account else rows.get(held_sap_id=held)).ref

    return committed(get)


def team_ref(leader: int) -> str:
    from apps.registrations.models import Team

    return committed(lambda: Team.objects.get(leader_id=leader).ref)


def respond(service, account: int, ref: str):
    def run():
        try:
            out = service(account_id=account, ref=ref, correlation_id=uuid.uuid4())
        except ApiError as refused:
            return ("refused", str(refused.code), refused.status)
        return ("ok", out.slot.state)

    return run


_BASELINE: set[str] = set()


@pytest.fixture(autouse=True)
def _baseline():
    """Other committed race modules leave seeded rows that the global verify lists (for example a PAID order
    planted without counters): a team race is clean when it adds no problem of its own."""
    _BASELINE.clear()
    _BASELINE.update(committed(verify.problems))


def clean() -> None:
    found = set(committed(verify.problems)) - _BASELINE
    assert found == set(), found


# --- T1: join two teams at once ----------------------------------------------------------------------------


def test_t1_one_person_accepts_two_teams_of_one_event_exactly_one_wins(observer):
    _, slug = team_event()
    p = person()
    l1, l2 = person(), person()
    for leader in (l1, l2):
        assert committed(team_checkout(leader, slug, [sap_of(p)]))[0] == "created"
    a, b = slot_ref(l1, account=p), slot_ref(l2, account=p)
    out = run_pair(respond(invitations.accept, p, a), respond(invitations.accept, p, b))
    results = sorted(v[1][0] + (":" + v[1][1] if v[1][0] == "refused" else "") for v in out.values())
    assert results == ["ok", "refused:MEMBER_ALREADY_ON_TEAM"], out
    assert (
        scalar(
            observer,
            "SELECT count(*) FROM registrations_teammembership WHERE account_id = %s AND state = 'ACCEPTED'",
            [p],
        )
        == 1
    )
    assert (
        scalar(observer, "SELECT count(*) FROM registrations_registration WHERE participant_id = %s", [p])
        == 1
    )
    clean()


# --- T2: the last team place --------------------------------------------------------------------------------


def test_t2_two_team_checkouts_compete_for_the_last_place(monkeypatch, observer):
    pk, slug = team_event(capacity=1)
    a, b = person(), person()
    results = pause_race(
        monkeypatch,
        observer,
        team_checkout(a, slug, [sap()]),
        team_checkout(b, slug, [sap()]),
        owner=locks,
        name="after_events_locked",
    )
    kinds = sorted(r[1][0] for r in (results["first"], results["second"]))
    assert kinds == ["created", "refused"]
    assert counters(observer, pk) == (0, 1)
    assert scalar(observer, "SELECT count(*) FROM registrations_team WHERE event_id = %s", [pk]) == 1
    clean()


# --- T4: binding a held slot against the leader removing it --------------------------------------------------


def test_t4_binding_against_the_leader_removing_a_held_slot_never_leaves_a_key_on_a_terminal_row(observer):
    _, slug = team_event()
    leader = person()
    target_sap = sap()
    assert committed(team_checkout(leader, slug, [target_sap]))[0] == "created"
    held = slot_ref(leader, held=target_sap)
    tref = team_ref(leader)
    account = committed(lambda: make_participant(sap_id=target_sap).pk)

    def bind():
        with transaction.atomic():
            locked = Account.objects.select_for_update().get(pk=account)
            return binding.bind_for_account(account=locked, correlation_id=uuid.uuid4(), cause="ACTIVATION")

    def remove():
        try:
            return (
                "ok",
                roster.remove(
                    leader_id=leader, team_ref=tref, member_ref=held, correlation_id=uuid.uuid4()
                ).slot.state,
            )
        except ApiError as refused:
            return ("refused", str(refused.code))

    out = run_pair(bind, remove)
    assert all(v[0] == "ok" for v in out.values()), out
    state, key = observer.execute(
        "SELECT state, held_sap_id FROM registrations_teammembership WHERE ref = %s", [held]
    ).fetchone()
    assert state == "REMOVED" and key is None
    clean()


# --- T5: activation while a held-slot checkout holds the account -----------------------------------------------


def test_t5_activation_waits_for_a_held_slot_checkout_and_then_binds_its_slot(monkeypatch, observer):
    _, slug = team_event()
    leader = person()
    pending_sap = sap()
    pending = committed(lambda: make_participant(sap_id=pending_sap, state=AccountState.PENDING_OTP).pk)

    def activate():
        with transaction.atomic():
            locked = Account.objects.select_for_update().get(pk=pending)  # as `verify_signup_otp`
            locked.state = AccountState.ACTIVE
            locked.unique_user_id = "TF26-ABCDEFGH"
            locked.save(update_fields=["state", "unique_user_id"])
            return binding.bind_for_account(account=locked, correlation_id=uuid.uuid4(), cause="ACTIVATION")

    results = pause_race(
        monkeypatch,
        observer,
        team_checkout(leader, slug, [pending_sap]),
        activate,
        owner=locks,
        name="after_events_locked",
    )
    assert results["first"][1][0] == "created"
    assert results["second"][1] == 1  # bound: the checkout held the account, so the activation came after it
    row = observer.execute(
        "SELECT account_id, held_sap_id, state FROM registrations_teammembership WHERE held_sap_id IS NULL AND role = 'MEMBER'"
    ).fetchall()
    assert any(r[0] == pending and r[2] == "INVITED" for r in row)
    clean()


# --- T8: acceptance against the expiry job ----------------------------------------------------------------------


def test_t8_acceptance_against_the_expiry_job_has_one_serial_outcome(observer):
    _, slug = team_event()
    leader, member = person(), person()
    ref = committed(team_checkout(leader, slug, [sap_of(member)]))[1]
    committed(_backdate(ref))
    slot = slot_ref(leader, account=member)
    order_id = scalar(observer, "SELECT id FROM registrations_registrationorder WHERE ref = %s", [ref])

    def job():
        return ("expired", expiry.expire_order(order_id=order_id, correlation_id=uuid.uuid4()))

    out = run_pair(respond(invitations.accept, member, slot), job)
    accept_result = next(v[1] for n, v in out.items() if n == "first")
    assert accept_result[0] == "refused", out  # the hold has lapsed: never accepted onto a lapsed order
    assert (
        scalar(
            observer, "SELECT count(*) FROM registrations_registration WHERE participant_id = %s", [member]
        )
        == 0
    )
    clean()
    # the job runs once more: idempotent
    assert committed(lambda: expiry.expire_order(order_id=order_id, correlation_id=uuid.uuid4())) in (
        True,
        False,
    )


# --- T12: removal against acceptance on one invitation ------------------------------------------------------------


def test_t12_removal_against_acceptance_leaves_no_orphan_member_row(observer):
    _, slug = team_event()
    leader, member = person(), person()
    assert committed(team_checkout(leader, slug, [sap_of(member)]))[0] == "created"
    slot, tref = slot_ref(leader, account=member), team_ref(leader)

    def remove():
        try:
            return (
                "ok",
                roster.remove(
                    leader_id=leader, team_ref=tref, member_ref=slot, correlation_id=uuid.uuid4()
                ).slot.state,
            )
        except ApiError as refused:
            return ("refused", str(refused.code))

    out = run_pair(respond(invitations.accept, member, slot), remove)
    assert all(v[0] == "ok" for v in out.values()), out
    state = scalar(observer, "SELECT state FROM registrations_teammembership WHERE ref = %s", [slot])
    rows = observer.execute(
        "SELECT state, void_reason FROM registrations_registration WHERE participant_id = %s", [member]
    ).fetchall()
    assert state == "REMOVED"
    assert rows in ([], [("VOID", "MEMBER_REMOVED")])  # accepted then removed, or removed first
    clean()
    assert connection
