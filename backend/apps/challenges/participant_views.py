"""Participant challenge routes (slice 4.9b; SRS §15.4.3). Own assignments only."""

from __future__ import annotations

from django.db.models import Q
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from apps.access.capabilities import Capability
from apps.access.permissions import requires
from apps.audit import service as audit
from apps.audit.service import client_address
from apps.core.responses import ok
from apps.sidequest import clock
from apps.sidequest import validation as v

from . import participation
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
