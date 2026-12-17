"""FR-LDG-1 (4.4a plan section 12, LG-1): the engine is the only writer of ledger entries, holds and
balances, and
the ledger holds no second balance-like column. AST and text guards over `apps/`."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest
from django.conf import settings

APPS = Path(settings.BASE_DIR) / "apps"
LEDGER_WRITES_BALANCE = {"ledger/engine.py", "ledger/locks.py"}
WRITE_VERBS = (
    "create",
    "bulk_create",
    "get_or_create",
    "update_or_create",
    "update",
    "bulk_update",
    "delete",
)
LEDGER_MODELS = ("LedgerEntry", "Hold", "Balance")


def _apps_files():
    for path in sorted(APPS.rglob("*.py")):
        if "migrations" not in path.parts:
            yield path.relative_to(APPS).as_posix(), path.read_text(encoding="utf-8")


@pytest.mark.srs("FR-LDG-1")
def test_only_the_engine_creates_entries_and_holds_and_only_the_engine_and_locks_write_balances():
    """Mutation (expected, not yet run): a `Balance.objects.update(...)` or an INSERT in another module
    fails."""
    offenders = []
    for rel, text in _apps_files():
        if rel.startswith("ledger/management/") and rel.endswith("__init__.py"):
            continue
        tree = ast.parse(text)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                written = ast.unparse(node.func)
                writes_model = any(
                    written.startswith(f"{model}.objects") and written.rsplit(".", 1)[-1] in WRITE_VERBS
                    for model in LEDGER_MODELS
                )
                if writes_model and rel != "ledger/engine.py":
                    offenders.append((rel, written))
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                for table in ("ledger_ledgerentry", "ledger_hold", "ledger_balance"):
                    if re.search(
                        rf"\b(insert\s+into|update|delete\s+from|truncate)\s+{table}\b", node.value, re.I
                    ):
                        allowed = rel in LEDGER_WRITES_BALANCE and table == "ledger_balance"
                        if not allowed:
                            offenders.append((rel, f"raw SQL on {table}"))
    assert offenders == []


@pytest.mark.srs("FR-LDG-1", scope="infrastructure")
def test_no_other_model_carries_a_coin_balance_column():
    """The ledger is the one canonical record (FR-LDG-1): a column named like a balance elsewhere must be a
    configuration amount (an event's coin reward), never a participant's holdings."""
    from django.apps import apps

    pattern = re.compile(r"(coin|balance|wallet)", re.IGNORECASE)
    allowed_models = {"ledger.LedgerEntry", "ledger.Balance", "ledger.Hold"}
    # Configuration, not holdings: an event's configured rewards (FR-CFG-2) and the Admin's coin expiry
    # (FR-TOP-17).
    configuration = {
        "events.RegisterableEvent.base_coin_reward",
        "events.RegisterableEvent.winner_coin_reward",
        "festival.PlatformSettings.coin_expiry_at",
        # Deliberate change (4.11b): the Admin-set margin of the top-up stock guard (configuration).
        "festival.PlatformSettings.topup_stock_guard_margin_coins",
        # Deliberate change (4.12a adoption M-3): an item's configured price, and the price snapshotted on a
        # redemption (the hold amount, RD-8); neither is a participant's holdings.
        "redemption.InventoryItem.price_coins",
        "redemption.Redemption.price_coins",
        # Deliberate change (4.11a plan section 13.3): the Admin-set rate (configuration) and a top-up's
        # stored `coins`, a quote of what a payment will credit, not a participant's holdings.
        "festival.PlatformSettings.topup_coins_per_rupee",
        "topups.TopUp.coins",
        "topups.TopUp.rate_coins_per_rupee",  # the rate in force at initiation (FR-TOP-4), a quote too
        # Deliberate change (4.6b1a, adoption M-3): the reward a registration was confirmed with (the event's
        # effective value, FR-CFG-15); the entry in the ledger is the holding.
        "registrations.Registration.base_coins_awarded",
        # Deliberate change (4.8a plan A.2): a tier's configured reward (FR-SQ-25), set by an Admin; the
        # reward itself is a ledger entry written by 4.8c, never a participant's holdings.
        "sidequest.DifficultyTier.reward_coins",
        # Deliberate change (4.8c plan C.3): Admin-configured first-completion bonus setting; the reward is
        # a ledger entry written by 4.8c (`quest_first`).
        "sidequest.SideQuestSettings.first_completion_reward_coins",
        # 4.8d prize configuration and settled payout records; 4.8e quest reward.
        "sidequest.LeaderboardReward.coins",
        "sidequest.BoardStanding.reward_coins",
        "sidequest.DaySettlement.payout_coins",
        "sidequest.MysteryQuestConfig.coin_reward",
        # Deliberate change (4.9a): a challenge's configured reward, not a participant's holdings.
        "challenges.ChallengeDefinition.reward_coins",
    }
    found = []
    for model in apps.get_models():
        label = f"{model._meta.app_label}.{model.__name__}"
        if label in allowed_models:
            continue
        found += [f"{label}.{f.name}" for f in model._meta.concrete_fields if pattern.search(f.name)]
    assert set(found) == configuration  # a new configuration amount must be added to this allowlist


@pytest.mark.srs("FR-LDG-1", scope="infrastructure")
def test_ledger_imports_nothing_from_topups_or_payments():
    """4.11a2 X-2: `ledger` stays independent of `topups` and `payments` (dependency direction)."""
    offenders = []
    for rel, text in _apps_files():
        if not rel.startswith("ledger/"):
            continue
        tree = ast.parse(text)
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                if node.module.startswith(("apps.topups", "apps.payments")):
                    offenders.append((rel, node.module))
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith(("apps.topups", "apps.payments")):
                        offenders.append((rel, alias.name))
    assert offenders == []
