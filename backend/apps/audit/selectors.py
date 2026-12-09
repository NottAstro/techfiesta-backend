"""Reading the audit log (FR-AUD-4, FR-AUD-5; Task 13). Read-only: the log is append-only (FR-AUD-3)."""

from __future__ import annotations

from typing import Any

from django.db.models import QuerySet

from .models import ANONYMOUS_ACTOR, SYSTEM_ACTOR, AuditLog

_COLUMNS = (
    "audit_id", "actor", "actor_role", "actor_permission", "participant", "event_ref", "target_type",
    "target_id", "terminal_ref", "action", "module", "reason", "previous_status", "new_status",
    "correlation_id", "created_at", "source_address", "metadata",
)  # fmt: skip


def base_queryset() -> QuerySet[AuditLog]:
    """The participant is joined for its Unique User ID only: no other account column (no hash) is read."""
    return AuditLog.objects.select_related("participant").only(*_COLUMNS, "participant__unique_user_id")


def apply_filters(queryset: QuerySet[AuditLog], filters: dict[str, Any]) -> QuerySet[AuditLog]:
    """`from` is inclusive and `to` exclusive (the serializer already moved a date-only `to` to the next
    day's start), so adjacent ranges neither overlap nor leave a gap."""
    actor = filters.get("actor")
    if actor in (SYSTEM_ACTOR, ANONYMOUS_ACTOR):
        queryset = queryset.filter(actor__isnull=True, actor_role=actor)
    elif actor is not None:
        queryset = queryset.filter(actor_id=actor)
    if filters.get("participant") is not None:
        queryset = queryset.filter(participant_id=filters["participant"])
    for name in ("action", "module", "correlation_id"):
        if filters.get(name) is not None:
            queryset = queryset.filter(**{name: filters[name]})
    if filters.get("from") is not None:
        queryset = queryset.filter(created_at__gte=filters["from"])
    if filters.get("to") is not None:
        queryset = queryset.filter(created_at__lt=filters["to"])
    return queryset


def admin_list(filters: dict[str, Any]) -> QuerySet[AuditLog]:
    """Newest first; the id breaks ties so paging is stable."""
    return apply_filters(base_queryset(), filters).order_by("-created_at", "-id")


def own_history(account, filters: dict[str, Any]) -> QuerySet[AuditLog]:
    """Rows where `account` is the actor (P-1 a)."""
    queryset = apply_filters(base_queryset().filter(actor_id=account.pk), filters)
    return queryset.order_by("-created_at", "-id")


def export_queryset(filters: dict[str, Any]) -> QuerySet[AuditLog]:
    """Oldest first, for a file read top to bottom."""
    return apply_filters(base_queryset(), filters).order_by("created_at", "id")
