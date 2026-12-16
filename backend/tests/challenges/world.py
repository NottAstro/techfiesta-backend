# ruff: noqa: S101
"""TEST-ONLY world for the 4.9 challenge tests: a three-day festival and one account per role that the pool
routes name. Fees and rewards here are fixtures, never festival values."""

from __future__ import annotations

from apps.accounts.models import Role
from tests.access.helpers import signed_in
from tests.sidequest.world import call, person, seed_festival

POOLS = "/api/admin/sidequest/pools"


class PoolWorld:
    def __init__(self) -> None:
        seed_festival()
        self.admin = person(Role.ADMIN)
        self.sqm = person(Role.SIDEQUEST_MANAGER)
        self.coin = person(Role.COIN_MANAGER)
        self.coordinator = person(Role.EVENT_COORDINATOR)
        self._apis: dict[int, object] = {}

    def api(self, account):
        if account.pk not in self._apis:
            self._apis[account.pk] = signed_in(account)
        return self._apis[account.pk]

    def call(self, account, method: str, path: str, body: dict | None = None, *, status: int = 200) -> dict:
        response = call(self.api(account), method, path, body)
        assert response.status_code == status, (response.status_code, response.content)
        return response.json()

    # --- builders ----------------------------------------------------------------------------------------

    def pool(self, *, day: int = 1, name: str = "Day 1 pool", by=None) -> dict:
        return self.call(by or self.sqm, "POST", POOLS, {"name": name, "festival_day": day}, status=201)[
            "pool"
        ]

    def add(self, pool: dict, *, by=None, status: int = 201, **fields) -> dict:
        body = {
            "name": "Visit the stall",
            "description": "Go to the stall.",
            "failure_conditions": "Not done by the deadline.",
            "acceptance_offset_minutes": 30,
            "completion_offset_minutes": 120,
            "verification_method": "STAFF_VERIFIED",
            "reward_coins": 8,
            "is_free": True,
            "version": pool["version"],
        }
        body.update(fields)
        body = {name: value for name, value in body.items() if value is not ...}
        data = self.call(by or self.sqm, "POST", f"{POOLS}/{pool['ref']}/definitions", body, status=status)
        return data.get("pool", data)

    def act(self, pool: dict, action: str, *, by=None, status: int = 200, **extra) -> dict:
        data = self.call(
            by or self.admin,
            "POST",
            f"{POOLS}/{pool['ref']}/{action}",
            {"version": pool["version"], **extra},
            status=status,
        )
        return data.get("pool", data)

    def approved(self, **definition) -> dict:
        pool = self.add(self.pool(), **definition)
        pool = self.act(pool, "submit", by=self.sqm)
        return self.act(pool, "approve")
