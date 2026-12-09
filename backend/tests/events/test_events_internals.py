# ruff: noqa: S101  (test assertions)
"""The building blocks under the services: references, advisory-lock order, row-lock helpers and the
integrity map (plan §3.8, §10, §11; E-5, E-24, C 4.3-7)."""

from __future__ import annotations

import hashlib
import re
import uuid

import pytest
from django.db import IntegrityError, connection
from django.test.utils import CaptureQueriesContext

from apps.access import services as access_services
from apps.accounts import admin_set
from apps.accounts.models import Role
from apps.events import integrity, locks, refs, service
from apps.events.models import ParentExhibit, RegisterableEvent
from tests.events.helpers import make_account

pytestmark = pytest.mark.django_db

REF = re.compile(r"^EV-[0-9A-HJKMNP-TV-Z]{8}$")


def test_a_reference_is_ev_plus_eight_crockford_characters_and_never_repeats_in_practice():
    made = {refs.new_ref() for _ in range(500)}
    assert len(made) == 500 and all(REF.match(r) for r in made)
    assert not any(set(r[3:]) & set("ILOU") for r in made)  # Crockford base32 has no I, L, O or U


def _admin_and_data(slug: str = "ref-test"):
    return make_account(Role.ADMIN), {"title": "Ref test", "slug": slug}


def test_a_reference_collision_is_retried_and_three_collisions_are_a_database_error(monkeypatch):
    """E-5: retry up to 3 times on `events_event_ref_key`. Mutation caught: no retry, or an endless one."""
    admin, data = _admin_and_data()
    first = service.create_event(data, actor=admin, correlation_id=uuid.uuid4())
    sequence = iter([first.ref, "EV-0000000Z"])
    monkeypatch.setattr(refs, "new_ref", lambda: next(sequence))
    second = service.create_event({**data, "slug": "ref-test-2"}, actor=admin, correlation_id=uuid.uuid4())
    assert second.ref == "EV-0000000Z"
    monkeypatch.setattr(refs, "new_ref", lambda: first.ref)
    with pytest.raises(IntegrityError):
        service.create_event({**data, "slug": "ref-test-3"}, actor=admin, correlation_id=uuid.uuid4())
    assert RegisterableEvent.objects.count() == 2  # the failed attempt left nothing behind


def test_the_advisory_keys_are_stable_namespaced_and_distinct_from_the_phase_2_keys():
    expected = int.from_bytes(
        hashlib.sha256(b"techfiesta.events.slug_claim").digest()[:8], "big", signed=True
    )
    assert locks.advisory_key(locks.SLUG_CLAIM) == expected
    keys = {
        locks.advisory_key(locks.SLUG_CLAIM),
        locks.advisory_key(locks.PREREQ_GRAPH),
        admin_set.ADMIN_SET_LOCK_KEY,
        access_services.EXPIRY_LOCK_KEY,
    }
    assert len(keys) == 4


def test_advisory_locks_are_taken_in_the_fixed_order_whatever_the_call_order():
    """E-24: `slug_claim` before `prereq_graph`. Mutation caught: take them in call order."""
    with CaptureQueriesContext(connection) as queries:
        locks.advisory(locks.PREREQ_GRAPH, locks.SLUG_CLAIM)
    taken = [
        # psycopg 3 renders a negative literal with a leading space ("( -123)") so it cannot start a comment.
        int(re.search(r"pg_advisory_xact_lock\(\s*(-?\d+)\s*\)", q["sql"]).group(1))
        for q in queries.captured_queries
    ]
    assert taken == [locks.advisory_key(locks.SLUG_CLAIM), locks.advisory_key(locks.PREREQ_GRAPH)]
    with pytest.raises(ValueError):
        locks.advisory("techfiesta.accounts.admin_set")  # a Phase 2 lock is not taken through this helper


def test_row_locks_are_taken_one_statement_per_key_in_ascending_order_and_missing_keys_are_skipped():
    admin = make_account(Role.ADMIN)
    made = [ParentExhibit.objects.create(title=f"E{n}", slug=f"lock-{n}", created_by=admin) for n in range(3)]
    wanted = [made[2].pk, 999_999, made[0].pk]
    with CaptureQueriesContext(connection) as queries:
        found = locks.lock_rows(ParentExhibit, wanted, locks.SHARE)
    assert found == [made[0].pk, made[2].pk]
    ids = [int(re.search(r'"id" = (\d+)', q["sql"]).group(1)) for q in queries.captured_queries]
    assert ids == sorted(wanted) and all(q["sql"].endswith("FOR SHARE") for q in queries.captured_queries)
    with pytest.raises(ValueError):
        locks.lock_rows(ParentExhibit, [1], "FOR NOTHING")


def test_the_integrity_map_names_exactly_the_constraints_the_plan_maps_and_ignores_everything_else():
    assert set(integrity.FIELD_BY_CONSTRAINT) == {
        "events_event_slug_key",
        "events_alias_slug_key",
        "events_exhibit_slug_key",
        "events_assign_live_key",
        "events_option_event_title_ci_unique",
        "events_event_capacity_respected",
        "access_grant_one_live_per_scope",
    }
    assert {name: field for name, (field, _) in integrity.FIELD_BY_CONSTRAINT.items()} == {
        "events_event_slug_key": "slug",
        "events_alias_slug_key": "slug",
        "events_exhibit_slug_key": "slug",
        "events_assign_live_key": "account_id",
        "events_option_event_title_ci_unique": "options",
        "events_event_capacity_respected": "capacity_limit",
        "access_grant_one_live_per_scope": "permission",
    }
    assert integrity.refusal_for(IntegrityError("no cause")) is None  # an unmapped fault is not a field error
