# ruff: noqa: S101  (test assertions, as for tests/** in pyproject.toml)
"""The Admin cap under concurrency (SD-121; D-2). Two creations of an Admin race with one Admin existing: the
first takes the advisory lock and pauses, the second is seen waiting on it, and once the first commits the
second counts it and is refused 409. Run as its own session: `pytest tests_committed` (see conftest.py)."""

from __future__ import annotations

import pytest

from apps.accounts.models import Account, Role
from apps.accounts.services import staff_accounts
from tests_committed.race import active_admin, race

pytestmark = pytest.mark.django_db


def _create(actor_pk: int, email: str):
    return lambda: (
        staff_accounts.create_staff_account(
            {"email": email, "name": "Racer", "role": Role.ADMIN},
            actor=Account.objects.get(pk=actor_pk),
            source_address=None,
        ).pk
    )


def test_two_concurrent_admin_creations_cannot_both_pass_the_cap(monkeypatch, observer):
    actor = active_admin()
    results = race(monkeypatch, observer, _create(actor, "one@nmims.in"), _create(actor, "two@nmims.in"))
    assert results["first"][0] == "ok"
    assert results["second"] == ("refused", 409, "VALIDATION_FAILED")
    assert Account.objects.filter(role=Role.ADMIN).count() == 2
