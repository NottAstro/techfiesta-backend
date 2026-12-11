# ruff: noqa: E501  (long lines in test data and SQL text)
"""Event cancellation, the marker side (slice 4.6d1 CP-1; plan 4.6d RL-2, RL-3, RL-20, RL-22; ED-10).

An Admin cancels an event for good: a dry run shows the counts, the marker needs a reason, the event's own slug
typed back and the event's version; the terminal marker then refuses every way back in. The cascade that cancels
the registrations is 4.6d1 CP-2 and CP-3 (it needs 4.6b1), so nothing here ends a registration."""

from __future__ import annotations

import uuid

import pytest

from apps.audit.models import AuditLog
from apps.events import cancellation
from apps.events.models import RegisterableEvent
from apps.ledger import sources
from apps.predictions.models import Market
from tests.festival.fest_helpers import make_account
from tests.ledger.helpers import credit
from tests.ledger.helpers import make_participant as make_ledger_participant
from tests.predictions.helpers import new_market, stake
from tests.registrations.helpers import (
    checkout,
    client_for,
    make_event,
    make_participant,
    planted,
    refused,
    send,
    set_confirmed,
)

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.usefixtures("settled"),
]


@pytest.fixture(autouse=True)
def _probe_source():
    sources.register("probe", "A test-only business event")


def _url(event: RegisterableEvent, suffix: str = "cancel") -> str:
    return f"/api/admin/events/{event.pk}/{suffix}"


def _body(event: RegisterableEvent, **over) -> dict:
    return {
        "reason": "The venue is unavailable.",
        "confirm": event.slug,
        "expected_version": event.version,
        **over,
    }


def _reload(event: RegisterableEvent) -> RegisterableEvent:
    return RegisterableEvent.objects.get(pk=event.pk)


def _cancelled_audit(event: RegisterableEvent):
    return AuditLog.objects.filter(action="config.event_cancelled", event_ref=event.ref)


@pytest.fixture
def admin():
    account = make_account("ADMIN")
    return account, client_for(account)


@pytest.fixture
def busy(admin):
    """An open paid event with: a CONFIRMED and a CHECKED_IN registration, one unpaid order, an OPEN market
    with an active stake, and a second event that lists it as a prerequisite."""
    account, _ = admin
    event = make_event(fee=10000)
    confirmed = set_confirmed(make_participant(), event)
    checked_in = set_confirmed(make_participant(), event)
    planted(
        [
            (
                "UPDATE registrations_registration SET state = 'CHECKED_IN' WHERE id = %s",
                [checked_in.pk],
            )
        ]
    )
    waiting = make_participant()
    response = checkout(client_for(waiting), [event], 10000)
    assert response.status_code == 201, response.content
    market = new_market(account, event)
    punter = make_ledger_participant()
    credit(punter, 500)
    stake(punter, market, amount=40)
    dependent = make_event(prerequisites=(event,))
    return event, market, confirmed, dependent


# --- The dry run ------------------------------------------------------------------------------------------------


@pytest.mark.srs("FR-REG-35", scope="infrastructure")
def test_the_dry_run_counts_what_the_cancellation_will_touch_and_writes_nothing(admin, busy):
    _, client = admin
    event, _, _, dependent = busy
    audits = AuditLog.objects.count()
    response = send(client, "POST", _url(event), {"dry_run": True})
    assert response.status_code == 200, response.content
    body = response.json()
    assert body["ok"] is True and body["dry_run"] is True
    assert body["event"] == {"id": event.ref, "slug": event.slug, "state": "REGISTRATION_OPEN", "version": 1}
    assert body["counts"] == {
        "registrations": {"PENDING_TEAM_CONFIRMATION": 0, "CONFIRMED": 1, "CHECKED_IN": 1},
        "participants": 2,
        "teams": 0,
        "open_orders": 1,
        "coins_to_reverse": 0,
        "expected_shortfall_participants": 0,
        "markets": {"open": 1, "closed": 0, "voided": 0, "active_stakes": 1},
        "dependent_events": [dependent.ref],
    }
    stored = _reload(event)
    assert (stored.cancelled_at, stored.version, stored.state) == (None, 1, "REGISTRATION_OPEN")
    assert AuditLog.objects.count() == audits  # no audit row, no lock-taking write
    assert Market.objects.get().state == "OPEN"


def test_a_dry_run_needs_no_reason_and_judges_what_is_present(admin, busy):
    _, client = admin
    event, *_ = busy
    assert send(client, "POST", _url(event), {"dry_run": True}).status_code == 200
    mismatch = refused(send(client, "POST", _url(event), {"dry_run": True, "confirm": "not-the-slug"}))
    assert mismatch["errors"]["confirm"] == "Type the event's slug to confirm."
    assert send(client, "POST", _url(event), {"dry_run": True, "confirm": event.slug}).status_code == 200


