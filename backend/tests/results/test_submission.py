# ruff: noqa: S101, E501  (test assertions)
"""Results submission (plan 4.6f RF-5, RF-6, RF-19, RF-21; T-1 to T-3, T-14; FR-REG-38, FR-REG-39, FR-PRD-5)."""

from __future__ import annotations

import uuid

import pytest

from apps.accounts.models import Role
from apps.audit.actions import AuditAction
from apps.events import transition_hooks
from apps.events.models import EventState, RegisterableEvent
from apps.ledger.models import LedgerEntry
from apps.predictions.models import Market
from apps.registrations import checkout
from apps.registrations import selection as payload
from apps.registrations.models import Registration
from apps.results.models import EventResult, ResultPlacement
from tests.ledger.helpers import make_staff
from tests.payments.schema_helpers import insert_payment
from tests.predictions.helpers import new_market
from tests.registrations.helpers import make_event, make_participant, planted
from tests.results.helpers import (
    audit_rows,
    client_for,
    confirmed_in,
    coordinator_of,
    live_event,
    make_account,
    post,
    submit,
    url,
)

pytestmark = pytest.mark.django_db


def _admin_client():
    return client_for(make_account(Role.ADMIN))


def _rows(event):
    return EventResult.objects.filter(event_id=event.pk).count(), ResultPlacement.objects.count()


def _state(event) -> str:
    return RegisterableEvent.objects.get(pk=event.pk).state


def _problem(response, status=400, code="VALIDATION_FAILED") -> dict:
    assert response.status_code == status, response.content
    body = response.json()
    assert body["ok"] is False and body["code"] == code, body
    return body


# --- T-1 ---------------------------------------------------------------------------------------------------


@pytest.mark.srs("FR-REG-38", "FR-REG-39")
@pytest.mark.srs("FR-REG-38", "FR-REG-39", scope="infrastructure")
def test_an_admin_submits_the_first_revision_and_the_event_moves_with_no_coin():
    event = live_event()
    (a, ra), (b, rb), (c, rc) = (confirmed_in(event) for _ in range(3))
    before_entries = LedgerEntry.objects.count()
    response = submit(_admin_client(), event, [rb, ra, rc], notes="Close finish.")
    assert response.status_code == 201, response.content
    body = response.json()
    assert body["result"]["revision"] == 1 and body["event"]["state"] == "RESULTS_PENDING"
    assert _state(event) == EventState.RESULTS_PENDING
    result = EventResult.objects.get(event_id=event.pk)
    assert (result.revision, result.notes, result.superseded_at, result.reason) == (
        1,
        "Close finish.",
        None,
        "Final standings",
    )
    positions = list(
        ResultPlacement.objects.filter(result=result)
        .order_by("position")
        .values_list("registration__ref", "position")
    )
    assert positions == [(rb.ref, 1), (ra.ref, 2), (rc.ref, 3)]
    assert LedgerEntry.objects.count() == before_entries  # FR-REG-39: no coin moves on submission
    moved = audit_rows(AuditAction.EVENT_STATE_CHANGED, event).get()
    assert (moved.previous_status, moved.new_status, moved.reason) == (
        "LIVE",
        "RESULTS_PENDING",
        "Final standings",
    )
    assert moved.metadata == {"expected_state": "LIVE", "cause": "results_submitted"}
    row = audit_rows(AuditAction.RESULTS_SUBMITTED, event).get()
    assert row.metadata == {"revision": 1, "placements": 3, "supersedes": "", "voided_held": 0}
    assert row.target_id == result.ref and row.reason == "Final standings"


