"""The campus list cannot hold an entry named "Other" (owner decision 2026-12-10 on OD-14).

"Other" is offered on its own on the sign-up form, with a box for the campus name, so a list entry with that
name would be ambiguous. The rule is for campuses only: an event category may still be called "Other".
"""

from __future__ import annotations

import pytest

from apps.festival.models import Campus, EventCategory
from tests.festival.fest_helpers import CAMPUSES, CATEGORIES, admin_client, refused, send

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]
RESERVED = "“Other” is always offered on its own; choose another name."


@pytest.mark.srs("FR-CFG-12", scope="infrastructure")
@pytest.mark.parametrize("name", ["Other", "other", " OTHER "])
def test_an_admin_cannot_create_or_rename_a_campus_called_other(name):
    client = admin_client()
    body = refused(send(client, "POST", CAMPUSES, {"name": name, "reason": "Setup"}))
    assert body["errors"] == {"name": RESERVED}
    entry = Campus.objects.create(name="Test Campus North")
    body = refused(send(client, "PATCH", f"{CAMPUSES}/{entry.pk}", {"name": name, "reason": "Rename"}))
    assert body["errors"] == {"name": RESERVED}
    assert list(Campus.objects.values_list("name", flat=True)) == ["Test Campus North"]


@pytest.mark.srs("FR-CFG-12", scope="infrastructure")
def test_an_event_category_may_still_be_called_other():
    response = send(admin_client(), "POST", CATEGORIES, {"name": "Other", "reason": "Setup"})
    assert response.status_code == 201, response.content
    assert EventCategory.objects.filter(name="Other").exists()
