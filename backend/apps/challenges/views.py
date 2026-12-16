"""Challenge pool HTTP views (slice 4.9a; SRS §15.4a). The capability admits the role; the service re-reads
the account under lock before it writes."""

from __future__ import annotations

from rest_framework import status as http
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from apps.access.capabilities import Capability
from apps.access.permissions import requires
from apps.audit import service as audit
from apps.audit.service import client_address
from apps.core.responses import ok
from apps.sidequest import validation as v
from apps.sidequest.errors import not_found

from . import selectors, service

CanManage = requires(
    Capability.MANAGE_CHALLENGE_POOLS,
    "Only an Admin, SideQuest Manager or Coin Manager may manage challenge pools.",
)
CanApprove = requires(
    Capability.APPROVE_CHALLENGE_POOLS, "Only an Admin may approve or reject a challenge pool."
)
CanActivate = requires(
    Capability.ACTIVATE_CHALLENGE_POOLS,
    "Only an Admin or SideQuest Manager may activate or retire a challenge pool.",
)


def _write(request) -> dict:
    return {
        "actor": request.user,
        "correlation_id": audit.new_correlation_id(),
        "source_address": client_address(request),
    }


def _version(data: dict) -> int:
    return v.whole("version", data.get("version"), low=1, high=2**31 - 1)


def _detail(pool, *, status: int = 200):
    return ok({"pool": selectors.pool_detail(pool)}, status=status)


class PoolListView(APIView):
    permission_classes = [IsAuthenticated, CanManage]

    def get(self, request):
        return ok({"pools": selectors.pool_list()})

    def post(self, request):
        data = v.body_of(request, service.POOL_FIELDS)
        return _detail(service.create_pool(data=data, **_write(request)), status=http.HTTP_201_CREATED)


class PoolDetailView(APIView):
    permission_classes = [IsAuthenticated, CanManage]

    def get(self, request, ref: str):
        pool = selectors.pool_by_ref(ref)
        if pool is None:
            raise not_found("There is no such challenge pool.")
        return _detail(pool)

    def patch(self, request, ref: str):
        data = v.body_of(request, service.POOL_FIELDS | {"version"})
        changes = {name: value for name, value in data.items() if name != "version"}
        return _detail(
            service.update_pool(pool_ref=ref, changes=changes, version=_version(data), **_write(request))
        )


class DefinitionListView(APIView):
    permission_classes = [IsAuthenticated, CanManage]

    def post(self, request, ref: str):
        data = v.body_of(request, service.DEFINITION_FIELDS | {"version"})
        fields = {name: value for name, value in data.items() if name != "version"}
        pool, _ = service.add_definition(pool_ref=ref, data=fields, version=_version(data), **_write(request))
        return _detail(pool, status=http.HTTP_201_CREATED)


class DefinitionDetailView(APIView):
    permission_classes = [IsAuthenticated, CanManage]

    def patch(self, request, ref: str, definition_ref: str):
        data = v.body_of(request, service.DEFINITION_FIELDS | {"version"})
        changes = {name: value for name, value in data.items() if name != "version"}
        pool, _ = service.update_definition(
            pool_ref=ref,
            definition_ref=definition_ref,
            changes=changes,
            version=_version(data),
            **_write(request),
        )
        return _detail(pool)


class ApplyFeeView(APIView):
    permission_classes = [IsAuthenticated, CanManage]

    def post(self, request, ref: str):
        data = v.body_of(request, frozenset({"version", "is_free", "acceptance_fee"}))
        return _detail(service.apply_fee(pool_ref=ref, data=data, version=_version(data), **_write(request)))


class _ActionView(APIView):
    operation = None

    def post(self, request, ref: str):
        data = v.body_of(request, frozenset({"version"}))
        return _detail(type(self).operation(pool_ref=ref, version=_version(data), **_write(request)))


class SubmitView(_ActionView):
    permission_classes = [IsAuthenticated, CanManage]
    operation = staticmethod(service.submit)


class ApproveView(_ActionView):
    permission_classes = [IsAuthenticated, CanApprove]
    operation = staticmethod(service.approve)


class ActivateView(_ActionView):
    permission_classes = [IsAuthenticated, CanActivate]
    operation = staticmethod(service.activate)


class RetireView(_ActionView):
    permission_classes = [IsAuthenticated, CanActivate]
    operation = staticmethod(service.retire)


class RejectView(APIView):
    permission_classes = [IsAuthenticated, CanApprove]

    def post(self, request, ref: str):
        data = v.body_of(request, frozenset({"version", "reason"}))
        return _detail(
            service.reject(pool_ref=ref, version=_version(data), reason=data.get("reason"), **_write(request))
        )
