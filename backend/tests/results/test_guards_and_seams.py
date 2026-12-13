# ruff: noqa: S101, E501  (test assertions)
"""AST guards, the seams to 4.6c/4.6d, the payment-initiation gate and the capability table (plan 4.6f RF-3, RF-9,
RF-15, RF-21; T-13)."""

from __future__ import annotations

import ast
import re
import uuid
from pathlib import Path

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.access.capabilities import CAPABILITY_ROLES, Capability
from apps.accounts.models import Role
from apps.events.models import RegisterableEvent
from apps.payments.models import Payment
from apps.registrations import checkout
from apps.registrations import selection as payload
from apps.results import blockers as result_blockers
from apps.results import seams
from tests.payments.helpers import new_key
from tests.payments.helpers import post as pay_post
from tests.registrations.helpers import make_event, make_participant
from tests.results.helpers import client_for

pytestmark = pytest.mark.django_db
APPS = Path(__file__).resolve().parents[2] / "apps"


def _calls(path: Path, name: str) -> list[int]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and (getattr(node.func, "attr", None) == name or getattr(node.func, "id", None) == name)
    ]


@pytest.mark.srs("FR-CFG-16", scope="infrastructure")
def test_only_the_results_service_calls_move_locked():
    """RF-3. Mutation caught: another app writes an event's state on the edges from LIVE onward."""
    callers = {
        str(path.relative_to(APPS)).replace("\\", "/")
        for path in APPS.rglob("*.py")
        if _calls(path, "move_locked") and "migrations" not in path.parts
    }
    assert callers == {"results/service.py"}


@pytest.mark.srs("FR-REG-43", scope="infrastructure")
def test_results_posts_only_winner_reward_and_never_a_reversal_itself():
    """RF-8, RF-9. Mutation caught: a second reversal function, or a REVERSAL poster outside `corrections`."""
    for path in (APPS / "results").glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        types = {
            node.attr
            for node in ast.walk(tree)
            if isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id == "EntryType"
        }
        assert types <= {"WINNER_REWARD"}, (path.name, types)
        assert not _calls(path, "reverse"), path.name  # no session.reverse / engine reverse
        assert not _calls(path, "adjust"), path.name
    assert _calls(APPS / "results" / "service.py", "reverse_linked")
    for path in (APPS / "results").glob("*.py"):
        if path.name != "service.py":
            assert not _calls(path, "reverse_linked"), path.name


def test_the_results_app_never_writes_the_registration_state_or_closes_an_order():
    """RF-21, B-4 withdrawn: 4.6f closes nothing and voids nothing (4.6d owns it)."""
    for path in (APPS / "results").glob("*.py"):
        text = path.read_text(encoding="utf-8")
        for banned in ("expire_locked", "fail_locked", "void_held_at_end", "capacity.release", "closeout"):
            assert banned not in text.replace("(4.6d", ""), (path.name, banned)
    assert not (APPS / "results" / "closeout.py").exists()


@pytest.mark.srs("FR-RBAC-3", scope="infrastructure")
def test_the_capabilities_are_the_plans():
    assert CAPABILITY_ROLES[Capability.SUBMIT_EVENT_RESULTS] == {Role.ADMIN, Role.EVENT_COORDINATOR}
    assert CAPABILITY_ROLES[Capability.FINALISE_EVENTS] == {Role.ADMIN}  # §2.2.4: no Coordinator finalises