def test_a_dry_run_of_an_event_that_cannot_be_cancelled_says_so(admin):
    _, client = admin
    draft = make_event(state="DRAFT")
    body = refused(send(client, "POST", _url(draft), {"dry_run": True}), 409)
    assert "archived, not cancelled" in body["errors"]["event"]


# --- The marker ---------------------------------------------------------------------------------------------------


@pytest.mark.srs("FR-REG-35", "FR-PRD-7", scope="infrastructure")
def test_the_marker_is_202_with_the_progress_body_and_one_audit_row(admin, busy):
    account, client = admin
    event, market, *_ = busy
    response = send(client, "POST", _url(event), _body(event))
    assert response.status_code == 202, response.content
    body = response.json()
    assert body["ok"] is True and body["replayed"] is False
    progress = body["cancellation"]
    assert progress["cancelled_by"] == account.full_name and progress["reason"] == "The venue is unavailable."
    assert progress["completed_at"] is None and progress["blocked"] == []
    assert progress["remaining"] == {"open_orders": 1, "registrations": 2, "teams": 0}
    assert progress["markets_voided"] == 1  # the OPEN market was closed and declared VOID in the transaction
    stored = _reload(event)
    assert stored.cancelled_at is not None and stored.cancelled_by_id == account.pk
    assert (stored.cancel_reason, stored.version, stored.state) == (
        "The venue is unavailable.",
        2,
        "REGISTRATION_OPEN",
    )
    assert stored.cancellation_completed_at is None
    row = _cancelled_audit(event).get()
    assert row.actor_id == account.pk and row.reason == "The venue is unavailable."
    assert (row.previous_status, row.new_status) == ("REGISTRATION_OPEN", "REGISTRATION_OPEN")
    assert row.metadata["markets_voided"] == 1 and row.metadata["expected_version"] == 1
    assert row.metadata["counts"]["registrations"]["CONFIRMED"] == 1
    assert Market.objects.get(pk=market.pk).resolution == "VOID"


def test_the_marker_does_not_touch_a_registration_or_an_order(admin, busy):
    """The cascade is the next checkpoint: the marker alone ends nothing (RL-3 vs RL-4)."""
    from apps.registrations.models import Registration, RegistrationOrder

    _, client = admin
    event, *_ = busy
    before = (
        sorted(Registration.objects.values_list("ref", "state")),
        sorted(RegistrationOrder.objects.values_list("ref", "state")),
    )
    assert send(client, "POST", _url(event), _body(event)).status_code == 202
    after = (
        sorted(Registration.objects.values_list("ref", "state")),
        sorted(RegistrationOrder.objects.values_list("ref", "state")),
    )
    assert before == after


def test_the_same_cancellation_again_is_a_200_replay_and_a_different_reason_is_409(admin):
    _, client = admin
    event = make_event()
    assert send(client, "POST", _url(event), _body(event)).status_code == 202
    again = send(client, "POST", _url(event), _body(event, expected_version=2))
    assert again.status_code == 200 and again.json()["replayed"] is True
    assert _cancelled_audit(event).count() == 1 and _reload(event).version == 2
    other = refused(send(client, "POST", _url(event), _body(event, reason="Another reason.")), 409)
    assert other["errors"]["event"] == "This event was already cancelled."
    assert _cancelled_audit(event).count() == 1


def test_a_wrong_slug_is_400_on_confirm_and_nothing_is_written(admin):
    _, client = admin
    event = make_event()
    body = refused(send(client, "POST", _url(event), _body(event, confirm="some-other-slug")))
    assert body["errors"]["confirm"] == "Type the event's slug to confirm."
    assert _reload(event).cancelled_at is None and not _cancelled_audit(event).exists()


def test_a_stale_version_is_409_and_the_event_is_untouched(admin):
    _, client = admin
    event = make_event()
    body = refused(send(client, "POST", _url(event), _body(event, expected_version=7)), 409)
    assert "version 1" in body["errors"]["event"]
    assert _reload(event).cancelled_at is None


@pytest.mark.parametrize(
    "state, fragment",
    [
        ("DRAFT", "archived, not cancelled"),
        ("RESULTS_PENDING", "has results and cannot be cancelled"),
        ("ADMIN_FINALIZED", "has results and cannot be cancelled"),
        ("SETTLED", "has results and cannot be cancelled"),
    ],
)
def test_only_published_to_live_can_be_cancelled(admin, state, fragment):
    _, client = admin
    event = make_event(state=state)
    body = refused(send(client, "POST", _url(event), _body(event)), 409)
    assert fragment in body["errors"]["event"]
    assert _reload(event).cancelled_at is None