@pytest.mark.srs("FR-REG-38")
@pytest.mark.srs("FR-REG-38", scope="infrastructure")
def test_a_coordinator_assigned_to_the_event_submits_and_a_foreign_one_is_refused():
    event, other = live_event(), live_event()
    _, registration = confirmed_in(event)
    mine = client_for(coordinator_of(event))
    foreign = client_for(coordinator_of(other))
    refused = submit(foreign, event, [registration])
    assert refused.status_code == 403 and _rows(event) == (0, 0) and _state(event) == "LIVE"
    done = submit(mine, event, [registration])
    assert done.status_code == 201, done.content
    assert audit_rows(AuditAction.RESULTS_SUBMITTED, event).get().actor_role == Role.EVENT_COORDINATOR


@pytest.mark.srs("FR-RBAC-3", scope="infrastructure")
@pytest.mark.parametrize(
    "role", [Role.VOLUNTEER, Role.COIN_MANAGER, Role.PARTICIPANT, Role.VENDOR, Role.SIDEQUEST_MANAGER]
)
def test_every_other_role_is_403_before_the_body_is_read(role):
    event = live_event()
    client = client_for(make_account(role))
    for body in ({}, {"junk": 1}, {"placements": "x"}):
        refused = post(client, url(event), body)
        assert refused.status_code == 403 and refused.json()["code"] == "FORBIDDEN"
    assert post(client_for(), url(event), {}).status_code in (401, 403)
    assert _rows(event) == (0, 0) and _state(event) == "LIVE"


@pytest.mark.srs("FR-REG-38", scope="infrastructure")
@pytest.mark.parametrize("reason", [None, "", "   "])
def test_a_reason_is_required_on_the_first_revision_too(reason):
    event = live_event()
    _, registration = confirmed_in(event)
    body = {"expected_revision": 0, "placements": [{"position": 1, "registration": registration.ref}]}
    if reason is not None:
        body["reason"] = reason
    errors = _problem(post(_admin_client(), url(event), body))["errors"]
    assert "reason" in errors and _rows(event) == (0, 0) and _state(event) == "LIVE"


@pytest.mark.srs("FR-REG-38", scope="infrastructure")
@pytest.mark.parametrize(
    "state", ["REGISTRATION_OPEN", "REGISTRATION_CLOSED", "ADMIN_FINALIZED", "SETTLED", "DRAFT"]
)
def test_a_state_other_than_live_or_results_pending_is_409_with_a_reason_name(state):
    event = make_event(state=state, fee=0)
    _, registration = confirmed_in(event)
    body = _problem(submit(_admin_client(), event, [registration]), 409)
    assert body["reason"] == "EVENT_STATE" and "event" in body["errors"] and _state(event) == state


def test_a_cancelled_event_refuses_a_submission():
    """ED-10: the marker is 4.6d1's real cancelled_at column on RegisterableEvent."""
    from django.utils import timezone

    from apps.accounts.models import Account, Role
    from apps.events.models import RegisterableEvent

    event = live_event()
    _, registration = confirmed_in(event)
    client = _admin_client()
    admin = Account.objects.filter(role=Role.ADMIN).order_by("id").first()
    assert admin is not None
    RegisterableEvent.objects.filter(pk=event.pk).update(
        cancelled_at=timezone.now(),
        cancelled_by=admin,
        cancel_reason="Cancelled",
    )
    assert _problem(submit(client, event, [registration]), 409)["reason"] == "EVENT_CANCELLED"
    assert _rows(event) == (0, 0) and _state(event) == "LIVE"


def test_a_mismatched_or_mixed_entrant_shape_is_refused():
    solo = live_event()
    _, reg = confirmed_in(solo)
    team_ev = live_event(participation_mode="TEAM", min_team_size=2, max_team_size=4)
    client = _admin_client()
    # Team key on a SOLO event -> 400
    body_solo = _problem(
        post(
            client,
            url(solo),
            {"expected_revision": 0, "placements": [{"position": 1, "team": "TM-AAAAAAAA"}], "reason": "r"},
        ),
        400,
    )
    assert "placements[0].registration" in body_solo["errors"]
    # Registration key on a TEAM event -> 400
    body_team = _problem(
        post(
            client,
            url(team_ev),
            {"expected_revision": 0, "placements": [{"position": 1, "registration": reg.ref}], "reason": "r"},
        ),
        400,
    )
    assert "placements[0].team" in body_team["errors"]
    # Mixing team and registration in one submission -> 400 before DB read
    mixed = _problem(
        post(
            client,
            url(solo),
            {
                "expected_revision": 0,
                "placements": [
                    {"position": 1, "registration": reg.ref},
                    {"position": 2, "team": "TM-AAAAAAAA"},
                ],
                "reason": "r",
            },
        ),
        400,
    )
    assert "placements" in mixed["errors"]


