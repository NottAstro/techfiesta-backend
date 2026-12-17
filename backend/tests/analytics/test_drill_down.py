"""AT-ANL-06 / FR-ANL-3: "every dashboard figure must be drillable to the underlying records".

A drill is a portal route plus filters. Each test seeds one record, reads the figure, then calls the API the
portal screen at that route reads, with the drill's own filters, and finds that record there.

Two drills do not reach their records (see the strict xfail at the end), so nothing here claims the whole
of AT-ANL-06: every citation is infrastructure scope.
"""

from __future__ import annotations

import json
import uuid

import pytest
from django.core.cache import cache

from apps.accounts.models import Account, AccountState, ParticipantType, Role
from apps.notifications.models import EmailState
from tests.analytics.world import admin_api, by_key, confirmed_redemption, group

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]
PARTIAL = pytest.mark.srs("AT-ANL-06", "FR-ANL-3", scope="infrastructure")


@pytest.fixture(autouse=True)
def _clean_limiter_store():
    cache.clear()
    yield
    cache.clear()


def drilled(api, figure: dict, route: str, path: str) -> dict:
    """The records behind `figure`: its drill must name `route`; `path` is that screen's list API."""
    assert figure["drill"]["route"] == route, figure
    response = api.client.get(path, figure["drill"]["params"])
    assert response.status_code == 200, response.content
    return response.json()


def holding(body, text: str) -> bool:
    return text in json.dumps(body)


@PARTIAL
def test_blocked_checkouts_drill_to_the_audit_rows(db):
    from apps.registrations import blocked_audit  # noqa: F401  (the writer under test)
    from tests.registrations.helpers import (
        all_immediate,
        checkout,
        client_for,
        make_event,
        make_participant,
    )

    event = make_event(state="REGISTRATION_CLOSED")
    assert checkout(client_for(make_participant()), [event], 0).status_code == 409
    all_immediate()
    api = admin_api()
    figure = by_key(group(api, "orders"))["orders.blocked_checkouts"]
    assert figure["value"] == 1
    body = drilled(api, figure, "/audit", "/api/admin/audit")
    # the filter is applied: the list is exactly the figure's own records, not the whole audit log
    assert body["count"] == figure["value"] == 1
    assert [row["action"] for row in body["results"]] == ["registration.checkout_blocked"]
    assert holding(body, event.ref)


@PARTIAL
def test_open_and_unresolved_markets_drill_to_the_market_list(db):
    from tests.predictions.helpers import admin, make_event, new_market

    market = new_market(admin(), make_event())
    api = admin_api()
    figures = by_key(group(api, "predictions"))
    for key in ("predictions.open", "predictions.unresolved"):
        assert figures[key]["value"] == 1
        assert holding(
            drilled(api, figures[key], "/predictions", "/api/admin/predictions/markets"), market.ref
        )


@PARTIAL
def test_low_and_out_of_stock_drill_to_the_stock_rows(db):
    from tests.redemption.world import make_scene

    scene = make_scene(price=70, stock=0, funds=100)
    api = admin_api()
    figures = by_key(group(api, "vendors"))
    for key in ("vendors.low_stock", "vendors.out_of_stock"):
        assert figures[key]["value"] == 1
        assert holding(drilled(api, figures[key], "/inventory", "/api/admin/inventory/stock"), scene.item.ref)


@PARTIAL
def test_each_accommodation_state_drills_to_exactly_its_applications(db):
    from tests.accommodation.world import make_application, nmims, open_booking

    open_booking(capacity=100)
    states = ("SUBMITTED", "PAID", "CONFIRMED", "REJECTED", "EXPIRED")
    made = {state: make_application(nmims(), (), state=state) for state in states}
    api = admin_api()
    figures = by_key(group(api, "accommodation"))
    for state, application in made.items():
        figure = figures[f"accommodation.{state.lower()}"]
        body = drilled(api, figure, "/accommodation/applications", "/api/admin/accommodation/applications")
        assert body["count"] == figure["value"] == 1, state
        assert holding(body, application.ref), state


@PARTIAL
def test_waiting_approvals_and_staff_figures_drill_to_the_accounts(db):
    from tests.accounts.auth_api import account

    waiting = account()
    Account.objects.filter(pk=waiting.pk).update(
        participant_type=ParticipantType.EXTERNAL, state=AccountState.PENDING_APPROVAL
    )
    staff = account(role=Role.VOLUNTEER)
    api = admin_api()
    figures = by_key(group(api, "accounts"))
    queue = drilled(api, figures["accounts.pending_approval"], "/approvals", "/api/admin/accounts/external")
    assert figures["accounts.pending_approval"]["value"] == 1 and holding(queue, waiting.email)
    listed = drilled(api, figures["accounts.staff"], "/accounts", "/api/admin/accounts")
    assert holding(listed, staff.email)
    assert figures["accounts.staff"]["value"] == Account.objects.exclude(role=Role.PARTICIPANT).count()


