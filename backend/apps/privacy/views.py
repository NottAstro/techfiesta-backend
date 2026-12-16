"""The Admin purge routes (plan 4). Every route is Admin only (`PURGE_PERSONAL_DATA`, not grantable), answers
`Cache-Control: no-store`, and CSRF applies to every POST. Thin views: bound the input, call the service."""

from __future__ import annotations

import unicodedata

from django.http import HttpResponse
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from apps.access.capabilities import Capability
from apps.access.permissions import requires
from apps.audit import service as audit
from apps.core.pagination import EnvelopePageNumberPagination
from apps.core.responses import ok
from apps.idempotency import records

from . import errors, gates, service
from .models import Attestation, PurgeRun
from .types import STATEMENT_KINDS, AttestationKind

CanPurge = requires(Capability.PURGE_PERSONAL_DATA, "Only an Admin handles the personal-data purge.")
IDEMPOTENCY_HEADER = "Idempotency-Key"
MIN_TEXT, MAX_TEXT, MAX_REFERENCE = 10, 500, 200


class PurgeView(APIView):
    permission_classes = [IsAuthenticated, CanPurge]

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "no-store"
        return response


def body_of(request, allowed: frozenset[str]) -> dict:
    data = request.data
    if not isinstance(data, dict):
        raise errors.invalid("body", "Send a JSON object.")
    for key in data:
        if key not in allowed:
            raise errors.invalid(str(key), "Not a field of this request.")
    return data


def text(data: dict, field: str, *, lowest: int = MIN_TEXT, highest: int = MAX_TEXT) -> str:
    raw = data.get(field)
    value = raw.strip() if isinstance(raw, str) else ""
    if any(unicodedata.category(ch).startswith("C") for ch in value) or not lowest <= len(value) <= highest:
        raise errors.invalid(
            field,
            f"{lowest} to {highest} characters. Do not include personal or health data; refer to people by "
            "their ID.",
        )
    return value


def person(account) -> dict | None:
    return None if account is None else {"name": account.full_name, "id": account.pk}


def run_dict(run: PurgeRun) -> dict:
    stamp = lambda value: value.isoformat() if value else None  # noqa: E731
    return {
        "ref": run.ref,
        "state": run.state,
        "phase": run.phase,
        "reason": run.reason,
        "created_at": stamp(run.created_at),
        "created_by": person(run.created_by),
        "export_rows": run.export_rows,
        "export_bytes": run.export_bytes,
        "export_snapshot_at": stamp(run.export_snapshot_at),
        "export_expires_at": stamp(run.export_expires_at),
        "export_available": run.export_deleted_at is None,
        "started_by": person(run.started_by),
        "started_at": stamp(run.started_at),
        "purge_not_before": stamp(run.purge_not_before),
        "purge_begun_at": stamp(run.purge_begun_at),
        "purged_count": run.purged_count,
        "batch_no": run.batch_no,
        "pass_no": run.pass_no,
        "halt_cause": run.halt_cause,
        "halt_code": run.halt_code,
        "halted_by": person(run.halted_by),
        "halted_at": stamp(run.halted_at),
        "skipped": run.skipped,
        "ended_at": stamp(run.ended_at),
    }


def attestation_dict(row: Attestation) -> dict:
    return {
        "kind": row.kind,
        "by": person(row.actor),
        "reason": row.reason,
        "approval_reference": row.approval_reference,
        "run_ref": row.run_ref,
        "revokes": row.revokes,
        "created_at": row.created_at.isoformat(),
    }


class _Page(EnvelopePageNumberPagination):
    page_size = 50
    max_page_size = 50


class PreviewView(PurgeView):
    """`POST /api/admin/privacy/purge/preview`: the dry run."""

    def post(self, request):
        body_of(request, frozenset())
        return ok(service.preview(actor_id=request.user.pk, correlation_id=audit.new_correlation_id()))


