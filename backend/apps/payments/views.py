"""The payment routes (plan section 8): thin views over `initiation.py` and `webhook.py`."""

from __future__ import annotations

import logging
import re
import uuid

from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.access.capabilities import Capability
from apps.access.permissions import requires
from apps.audit.service import client_address
from apps.core.errors import ApiError, ErrorCode, error_body
from apps.idempotency import records

from . import initiation, refs, registry, serializers, webhook
from .adapters.base import GatewayUnavailable
from .models import Payment
from .types import MAX_BODY_BYTES

logger = logging.getLogger(__name__)

CanMakePayments = requires(Capability.MAKE_PAYMENTS, "Only a participant can pay.")
TARGET_TYPE = re.compile(r"^[A-Z_]{3,32}\Z")
TARGET_REF = re.compile(r"^[A-Za-z0-9-]{3,32}\Z")
GATEWAY_BUSY = "The payment service is unavailable. Retry with the same Idempotency-Key."


def _bad_request(errors: dict[str, str], message: str = "The request is invalid.") -> ApiError:
    return ApiError(ErrorCode.VALIDATION_FAILED, message, status=400, errors=errors)


class InitiateView(APIView):
    """`POST /api/payments/initiate`: body exactly `{target_type, target_id}`; `Idempotency-Key` required."""

    permission_classes = [IsAuthenticated, CanMakePayments]

    def post(self, request):
        data = request.data
        if not isinstance(data, dict) or set(data) != {"target_type", "target_id"}:
            raise _bad_request(
                {"body": "Send exactly target_type and target_id."}
            )  # unknown keys are not echoed
        target_type, target_ref = data["target_type"], data["target_id"]
        errors: dict[str, str] = {}
        if not isinstance(target_type, str) or not TARGET_TYPE.match(target_type):
            errors["target_type"] = "Must be a payment target type."
        if not isinstance(target_ref, str) or not TARGET_REF.match(target_ref):
            errors["target_id"] = "Must be the target's reference."
        key = request.headers.get("Idempotency-Key")
        if key is None:
            errors["idempotency_key"] = "The Idempotency-Key header is required."
        elif not records.valid_key(key):
            errors["idempotency_key"] = "Must be 8 to 64 letters, digits, hyphens or underscores."
        if errors:
            raise _bad_request(errors)
        try:
            result = initiation.initiate(
                payer=request.user,
                target_type=target_type,
                target_ref=target_ref,
                key=key,
                correlation_id=uuid.uuid4(),
            )
        except GatewayUnavailable:
            busy = Response(error_body(ErrorCode.SERVER_ERROR, GATEWAY_BUSY), status=503)
            busy["Retry-After"] = "2"
            return busy
        payment = result.payment
        handler = registry.get(payment.target_type)
        return Response(
            {
                "ok": True,
                "payment": serializers.payment_payload(payment, handler),
                "checkout": serializers.checkout_payload(payment),
                "replayed": result.replayed,
            },
            status=201,
        )


class DetailView(APIView):
    """`GET /api/payments/<ref>`: the payer's own payment; anyone else's, and a malformed ref, is a 404.
    Clients poll this until `confirmed` is true or the state is FAILED, CANCELLED or EXPIRED (FR-PAY-5)."""

    permission_classes = [IsAuthenticated, CanMakePayments]

    def get(self, request, ref: str):
        if not refs.valid_ref(ref):
            raise ApiError(ErrorCode.NOT_FOUND, "Not found.", status=404)
        payment = Payment.objects.filter(ref=ref, payer_id=request.user.pk).first()
        if payment is None:
            raise ApiError(ErrorCode.NOT_FOUND, "Not found.", status=404)
        handler = registry.get(payment.target_type)
        return Response(
            {
                "ok": True,
                "payment": serializers.payment_payload(payment, handler),
                "checkout": serializers.checkout_payload(payment),
            }
        )


class WebhookView(APIView):
    """`POST /api/webhooks/payment`: the gateway's callback. No authentication class, so no CSRF and no
    session: the signature is the only credential (FR-PAY-6). It never reads `request.user`. A rejected
    request answers 400, a verified one 200, a payable that is not ready 503."""

    authentication_classes = ()
    permission_classes = (AllowAny,)
    parser_classes = ()
    http_method_names = ["post", "options"]

    def post(self, request):
        django_request = request._request
        declared = django_request.META.get("CONTENT_LENGTH") or ""
        too_large = declared.isascii() and declared.isdigit() and int(declared) > MAX_BODY_BYTES
        # Bounded: never the whole stream (review L-2). A declared length over the cap is refused unread.
        body = b"" if too_large else django_request.read(MAX_BODY_BYTES + 1)
        result = webhook.receive(
            body=body,
            headers=request.headers,
            address=client_address(request),
            declared_bytes=int(declared) if too_large else None,
        )
        if result.rejected:
            return Response(error_body(ErrorCode.VALIDATION_FAILED, webhook.REJECTED_MESSAGE), status=400)
        if result.status == 503:
            busy = Response(
                error_body(ErrorCode.SERVER_ERROR, "The service is busy. Please try again in a moment."),
                status=503,
            )
            busy["Retry-After"] = str(result.retry_after or 2)
            return busy
        return Response({"ok": True})
