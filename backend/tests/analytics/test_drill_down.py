"""AT-ANL-06 / FR-ANL-3: "every dashboard figure must be drillable to the underlying records".

A drill is a portal route plus filters. Each test seeds records, reads the figure, then calls the API the
portal screen at that route reads, with the drill's own filters, and finds those records there. The walk over
every figure is `test_every_figure_drills.py`. The per-gender accommodation cells carry no drill (AN-8a), so
every citation here is infrastructure scope.
"""

from __future__ import annotations

import json
import uuid

import pytest
from django.core.cache import cache

from apps.accounts.models import Account, AccountState, ParticipantType, Role
from apps.ledger.models import LedgerEntry
from apps.notifications.models import EmailState
from tests.access.helpers import signed_in
from tests.accounts.auth_api import account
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


def listing(api, figure: dict, name: str) -> dict:
    return drilled(api, figure, f"/reports/records/{name}", f"/api/admin/analytics/records/{name}")


def holding(body, text: str) -> bool:
    return text in json.dumps(body)


@PARTIAL
def test_blocked_checkouts_drill_to_the_blocked_attempts(db):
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
    body = listing(api, figure, "blocked-checkouts")
    # exactly the figure's own records, not the whole audit log
    assert body["count"] == figure["value"] == 1
    assert body["results"][0]["events"] == event.ref


@PARTIAL
def test_open_and_unresolved_markets_drill_to_the_market_list(db):
    from tests.predictions.helpers import admin, make_event, new_market

    market = new_market(admin(), make_event())
    api = admin_api()
    figures = by_key(group(api, "predictions"))
    for key in ("predictions.open", "predictions.unresolved"):
        assert figures[key]["value"] == 1
        assert holding(listing(api, figures[key], "markets"), market.ref)


@PARTIAL
def test_low_and_out_of_stock_drill_to_the_stock_rows(db):
    from tests.redemption.world import make_scene

    scene = make_scene(price=70, stock=0, funds=100)
    api = admin_api()
    figures = by_key(group(api, "vendors"))
    for key in ("vendors.low_stock", "vendors.out_of_stock"):
        assert figures[key]["value"] == 1
        assert holding(listing(api, figures[key], "stock"), scene.item.ref)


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
        body = listing(api, figure, "applications")
        assert body["count"] == figure["value"] == 1, state
        assert holding(body, application.ref), state


@PARTIAL
def test_waiting_approvals_and_staff_figures_drill_to_the_accounts(db):
    waiting = account()
    Account.objects.filter(pk=waiting.pk).update(
        participant_type=ParticipantType.EXTERNAL, state=AccountState.PENDING_APPROVAL
    )
    staff = account(role=Role.VOLUNTEER)
    api = admin_api()
    figures = by_key(group(api, "accounts"))
    queue = listing(api, figures["accounts.pending_approval"], "accounts")
    waiting.refresh_from_db()
    assert queue["count"] == figures["accounts.pending_approval"]["value"] == 1
    assert [row["unique_user_id"] for row in queue["results"]] == [waiting.unique_user_id]
    listed = listing(api, figures["accounts.staff"], "accounts")
    assert staff.pk in {row["account"] for row in listed["results"]}
    assert figures["accounts.staff"]["value"] == Account.objects.exclude(role=Role.PARTICIPANT).count()
    assert not holding(queue, waiting.email) and not holding(listed, staff.email)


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
    for key, ref in (("health.pending_adjustments", pending.ref), ("health.pending_reversals", undo.ref)):
        assert figures[key]["value"] == 1, key
        assert [row["ref"] for row in listing(api, figures[key], "requests")["results"]] == [ref], key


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
    body = listing(api, figure, "failed-emails")
    assert [row["template"] for row in body["results"]] == ["password_changed"]
    assert not holding(body, "drill-failed@example.test")  # the address stays in the email log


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
    body = listing(api, figure, "check-ins")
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
    body = listing(api, figure, "unresolved-flags")
    assert holding(body, flag.ref)
    keys = [column["key"] for column in body["columns"]]
    assert keys == ["ref", "attempt", "created_at"]  # no observation and no reason
    assert all(set(row) == set(keys) for row in body["results"])


