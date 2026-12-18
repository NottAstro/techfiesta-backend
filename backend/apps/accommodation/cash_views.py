"""The Admin routes of the cash record (4.13e; `MANAGE_ACCOMMODATION`, Admin only; no warden login).

`GET  /api/admin/accommodation/cash?status&kind&q&page&page_size`   every cash record, newest first
`GET  /api/admin/accommodation/applications/<ref>/cash`           one application: people and records
`POST /api/admin/accommodation/applications/<ref>/cash`           record a collection or a refund
`POST /api/admin/accommodation/cash/<ref>/collected`              the cash was handed to the warden
`POST /api/admin/accommodation/cash/<ref>/cancel`                 cancel a wrong record, with a reason

Thin: capability, then shape checks, then one service (`cash.py`) that applies the rules."""

from __future__ import annotations

from django.db.models import Exists, OuterRef, Q
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from apps.access.capabilities import Capability
from apps.access.permissions import requires
from apps.audit import service as audit
from apps.core.db.snapshot import read_snapshot
from apps.core.pagination import EnvelopePageNumberPagination
from apps.core.responses import ok

from . import cash, selectors, validation
from .errors import invalid, not_found
from .models import Application, CashEntry, CashEvent
from .types import CASH_REF_PATTERN

CanManage = requires(Capability.MANAGE_ACCOMMODATION, "Only an Admin manages accommodation.")
RECORD_KEYS = frozenset(
    {
        "occupant",
        "kind",
        "amount_paise",
        "status",
        "collection_date",
        "warden_name",
        "warden_confirmed",
        "responsible_name",
        "reason",
        "corrects",
    }
)
STATUS_FILTERS = (cash.NOT_COLLECTED, cash.COLLECTED, cash.RECORDED, cash.CANCELLED)
MAX_PAGE_SIZE = 100
CATEGORY = {"NMIMS": "University campus"}


def category_of(account) -> str:
    return CATEGORY.get(account.participant_type, "External")


def _cash_ref_or_404(value: str) -> str:
    if not isinstance(value, str) or not CASH_REF_PATTERN.fullmatch(value):
        raise not_found("There is no such cash record.")
    return value


def entry_payload(entry: CashEntry) -> dict:
    events = list(entry.events.all())
    status = cash.status_of(entry, events)
    cancelled = next((e for e in events if e.event == cash.CANCELLED), None)
    collected = next((e for e in events if e.event == cash.COLLECTED), None)
    return {
        "ref": entry.ref,
        "application": entry.application.ref,
        "kind": entry.kind,
        "status": status,
        "amount_paise": entry.amount_paise,
        "collection_date": (collected.collection_date if collected else entry.collection_date),
        "warden_name": entry.warden_name,
        "responsible_name": entry.responsible_name or None,
        "reason": entry.reason or None,
        "corrects": entry.corrects.ref if entry.corrects_id else None,
        "person": {
            "full_name": entry.account.full_name,
            "unique_user_id": entry.account.unique_user_id,
            "category": category_of(entry.account),
        },
        "recorded_by": entry.recorded_by.full_name,
        "recorded_at": entry.recorded_at,
        "cancelled": (
            {"at": cancelled.at, "by": cancelled.by.full_name, "reason": cancelled.reason}
            if cancelled
            else None
        ),
    }


def _base():
    return CashEntry.objects.select_related(
        "application", "account", "recorded_by", "corrects"
    ).prefetch_related("events", "events__by")


class CashListView(APIView):
    permission_classes = [IsAuthenticated, CanManage]

    def get(self, request):
        params = request.query_params
        status = params.get("status", "")
        if status and status not in STATUS_FILTERS:
            raise invalid("status", "Choose a status.")
        kind = params.get("kind", "")
        if kind and kind not in (cash.COLLECTION, cash.REFUND):
            raise invalid("kind", "Choose COLLECTION or REFUND.")
        q = validation.search_term(params.get("q"))
        validation.page_number("page", params.get("page"))
        validation.page_number("page_size", params.get("page_size"))
        queryset = _base().order_by("-id")
        if kind:
            queryset = queryset.filter(kind=kind)
        if q:
            queryset = queryset.filter(
                Q(ref__iexact=q) | Q(application__ref__iexact=q) | Q(account__unique_user_id__iexact=q)
            )
        if status:
            cancelled = Exists(CashEvent.objects.filter(entry=OuterRef("pk"), event=cash.CANCELLED))
            collected = Exists(CashEvent.objects.filter(entry=OuterRef("pk"), event=cash.COLLECTED))
            queryset = queryset.annotate(_cancelled=cancelled, _collected=collected)
            if status == cash.CANCELLED:
                queryset = queryset.filter(_cancelled=True)
            elif status == cash.COLLECTED:
                queryset = queryset.filter(_cancelled=False).filter(
                    Q(_collected=True) | Q(kind=cash.COLLECTION, status=cash.COLLECTED)
                )
            elif status == cash.NOT_COLLECTED:
                queryset = queryset.filter(_cancelled=False, _collected=False, status=cash.NOT_COLLECTED)
            else:
                queryset = queryset.filter(_cancelled=False, kind=cash.REFUND)
        paginator = EnvelopePageNumberPagination()
        paginator.max_page_size = MAX_PAGE_SIZE
        with read_snapshot():
            page = paginator.paginate_queryset(queryset, request, view=self)
            rows = [entry_payload(entry) for entry in page]
        return paginator.get_paginated_response(rows)