class AttestationsView(PurgeView):
    """`GET` what is recorded and held; `POST {reason[, kind, approval_reference]}` records a statement."""

    def get(self, request):
        rows = Attestation.objects.select_related("actor").order_by("-id")[:50]
        return ok(
            {
                "attestations": [attestation_dict(r) for r in rows],
                "purge_enabled": gates.enabled(),
                "held": service.held_residue(),
            }
        )

    def post(self, request):
        data = body_of(request, frozenset({"reason", "kind", "approval_reference", "run_ref", "revokes"}))
        kind = data.get("kind", AttestationKind.SD92_NO_INSTITUTIONAL_HOLD.value)
        if not isinstance(kind, str) or kind not in {k.value for k in AttestationKind}:
            raise errors.invalid("kind", "Not an attestation kind.")
        reference = ""
        if kind == AttestationKind.INSTITUTIONAL_PURGE_APPROVAL:
            reference = text(data, "approval_reference", lowest=3, highest=MAX_REFERENCE)
        elif data.get("approval_reference"):
            raise errors.invalid("approval_reference", "Only an institutional approval has a reference.")
        run_ref, revokes = data.get("run_ref", ""), data.get("revokes", "")
        if not isinstance(run_ref, str) or len(run_ref) > 11:
            raise errors.invalid("run_ref", "Not a run reference.")
        if kind == AttestationKind.REVOCATION:
            if not isinstance(revokes, str) or revokes not in {k.value for k in STATEMENT_KINDS}:
                raise errors.invalid("revokes", "Say which statement is withdrawn.")
        elif revokes != "":
            raise errors.invalid("revokes", "Only a withdrawal names a statement.")
        row = service.attest(
            run_ref=run_ref,
            revokes=revokes,
            actor_id=request.user.pk,
            kind=kind,
            reason=text(data, "reason"),
            approval_reference=reference,
            correlation_id=audit.new_correlation_id(),
            source_address=audit.client_address(request),
        )
        return ok({"attestation": attestation_dict(row)}, status=201)


class RunsView(PurgeView):
    """`GET` the runs; `POST {reason}` with an `Idempotency-Key` creates the export and the run."""

    def get(self, request):
        rows = PurgeRun.objects.select_related("created_by", "started_by", "halted_by").order_by("-id")
        paginator = _Page()
        page = paginator.paginate_queryset(rows, request, view=self)
        return paginator.get_paginated_response([run_dict(r) for r in page])

    def post(self, request):
        data = body_of(request, frozenset({"reason"}))
        reason = text(data, "reason")
        key = request.headers.get(IDEMPOTENCY_HEADER)
        if not records.valid_key(key):
            raise errors.invalid("idempotency_key", "Send an Idempotency-Key of 8 to 64 characters.")
        run, replayed = service.create(
            actor_id=request.user.pk,
            reason=reason,
            key=key,
            correlation_id=audit.new_correlation_id(),
            source_address=audit.client_address(request),
        )
        return ok({"run": run_dict(run), "replayed": replayed}, status=201)


class RunDetailView(PurgeView):
    def get(self, request, ref: str):
        return ok({"run": run_dict(service.get_run(ref))})


class ExportView(PurgeView):
    """`POST .../export`: the CSV. A POST so that CSRF applies and no link can fetch it."""

    def post(self, request, ref: str):
        body_of(request, frozenset())
        data = service.download(
            actor_id=request.user.pk, ref=ref, source_address=audit.client_address(request)
        )
        response = HttpResponse(data, content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="personal-data-export-{ref}.csv"'
        response["X-Content-Type-Options"] = "nosniff"
        return response


class CancelView(PurgeView):
    def post(self, request, ref: str):
        data = body_of(request, frozenset({"reason"}))
        run = service.cancel(
            actor_id=request.user.pk,
            ref=ref,
            reason=text(data, "reason"),
            source_address=audit.client_address(request),
        )
        return ok({"run": run_dict(run)})


class StartView(PurgeView):
    def post(self, request, ref: str):
        data = body_of(request, frozenset({"confirmation", "expected_participants", "password"}))
        expected = data.get("expected_participants")
        if not isinstance(expected, int) or isinstance(expected, bool) or expected < 0:
            raise errors.invalid("expected_participants", "Send the number of participants you saw.")
        password = data.get("password")
        if not isinstance(password, str) or not 1 <= len(password) <= 1024:
            raise errors.invalid("password", "Enter your password.")
        run = service.start(
            actor_id=request.user.pk,
            ref=ref,
            confirmation=data.get("confirmation"),
            expected_participants=expected,
            password=password,
            source_address=audit.client_address(request),
        )
        return ok({"run": run_dict(run)}, status=202)


class _ReasonView(PurgeView):
    operation: str

    def post(self, request, ref: str):
        data = body_of(request, frozenset({"reason"}))
        run = getattr(service, self.operation)(
            actor_id=request.user.pk,
            ref=ref,
            reason=text(data, "reason"),
            source_address=audit.client_address(request),
        )
        return ok({"run": run_dict(run)})


class HaltView(_ReasonView):
    operation = "halt"


class ResumeView(PurgeView):
    def post(self, request, ref: str):
        data = body_of(request, frozenset({"reason", "password"}))
        password = data.get("password")
        if not isinstance(password, str) or not 1 <= len(password) <= 1024:
            raise errors.invalid("password", "Enter your password.")
        run = service.resume(
            actor_id=request.user.pk,
            ref=ref,
            reason=text(data, "reason"),
            password=password,
            source_address=audit.client_address(request),
        )
        return ok({"run": run_dict(run)})


class CloseView(_ReasonView):
    operation = "close"
