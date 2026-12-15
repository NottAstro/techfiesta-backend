"""Staff-facing shapes of the coin routes (4.4b plan section 6.2; AJ-14; review L-2, SD-116).

Staff see public references only: an entry's `transaction_id`, a hold's reference and a request's reference.
`idempotency_key` and the raw `source_id` are never serialised (review L-2), and neither is `threshold_seen`
(AJ-15: a Coin Manager learns the outcome from 201 or 202, not the threshold). Every request carries its
decision reason, which only staff read: a participant never sees a rejection or cancellation note (SD-116).
"""

from __future__ import annotations

from django.utils import timezone

from apps.accounts.models import Account, AccountState, Role, SecurityState

from .corrections import Kind
from .models import AdjustmentRequest, LedgerEntry, ReversalRequest
from .selectors import BalanceView
from .staff_selectors import EntryLinks
from .types import EntryType, participant_effect

REQUEST_KEYS = (
    "id",
    "kind",
    "participant",
    "amount",
    "direction",
    "linked_transaction_id",
    "target_transaction_id",
    "reason",
    "state",
    "approval_required",
    "requested_by",
    "created_at",
    "decided_by",
    "decided_at",
    "decision_reason",
    "transaction_id",
    "shortfall",
    "gateway_reason",
    "evidence_payment",
)


def _when(value) -> str | None:
    return None if value is None else timezone.localtime(value).isoformat()


def person(account: Account) -> dict:
    """A participant as staff see one: name, Unique User ID and state; no email, mobile or SAP ID (AJ-13)."""
    return {"unique_user_id": account.unique_user_id, "full_name": account.full_name, "state": account.state}


def _still_permitted(account: Account) -> bool:
    """Whether the requester could still request today: the queue flags a Coin Manager who was demoted or
    suspended since (AJ-8). The request stays decidable by an Admin either way."""
    return (
        account.state == AccountState.ACTIVE
        and account.security_state == SecurityState.NONE
        and account.role in (Role.ADMIN, Role.COIN_MANAGER)
    )


def request_payload(row: AdjustmentRequest | ReversalRequest, kind: Kind, *, entry=None) -> dict:
    """One request, for every write and every list row. `entry` is the entry just posted, when the caller has
    it (an approval or an immediate application); otherwise the applied entry is read from the row."""
    applied = entry if entry is not None else row.applied_entry
    if kind == Kind.ADJUSTMENT:
        kind_name = row.kind
        direction = row.direction
        linked = None if row.linked_entry_id is None else row.linked_entry.ref
        target = None
    else:
        kind_name = EntryType.REVERSAL.value
        direction = None
        linked = None
        target = row.target_entry.ref
    return {
        "id": row.ref,
        "kind": kind_name,
        "participant": person(row.participant),
        "amount": row.amount,
        "direction": direction,
        "linked_transaction_id": linked,
        "target_transaction_id": target,
        "reason": row.reason,
        "state": row.state,
        "approval_required": row.approval_required,
        "requested_by": {
            "name": "System" if row.requested_by_id is None else row.requested_by.full_name,
            "role_at_request": row.requested_role,
            "still_permitted": False if row.requested_by_id is None else _still_permitted(row.requested_by),
        },
        "created_at": _when(row.created_at),
        "decided_by": None if row.decided_by_id is None else row.decided_by.full_name,
        "decided_at": _when(row.decided_at),
        "decision_reason": row.decision_reason,
        "transaction_id": None if applied is None else applied.ref,
        "shortfall": None if applied is None else applied.shortfall,
        "gateway_reason": None if kind == Kind.ADJUSTMENT else row.gateway_reason,
        "evidence_payment": None if kind == Kind.ADJUSTMENT else row.evidence_ref,
    }


def write_payload(outcome, kind: Kind) -> dict:
    return {
        "ok": True,
        "request": request_payload(outcome.request, kind, entry=outcome.entry),
        "replayed": outcome.replayed,
    }


def history_row(entry: LedgerEntry, links: EntryLinks) -> dict:
    """The participant's 9e row plus what staff need (AJ-14), with public references only (review L-2)."""
    actor = None
    if entry.actor_type == "SYSTEM":
        actor = {"type": "SYSTEM", "name": None}
    else:
        actor = {"type": entry.actor_type, "name": None if entry.actor is None else entry.actor.full_name}
    return {
        "transaction_id": entry.ref,
        "type": entry.type,
        "effect": participant_effect(entry.type, entry.direction, entry.balance_effect),
        "direction": entry.direction,
        "amount": entry.amount,
        "balance_change": entry.balance_effect,
        "balance_after": entry.balance_after,
        "held_after": entry.held_after,
        "available_after": entry.balance_after - entry.held_after,
        "shortfall": entry.shortfall,
        "linked_transaction_id": None if entry.linked_entry_id is None else entry.linked_entry.ref,
        "reason": entry.reason,
        "actor": actor,
        "source_type": entry.source_type,
        "correlation_id": str(entry.correlation_id),
        "hold": links.holds.get(entry.pk),
        "reversed_by": links.reversed_by.get(entry.pk),
        "request": links.requests.get(entry.pk),
        "created_at": _when(entry.created_at),
    }


def entry_payload(
    entry: LedgerEntry,
    links: EntryLinks,
    *,
    obstacle: str | None,
    open_request: str | None,
    preview: dict,
) -> dict:
    """One entry for the reversal dialog: the history row, its owner, and whether and what a reversal would do
    (`preview` is informational; approval judges again)."""
    return {
        **history_row(entry, links),
        "participant": person(entry.participant),
        "reversible": obstacle is None,
        "not_reversible_because": obstacle,
        "reversal_request": open_request,
        "preview": preview if obstacle is None else None,
    }


def participant_payload(
    account: Account, balance: BalanceView, holds, adjustments: list[str], reversals: list[str]
) -> dict:
    return {
        "participant": person(account),
        "balance": {
            "confirmed_balance": balance.confirmed_balance,
            "active_holds": balance.active_holds,
            "available_balance": balance.available_balance,
        },
        "holds": [
            {
                "hold_id": hold.ref,
                "kind": hold.kind,
                "amount": hold.amount,
                "created_at": _when(hold.created_at),
                "expires_at": _when(hold.expires_at),
            }
            for hold in holds
        ],
        "open_requests": {"adjustments": adjustments, "reversals": reversals},
    }
