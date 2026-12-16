"""Participant challenge routes (slice 4.9b; SRS §15.4.3). Own assignments only."""

from __future__ import annotations

from django.db.models import Q
from rest_framework.parsers import MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from apps.access.capabilities import Capability
from apps.access.permissions import requires
from apps.audit import service as audit
from apps.audit.service import client_address
from apps.core.responses import ok
from apps.sidequest import clock, errors
from apps.sidequest import validation as v
from apps.sidequest.uploads import ENVELOPE_ALLOWANCE, HeaderCsrfAuthentication, MultiFileCappedUploadHandler

from . import evidence, participation, submissions
from .models import ChallengeAssignment
from .serializers import OPEN_STATES, participant_assignment

CanTake = requires(Capability.TAKE_CHALLENGES, "Only a participant may take a challenge.")


class CurrentView(APIView):
    """`GET /api/challenges/current`: today's assignments and any still open from an earlier day
    (FR-CHL-11d lets a deadline run past its day)."""

    permission_classes = [IsAuthenticated, CanTake]

    def get(self, request):
        now = clock.instant()
        today = clock.festival_day_of(now)
        rows = ChallengeAssignment.objects.filter(participant_id=request.user.pk).filter(
            Q(state__in=OPEN_STATES) | Q(festival_day=today)
        )
        return ok(
            {"challenges": [participant_assignment(a, now) for a in rows.order_by("assigned_at", "pk")]}
        )


class _ActionView(APIView):
    permission_classes = [IsAuthenticated, CanTake]
    operation = None

    def post(self, request, ref: str):
        v.body_of(request, frozenset())
        done = type(self).operation(
            account=request.user,
            ref=ref,
            correlation_id=audit.new_correlation_id(),
            source_address=client_address(request),
        )
        return ok({"challenge": participant_assignment(done, clock.instant())})


class AcceptView(_ActionView):
    operation = staticmethod(participation.accept)


class RejectView(_ActionView):
    operation = staticmethod(participation.reject)


class EvidenceView(APIView):
    """`POST /api/challenges/:ref/evidence`: 1 to 3 image parts named `evidence`, once (FR-CHL-22). The body
    is not read before the session, the CSRF header and the capability are checked."""

    authentication_classes = [HeaderCsrfAuthentication]
    permission_classes = [IsAuthenticated, CanTake]
    parser_classes = [MultiPartParser]
    handler: MultiFileCappedUploadHandler | None = None

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        limit = evidence.upload_cap_bytes()
        declared = request.META.get("CONTENT_LENGTH", "")
        if declared.isdigit() and int(declared) > limit * 3 + ENVELOPE_ALLOWANCE:
            raise errors.evidence_too_large(limit)
        self.handler = MultiFileCappedUploadHandler(request._request, limit)
        request._request.upload_handlers = [self.handler]

    def post(self, request, ref: str):
        handler = self.handler
        uploaded = []
        try:
            form = request.POST
            if handler.exceeded:
                raise errors.evidence_too_large(handler.limit)
            if handler.too_many_files:
                raise errors.evidence_limit()
            if handler.bad_shape or form:
                raise errors.evidence_shape()
            uploaded = request.FILES.getlist("evidence")
            checked = evidence.prepare_upload(request.user.pk, uploaded)
            done = submissions.submit(
                account=request.user,
                ref=ref,
                checked=checked,
                correlation_id=audit.new_correlation_id(),
                source_address=client_address(request),
            )
        finally:
            for part in uploaded:
                part.close()
            handler.close()
        return ok({"challenge": participant_assignment(done, clock.instant())}, status=201)
