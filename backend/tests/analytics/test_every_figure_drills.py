"""AT-ANL-06 / FR-ANL-3: every dashboard figure, in every group, drills to records that reconcile with it.

The walk reads each group, follows each figure's drill to the API behind that portal route and compares by the
figure's unit. A new figure with no drill, or a drill whose records do not add up to it, fails here.

The one exception is named below: the per-gender accommodation cells (and the housed total when the split is
suppressed) carry no drill, because listing the people of one gender would undo the suppression (AN-8a) and
gender is restricted to the warden export (FR-ACM-9). So AT-ANL-06 is cited at infrastructure scope.
"""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from django.core.cache import cache
from django.utils import timezone

from apps.accounts.models import Account, AccountState, ParticipantType, Role
from apps.analytics.reports import datasets
from apps.notifications.models import EmailLog, EmailState
from apps.payments.models import Payment, WebhookReceipt
from tests.accounts.auth_api import account
from tests.analytics.world import GROUPS, admin_api, by_key, confirmed_redemption, group, seed_world
from tests.payments.conftest import _fake_gateway  # noqa: F401

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

NO_DRILL_PREFIX = "accommodation.housed.gender."
# route of a drill -> the API that screen reads
RECORDS_PREFIX = "/reports/records/"
OWN_PAGES = {
    "/reports/redemptions": "/api/admin/analytics/redemptions",
    "/reports/issued-coins": "/api/admin/analytics/issued-coins",
}
# the walk proves reconciliation on real rows, not on zeros
NOT_ZERO = (
    "registrations.total",
    "registrations.team",
    "orders.paid",
    "orders.average_events",
    "orders.blocked_checkouts",
    "orders.reservations.",
    "revenue.total",
    "revenue.event.",
    "payments.REGISTRATION.pending",
    "coins.issued",
    "coins.removed",
    "coins.redeemed",
    "coins.in_circulation",
    "coins.held",
    "coins.spendable",
    "coins.purchased",
    "coins.earned",
    "coins.inventory_value",
    "predictions.open",
    "predictions.staked",
    "predictions.held_coins",
    "vendors.redemptions",
    "vendors.low_stock",
    "vendors.out_of_stock",
    "accommodation.confirmed",
    "accommodation.housed",
    "accounts.participants",
    "accounts.external",
    "accounts.pending_approval",
    "accounts.staff",
    "health.pending_adjustments",
    "health.pending_reversals",
    "health.holds.",
    "health.failed_emails",
    "health.unprocessed_webhooks",
    "teams.formed",
    "teams.invitations_outstanding",
    "teams.at_risk",
    "attendance.confirmed",
    "attendance.checked_in",
    "attendance.rate",
    "attendance.method.",
    "attendance.event.",
    "sidequest.attempts",
    "sidequest.attempts_per_participant_day",
    "sidequest.active.",
    "sidequest.tier.",
    "sidequest.flag_rate",
    "sidequest.unresolved_flags",
)


@pytest.fixture(autouse=True)
def _clean_limiter_store():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def team_on(monkeypatch):
    from apps.registrations import features

    monkeypatch.setattr(features, "TEAM_CHECKOUT_ENABLED", True)


def records_of(api, drill: dict) -> dict:
    route = drill["route"]
    if route.startswith(RECORDS_PREFIX):
        path = "/api/admin/analytics/records/" + route.removeprefix(RECORDS_PREFIX)
    else:
        path = OWN_PAGES[route]
    cache.clear()  # the walk is far over the 120-a-minute analytics limit
    response = api.client.get(path, drill["params"])
    assert response.status_code == 200, (drill, response.content)
    return response.json()


def reconciled(figure: dict, body: dict):
    unit, count = figure["unit"], body["count"]
    if unit == "count":
        return count
    if unit in ("coins", "paise"):
        return body.get("total_coins", body.get("total"))
    if unit == "percent":
        return None if count == 0 else round(100 * body["matched"] / count, 1)
    if unit == "ratio":
        return None if count == 0 else round(body["total"] / count, 2)
    raise AssertionError(f"a new unit needs a reconciliation rule: {figure}")


def walk(api) -> dict[str, object]:
    values = {}
    for name in GROUPS:
        for figure in group(api, name)["figures"]:
            key, value = figure["key"], figure["value"]
            values[key] = value
            if not figure["available"]:
                continue
            if figure["drill"] is None:
                suppressed = key == "accommodation.housed" and not isinstance(value, int)
                assert key.startswith(NO_DRILL_PREFIX) or suppressed, f"{key} has no drill (FR-ANL-3)"
                continue
            body = records_of(api, figure["drill"])
            empty_ratio = figure["unit"] == "ratio" and body["count"] == 0 and value in (0, None)
            assert empty_ratio or reconciled(figure, body) == value, figure
    return values


