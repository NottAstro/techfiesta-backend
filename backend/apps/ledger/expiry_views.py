"""The Admin coin-expiry routes (4.11b plan section 4; FR-TOP-20, 20a, 20b; ED-C6, ED-C1, ED-35).

Thin, as `staff_views.py`: the capability class (`MANAGE_COIN_EXPIRY`, Admin only) runs before any
lookup, so an
unknown reference never answers a caller who may not ask. The dry run is a GET that reads once and
writes nothing
(no row, no audit record). The services in `expiry.py` hold every rule, lock and write."""

from __future__ import annotations

from django.utils import timezone
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.access.capabilities import Capability
from apps.access.permissions import requires
from apps.audit import service as audit
from apps.core.db.snapshot import read_snapshot
from apps.core.errors import ApiError, ErrorCode
from apps.core.pagination import EnvelopePageNumberPagination
from apps.core.responses import ok

from . import expiry
from .models import ExpiryCohort, ExpiryRun

ManageCoinExpiry = requires(Capability.MANAGE_COIN_EXPIRY, "Only an Admin may do this.")
COHORT_FIELDS = frozenset({"name", "participant_type", "campus_id"})
APPLY_FIELDS = frozenset({"reason", "confirm_count", "confirm_total"})


def _body(request, allowed: frozenset[str]) -> dict:
    data = request.data
    if not isinstance(data, dict):
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            "The request is invalid.",
            status=400,
            errors={"body": "Send a JSON object."},
        )
    unknown = sorted(str(key) for key in data if key not in allowed)
    if unknown:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            "The request is invalid.",
            status=400,
            errors={name: "Not a field of this request." for name in unknown},
        )
    return data


def _when(value) -> str | None:
    return None if value is None else timezone.localtime(value).isoformat()


def cohort_payload(cohort: ExpiryCohort) -> dict:
    return {
        "id": cohort.ref,
        "name": cohort.name,
        "participant_type": cohort.participant_type,
        "campus_id": cohort.campus_id,
        "created_at": _when(cohort.created_at),
    }


def run_payload(run: ExpiryRun) -> dict:
    return {
        "id": run.ref,
        "kind": run.kind,
        "state": run.state,
        "expiry_at": _when(run.expiry_at),
        "cohort_id": None if run.cohort is None else run.cohort.ref,
        "reason": run.reason,
        "dry_run_count": run.preview_count,
        "dry_run_total": run.preview_total,
        "affected_count": run.affected_count,
        "total_expired": run.total_expired,
        "created_at": _when(run.created_at),
        "completed_at": _when(run.completed_at),
    }


class CohortListCreateView(APIView):
    """`GET`/`POST /api/admin/coins/expiry/cohorts`."""

    permission_classes = [IsAuthenticated, ManageCoinExpiry]

    def get(self, request):
        paginator = EnvelopePageNumberPagination()
        page = paginator.paginate_queryset(ExpiryCohort.objects.order_by("-id"), request, view=self)
        return paginator.get_paginated_response([cohort_payload(c) for c in page])

    def post(self, request):
        data = _body(request, COHORT_FIELDS)
        cohort = expiry.create_cohort(
            actor_id=request.user.pk,
            name=data.get("name"),
            participant_type=data.get("participant_type"),
            campus_id=data.get("campus_id"),
            correlation_id=audit.new_correlation_id(),
        )
        return ok({"cohort": cohort_payload(cohort)}, status=201)


class CohortDryRunView(APIView):
    """`GET /api/admin/coins/expiry/cohorts/<ref>/dry-run`: what an apply would expire now. Writes nothing."""

    permission_classes = [IsAuthenticated, ManageCoinExpiry]

    def get(self, request, ref):
        with read_snapshot():
            cohort = expiry.get_cohort(ref)
            found = expiry.preview(cohort)
        return ok({"cohort": cohort_payload(cohort), "dry_run": {"count": found.count, "total": found.total}})


class CohortApplyView(APIView):
    """`POST /api/admin/coins/expiry/cohorts/<ref>/apply`: 202 with the run. Needs `reason`, the dry run's
    `confirm_count` and `confirm_total`, and an `Idempotency-Key` header."""

    permission_classes = [IsAuthenticated, ManageCoinExpiry]

    def post(self, request, ref):
        data = _body(request, APPLY_FIELDS)
        applied = expiry.apply_cohort(
            actor_id=request.user.pk,
            cohort_ref=ref,
            reason=data.get("reason"),
            confirm_count=data.get("confirm_count"),
            confirm_total=data.get("confirm_total"),
            request_key=request.headers.get("Idempotency-Key"),
            correlation_id=audit.new_correlation_id(),
        )
        run = ExpiryRun.objects.select_related("cohort").get(pk=applied.run.pk)
        return Response({"ok": True, "run": run_payload(run)}, status=200 if applied.replayed else 202)


class RunListView(APIView):
    """`GET /api/admin/coins/expiry/runs`: the global sweep's and every cohort run, newest first."""

    permission_classes = [IsAuthenticated, ManageCoinExpiry]

    def get(self, request):
        paginator = EnvelopePageNumberPagination()
        page = paginator.paginate_queryset(
            ExpiryRun.objects.select_related("cohort").order_by("-id"), request, view=self
        )
        return paginator.get_paginated_response([run_payload(r) for r in page])


class RunView(APIView):
    """`GET /api/admin/coins/expiry/runs/<ref>`."""

    permission_classes = [IsAuthenticated, ManageCoinExpiry]

    def get(self, request, ref):
        return ok({"run": run_payload(expiry.get_run(ref))})
