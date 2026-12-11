"""The participant top-up routes (plan section 8): thin views over `initiation.py` (TU-9, TU-10, FR-API-26).

Each view admits `MAKE_PAYMENTS` before any lookup (the permission class runs first). There is no list route,
no filter, and no route that credits, refunds, reverses or converts coins (FR-TOP-13, 14, FR-API-24): the only
path that credits is the payments webhook, through `TopupPayable.on_success`.
"""

from __future__ import annotations

import uuid

from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from apps.access.capabilities import Capability
from apps.access.permissions import requires
from apps.core.db.snapshot import read_snapshot
from apps.core.responses import ok
from apps.ledger import clock

from . import initiation, refs, selectors, serializers
from .errors import not_found

CanBuyCoins = requires(Capability.MAKE_PAYMENTS, "Only a participant can buy coins.")
IDEMPOTENCY_HEADER = "Idempotency-Key"


class TermsView(APIView):
    """`GET /api/topups/terms`: whether top-ups are open, the rate, the limits and the terms to show."""

    permission_classes = [IsAuthenticated, CanBuyCoins]

    def get(self, request):
        with read_snapshot():
            stamp = selectors.settings_stamp()
            payload = serializers.terms_payload(
                payer_id=request.user.pk, stamp=stamp, instant=clock.posting_instant()
            )
        return ok({"topups": payload})


class InitiateView(APIView):
    """`POST /api/topups/initiate`: exactly `{amount_paise, expected_coins, terms_version, terms_accepted,
    coin_expiry_at}`; `Idempotency-Key` required. The payment then starts through 4.5's
    `POST /api/payments/initiate` with `{"target_type": "TOPUP", "target_id": "TU-..."}` (TU-9)."""

    permission_classes = [IsAuthenticated, CanBuyCoins]

    def post(self, request):
        parsed = initiation.parse_request(request.data)
        outcome = initiation.initiate(
            payer_id=request.user.pk,
            request=parsed,
            idempotency_key=request.headers.get(IDEMPOTENCY_HEADER),
            correlation_id=uuid.uuid4(),
        )
        return ok({**outcome.body, "replayed": outcome.replayed}, status=outcome.status)


class DetailView(APIView):
    """`GET /api/topups/<ref>`: the payer's own top-up; another's, an unknown and a malformed ref are 404."""

    permission_classes = [IsAuthenticated, CanBuyCoins]

    def get(self, request, ref: str):
        if not refs.valid_ref(ref):
            raise not_found()
        with read_snapshot():
            topup = selectors.topup_for(ref=ref, payer_id=request.user.pk)
            if topup is None:
                raise not_found()
            return ok({"topup": serializers.detail_payload(topup)})
