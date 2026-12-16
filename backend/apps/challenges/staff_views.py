"""Staff challenge routes (slice 4.9c, plan section 9): monitor, review queue, decision, evidence view. The
capability admits the role; the grant test (CL-20) and the audit are in the services."""

from __future__ import annotations

from django.http import HttpResponse
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.views import APIView

from apps.access.capabilities import Capability, role_has
from apps.access.permissions import requires
from apps.audit import service as audit
from apps.audit.service import client_address
from apps.core.pagination import EnvelopePageNumberPagination
from apps.core.responses import ok
from apps.sidequest import clock
from apps.sidequest import validation as v

from . import monitor, submissions, verification

VERIFY_FIELDS = frozenset({"decision", "reason"})
CanVerify = requires(
    Capability.VERIFY_CHALLENGES,
    "Only an Admin, SideQuest Manager or Event Coordinator may review a challenge.",
)


class CanSee(BasePermission):
    """The monitor's readers, and the reviewers (who see their own scope only)."""

    message = "You may not see challenge assignments."

    def has_permission(self, request, view) -> bool:
        role = request.user.role
        return role_has(role, Capability.VIEW_CHALLENGE_ASSIGNMENTS) or role_has(
            role, Capability.VERIFY_CHALLENGES
        )


class AssignmentListView(APIView):
    permission_classes = [IsAuthenticated, CanSee]

    def get(self, request):
        rows, counts = monitor.listing(request.user, request.query_params, clock.instant())
        pager = EnvelopePageNumberPagination()
        page = pager.paginate_queryset(rows, request, view=self)
        response = pager.get_paginated_response([monitor.summary(row) for row in page])
        response.data["counts"] = counts
        return response


class AssignmentDetailView(APIView):
    permission_classes = [IsAuthenticated, CanSee]

    def get(self, request, ref: str):
        row = monitor.find(request.user, ref)
        return ok({"assignment": monitor.detail(request.user, row, clock.instant())})


class VerifyView(APIView):
    permission_classes = [IsAuthenticated, CanVerify]

    def post(self, request, ref: str):
        data = v.body_of(request, VERIFY_FIELDS)
        done = verification.verify(
            actor=request.user,
            ref=ref,
            decision=data.get("decision"),
            reason=data.get("reason"),
            correlation_id=audit.new_correlation_id(),
            source_address=client_address(request),
        )
        row = monitor.find(request.user, done.ref)
        return ok({"assignment": monitor.detail(request.user, row, clock.instant())})


class EvidenceView(APIView):
    """The verified bytes as an attachment that no browser will run."""

    permission_classes = [IsAuthenticated, CanVerify]

    def get(self, request, ref: str, file_ref: str):
        stored, data = submissions.view(
            actor=request.user,
            ref=ref,
            file_ref=file_ref,
            correlation_id=audit.new_correlation_id(),
            source_address=client_address(request),
        )
        response = HttpResponse(data, content_type="application/octet-stream")
        response["Content-Disposition"] = (
            f'attachment; filename="evidence-{stored.ref}.{stored.detected_type}"'
        )
        response["X-Content-Type-Options"] = "nosniff"
        response["Content-Security-Policy"] = "default-src 'none'; sandbox"
        response["Cache-Control"] = "private, no-store"
        return response