REDEMPTIONS = ("/reports/redemptions", "/api/admin/analytics/redemptions")
ISSUED = ("/reports/issued-coins", "/api/admin/analytics/issued-coins")


@PARTIAL
def test_total_redemptions_drills_to_exactly_the_confirmed_redemptions(db):
    from apps.redemption.models import Redemption
    from tests.redemption.world import http, make_scene, start_via_api

    first, second = make_scene(price=70, funds=300), make_scene(price=40, funds=300)
    refs = {confirmed_redemption(first), confirmed_redemption(first), confirmed_redemption(second)}
    # a redemption still waiting at the stall is not one of the figure's records
    assert start_via_api(http(second.participant), second).status_code == 201
    assert Redemption.objects.count() == 4
    api = admin_api()
    figures = by_key(group(api, "vendors"))
    body = drilled(api, figures["vendors.redemptions"], *REDEMPTIONS)
    assert body["count"] == figures["vendors.redemptions"]["value"] == 3
    assert body["total_coins"] == figures["vendors.coins"]["value"] == 180
    assert {row["ref"] for row in body["results"]} == refs
    assert drilled(api, figures["vendors.coins"], *REDEMPTIONS)["count"] == 3
    # each split drills to its own part
    for key, coins, count in (
        (f"vendors.stall.{first.vendor.ref}", 140, 2),
        (f"vendors.stall.{second.vendor.ref}", 40, 1),
    ):
        part = drilled(api, figures[f"{key}.redemptions"], *REDEMPTIONS)
        assert part["count"] == figures[f"{key}.redemptions"]["value"] == count
        assert drilled(api, figures[f"{key}.coins"], *REDEMPTIONS)["total_coins"] == coins
        assert figures[f"{key}.coins"]["value"] == coins
    item = figures[f"vendors.item.{second.item.ref}"]
    assert [row["item"]["ref"] for row in drilled(api, item, *REDEMPTIONS)["results"]] == [second.item.ref]
    row = next(r for r in body["results"] if r["stall"]["ref"] == second.vendor.ref)
    debit = Redemption.objects.get(ref=row["ref"]).debit_entry_id
    second.participant.refresh_from_db()
    assert row["unique_user_id"] == second.participant.unique_user_id and row["coins"] == 40
    assert row["transaction_id"] == LedgerEntry.objects.get(pk=debit).ref


@PARTIAL
def test_total_coins_issued_drills_to_exactly_the_issuing_entries(db):
    from apps.analytics.reports import circulation
    from apps.ledger.types import EntryType
    from tests.ledger.correction_helpers import adjust, admin, manager, reverse, set_threshold
    from tests.ledger.helpers import credit, make_participant

    set_threshold(admin(), 100)  # the two small adjustments below apply at once
    person = make_participant()
    credit(person, 500, EntryType.TOPUP_CREDIT)
    quest = credit(person, 120, EntryType.QUEST_REWARD)
    adjust(manager(), person, amount=25)  # applied at once: MANUAL_CREDIT
    adjust(manager(), person, kind="MANUAL_DEBIT", amount=10)  # removes coins: not listed
    reverse(manager(), quest.ref)  # takes coins back: not listed
    api = admin_api()
    figures = by_key(group(api, "coins"))
    body = drilled(api, figures["coins.issued"], *ISSUED)
    assert body["total_coins"] == figures["coins.issued"]["value"] == 645
    assert body["count"] == len(body["results"]) == 3
    assert sum(row["coins"] for row in body["results"]) == body["total_coins"]
    issuing = {
        e.ref
        for e in LedgerEntry.objects.all()
        if e.balance_effect > 0 and circulation.line_for(e.type, e.direction) in circulation.ISSUED_LINES
    }
    assert {row["transaction_id"] for row in body["results"]} == issuing
    for line in circulation.ISSUED_LINES:
        figure = figures[f"coins.issued.{line}"]
        part = drilled(api, figure, *ISSUED)
        assert part["total_coins"] == figure["value"], line
        assert {row["line"] for row in part["results"]} <= {line}


