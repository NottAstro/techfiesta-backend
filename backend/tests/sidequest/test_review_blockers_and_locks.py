# ruff: noqa: S101, S106, E501
"""4.8c FR-CFG-17 blocker (`sidequest.unresolved_flags`, AT-CFG-11) and SQ-L lock-order verification."""

from __future__ import annotations

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.events import blockers as event_blockers
from apps.events.models import EventState, RegisterableEvent
from apps.festival.models import EventCategory
from apps.sidequest import blockers as sq_blockers
from apps.sidequest.models import Attempt, ProctorFlag
from tests.sidequest import xlsx_build as xb
from tests.sidequest.import_world import attempt_for, row_for, upload
from tests.sidequest.world import LAB, call, signed_in

pytestmark = pytest.mark.django_db


def _submitted(world):
    p = world.registered()
    att = attempt_for(world, p, finish=True)
    assert (
        upload(signed_in(world.sqm), world.session.ref, xb.result_file([row_for(world, att, p)])).status_code
        == 201
    )
    return Attempt.objects.get(pk=att.pk)


@pytest.mark.srs("FR-CFG-17", "FR-REG-42", "AT-CFG-11", "AT-SQ-23")
def test_unresolved_flags_blocker_contract_bounds_and_blocks_admin_finalized(world):
    assert sq_blockers.unresolved_flags in event_blockers._PROVIDERS[EventState.ADMIN_FINALIZED]

    att = _submitted(world)
    world.proctor(world.volunteer, session=True)
    vol = signed_in(world.volunteer)
    admin = signed_in(world.admin)

    # Blocker endpoint lists sidequest.unresolved_flags when flag raised
    f = call(
        vol, "POST", f"{LAB}/attempts/{att.ref}/flag", {"observation": "PHONE", "reason": "Open"}
    ).json()["flag"]["ref"]
    listed = call(admin, "GET", f"/api/admin/events/{world.event.pk}/blockers?target=ADMIN_FINALIZED")
    assert listed.status_code == 200
    sq_found = [b for b in listed.json()["blockers"] if b["kind"] == "sidequest.unresolved_flags"]
    assert len(sq_found) == 1 and sq_found[0]["count"] == 1 and f in sq_found[0]["refs"]
    assert sq_found[0]["link"] == "/sidequest/flags/unresolved"

    # Unresolved flags list endpoint returns the flag for the day
    uf = call(admin, "GET", f"{LAB}/flags/unresolved?day=1")
    assert uf.status_code == 200 and any(row["ref"] == f for row in uf.json()["results"])

    # Bound check: > 50 flags -> refs capped at MAX_REFS=50, count keeps exact total
    att2 = _submitted(world)
    for i in range(52):
        ProctorFlag.objects.create(
            ref=f"PF-BOUND{i:03d}",
            attempt=att2,
            raised_by=world.volunteer,
            observation="OTHER",
            reason="Spam",
        )
    bound_block = sq_blockers.unresolved_flags(world.event)[0].as_json()
    assert bound_block["count"] == 53 and len(bound_block["refs"]) == event_blockers.MAX_REFS == 50

    # Once event reaches ADMIN_FINALIZED, new flags are refused 409 EVENT_FINALIZED
    cat, _ = EventCategory.objects.get_or_create(name="SideQuest Walk Cat", defaults={"display_order": 99})
    RegisterableEvent.objects.filter(pk=world.event.pk).update(
        state=EventState.ADMIN_FINALIZED,
        category=cat,
        first_published_at=timezone.now(),
    )
    refused = call(
        vol, "POST", f"{LAB}/attempts/{att.ref}/flag", {"observation": "PHONE", "reason": "Too late"}
    )
    assert refused.status_code == 409 and refused.json()["reason"] == "EVENT_FINALIZED"


@pytest.mark.srs("FR-SQ-50")
def test_4_8c_services_take_locks_in_merged_g0_g1_g3_g8_g12_order(world):
    """Prove G0 -> G1/G3 -> G8/G12: accounts & ledger balance are NEVER locked after sidequest_attempt."""
    att = _submitted(world)
    world.proctor(world.volunteer, session=True)
    vol = signed_in(world.volunteer)
    sqm = signed_in(world.sqm)

    with CaptureQueriesContext(connection) as flag_cap:
        assert (
            call(
                vol,
                "POST",
                f"{LAB}/attempts/{att.ref}/flag",
                {"observation": "PHONE", "reason": "Check lock order"},
            ).status_code
            == 201
        )
    sqls = [q["sql"] for q in flag_cap.captured_queries]
    g0 = next(i for i, s in enumerate(sqls) if "pg_advisory_xact_lock_shared" in s)
    g1 = next(i for i, s in enumerate(sqls) if 'FROM "accounts_account"' in s and "FOR SHARE" in s)
    g8 = next(i for i, s in enumerate(sqls) if 'FROM "events_eventgate"' in s and "FOR SHARE" in s)
    g12 = next(i for i, s in enumerate(sqls) if 'FROM "sidequest_attempt"' in s and "FOR NO KEY UPDATE" in s)
    assert g0 < g1 < g8 < g12

    att.refresh_from_db()
    with CaptureQueriesContext(connection) as rev_cap:
        assert (
            call(
                sqm,
                "POST",
                f"{LAB}/attempts/{att.ref}/review",
                {"decision": "APPROVE", "version": att.version},
            ).status_code
            == 200
        )
    r_sqls = [q["sql"] for q in rev_cap.captured_queries]
    rg0 = next(i for i, s in enumerate(r_sqls) if "pg_advisory_xact_lock_shared" in s)
    rg1 = next(
        i
        for i, s in enumerate(r_sqls)
        if ('"accounts_account"' in s or "accounts_account" in s) and "FOR " in s
    )
    rg12 = next(
        i for i, s in enumerate(r_sqls) if 'FROM "sidequest_attempt"' in s and "FOR NO KEY UPDATE" in s
    )
    assert rg0 < rg1 < rg12
    # Never locks accounts_account or ledger_balance after locking sidequest_attempt
    assert not any(
        ("accounts_account" in s or "ledger_balance" in s) and "FOR " in s for s in r_sqls[rg12 + 1 :]
    )
