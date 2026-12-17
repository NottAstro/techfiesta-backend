"""TEST-ONLY helpers for the 4.14a1 analytics tests (absolute imports: `from tests.analytics.world import x`;
`tests/` has no `__init__.py` files).

Worlds are built through the real services and the shared builders of the other apps' tests, so the
figures are checked against what the platform itself writes."""

from __future__ import annotations

import itertools

from apps.accounts.models import Account, Role
from apps.analytics.reports import datasets
from apps.ledger import releasers, sources
from tests.access.helpers import signed_in
from tests.accounts.auth_api import Api, account

sources.register("probe", "A test-only business event")
releasers.register("probe", releasers.default_releaser)

BASE = "/api/admin/analytics"
GROUPS = (
    "registrations",
    "orders",
    "revenue",
    "coins",
    "predictions",
    "vendors",
    "accommodation",
    "accounts",
    "health",
    "teams",
    "attendance",
    "sidequest",
    "challenges",
)
# every record list (`/records/<name>`), with the filter it cannot do without (FR-ANL-3)
NEEDED = {
    "ledger": "?set=earned",
    "balances": "?measure=balance",
    "requests": "?kind=adjustment",
    "webhooks": "?as_of=2027-01-01T00:00:00Z",
    "indicator": "?kind=topup_velocity&from=2026-01-01&to=2026-01-02",
}
RECORD_LISTS = [f"records/{name}{NEEDED.get(name, '')}" for name in datasets.DATASETS]
_n = itertools.count(1)


def admin_api() -> Api:
    return signed_in(account(role=Role.ADMIN))


def api_for(role: str) -> Api:
    return signed_in(account(role=role))


def fetch(api: Api, path: str, **params) -> dict:
    response = api.client.get(f"{BASE}/{path}", params or {})
    assert response.status_code == 200, response.content
    return response.json()


def group(api: Api, name: str) -> dict:
    return fetch(api, f"dashboard/{name}")


def by_key(body: dict) -> dict:
    return {f["key"]: f for f in body["figures"]}


def value(body: dict, key: str):
    return by_key(body)[key]["value"]


def staff(role: str = Role.ADMIN) -> Account:
    return account(role=role)


# --- Ledger builders --------------------------------------------------------------------------------------


def debit(participant, amount: int, entry_type, source=None):
    from tests.ledger.helpers import Actor, cid, pid, posting, src

    with posting([participant], Actor.system()) as session:
        return session.debit(
            participant=pid(participant),
            type=entry_type,
            amount=amount,
            source=source or src(),
            correlation_id=cid(),
            reason="Test",
        )


# --- A world with something in every dashboard group -------------------------------------------------------


def confirmed_redemption(scene) -> str:
    """Start a redemption through the API and confirm it as the stall (the real flow)."""
    from apps.redemption.models import Redemption
    from tests.redemption.world import http, new_key, send, start_via_api

    started = start_via_api(http(scene.participant), scene)
    assert started.status_code == 201, started.content
    row = Redemption.objects.get(ref=started.json()["redemption"]["ref"])
    done = send(
        http(scene.vendor.account),
        "POST",
        "/api/vendor/redemptions/confirm",
        {"redemption": row.ref, "code": row.code},
        key=new_key(),
    )
    assert done.status_code == 200, done.content
    return row.ref


def seed_world(*, scale: int = 1) -> dict:
    """`scale` rows of each kind through the services and shared builders (the query-count test runs it at 1
    and at several)."""
    from apps.accounts.models import AccountState, ParticipantType
    from apps.ledger.types import EntryType
    from tests.accommodation.world import make_application, nmims, open_booking
    from tests.ledger.helpers import credit, make_participant
    from tests.predictions.helpers import admin as pred_admin
    from tests.predictions.helpers import make_event as pred_event
    from tests.predictions.helpers import new_market, stake
    from tests.redemption.world import make_scene
    from tests.registrations.helpers import make_event, set_confirmed
    from tests.registrations.helpers import make_participant as reg_participant

    open_booking(capacity=1000)
    out: dict = {"events": [], "scenes": [], "markets": []}
    for _ in range(scale):
        event = make_event()
        out["events"].append(event)
        for _ in range(2):
            set_confirmed(reg_participant(), event)
        p = make_participant()
        credit(p, 500, EntryType.TOPUP_CREDIT)
        credit(p, 100, EntryType.QUEST_REWARD)
        scene = make_scene(price=70, funds=300)
        confirmed_redemption(scene)
        out["scenes"].append(scene)
        market = new_market(pred_admin(), pred_event())
        stake(p, market, 1, 30)
        out["markets"].append(market)
        make_application(
            nmims(), tuple(nmims() for _ in range(3)), state="CONFIRMED"
        )  # four housed in one gender
    from apps.accounts.models import Account

    Account.objects.filter(role="PARTICIPANT").exclude(unique_user_id=None).first()
    del AccountState, ParticipantType
    return out