@PARTIAL
def test_pending_adjustments_and_reversals_drill_to_the_requests(db):
    from apps.ledger.types import EntryType
    from tests.ledger.correction_helpers import adjust, admin, manager, reverse, set_threshold
    from tests.ledger.helpers import credit, make_participant

    set_threshold(admin(), 10)
    p = make_participant()
    entry = credit(p, 500, EntryType.QUEST_REWARD)  # a top-up reversal needs gateway evidence
    pending = adjust(manager(), p, amount=50).request
    undo = reverse(manager(), entry.ref).request
    api = admin_api()
    figures = by_key(group(api, "health"))
    for key, path, ref in (
        ("health.pending_adjustments", "/api/admin/coins/adjustments", pending.ref),
        ("health.pending_reversals", "/api/admin/coins/reversals", undo.ref),
    ):
        assert figures[key]["value"] == 1, key
        assert holding(drilled(api, figures[key], "/coins/requests", path), ref), key


@PARTIAL
def test_failed_emails_drill_to_the_delivery_log(db):
    from apps.notifications.models import EmailLog

    api = admin_api()
    EmailLog.objects.create(
        recipient="drill-failed@example.test",
        template="password_changed",
        trigger="t",
        state=EmailState.FAILED,
        attempts=1,
        correlation_id=uuid.uuid4(),
    )
    figure = by_key(group(api, "health"))["health.failed_emails"]
    assert figure["value"] == 1
    body = drilled(api, figure, "/audit/emails", "/api/admin/email-log")
    assert holding(body, "drill-failed@example.test") and holding(body, "FAILED")


@PARTIAL
def test_an_events_check_ins_drill_to_the_attendance_list(db):
    from tests.attendance.helpers import Desk, confirmed_in, live_event, staff_member

    event = live_event()
    desk = Desk(staff_member(Role.EVENT_COORDINATOR, event), event)
    participant, registration = confirmed_in(event)
    assert desk.scan(registration).status_code == 200
    api = admin_api()
    figure = by_key(group(api, "attendance"))[f"attendance.event.{event.ref}"]
    assert figure["value"] == 1
    body = drilled(api, figure, f"/events/{event.pk}/attendance", f"/api/admin/events/{event.pk}/attendance")
    participant.refresh_from_db()
    assert [row["unique_user_id"] for row in body["results"]] == [participant.unique_user_id]


@PARTIAL
def test_unresolved_flags_drill_to_the_flag_queue(db, settings, tmp_path, monkeypatch):
    from apps.sidequest import clock
    from apps.sidequest.models import ProctorFlag
    from tests.sidequest.test_review_flags_and_evidence import _flag_multipart, _submitted
    from tests.sidequest.world import World, ist, signed_in

    settings.PRIVATE_MEDIA_ROOT = str(tmp_path / "private-media")
    monkeypatch.setattr(clock, "instant", lambda: ist(1, 10, 0))
    world = World()
    _participant, attempt = _submitted(world)
    world.proctor(world.volunteer, session=True)
    assert _flag_multipart(signed_in(world.volunteer), attempt.ref).status_code == 201
    flag = ProctorFlag.objects.get(attempt=attempt)
    api = admin_api()
    figure = by_key(group(api, "sidequest"))["sidequest.unresolved_flags"]
    assert figure["value"] == 1
    body = drilled(api, figure, "/sidequest/flags/unresolved", "/api/staff/sidequest/flags/unresolved")
    assert holding(body, flag.ref)


@pytest.mark.xfail(
    strict=True,
    reason="PRODUCT DEFECT (FR-ANL-3, AT-ANL-06): /vendors lists stalls, not redemptions, and /coins only "
    "looks up one participant or transaction, so neither figure reaches its records",
)
@pytest.mark.parametrize(
    ("group_name", "key", "path"),
    [
        ("vendors", "vendors.redemptions", "/api/admin/vendors"),
        ("coins", "coins.issued", "/api/admin/coins/adjustments"),
    ],
)
@PARTIAL
def test_redemption_and_issued_coin_figures_drill_to_their_records(db, group_name, key, path):
    """When a records list is built for either screen, point `path` at it: the XPASS will say so."""
    from apps.ledger.models import LedgerEntry
    from apps.redemption.models import Redemption
    from tests.redemption.world import make_scene

    scene = make_scene(price=70, funds=300)
    ref = confirmed_redemption(scene)
    api = admin_api()
    figure = by_key(group(api, group_name))[key]
    assert figure["value"] > 0
    record = (
        Redemption.objects.get(ref=ref).ref
        if group_name == "vendors"
        else LedgerEntry.objects.filter(balance_effect__gt=0).earliest("id").ref
    )
    assert holding(drilled(api, figure, f"/{group_name}", path), record)