class ApplicationCashView(APIView):
    permission_classes = [IsAuthenticated, CanManage]

    def get(self, request, ref: str):
        validation.ref_or_404(ref)
        with read_snapshot():
            application = Application.objects.filter(ref=ref).first()
            if application is None:
                raise not_found()
            people = []
            for occupant in selectors.people(application):
                account = occupant.account
                entries = [
                    entry_payload(e)
                    for e in _base().filter(application=application, account=account).order_by("id")
                ]
                external = account.participant_type != cash.NMIMS
                people.append(
                    {
                        "position": occupant.position,
                        "full_name": account.full_name,
                        "unique_user_id": account.unique_user_id,
                        "category": category_of(account),
                        "charge_paise": None if external else 0,  # the warden decides an external amount
                        "held_paise": cash.held_paise(application.pk, account.pk) if external else 0,
                        "entries": entries,
                    }
                )
        return ok({"application": application.ref, "state": application.state, "people": people})

    def post(self, request, ref: str):
        validation.ref_or_404(ref)
        data = validation.body_of(request, RECORD_KEYS)
        kind = data.get("kind")
        if kind not in (cash.COLLECTION, cash.REFUND):
            raise invalid("kind", "Choose COLLECTION or REFUND.")
        position = validation.whole("occupant", data.get("occupant"), low=1, high=10)
        amount = validation.whole("amount_paise", data.get("amount_paise"), low=1, high=cash.MAX_PAISE)
        if data.get("warden_confirmed") is not True:
            raise invalid("warden_confirmed", "Confirm that the hostel warden stated this amount.")
        warden = validation.note(data.get("warden_name"), field="warden_name", required=True, high=120)
        if len(warden) < 2:
            raise invalid("warden_name", "Give the warden's name.")
        status = data.get("status", cash.COLLECTED if kind == cash.COLLECTION else cash.RECORDED)
        if kind == cash.COLLECTION and status not in (cash.NOT_COLLECTED, cash.COLLECTED):
            raise invalid("status", "Choose NOT_COLLECTED or COLLECTED.")
        if kind == cash.REFUND and status != cash.RECORDED:
            raise invalid("status", "A refund has no status to choose.")
        raw_date = data.get("collection_date")
        collection_date = validation.day("collection_date", raw_date) if raw_date not in (None, "") else None
        responsible = reason = ""
        if kind == cash.REFUND:
            responsible = validation.note(
                data.get("responsible_name"), field="responsible_name", required=True, high=120
            )
            reason = validation.note(data.get("reason"), field="reason", required=True, high=500)
            if len(reason) < 5:
                raise invalid("reason", "Give a reason of at least 5 characters.")
        elif data.get("reason") or data.get("responsible_name"):
            raise invalid("reason", "A reason and a responsible person belong to a refund only.")
        corrects = data.get("corrects")
        if corrects is not None:
            corrects = _cash_ref_or_404(corrects)
        outcome = cash.record(
            actor=request.user,
            application_ref=ref,
            position=position,
            kind=kind,
            amount_paise=amount,
            status=status,
            collection_date=collection_date,
            warden_name=warden,
            responsible_name=responsible,
            reason=reason,
            corrects_ref=corrects,
            correlation_id=audit.new_correlation_id(),
        )
        return ok({"ref": outcome.ref}, status=201)


class CollectedView(APIView):
    permission_classes = [IsAuthenticated, CanManage]

    def post(self, request, ref: str):
        _cash_ref_or_404(ref)
        data = validation.body_of(request, frozenset({"collection_date", "warden_confirmed"}))
        if data.get("warden_confirmed") is not True:
            raise invalid("warden_confirmed", "Confirm that the hostel warden received this cash.")
        day = validation.day("collection_date", data.get("collection_date"))
        cash.mark_collected(
            actor=request.user, ref=ref, collection_date=day, correlation_id=audit.new_correlation_id()
        )
        return ok({})


class CancelView(APIView):
    permission_classes = [IsAuthenticated, CanManage]

    def post(self, request, ref: str):
        _cash_ref_or_404(ref)
        data = validation.body_of(request, frozenset({"reason"}))
        reason = validation.note(data.get("reason"), field="reason", required=True, high=500)
        if len(reason) < 5:
            raise invalid("reason", "Give a reason of at least 5 characters.")
        cash.cancel(actor=request.user, ref=ref, reason=reason, correlation_id=audit.new_correlation_id())
        return ok({})