def rich_world(settings, tmp_path, monkeypatch) -> None:
    """Something behind each family of figures, built through the services."""
    from apps.ledger.types import EntryType
    from apps.sidequest import clock as sidequest_clock
    from tests.attendance.helpers import Desk, confirmed_in, live_event, staff_member
    from tests.ledger.correction_helpers import adjust, admin, manager, reverse, set_threshold
    from tests.ledger.helpers import credit, make_participant
    from tests.redemption.world import make_scene
    from tests.registrations.helpers import checkout, client_for, make_event
    from tests.registrations.helpers import make_participant as reg_participant
    from tests.registrations.test_team_confirmation import build, pay
    from tests.sidequest.test_review_flags_and_evidence import _flag_multipart, _submitted
    from tests.sidequest.world import World, ist, signed_in

    seed_world(scale=2)
    # teams and money: one paid and confirmed team, one with a payment started and not finished
    _leader, _invitees, _event, client, order_ref, _team = build(2, reward=50)
    pay(client, order_ref)
    _leader, _invitees, _event, client, order_ref, _team = build(1, accept=False)
    from tests.payments.helpers import new_key, post

    started = post(
        client,
        "/api/payments/initiate",
        {"target_type": "REGISTRATION_ORDER", "target_id": order_ref},
        HTTP_IDEMPOTENCY_KEY=new_key(),
    )
    assert started.status_code == 201, started.content
    # a blocked checkout
    closed = make_event(state="REGISTRATION_CLOSED")
    assert checkout(client_for(reg_participant()), [closed], 0).status_code == 409
    # stock, corrections, holds
    make_scene(price=70, stock=0, funds=100)
    confirmed_redemption(make_scene(price=40, funds=300))
    set_threshold(admin(), 10)
    person = make_participant()
    entry = credit(person, 500, EntryType.QUEST_REWARD)
    adjust(manager(), person, amount=50)  # waits for approval
    reverse(manager(), entry.ref)  # waits for approval
    # accounts
    waiting = account()
    Account.objects.filter(pk=waiting.pk).update(
        participant_type=ParticipantType.EXTERNAL, state=AccountState.PENDING_APPROVAL
    )
    account(role=Role.VOLUNTEER)
    # operations
    EmailLog.objects.create(
        recipient="walk-failed@example.test",
        template="password_changed",
        trigger="t",
        state=EmailState.FAILED,
        attempts=1,
        correlation_id=uuid.uuid4(),
    )
    WebhookReceipt.objects.create(
        provider="fake",
        event_key="walk-stale",
        payment=Payment.objects.get(ref=started.json()["payment"]["id"]),
        source="WEBHOOK",
        event_kind="CAPTURED",
        outcome="RECEIVED",
        raw_body=b"{}",
        body_sha256="0" * 64,
        body_bytes=2,
        signature="synthetic",
        received_at=timezone.now() - timedelta(minutes=11),  # past the ten minutes a webhook may wait
    )
    # attendance
    event = live_event()
    desk = Desk(staff_member(Role.EVENT_COORDINATOR, event), event)
    _participant, registration = confirmed_in(event)
    assert desk.scan(registration).status_code == 200
    # sidequest: one submitted and flagged attempt
    settings.PRIVATE_MEDIA_ROOT = str(tmp_path / "private-media")
    monkeypatch.setattr(sidequest_clock, "instant", lambda: ist(1, 10, 0))
    world = World()
    _p, attempt = _submitted(world)
    world.proctor(world.volunteer, session=True)
    assert _flag_multipart(signed_in(world.volunteer), attempt.ref).status_code == 201


@pytest.mark.srs("AT-ANL-06", "FR-ANL-3", scope="infrastructure")
@pytest.mark.usefixtures("team_on")
def test_every_dashboard_figure_drills_to_records_that_reconcile(db, settings, tmp_path, monkeypatch):
    rich_world(settings, tmp_path, monkeypatch)
    values = walk(admin_api())
    for wanted in NOT_ZERO:
        prefix = wanted.endswith(".")
        found = [v for k, v in values.items() if (k.startswith(wanted) if prefix else k == wanted)]
        assert any(found), f"the walk's world has nothing behind {wanted}"