@pytest.mark.parametrize("state", ["PUBLISHED", "REGISTRATION_OPEN", "REGISTRATION_CLOSED", "LIVE"])
def test_every_state_from_published_to_live_can_be_cancelled(admin, state):
    _, client = admin
    event = make_event(state=state)
    assert send(client, "POST", _url(event), _body(event)).status_code == 202
    assert _reload(event).state == state  # the eight states are unchanged (ED-10: columns, not a state)


def test_an_archived_event_is_refused(admin):
    _, client = admin
    event = make_event(state="PUBLISHED")
    RegisterableEvent.objects.filter(pk=event.pk).update(
        archived_at="2026-01-01T00:00:00Z", archived_by=event.created_by
    )
    body = refused(send(client, "POST", _url(event), _body(event)), 409)
    assert "archived" in body["errors"]["event"]


@pytest.mark.parametrize(
    "mutate, field",
    [
        (lambda b: b.pop("reason"), "reason"),
        (lambda b: b.pop("confirm"), "confirm"),
        (lambda b: b.pop("expected_version"), "expected_version"),
        (lambda b: b.update(reason=""), "reason"),
        (lambda b: b.update(reason="   "), "reason"),
        (lambda b: b.update(reason="x" * 501), "reason"),
        (lambda b: b.update(reason="bad\x00reason"), "reason"),
        (lambda b: b.update(reason="two\nlines"), "reason"),
        (lambda b: b.update(reason=5), "reason"),
        (lambda b: b.update(confirm=5), "confirm"),
        (lambda b: b.update(confirm="UPPER CASE"), "confirm"),
        (lambda b: b.update(confirm="x" * 81), "confirm"),
        (lambda b: b.update(confirm="bad\x00slug"), "confirm"),
        (lambda b: b.update(expected_version=True), "expected_version"),
        (lambda b: b.update(expected_version="1"), "expected_version"),
        (lambda b: b.update(expected_version=0), "expected_version"),
        (lambda b: b.update(expected_version=1.5), "expected_version"),
        (lambda b: b.update(expected_version=2**40), "expected_version"),
        (lambda b: b.update(dry_run="yes"), "dry_run"),
        (lambda b: b.update(dry_run=1), "dry_run"),
        (lambda b: b.update(extra="nope"), "extra"),
    ],
)
def test_every_malformed_input_is_a_400_naming_the_field_and_writes_nothing(admin, mutate, field):
    _, client = admin
    event = make_event()
    body = _body(event)
    mutate(body)
    answer = refused(send(client, "POST", _url(event), body))
    assert field in answer["errors"]
    assert _reload(event).cancelled_at is None and not _cancelled_audit(event).exists()


def test_a_non_object_body_is_400_and_an_unknown_event_is_404(admin):
    _, client = admin
    event = make_event()
    refused(send(client, "POST", _url(event), [1, 2]))
    refused(send(client, "POST", "/api/admin/events/999999/cancel", {"dry_run": True}), 404, "NOT_FOUND")


# --- What the marker refuses afterwards (RL-22) -----------------------------------------------------------------


@pytest.fixture
def cancelled(admin):
    _, client = admin
    event = make_event()
    assert send(client, "POST", _url(event), _body(event)).status_code == 202
    return _reload(event)


def test_a_lifecycle_move_of_a_cancelled_event_is_400(admin, cancelled):
    _, client = admin
    response = send(
        client,
        "POST",
        _url(cancelled, "transition"),
        {"to": "REGISTRATION_CLOSED", "expected_state": cancelled.state, "reason": "Closing"},
    )
    body = refused(response)
    assert body["errors"]["event"] == "This event has been cancelled."
    assert _reload(cancelled).state == "REGISTRATION_OPEN"


def test_an_edit_of_a_cancelled_event_is_400(admin, cancelled):
    _, client = admin
    response = send(
        client, "PATCH", f"/api/admin/events/{cancelled.pk}", {"version": cancelled.version, "title": "New"}
    )
    assert refused(response)["errors"]["event"] == "This event has been cancelled."
    assert _reload(cancelled).title == cancelled.title


def test_a_cancelled_event_cannot_be_archived(admin, cancelled):
    _, client = admin
    response = send(
        client, "POST", _url(cancelled, "archive"), {"version": cancelled.version, "reason": "Tidy up"}
    )
    assert refused(response)["errors"]["event"] == "This event has been cancelled."
    assert _reload(cancelled).archived_at is None


def test_a_checkout_of_a_cancelled_event_is_blocked_as_closed(cancelled):
    shopper = make_participant()
    response = checkout(client_for(shopper), [cancelled], 10000)
    body = refused(response, 409, "CHECKOUT_BLOCKED")
    assert body["blocking"][0]["code"] == "REGISTRATION_CLOSED"
    assert body["blocking"][0]["message"] == "This event has been cancelled."