# --- T-3 ---------------------------------------------------------------------------------------------------


def _world(n=3):
    event = live_event()
    regs = [confirmed_in(event)[1] for _ in range(n)]
    return event, regs


def test_positions_must_be_unique_and_contiguous_and_an_entrant_appears_once():
    event, (a, b, c) = _world()
    client = _admin_client()
    base = {"expected_revision": 0, "reason": "r"}
    cases = {
        "duplicate position": [
            {"position": 1, "registration": a.ref},
            {"position": 1, "registration": b.ref},
        ],
        "gap": [{"position": 1, "registration": a.ref}, {"position": 3, "registration": b.ref}],
        "starts at 2": [{"position": 2, "registration": a.ref}],
        "same entrant twice": [
            {"position": 1, "registration": a.ref},
            {"position": 2, "registration": a.ref},
        ],
        "zero": [{"position": 0, "registration": a.ref}],
        "boolean position": [{"position": True, "registration": a.ref}],
        "unknown key": [{"position": 1, "registration": a.ref, "team": "TM-AAAAAAAA"}],
        "not an object": ["x"],
    }
    for name, placements in cases.items():
        body = _problem(post(client, url(event), {**base, "placements": placements}))
        assert body["errors"], name
    assert _rows(event) == (0, 0) and _state(event) == "LIVE"


def test_more_than_fifty_placements_nul_and_non_ascii_refs_are_400_never_500():
    event, (a, *_rest) = _world()
    client = _admin_client()
    too_many = [{"position": i, "registration": a.ref} for i in range(1, 52)]
    assert (
        "placements"
        in _problem(
            post(client, url(event), {"expected_revision": 0, "reason": "r", "placements": too_many})
        )["errors"]
    )
    for bad in ("RG-\x00AAAAAAA", "RG-ÀÀÀÀÀÀÀÀ", a.ref + "\n", "rg-" + a.ref[3:], "x" * 5000):
        body = _problem(
            post(
                client,
                url(event),
                {"expected_revision": 0, "reason": "r", "placements": [{"position": 1, "registration": bad}]},
            )
        )
        assert "placements[0].registration" in body["errors"]
    raw = post(client, url(event), raw=b'{"reason": "r\\u0000", "expected_revision": 0, "placements": []}')
    assert raw.status_code == 400
    assert post(client, url(event), raw=b"[1, 2]").status_code == 400
    assert post(client, url(event), raw=b"not json").status_code == 400
    assert _rows(event) == (0, 0)


