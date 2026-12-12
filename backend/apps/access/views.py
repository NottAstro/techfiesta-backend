"""Permission-grant endpoints (Task 11, C-6). Thin: `services` holds the rules, `selectors` the reads."""

from __future__ import annotations

from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from apps.accounts.models import Account, Role
from apps.audit.service import client_address
from apps.core.errors import ApiError, ErrorCode
from apps.core.pagination import EnvelopePageNumberPagination
from apps.core.responses import ok

from . import selectors, services
from .capabilities import Capability
from .permissions import requires
from .serializers import GrantSerializer, RevokeSerializer, grant_payload

CanGrantProctor = requires(Capability.GRANT_PROCTOR, "You may not manage permissions.")  # Admin only, ED-C17


def _valid(serializer_class, request) -> dict:
    serializer = serializer_class(data=request.data, context={"request": request})
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


class GrantView(APIView):
    """`POST /api/admin/permissions/grant` (FR-RBAC-8, FR-RBAC-9). Who may grant what is decided in the
    service, from the signed-in account."""

    permission_classes = [IsAuthenticated, CanGrantProctor]

    def post(self, request):
        data = _valid(GrantSerializer, request)
        grant = services.grant_permission(
            data["account_id"],
            data["permission"],
            reason=data["reason"],
            expires_at=data["expires_at"],
            scope_event_id=data["scope"]["event_id"]
            if data["scope"] and data["scope"]["type"] == "EVENT"
            else None,
            scope_lab_session_ref=(
                data["scope"]["session_ref"]
                if data["scope"] and data["scope"]["type"] == "LAB_SESSION"
                else None
            ),
            actor=request.user,
            source_address=client_address(request),
        )
        return ok({"grant": grant_payload(grant, now=timezone.now())}, status=status.HTTP_201_CREATED)


class RevokeView(APIView):
    """`POST /api/admin/permissions/revoke`: ends the grant and the holder's sessions (FR-RBAC-16)."""

    permission_classes = [IsAuthenticated, CanGrantProctor]

    def post(self, request):
        data = _valid(RevokeSerializer, request)
        grant = services.revoke_permission(
            data["grant_id"],
            reason=data["reason"],
            actor=request.user,
            source_address=client_address(request),
        )
        return ok({"grant": grant_payload(grant, now=timezone.now())})


class AccountGrantsView(APIView):
    """`GET /api/admin/accounts/<id>/grants` (FR-RBAC-3d, AT-RBAC-20). An Admin sees every grant. A SideQuest
    Manager or an Event Coordinator sees only the permissions they may grant, and only on accounts within
    their authority (C-6), so they can revoke a grant they did not make.

    `status` is computed from the grant row alone (revoked, expired or active). A grant held by a suspended or
    otherwise ineligible holder can show ACTIVE here while `selectors.listed_grants` does not count it.
    `effective` (M-1) says whether the grant counts now, taken from that same selector."""

    permission_classes = [IsAuthenticated, CanGrantProctor]

    def get(self, request, account_id: int):
        actor = request.user
        target = Account.objects.filter(pk=account_id).first()
        if target is None:
            raise ApiError(ErrorCode.NOT_FOUND, "There is no such account.", status=404)
        permissions = selectors.visible_permissions(actor, target)
        if permissions is selectors.OUT_OF_AUTHORITY:
            raise ApiError(ErrorCode.FORBIDDEN, "This account is outside your authority.", status=403)
        now = timezone.now()
        paginator = EnvelopePageNumberPagination()
        own_events = None
        if actor.role == Role.EVENT_COORDINATOR:  # C-6: unscoped grants and grants on their own events only
            from apps.events.scope import assigned_event_ids  # lazy: access never imports events at load

            own_events = assigned_event_ids(actor.pk)
        page = paginator.paginate_queryset(
            selectors.grants_of(target.pk, permissions=permissions, now=now, own_event_ids=own_events),
            request,
            view=self,
        )
        counting = selectors.effective_grant_ids(target, now=now)  # M-1: the one effective-grant rule
        return paginator.get_paginated_response(
            [grant_payload(grant, now=now, effective=grant.pk in counting) for grant in page]
        )
