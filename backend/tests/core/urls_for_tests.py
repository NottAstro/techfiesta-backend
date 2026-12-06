"""Test-only URLconf: the real routes plus probe views that exercise the API conventions.

Lives under tests/ so none of these views can reach production (Phase 1 risk R8).
"""

from __future__ import annotations

import datetime as dt

from django.http import HttpResponse
from django.urls import path
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import NotAuthenticated, Throttled
from rest_framework.generics import ListAPIView
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from apps.core.errors import ApiError, ErrorCode
from apps.core.fields import CoinField, PaiseField
from config import urls as real_urls


class MemberSerializer(serializers.Serializer):
    sap = serializers.RegexField(r"^[0-9]{8,12}$")


class SubmissionSerializer(serializers.Serializer):
    events = serializers.ListField(child=serializers.CharField(), min_length=1)
    members = MemberSerializer(many=True)
    fee = PaiseField()
    coins = CoinField()

    def validate(self, attrs):
        if attrs["coins"] > 1000:
            raise serializers.ValidationError("Coin amount exceeds the allowed maximum.")
        return attrs


@api_view(["POST"])
@permission_classes([AllowAny])
def validate_submission(request):
    serializer = SubmissionSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    return Response({"ok": True})


@api_view(["GET"])
@permission_classes([AllowAny])
def raise_api_error(request):
    raise ApiError(
        ErrorCode.EVENT_FULL, "Code Vyuh 26 has reached capacity.", status=409, errors={"events": "Full."}
    )


@api_view(["GET"])
@permission_classes([AllowAny])
def raise_not_authenticated(request):
    raise NotAuthenticated()


@api_view(["GET"])
@permission_classes([AllowAny])
def raise_throttled(request):
    raise Throttled(wait=30)


@api_view(["GET"])
@permission_classes([AllowAny])
def raise_unhandled(request):
    raise RuntimeError("internal detail that must not leak")


@api_view(["GET"])
def protected(request):  # default permission: IsAuthenticated
    return Response({"ok": True})


@api_view(["GET"])
@permission_classes([AllowAny])
def timestamp(request):
    moment = dt.datetime(2027, 2, 10, 13, 15, tzinfo=dt.UTC)
    return Response({"ok": True, "at": serializers.DateTimeField().to_representation(moment)})


class NumberList(ListAPIView):
    permission_classes = [AllowAny]

    class _Serializer(serializers.Serializer):
        n = serializers.IntegerField()

    serializer_class = _Serializer

    def get_queryset(self):
        return [{"n": n} for n in range(1, 8)]


def plain_django_post(request):  # not DRF: CsrfViewMiddleware protects it
    return HttpResponse("ok")


def plain_django_crash(request):
    raise RuntimeError("internal detail that must not leak")


urlpatterns = [
    path("api/_test/validate", validate_submission),
    path("api/_test/api-error", raise_api_error),
    path("api/_test/not-authenticated", raise_not_authenticated),
    path("api/_test/throttled", raise_throttled),
    path("api/_test/unhandled", raise_unhandled),
    path("api/_test/protected", protected),
    path("api/_test/timestamp", timestamp),
    path("api/_test/numbers", NumberList.as_view()),
    path("api/_test/plain-post", plain_django_post),
    path("api/_test/plain-crash", plain_django_crash),
    *real_urls.urlpatterns,  # last, so the real /api catch-all cannot shadow the probes above
]

handler404 = real_urls.handler404
handler500 = real_urls.handler500