def test_a_registration_of_another_event_is_400_and_one_that_is_not_live_is_eligibility_failed_with_a_reason():
    event, (a, b, c) = _world()
    other = live_event()
    _, foreign = confirmed_in(other)
    client = _admin_client()
    body = _problem(submit(client, event, [foreign]))
    assert "placements[0].registration" in body["errors"] and "reason" not in body
    for state, extra in (
        ("VOID", {"void_reason": "ORDER_EXPIRED", "voided_at": "now()"}),
        ("CANCELLED", {}),
        ("PENDING_TEAM_CONFIRMATION", {}),
    ):
        participant = make_participant()
        planted_row = confirmed_in(event)[1]
        if state == "VOID":
            planted(
                [
                    (
                        "UPDATE registrations_registration SET state = 'VOID', void_reason = 'ORDER_EXPIRED', voided_at = now(), confirmed_at = NULL, base_coins_awarded = NULL, qr_token = NULL WHERE id = %s",
                        [planted_row.pk],
                    )
                ]
            )
        elif state == "CANCELLED":
            planted(
                [
                    (
                        "UPDATE registrations_registration SET state = 'CANCELLED', "
                        "cancelled_at = statement_timestamp(), cancelled_by_id = participant_id, "
                        "cancellation_reason = 'Cancelled' WHERE id = %s",
                        [planted_row.pk],
                    )
                ]
            )
        else:
            planted(
                [
                    (
                        "UPDATE registrations_registration SET state = 'PENDING_TEAM_CONFIRMATION', "
                        "held_reason = 'TEAM_SIZE', held_at = statement_timestamp(), "
                        "confirmed_at = NULL, base_coins_awarded = NULL, qr_token = NULL WHERE id = %s",
                        [planted_row.pk],
                    )
                ]
            )
        body = _problem(submit(client, event, [planted_row]), 409, "ELIGIBILITY_FAILED")
        assert body["reason"] == "PLACEMENT_NOT_LIVE" and "placements[0].registration" in body["errors"], (
            state
        )
        del participant, extra
    assert _rows(event) == (0, 0) and _state(event) == "LIVE"


def test_an_empty_list_needs_a_note_and_is_allowed_with_one():
    event = live_event()
    client = _admin_client()
    body = {"expected_revision": 0, "placements": [], "reason": "A workshop has no placings."}
    assert "notes" in _problem(post(client, url(event), body))["errors"]
    done = post(client, url(event), {**body, "notes": "Workshop: no competition."})
    assert done.status_code == 201 and _state(event) == "RESULTS_PENDING"
    assert EventResult.objects.get(event_id=event.pk).notes == "Workshop: no competition."
    assert ResultPlacement.objects.count() == 0


def test_a_resubmission_supersedes_and_a_stale_revision_is_409():
    event, (a, b, c) = _world()
    client = _admin_client()
    assert submit(client, event, [a, b]).status_code == 201
    stale = _problem(submit(client, event, [b, a], revision=0), 409)
    assert stale["reason"] == "STALE_REVISION" and stale["current_revision"] == 1
    assert _problem(submit(client, event, [b, a], revision=5), 409)["reason"] == "STALE_REVISION"
    done = submit(client, event, [b, a, c], revision=1, reason="Corrected order")
    assert done.status_code == 201 and done.json()["result"]["revision"] == 2
    first, second = EventResult.objects.filter(event_id=event.pk).order_by("revision")
    assert first.superseded_at is not None and second.superseded_at is None
    assert (
        _state(event) == EventState.RESULTS_PENDING
        and RegisterableEvent.objects.get(pk=event.pk).version == event.version + 1
    )
    row = audit_rows(AuditAction.RESULTS_SUBMITTED, event).order_by("-id").first()
    assert row.metadata["supersedes"] == first.ref and row.metadata["revision"] == 2
    assert audit_rows(AuditAction.EVENT_STATE_CHANGED, event).count() == 1  # the resubmission is not a move
    assert _problem(submit(client, event, [a], revision=2, reason=""), 400)["errors"]["reason"]


def test_the_generic_transition_refuses_the_edge_and_names_the_endpoint():
    event, _ = _world()
    client = _admin_client()
    body = {"to": "RESULTS_PENDING", "expected_state": "LIVE", "reason": "Skip"}
    refused = post(client, f"/api/admin/events/{event.pk}/transition", body)
    assert refused.status_code == 400 and "Submit the event's results" in refused.json()["errors"]["to"]
    assert _state(event) == "LIVE"


# --- T-2: the move's hooks -----------------------------------------------------------------------------------


@pytest.mark.srs("FR-PRD-5", scope="infrastructure")
def test_the_move_closes_every_open_market_in_the_same_transaction_at_no_cost():
    event, (a, b, _c) = _world()
    market = new_market(make_staff(Role.ADMIN), event)
    assert Market.objects.get(pk=market.pk).state == "OPEN"
    assert submit(_admin_client(), event, [a, b]).status_code == 201
    assert Market.objects.get(pk=market.pk).state == "CLOSED"


