# ruff: noqa: S101  (test assertions)
"""AT-CFG-07 for the 4.1 configuration rows: every change is audited with before and after values, the
Admin and the reason (FR-CFG-13). Partial at slice close (SD-44): later configuration slices re-prove it."""

from __future__ import annotations

import pytest

from apps.accounts.models import Role
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.festival.models import Campus, EventCategory
from tests.festival.fest_helpers import (
    CAMPUSES,
    CATEGORIES,
    CONFIG,
    admin_client,
    client_for,
    config_changes,
    configured,
    make_account,
    send,
)

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

FOUR = {"festival_start_date": "2027-02-18", "festival_end_date": "2027-02-21"}
EMPTY_LABELS = [None] * 4

# (setup applied first, change under test, the audited changes that must result, in registry order)
SETTING_CASES = {
    "festival_start_date": (
        {},
        {"festival_start_date": "2027-02-18"},
        [{"field": "festival_start_date", "before": None, "after": "2027-02-18"}],
    ),
    "festival_end_date": (
        {"festival_start_date": "2027-02-18"},
        {"festival_end_date": "2027-02-21"},
        [
            {"field": "festival_end_date", "before": None, "after": "2027-02-21"},
            {"field": "day_labels", "before": [], "after": EMPTY_LABELS},
        ],
    ),
    "provisional_timings": (
        {},
        {"provisional_timings": False},
        [{"field": "provisional_timings", "before": True, "after": False}],
    ),
    "festival_name": (
        {},
        {"festival_name": "Techfiesta"},
        [{"field": "festival_name", "before": None, "after": "Techfiesta"}],
    ),
    "edition": ({}, {"edition": "26"}, [{"field": "edition", "before": None, "after": "26"}]),
    "theme": ({}, {"theme": "Odyssey"}, [{"field": "theme", "before": None, "after": "Odyssey"}]),
    "tagline": ({}, {"tagline": "Go"}, [{"field": "tagline", "before": None, "after": "Go"}]),
    "former_name": ({}, {"former_name": "Old"}, [{"field": "former_name", "before": None, "after": "Old"}]),
    "host": ({}, {"host": "NMIMS"}, [{"field": "host", "before": None, "after": "NMIMS"}]),
    "city": ({}, {"city": "Pune"}, [{"field": "city", "before": None, "after": "Pune"}]),
    "contact_email": (
        {},
        {"contact_email": "Hi@Example.test"},
        [{"field": "contact_email", "before": None, "after": "hi@example.test"}],
    ),
    "social_links": (
        {},
        {"social_links": [{"label": "X", "url": "https://example.test/x"}]},
        [{"field": "social_links", "before": [], "after": [{"label": "X", "url": "https://example.test/x"}]}],
    ),
    "day_labels": (
        FOUR,
        {"day_labels": ["Open", None, None, None]},
        [{"field": "day_labels", "before": EMPTY_LABELS, "after": ["Open", None, None, None]}],
    ),
}


@pytest.mark.srs("AT-CFG-07", "FR-CFG-13", scope="infrastructure")
@pytest.mark.parametrize("name", list(SETTING_CASES))
def test_at_cfg_07_a_change_of_each_setting_is_audited_with_before_after_actor_and_reason(name):
    """Mutation: leave a registry field out of the audited change list."""
    setup, change, expected = SETTING_CASES[name]
    admin = make_account(Role.ADMIN)
    client = client_for(admin)
    if setup:
        configured(client, setup, reason="Setup")
    before = config_changes().count()
    body = configured(client, change, reason=f"Change {name}")
    assert config_changes().count() == before + 1  # exactly one record per change
    entry = config_changes().last()
    assert entry.action == AuditAction.CONFIG_CHANGED
    assert (entry.actor, entry.actor_role, entry.reason) == (admin, Role.ADMIN, f"Change {name}")
    assert (entry.target_type, entry.target_id) == ("platform_settings", "1")
    assert entry.metadata == {"settings_version": body["version"], "changes": expected}
    assert entry.new_status == f"v{body['version']}"