def test_the_cancellation_seam_reads_the_column_only_when_the_model_has_it_and_never_drifts():
    """4.6e H1 pattern: if the database has `events.cancelled_at` while the model lacks it, the check-in's twin
    would fail open. This fails then; when 4.6d1 merges, replace `event_cancelled` by the direct read and delete
    this test."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'events_registerableevent' AND column_name = 'cancelled_at')"
        )
        in_database = cursor.fetchone()[0]
    assert in_database == seams.column_present()
    event = make_event(state="LIVE", fee=0)
    assert seams.event_cancelled(event) is False


def _order_of(*events):
    payer = make_participant()
    order = checkout.submit(
        payer_id=payer.pk,
        entries=payload.Selection(
            tuple(payload.Entry(e.slug, None) for e in events), sum(e.fee_amount for e in events)
        ),
        request_key=f"world-{uuid.uuid4().hex[:20]}",
        correlation_id=uuid.uuid4(),
    ).order
    return payer, order


@pytest.mark.srs("FR-REG-34", scope="infrastructure")
def test_a_payment_cannot_be_started_for_an_order_of_an_event_that_has_ended_and_one_before_that_creates_the_blocker():
    """RF-21: initiation is a creator of the `results.open_orders` blocker, so it takes the gate and refuses
    once the event is RESULTS_PENDING (committed race R-11 proves the serialisation)."""
    event = make_event(fee=5000, state="REGISTRATION_OPEN")
    payer, order = _order_of(event)
    RegisterableEvent.objects.filter(pk=event.pk).update(state="LIVE")
    client = client_for(payer)
    done = pay_post(
        client,
        "/api/payments/initiate",
        {"target_type": "REGISTRATION_ORDER", "target_id": order.ref},
        HTTP_IDEMPOTENCY_KEY=new_key(),
    )
    assert done.status_code == 201, done.content
    assert [
        b.kind for b in result_blockers.open_orders_blocker(RegisterableEvent.objects.get(pk=event.pk))
    ] == ["results.open_orders"]
    other = make_event(fee=5000, state="REGISTRATION_OPEN")
    payer2, order2 = _order_of(other)
    for state in ("RESULTS_PENDING", "ADMIN_FINALIZED", "SETTLED"):
        RegisterableEvent.objects.filter(pk=other.pk).update(state=state)
        refused = pay_post(
            client_for(payer2),
            "/api/payments/initiate",
            {"target_type": "REGISTRATION_ORDER", "target_id": order2.ref},
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )
        assert refused.status_code == 409 and refused.json()["code"] == "RESERVATION_EXPIRED", (
            state,
            refused.content,
        )
    assert Payment.objects.filter(target_id=order2.pk).count() == 0


def test_payment_initiation_locks_g1_then_g8g_ascending_then_g12_and_never_g8g_after_g12():
    """Medium #1 regression: `acquire(INITIATE)` takes G1 (payer) -> G8g (event gates ascending) -> G12 (order),
    and `quote()` reads event states without locking G8g after G12."""
    first = make_event(fee=5000, state="REGISTRATION_OPEN")
    second = make_event(fee=5000, state="REGISTRATION_OPEN")
    payer, order = _order_of(second, first)
    client = client_for(payer)
    with CaptureQueriesContext(connection) as captured:
        done = pay_post(
            client,
            "/api/payments/initiate",
            {"target_type": "REGISTRATION_ORDER", "target_id": order.ref},
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )
    assert done.status_code == 201, done.content
    sqls = [q["sql"] for q in captured.captured_queries]
    g1 = [i for i, q in enumerate(sqls) if "FROM accounts_account" in q and "FOR KEY SHARE" in q]
    g8g = [
        (i, int(m.group(1)))
        for i, q in enumerate(sqls)
        if (m := re.search(r'FROM "events_eventgate" WHERE "event_id" = (\d+) FOR SHARE', q))
    ]
    g12 = [
        i
        for i, q in enumerate(sqls)
        if "FROM registrations_registrationorder" in q and "FOR NO KEY UPDATE" in q
    ]
    assert g1 and g8g and g12
    assert [pk for _, pk in g8g] == sorted([first.pk, second.pk])
    # Tx1 takes G1 (g1[0]) -> G8g ascending (g8g) -> G12 (g12[0]); Tx2 (RECORD_ORDER) takes G1 -> G12 only.
    assert g1[0] < g8g[0][0] < g8g[-1][0] < g12[0]
    assert all(i < g12[0] for i, _ in g8g)