@PARTIAL
def test_the_listing_filters_cover_every_entry_the_circulation_report_counts_as_issued(db):
    """The filter is built from the report's own mapping: each type and direction on an issued line is in it,
    and nothing else."""
    from apps.analytics.reports import circulation

    for entry_type, target in circulation.LINE_OF.items():
        directions = target if isinstance(target, dict) else {None: target}
        for direction, line in directions.items():
            lookup = {"type": entry_type.value, "direction": getattr(direction, "value", None)}
            listed = _matches(circulation.issued_filter(), lookup)
            assert listed is (line in circulation.ISSUED_LINES), (entry_type, direction)


def _matches(condition, row: dict) -> bool:
    """Evaluate a `Q` of equality tests against one row, without the database."""
    results = [
        _matches(child, row)
        if hasattr(child, "children")
        else (False if child[0] == "pk__in" else row[child[0]] == child[1])
        for child in condition.children
    ]
    return all(results) if condition.connector == "AND" else any(results)


@PARTIAL
def test_the_listings_are_paged_and_filtered_on_the_server(db):
    from tests.redemption.world import make_scene

    scene = make_scene(price=70, funds=300)
    for _ in range(3):
        confirmed_redemption(scene)
    api = admin_api()
    url = REDEMPTIONS[1]
    one = api.client.get(url, {"page_size": 2}).json()
    two = api.client.get(url, {"page_size": 2, "page": 2}).json()
    assert (one["count"], two["count"], len(one["results"]), len(two["results"])) == (3, 3, 2, 1)
    assert one["total_coins"] == two["total_coins"] == 210 and one["computed_at"]
    assert not {r["ref"] for r in one["results"]} & {r["ref"] for r in two["results"]}
    assert api.client.get(url, {"page": 9}).status_code == 404
    stamp = one["results"][0]["confirmed_at"][:10]  # Asia/Kolkata date
    assert api.client.get(url, {"from": stamp, "to": stamp}).json()["count"] >= 1
    assert api.client.get(url, {"to": "2000-01-01"}).json()["count"] == 0
    assert api.client.get(url, {"from": "2999-01-01"}).json()["count"] == 0
    assert api.client.get(url, {"vendor": "VN-ZZZZZZZZ"}).json()["count"] == 0
    assert api.client.get(ISSUED[1], {"to": "2000-01-01"}).json()["total_coins"] == 0


@pytest.mark.parametrize(
    ("url", "query", "field"),
    [
        (REDEMPTIONS[1], {"vendor": "stall one"}, "vendor"),
        (REDEMPTIONS[1], {"item": "VN-ABCD2345"}, "item"),
        (REDEMPTIONS[1], {"from": "yesterday"}, "from"),
        (REDEMPTIONS[1], {"to": "9999-12-31"}, "to"),
        (REDEMPTIONS[1], {"from": "2027-02-02", "to": "2027-02-01"}, "from"),
        (ISSUED[1], {"line": "redeemed"}, "line"),  # a removed line is not an issued one
        (ISSUED[1], {"line": "nonsense"}, "line"),
        (ISSUED[1], {"from": "0001-01-01"}, "from"),
    ],
)
def test_a_bad_filter_is_400_and_names_the_field(db, url, query, field):
    response = admin_api().client.get(url, query)
    assert response.status_code == 400, response.content
    assert field in response.json()["errors"]


@pytest.mark.parametrize("url", [REDEMPTIONS[1], ISSUED[1]])
def test_each_listing_also_needs_the_capability_that_covers_its_records(db, monkeypatch, url):
    """Were `VIEW_ANALYTICS` widened to another role, that alone would not open the listings."""
    from apps.access import capabilities

    monkeypatch.setitem(
        capabilities.CAPABILITY_ROLES, capabilities.Capability.VIEW_ANALYTICS, frozenset(Role.values)
    )
    api = signed_in(account(role=Role.VOLUNTEER))
    assert api.client.get("/api/admin/analytics/funnel").status_code == 200  # widened
    assert api.client.get(url).status_code == 403
