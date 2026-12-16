# ruff: noqa: E501, S608  (long documentation lines and fixed SQL text)
"""The reconciliation, close-out and export routes (plan 4.14b B.3; every route Admin only, ED-35).

Thin views: parse and bound the input, call a service, shape the answer. Every route is
`Cache-Control: no-store`. The four writes that can repeat (apply, acknowledge, close, reopen) need an
`Idempotency-Key` and a reason, and CSRF applies to every POST."""

from __future__ import annotations

import re

from django.http import HttpResponse
from rest_framework.permissions import IsAuthenticated
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.audit import service as audit
from apps.core.pagination import EnvelopePageNumberPagination
from apps.core.responses import ok
from apps.payments import reconcile

from . import (
    acknowledgements,
    checks,
    closeout,
    idempotent,
    orders,
    presenters,
    runs,
    shortfalls,
    validation,
    vendors,
)
from .errors import invalid, not_found
from .exports import service as exports
from .models import Run
from .permissions import CanExportFestivalData, CanManageReconciliation
from .types import PAGE_SIZE

_ORDER_KEY = re.compile(r"^ORDER:[A-Z_]+:OR-[0-9A-HJKMNP-TV-Z]{8}\Z", re.ASCII)
_VENDOR_KEY = re.compile(
    r"^VENDOR:(?:(?:VN-[0-9A-HJKMNP-TV-Z]{8}|PLATFORM):IT-[0-9A-HJKMNP-TV-Z]{8}:[0-9a-f]{12}"
    r"|UNATTRIBUTED:TX-[0-9A-HJKMNP-TV-Z]{8})\Z",
    re.ASCII,
)
IDEMPOTENCY_HEADER = "Idempotency-Key"


class NoStore:
    """`Cache-Control: no-store` on every answer, errors included."""

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "no-store"
        return response


class ManageView(NoStore, APIView):
    permission_classes = [IsAuthenticated, CanManageReconciliation]


def _key(request) -> str:
    return validation.idempotency_key(request.headers.get(IDEMPOTENCY_HEADER))


def _respond(status: int, body: dict) -> Response:
    return Response(body, status=status)


class _Page100(EnvelopePageNumberPagination):
    page_size = PAGE_SIZE
    max_page_size = PAGE_SIZE


class SummaryView(ManageView):
    """`GET /api/admin/reconciliation/summary`."""

    def get(self, request):
        return ok(presenters.summary())


class RunsView(ManageView):
    """`GET` the runs (`flow`, `page`); `POST {flow, scope, hours?}` starts one (202, queued)."""

    def get(self, request):
        flow = request.query_params.get("flow")
        rows = Run.objects.select_related("requested_by").order_by("-id")
        if flow:
            if flow not in ("REGISTRATION", "TOPUP", "ACCOMMODATION"):
                raise invalid("flow", "Choose REGISTRATION, TOPUP or ACCOMMODATION.")
            rows = rows.filter(flow=flow)
        paginator = _Page100()
        page = paginator.paginate_queryset(rows, request, view=self)
        return paginator.get_paginated_response([presenters.run_dict(r) for r in page])

    def post(self, request):
        data = validation.body_of(request, frozenset({"flow", "scope", "hours"}))
        run = runs.request_run(
            flow=data.get("flow"),
            scope=data.get("scope"),
            hours=data.get("hours"),
            actor_id=request.user.pk,
            correlation_id=audit.new_correlation_id(),
        )
        return ok({"run": presenters.run_dict(run, current=False)}, status=202)


class RunDetailView(ManageView):
    """`GET /api/admin/reconciliation/runs/<RR-ref>`: the run and its items (100 per page)."""

    def get(self, request, ref: str):
        ref = validation.run_ref_or_404(ref)
        run = Run.objects.select_related("requested_by").filter(ref=ref).first()
        if run is None:
            raise not_found()
        klass = request.query_params.get("class")
        items = run.items.order_by("id")
        if klass:
            items = items.filter(klass=klass)
        paginator = _Page100()
        page = paginator.paginate_queryset(items, request, view=self)
        effective = acknowledgements.effective_map()
        response = paginator.get_paginated_response([presenters.item_dict(i, effective) for i in page])
        response.data["run"] = presenters.run_dict(run)
        return response


