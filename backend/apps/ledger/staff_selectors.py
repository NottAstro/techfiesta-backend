"""Reads for the staff coin routes (4.4b plan sections 6, 9; AJ-13, AJ-14). No writes.

Every function reads; the views call them inside `read_snapshot()` so a response is one committed state
(TD-53 (e)). Inputs are pattern-checked here before any query, so a NUL or a malformed value is a 404 or a
400, never a 500 from psycopg.
"""

from __future__ import annotations

from dataclasses import dataclass

from apps.accounts.identifiers import UID_PATTERN
from apps.accounts.models import Account, Role

from . import corrections, selectors
from .corrections import Kind
from .models import AdjustmentRequest, Hold, LedgerEntry, ReversalRequest
from .types import EntryType, HoldState, RequestState


def participant(unique_user_id: str) -> Account | None:
    """The PARTICIPANT account a path's Unique User ID names, in any state (AJ-13); None when it is malformed,
    unknown or not a participant (a 404 either way)."""
    if not isinstance(unique_user_id, str) or not unique_user_id.isascii():
        return None
    wanted = unique_user_id.upper()
    if not UID_PATTERN.fullmatch(wanted):
        return None
    return Account.objects.filter(unique_user_id=wanted, role=Role.PARTICIPANT).first()


def entry(transaction_id: str) -> LedgerEntry | None:
    if not isinstance(transaction_id, str) or not corrections.TX_PATTERN.fullmatch(transaction_id):
        return None
    return LedgerEntry.objects.filter(ref=transaction_id).select_related("participant", "actor").first()


def history(account: Account):
    """The participant's whole ledger, newest first, `VENDOR_SETTLEMENT` rows included (AJ-14)."""
    return (
        LedgerEntry.objects.filter(participant=account)
        .select_related("linked_entry", "actor")
        .order_by("-seq")
    )


@dataclass(frozen=True)
class EntryLinks:
    """The public references that hang off a page of entries, read in four queries (never per row)."""

    reversed_by: dict[int, str]  # entry id -> the reversing entry's transaction id
    requests: dict[int, str]  # entry id -> the request (AJ-/RV-) that applied it
    holds: dict[int, str]  # entry id -> the hold's reference (a hold entry or its resolution entry)


def links_for(entry_ids: list[int]) -> EntryLinks:
    reversed_by = dict(
        LedgerEntry.objects.filter(
            linked_entry_id__in=entry_ids,
            type__in=[EntryType.REVERSAL.value, EntryType.TOPUP_REVERSAL.value],
        ).values_list("linked_entry_id", "ref")
    )
    requests = dict(
        AdjustmentRequest.objects.filter(
            applied_entry_id__in=entry_ids, state=RequestState.APPLIED.value
        ).values_list("applied_entry_id", "ref")
    )
    requests.update(
        ReversalRequest.objects.filter(
            applied_entry_id__in=entry_ids, state=RequestState.APPLIED.value
        ).values_list("applied_entry_id", "ref")
    )
    holds = dict(Hold.objects.filter(hold_entry_id__in=entry_ids).values_list("hold_entry_id", "ref"))
    holds.update(
        Hold.objects.filter(resolution_entry_id__in=entry_ids).values_list("resolution_entry_id", "ref")
    )
    return EntryLinks(reversed_by, requests, holds)


def active_holds(account: Account) -> list[Hold]:
    return list(Hold.objects.filter(participant=account, state=HoldState.ACTIVE.value).order_by("id"))


def open_request_refs(account: Account) -> tuple[list[str], list[str]]:
    """The references of the participant's waiting adjustment and reversal requests."""
    pending = RequestState.PENDING_APPROVAL.value
    adjustments = AdjustmentRequest.objects.filter(participant=account, state=pending).order_by(
        "created_at", "id"
    )
    reversals = ReversalRequest.objects.filter(participant=account, state=pending).order_by(
        "created_at", "id"
    )
    return list(adjustments.values_list("ref", flat=True)), list(reversals.values_list("ref", flat=True))


def requests_queryset(kind: Kind, *, viewer: Account, state: str | None, adjustment_kind: str | None = None):
    """The list behind `GET /api/admin/coins/adjustments` and `.../reversals`: an Admin sees every request,
    a Coin Manager only their own (plan section 6.1). Waiting requests list oldest first, as a queue; every
    other view lists newest first; `id` breaks ties."""
    model = AdjustmentRequest if kind == Kind.ADJUSTMENT else ReversalRequest
    related = ["participant", "requested_by", "decided_by", "applied_entry"]
    related.append("linked_entry" if kind == Kind.ADJUSTMENT else "target_entry")
    queryset = model.objects.select_related(*related)
    if viewer.role != Role.ADMIN:
        queryset = queryset.filter(requested_by=viewer)
    if state is not None:
        queryset = queryset.filter(state=state)
    if adjustment_kind is not None and kind == Kind.ADJUSTMENT:
        queryset = queryset.filter(kind=adjustment_kind)
    if state == RequestState.PENDING_APPROVAL.value:
        return queryset.order_by("created_at", "id")
    return queryset.order_by("-created_at", "-id")


def reversal_status(target: LedgerEntry) -> tuple[str | None, str | None]:
    """(why it cannot be reversed here or None, the reference of its open or applied request or None)."""
    obstacle = corrections.reversal_obstacle(target) or corrections.open_obstacle(target.pk)
    open_request = (
        ReversalRequest.objects.filter(
            target_entry_id=target.pk,
            state__in=[RequestState.PENDING_APPROVAL.value, RequestState.APPLIED.value],
        )
        .values_list("ref", flat=True)
        .first()
    )
    return obstacle, open_request


def preview(target: LedgerEntry) -> dict:
    """What a reversal would do now (informational; the approval judges again, AJ-11): a credit entry is taken
    back up to the available balance, the rest being the shortfall (SD-114 (5)); a debit entry is returned in
    full."""
    amount = target.abs_effect
    if target.balance_effect < 0:
        return {"amount": amount, "would_recover": amount, "shortfall": 0}
    recovered = min(amount, selectors.balance_row(target.participant_id).available_balance)
    return {"amount": amount, "would_recover": recovered, "shortfall": amount - recovered}