def test_a_hook_that_fails_rolls_the_whole_submission_back():
    event, (a, _b, _c) = _world()

    def explode(_event):
        raise RuntimeError("hook fault")

    transition_hooks.register("RESULTS_PENDING", explode)
    try:
        assert submit(_admin_client(), event, [a]).status_code == 500
    finally:
        transition_hooks.unregister("RESULTS_PENDING", explode)
    assert _rows(event) == (0, 0) and _state(event) == "LIVE"
    assert not audit_rows(AuditAction.RESULTS_SUBMITTED, event).exists()


def test_the_hooks_run_after_the_blockers_and_never_when_a_blocker_refuses():
    from apps.events import blockers

    event, (a, _b, _c) = _world()
    calls = []
    hook = lambda e: calls.append(("hook", e.state))  # noqa: E731
    provider = lambda e: calls.append(("provider", e.state)) or [blockers.Blocker("probe.x", 1, "Blocked.")]  # noqa: E731
    transition_hooks.register("RESULTS_PENDING", hook)
    blockers.register("RESULTS_PENDING", provider)
    try:
        body = _problem(submit(_admin_client(), event, [a]))
        assert body["reason"] == "BLOCKED" and body["blockers"][0]["kind"] == "probe.x"
        assert calls == [("provider", "LIVE")]  # the hook did not run
        blockers.unregister("RESULTS_PENDING", provider)
        provider = lambda e: calls.append(("provider", e.state)) or []  # noqa: E731
        blockers.register("RESULTS_PENDING", provider)
        calls.clear()
        assert submit(_admin_client(), event, [a]).status_code == 201
        assert calls == [("provider", "LIVE"), ("hook", "LIVE")]
    finally:
        transition_hooks.unregister("RESULTS_PENDING", hook)
        blockers.unregister("RESULTS_PENDING", provider)


def test_a_resubmission_runs_no_provider_and_no_hook():
    from apps.events import blockers

    event, (a, b, _c) = _world()
    assert submit(_admin_client(), event, [a]).status_code == 201
    calls = []
    hook = lambda e: calls.append("hook")  # noqa: E731
    provider = lambda e: calls.append("provider") or []  # noqa: E731
    transition_hooks.register("RESULTS_PENDING", hook)
    blockers.register("RESULTS_PENDING", provider)
    try:
        assert submit(_admin_client(), event, [b], revision=1).status_code == 201
    finally:
        transition_hooks.unregister("RESULTS_PENDING", hook)
        blockers.unregister("RESULTS_PENDING", provider)
    assert calls == []


# --- T-14: open orders ----------------------------------------------------------------------------------------


def _awaiting_order(event, *, payment: str | None):
    payer = make_participant()
    order = checkout.submit(
        payer_id=payer.pk,
        entries=payload.Selection((payload.Entry(event.slug, None),), event.fee_amount),
        request_key=f"world-{uuid.uuid4().hex[:20]}",
        correlation_id=uuid.uuid4(),
    ).order
    if payment:
        insert_payment(
            payer.pk, target_type="REGISTRATION_ORDER", flow="REGISTRATION", target_id=order.pk, state=payment
        )
    return order


