"""The email log list and its filters (FR-CNT-14 "auditable"; 4.7a ET-18). Read-only: nothing here writes."""

from __future__ import annotations

from typing import Any

from django.db.models import QuerySet

from .models import EmailLog


def listed(filters: dict[str, Any]) -> QuerySet[EmailLog]:
    """Newest first (the id breaks ties so paging is stable). `from` is inclusive and `to` exclusive, as the
    audit log reads them; `recipient` matches exactly, ignoring case."""
    queryset = EmailLog.objects.order_by("-created_at", "-id")
    for name in ("template", "state", "trigger", "correlation_id"):
        if filters.get(name) is not None:
            queryset = queryset.filter(**{name: filters[name]})
    if filters.get("recipient") is not None:
        queryset = queryset.filter(recipient__iexact=filters["recipient"].strip())
    if filters.get("account") is not None:
        queryset = queryset.filter(account_id=filters["account"])
    if filters.get("from") is not None:
        queryset = queryset.filter(created_at__gte=filters["from"])
    if filters.get("to") is not None:
        queryset = queryset.filter(created_at__lt=filters["to"])
    return queryset