class OrdersView(ManageView):
    """`GET /api/admin/reconciliation/orders?check=&after=`: the FR-ANL-16a rows (100 per page)."""

    def get(self, request):
        check = request.query_params.get("check") or None
        if check is not None and check not in orders.ORDER_CHECKS:
            raise invalid("check", "Not one of the six order checks.")
        after = request.query_params.get("after") or None
        if after is not None and not _ORDER_KEY.fullmatch(after):
            raise invalid("after", "Must be the subject key of the last row you have.")
        found = [f.as_dict() for f in orders.findings(check=check)]
        if after is not None:
            keys = [row["subject_key"] for row in found]
            found = found[keys.index(after) + 1 :] if after in keys else []
        effective = acknowledgements.effective_map()
        page, more = found[:PAGE_SIZE], len(found) > PAGE_SIZE
        for row in page:
            row["acknowledgement"] = presenters.ack_dict(effective.get(row["subject_key"]))
        return ok({"results": page, "next": page[-1]["subject_key"] if more else None})


class ShortfallsView(ManageView):
    """`GET /api/admin/reconciliation/shortfalls?after=<TX-ref>`: the FR-ANL-19 rows (100 per page)."""

    def get(self, request):
        after = validation.ledger_ref(request.query_params.get("after"))
        rows, cursor = shortfalls.page(after=after)
        effective = acknowledgements.effective_map()
        for row in rows:
            row["acknowledgement"] = presenters.ack_dict(effective.get(row["subject_key"]))
        entries, coins = shortfalls.total()
        return ok({"results": rows, "next": cursor, "entries": entries, "coins": coins})


class VendorsView(ManageView):
    """`GET /api/admin/reconciliation/vendors?after=`: the V-1 rows (100 per page), in subject-key order."""

    def get(self, request):
        after = request.query_params.get("after") or None
        if after is not None and not _VENDOR_KEY.fullmatch(after):
            raise invalid("after", "Must be the subject key of the last row you have.")
        facts = vendors.collect()
        found = [dict(row) for row in facts.rows if after is None or row["subject_key"] > after]
        effective = acknowledgements.effective_map()
        page, more = found[:PAGE_SIZE], len(found) > PAGE_SIZE
        for row in page:
            row["acknowledgement"] = presenters.ack_dict(effective.get(row["subject_key"]))
        return ok(
            {"results": page, "next": page[-1]["subject_key"] if more else None, "counts": facts.counts}
        )


class ApplyView(ManageView):
    """`POST /api/admin/reconciliation/payments/<PY-ref>/apply {reason}`: `reconcile.apply_missed()` unchanged
    (the audited 4.5 service; its own 404 and 409 answers pass through)."""

    def post(self, request, ref: str):
        ref = validation.payment_ref_or_404(ref)
        data = validation.body_of(request, frozenset({"reason"}))
        reason = validation.reason(data.get("reason"))
        key = _key(request)
        correlation_id = audit.new_correlation_id()

        def operation() -> tuple[int, dict]:
            result = reconcile.apply_missed(
                payment_ref=ref, actor_id=request.user.pk, correlation_id=correlation_id, reason=reason
            )
            return 200, {
                "ok": True,
                "payment": ref,
                "outcome": result.outcome if result else None,
                "payment_state": result.payment_state if result else None,
            }

        status, body = idempotent.claim_first(
            account_id=request.user.pk,
            scope="reconciliation-apply",
            key=key,
            fields={"payment": ref, "reason": reason},
            resource_ref=ref,
            operation=operation,
        )
        return _respond(status, body)