def test_the_registration_dry_run_agrees_with_the_checkout(cancelled):
    shopper = make_participant()
    response = send(
        client_for(shopper), "POST", "/api/registrations/validate", {"events": [{"event": cancelled.slug}]}
    )
    assert response.status_code == 200
    blocking = response.json()["blocking"]
    assert [b["code"] for b in blocking] == ["REGISTRATION_CLOSED"]


def test_a_cancelled_event_stays_public_flagged_cancelled_with_its_registration_off(cancelled):
    anonymous = client_for()
    detail = anonymous.get(f"/api/events/{cancelled.slug}").json()["event"]
    assert detail["cancelled"] is True and detail["registration_open"] is False
    assert "cancel_reason" not in detail and "reason" not in detail
    listed = anonymous.get("/api/events").json()["results"]
    assert [row["cancelled"] for row in listed if row["slug"] == cancelled.slug] == [True]
    assert cancelled.cancel_reason not in anonymous.get(f"/api/events/{cancelled.slug}").content.decode()


def test_an_event_that_is_not_cancelled_is_public_and_open_as_before(admin):
    event = make_event()
    detail = client_for().get(f"/api/events/{event.slug}").json()["event"]
    assert detail["cancelled"] is False and detail["registration_open"] is True


# --- The progress read and the Admin payloads ---------------------------------------------------------------------


def test_the_progress_read_is_null_before_and_the_body_after(admin):
    _, client = admin
    event = make_event()
    assert send(client, "GET", _url(event, "cancellation")).json() == {"ok": True, "cancellation": None}
    assert send(client, "POST", _url(event), _body(event)).status_code == 202
    body = send(client, "GET", _url(event, "cancellation")).json()["cancellation"]
    assert body["reason"] == "The venue is unavailable." and body["completed_at"] is None
    refused(send(client, "GET", "/api/admin/events/999999/cancellation"), 404, "NOT_FOUND")


def test_the_admin_event_payload_and_list_show_the_marker(admin, cancelled):
    _, client = admin
    detail = send(client, "GET", f"/api/admin/events/{cancelled.pk}").json()["event"]
    assert detail["cancelled_at"] is not None and detail["cancel_reason"] == "The venue is unavailable."
    assert detail["cancellation_completed_at"] is None
    rows = send(client, "GET", "/api/admin/events").json()["results"]
    assert [row["cancelled_at"] is not None for row in rows if row["id"] == cancelled.pk] == [True]


def test_a_blocked_provider_unit_is_listed_by_the_progress_read(admin, cancelled):
    def blocked(event):
        return [
            {"ref": "RG-ABCDEFGH", "code": "REVERSAL_PENDING", "message": "A reversal request is pending."}
        ]

    cancellation.register_blocked(blocked)
    try:
        _, client = admin
        body = send(client, "GET", _url(cancelled, "cancellation")).json()["cancellation"]
        assert body["blocked"] == [
            {"ref": "RG-ABCDEFGH", "code": "REVERSAL_PENDING", "message": "A reversal request is pending."}
        ]
    finally:
        cancellation.unregister(blocked)


# --- Hooks: the in-transaction result is audited, an after-commit fault never undoes the marker -------------------


def test_an_in_transaction_hook_failure_rolls_the_marker_back(admin):
    _, client = admin
    event = make_event()

    def boom(context):
        raise RuntimeError("a hook failed")

    cancellation.register_in_transaction(boom)
    try:
        assert send(client, "POST", _url(event), _body(event)).status_code == 500
    finally:
        cancellation.unregister(boom)
    assert _reload(event).cancelled_at is None and not _cancelled_audit(event).exists()


def test_the_after_commit_hook_runs_and_a_fault_in_it_is_logged_not_raised(
    admin, django_capture_on_commit_callbacks, caplog
):
    _, client = admin
    event = make_event()
    kicked: list[int] = []

    def kick(row):
        kicked.append(row.pk)

    def broken(row):
        raise RuntimeError("the kick failed")

    cancellation.register_after_commit(broken)
    cancellation.register_after_commit(kick)
    try:
        with django_capture_on_commit_callbacks(execute=True):
            response = send(client, "POST", _url(event), _body(event))
        assert response.status_code == 202
    finally:
        cancellation.unregister(broken)
        cancellation.unregister(kick)
    assert kicked == [event.pk]
    assert "after-commit hook failed" in caplog.text
    assert _reload(event).cancelled_at is not None


def test_a_correlation_id_ties_the_marker_and_the_market_audit_rows(admin, busy):
    _, client = admin
    event, *_ = busy
    assert send(client, "POST", _url(event), _body(event)).status_code == 202
    marker = _cancelled_audit(event).get()
    related = AuditLog.objects.filter(correlation_id=marker.correlation_id).values_list("action", flat=True)
    assert {"predictions.market_closed", "predictions.market_voided"} <= set(related)
    assert isinstance(marker.correlation_id, uuid.UUID)