def _created(client, url: str, key: str, name: str, reason: str = "Add it") -> dict:
    response = send(client, "POST", url, {"name": name, "reason": reason})
    assert response.status_code == 201, response.content
    return response.json()[key]


CATALOGUES = [
    ("campus", CAMPUSES, "campus", Campus),
    ("event_category", CATEGORIES, "category", EventCategory),
]


@pytest.mark.srs("AT-CFG-07", "FR-CFG-13", scope="infrastructure")
@pytest.mark.parametrize(("entity", "url", "key", "model"), CATALOGUES)
def test_at_cfg_07_a_create_is_audited_with_the_admin_and_the_reason(entity, url, key, model):
    admin = make_account(Role.ADMIN)
    client = client_for(admin)
    created = _created(client, url, key, "Test Entry", reason="Needed for signup")
    entry = AuditLog.objects.get(action=AuditAction.CONFIG_CHANGED, target_type=entity)
    assert (entry.target_id, entry.actor, entry.reason) == (str(created["id"]), admin, "Needed for signup")
    assert entry.metadata["entity"] == entity and entry.metadata["operation"] == "create"
    assert entry.metadata["changes"] == [
        {"field": "name", "before": None, "after": "Test Entry"},
        {"field": "display_order", "before": None, "after": 0},
        {"field": "is_active", "before": None, "after": True},
    ]


@pytest.mark.srs("AT-CFG-07", "FR-CFG-13", scope="infrastructure")
@pytest.mark.parametrize(("entity", "url", "key", "model"), CATALOGUES)
def test_at_cfg_07_a_rename_and_a_deactivation_are_each_audited(entity, url, key, model):
    admin = make_account(Role.ADMIN)
    client = client_for(admin)
    created = _created(client, url, key, "Old Name")
    path = f"{url}/{created['id']}"

    renamed = send(client, "PATCH", path, {"name": "New Name", "reason": "Typo"})
    assert renamed.status_code == 200, renamed.content
    rename = AuditLog.objects.filter(target_type=entity).order_by("id").last()
    assert (rename.actor, rename.reason, rename.previous_status, rename.new_status) == (admin, "Typo", "", "")
    assert rename.metadata == {
        "entity": entity,
        "operation": "update",
        "changes": [{"field": "name", "before": "Old Name", "after": "New Name"}],
    }

    off = send(client, "PATCH", path, {"is_active": False, "reason": "Withdrawn"})
    assert off.status_code == 200, off.content
    deactivation = AuditLog.objects.filter(target_type=entity).order_by("id").last()
    assert (deactivation.reason, deactivation.previous_status, deactivation.new_status) == (
        "Withdrawn",
        "active",
        "inactive",
    )
    assert deactivation.metadata["changes"] == [{"field": "is_active", "before": True, "after": False}]
    assert AuditLog.objects.filter(target_type=entity).count() == 3  # create, rename, deactivate


@pytest.mark.srs("FR-CFG-13", scope="infrastructure")
def test_a_list_edit_never_bumps_the_settings_version_and_a_refusal_audits_nothing():
    """DP-11."""
    client = admin_client()
    created = _created(client, CAMPUSES, "campus", "Test Campus A")
    assert client.get(CONFIG).json()["version"] == 1
    audits = AuditLog.objects.count()
    refusals = [
        send(client, "PATCH", f"{CAMPUSES}/{created['id']}", {"reason": "same", "name": "Test Campus A"}),
        send(client, "PATCH", f"{CAMPUSES}/{created['id']}", {"name": "New"}),
        send(client, "POST", CAMPUSES, {"name": "test campus a", "reason": "dup"}),
    ]
    assert [r.status_code for r in refusals] == [400, 400, 400]
    assert AuditLog.objects.count() == audits