class AcknowledgementsView(ManageView):
    """`POST /api/admin/reconciliation/acknowledgements {subject_key, disposition, reason}`."""

    def post(self, request):
        data = validation.body_of(request, frozenset({"subject_key", "disposition", "reason"}))
        reason = validation.reason(data.get("reason"))
        parsed = acknowledgements.parse_key(data.get("subject_key"))
        key = _key(request)
        correlation_id = audit.new_correlation_id()

        def operation() -> tuple[int, dict]:
            row = acknowledgements.acknowledge(
                actor_id=request.user.pk,
                subject_key=data.get("subject_key"),
                disposition=data.get("disposition"),
                reason=reason,
                correlation_id=correlation_id,
            )
            return 201, {"ok": True, "acknowledgement": presenters.ack_dict(row)}

        fields = {
            "subject_key": data.get("subject_key"),
            "disposition": data.get("disposition"),
            "reason": reason,
        }
        status, body = self._run(request, key, fields, parsed.base, operation)
        return _respond(status, body)

    @staticmethod
    def _run(request, key, fields, base, operation):
        from django.db import transaction

        from apps.idempotency import records

        for attempt in (1, 2):
            try:
                with transaction.atomic():
                    return idempotent.within(
                        account_id=request.user.pk,
                        scope="reconciliation-ack",
                        key=key,
                        fields=fields,
                        resource_ref="ack-" + records.request_hash({"k": base})[:16],
                        operation=operation,
                    )
            except records.KeyConflict:
                if attempt == 2:
                    raise
        raise AssertionError("unreachable")


class PreviewView(ManageView):
    """`POST /api/admin/reconciliation/closeout/preview`: the dry run."""

    def post(self, request):
        validation.body_of(request, frozenset())
        answer = closeout.preview(actor=request.user, correlation_id=audit.new_correlation_id())
        return ok(answer)


class CloseView(ManageView):
    """`POST /api/admin/reconciliation/closeout/close {reason, confirm, report_sha256}`."""

    def post(self, request):
        data = validation.body_of(request, frozenset({"reason", "confirm", "report_sha256"}))
        status, body = closeout.close(
            actor_id=request.user.pk,
            reason=data.get("reason"),
            confirm=data.get("confirm"),
            report_sha256=data.get("report_sha256"),
            key=_key(request),
            correlation_id=audit.new_correlation_id(),
        )
        return _respond(status, body)


class ReopenView(ManageView):
    """`POST /api/admin/reconciliation/closeout/reopen {reason, confirm}`."""

    def post(self, request):
        data = validation.body_of(request, frozenset({"reason", "confirm"}))
        status, body = closeout.reopen(
            actor_id=request.user.pk,
            reason=data.get("reason"),
            confirm=data.get("confirm"),
            key=_key(request),
            correlation_id=audit.new_correlation_id(),
        )
        return _respond(status, body)


class CloseoutView(ManageView):
    """`GET /api/admin/reconciliation/closeout`: the state, the history and the drift since closing (RC-10)."""

    def get(self, request):
        when = closeout.closed_at()
        return ok(
            {
                "state": "CLOSED" if when else "OPEN",
                "closed_at": presenters.iso(when),
                "integrity_ok": closeout.integrity_ok(),
                "events": closeout.history(),
                "drift": closeout.drift(),
                "required_checks": [
                    {"id": ident, "title": title, "sub_slice": sub_slice}
                    for ident, title, _, _, sub_slice in checks.REGISTRY
                ],
            }
        )


class ExportView(NoStore, APIView):
    """`GET /api/admin/exports/<kind>?<filters>`: a CSV attachment (RC-6; FR-ANL-21, 22)."""

    permission_classes = [IsAuthenticated, CanExportFestivalData]

    def perform_content_negotiation(self, request, force=False):
        # The Accept header is ignored: a 406 would leave the JSON envelope; errors stay JSON.
        return JSONRenderer(), JSONRenderer.media_type

    def get(self, request, kind: str):
        built = exports.export(
            kind,
            request.query_params.dict(),
            actor=request.user,
            source_address=audit.client_address(request),
        )
        response = HttpResponse(built.content, content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="{built.filename}"'
        response["X-Content-Type-Options"] = "nosniff"
        return response