def test_an_empty_platform_reconciles_too(db):
    walk(admin_api())


@pytest.mark.parametrize("name", sorted(datasets.DATASETS))
def test_each_record_list_needs_the_capability_that_covers_its_records(db, monkeypatch, name):
    """Were `VIEW_ANALYTICS` widened to every role, a volunteer still reads only what another capability
    of theirs covers (team rosters, attendance, attempts)."""
    from apps.access import capabilities
    from tests.access.helpers import signed_in

    needed = datasets.DATASETS[name].capability
    monkeypatch.setitem(
        capabilities.CAPABILITY_ROLES, capabilities.Capability.VIEW_ANALYTICS, frozenset(Role.values)
    )
    volunteer = signed_in(account(role=Role.VOLUNTEER))
    allowed = Role.VOLUNTEER in capabilities.CAPABILITY_ROLES[needed]
    response = volunteer.client.get(f"/api/admin/analytics/records/{name}")
    if allowed:
        assert response.status_code in (200, 400), response.content
    else:
        assert response.status_code == 403, response.content


def test_a_record_list_is_for_analytics_viewers_only(db):
    from tests.access.helpers import signed_in

    participant = signed_in(account(role=Role.PARTICIPANT))
    assert participant.client.get("/api/admin/analytics/records/registrations").status_code == 403
    assert admin_api().client.get("/api/admin/analytics/records/nothing").status_code == 404


@pytest.mark.parametrize(
    ("name", "query", "field"),
    [
        ("registrations", {"state": "NOPE"}, "state"),
        ("registrations", {"gender": "F"}, "gender"),
        ("applications", {"gender": "F"}, "gender"),
        ("housed", {"gender": "F"}, "gender"),
        ("accounts", {"email": "someone"}, "email"),
        ("ledger", {}, "set"),
        ("balances", {}, "measure"),
        ("holds", {"bucket": "lt_5_minutes"}, "as_of"),
        ("reservations", {"bucket": "lt_5_minutes", "as_of": "today"}, "as_of"),
        ("teams", {"set": "at_risk"}, "as_of"),
        ("webhooks", {"as_of": "0001-01-01T00:00:00+00:00"}, "as_of"),
        ("indicator", {"kind": "topup_velocity"}, "from"),
        ("blocked-checkouts", {"event": "x"}, "event"),
    ],
)
def test_a_bad_or_unknown_filter_is_400_and_names_the_field(db, name, query, field):
    response = admin_api().client.get(f"/api/admin/analytics/records/{name}", query)
    assert response.status_code == 400, response.content
    assert field in response.json()["errors"]


def test_the_record_lists_are_paged_and_carry_no_contact_detail_or_gender(
    db, settings, tmp_path, monkeypatch
):
    from apps.registrations import features

    monkeypatch.setattr(features, "TEAM_CHECKOUT_ENABLED", True)
    rich_world(settings, tmp_path, monkeypatch)
    api = admin_api()
    url = "/api/admin/analytics/records/accounts"
    one = api.client.get(url, {"page_size": 2}).json()
    two = api.client.get(url, {"page_size": 2, "page": 2}).json()
    assert len(one["results"]) == 2 and one["count"] == two["count"] > 4 and one["computed_at"]
    assert not {r["account"] for r in one["results"]} & {r["account"] for r in two["results"]}
    # participants get names no staff member has, so that finding one in a list means a participant's
    for pk in Account.objects.filter(role=Role.PARTICIPANT).values_list("pk", flat=True):
        Account.objects.filter(pk=pk).update(full_name=f"Participant Name {pk:05d}")
    contact = [
        v
        for row in Account.objects.values("email", "mobile", "sap_id", "full_name", "role")
        for k, v in row.items()
        if v
        and (k in ("email", "mobile", "sap_id") or (k == "full_name" and row["role"] == Role.PARTICIPANT))
        and k != "role"
    ]
    assert contact
    seen = set()
    for name in GROUPS:
        for figure in group(api, name)["figures"]:
            drill = figure["drill"]
            if drill is None or not drill["route"].startswith(RECORDS_PREFIX):
                continue
            body = records_of(api, drill)
            seen.add(body["dataset"])
            text = str(body["results"])
            assert not [value for value in contact if value in text], body["dataset"]
            assert not {"gender", "email", "mobile", "sap_id"} & {c["key"] for c in body["columns"]}
    assert seen == set(datasets.DATASETS), set(datasets.DATASETS) ^ seen
    assert by_key(group(api, "accommodation"))["accommodation.housed"]["drill"] is not None