@pytest.mark.srs("FR-REG-34", scope="infrastructure")
def test_an_awaiting_order_with_a_live_payment_blocks_the_submission_and_a_failed_one_does_not():
    event = make_event(fee=5000, state="REGISTRATION_OPEN")
    _, registration = confirmed_in(event)
    order = _awaiting_order(event, payment="INITIATED")
    idle = _awaiting_order(event, payment=None)  # no live payment: expires on its own, not listed
    RegisterableEvent.objects.filter(pk=event.pk).update(state="LIVE")
    client = _admin_client()
    body = _problem(submit(client, event, [registration]))
    (blocker,) = body["blockers"]
    assert body["reason"] == "BLOCKED" and blocker["kind"] == "results.open_orders"
    assert blocker["refs"] == [order.ref] and idle.ref not in blocker["refs"] and blocker["count"] == 1
    assert _state(event) == "LIVE" and _rows(event) == (0, 0)
    planted(
        [
            (
                "UPDATE registrations_registrationorder SET state = 'FAILED', failed_at = now() WHERE id = %s",
                [order.pk],
            ),
            (
                "UPDATE registrations_capacityreservation SET state = 'RELEASED', resolved_at = now(), "
                "release_reason = 'ORDER_FAILED' WHERE order_id = %s",
                [order.pk],
            ),
            (
                "UPDATE registrations_registration SET state = 'VOID', void_reason = 'ORDER_FAILED', "
                "voided_at = now() WHERE order_id = %s",
                [order.pk],
            ),
        ]
    )
    assert submit(client, event, [registration]).status_code == 201


def test_a_provider_fault_is_500_and_nothing_is_written():
    from apps.events import blockers

    event, (a, _b, _c) = _world()

    def broken(_event):
        raise RuntimeError("provider fault")

    blockers.register("RESULTS_PENDING", broken)
    try:
        response = submit(_admin_client(), event, [a])
    finally:
        blockers.unregister("RESULTS_PENDING", broken)
    assert response.status_code == 500 and response.json()["code"] == "SERVER_ERROR"
    assert _rows(event) == (0, 0) and _state(event) == "LIVE"


# --- reads -----------------------------------------------------------------------------------------------------


def test_the_results_read_shows_only_a_name_and_a_unique_user_id_and_is_scoped():
    event, (a, b, _c) = _world()
    client = _admin_client()
    assert submit(client, event, [a, b]).status_code == 201
    page = client.get(url(event))
    assert page.status_code == 200 and page["Cache-Control"] == "private, no-store"
    body = page.json()
    assert body["current"]["revision"] == 1 and len(body["current"]["placements"]) == 2
    text = page.content.decode()
    for banned in ("@example.com", "sap_id", "mobile", "gender", "emergency", "medical", "accessib"):
        assert banned not in text.lower()
    assert set(body["current"]["placements"][0]["participant"]) == {"name", "unique_user_id"}
    foreign = client_for(coordinator_of(live_event()))
    assert foreign.get(url(event)).status_code == 403
    assert client_for(make_account(Role.VOLUNTEER)).get(url(event)).status_code == 403
    assert client_for(coordinator_of(event)).get(url(event)).status_code == 200


def test_the_candidates_read_is_scoped_paged_and_minimal():
    event, regs = _world(4)
    planted(
        [
            (
                "UPDATE registrations_registration SET state = 'CANCELLED', "
                "cancelled_at = statement_timestamp(), cancelled_by_id = participant_id, "
                "cancellation_reason = 'Cancelled' WHERE id = %s",
                [regs[3].pk],
            )
        ]
    )
    client = _admin_client()
    page = client.get(url(event, "results/candidates"))
    body = page.json()
    assert page.status_code == 200 and len(body["results"]) == 3
    assert {r["registration"] for r in body["results"]} == {r.ref for r in regs[:3]}
    assert set(body["results"][0]) == {"registration", "participant", "state", "checked_in"}
    found = client.get(url(event, "results/candidates") + f"?q={regs[0].ref}").json()["results"]
    assert [r["registration"] for r in found] == [regs[0].ref]
    assert client.get(url(event, "results/candidates") + "?q=%00").status_code == 400
    assert client.get(url(event, "results/candidates") + "?q=" + "x" * 101).status_code == 400
    assert client_for(coordinator_of(live_event())).get(url(event, "results/candidates")).status_code == 403
    assert client_for(make_account(Role.VOLUNTEER)).get(url(event, "results/candidates")).status_code == 403
    assert Registration.objects.filter(event_id=event.pk).count() == 4
