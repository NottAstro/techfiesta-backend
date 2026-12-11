"""The payment record, its state history and the webhook receipts (SRS FR-PAY-8, FR-PAY-9, FR-DATA-4;
plan sections 3 and 4).

* `Payment`: one money movement for one target (FR-PAY-3e). Created `INITIATED` by initiation only; moved
  along the drawn edges by `processing.py`, `initiation.py`, `expiry.py` and `api.close_open`. Guard triggers
  (every role) keep the identity columns immutable, the gateway ids set-once and the state on the drawn edges.
* `PaymentHistory`: append-only (REVOKE plus triggers, SD-14), a database-proven chain per payment.
* `WebhookReceipt`: the verified payload of every gateway event (FR-PAY-9), keyed by the event id taken from
  the signed bytes. Unmatched and ignored receipts keep only a hash and ids (review M-3).

Every CHECK that needs more than a column comparison, the partial unique indexes' predicates, the triggers
and the composite foreign keys are SQL in the migrations (`0001`, `0002`).
"""

from __future__ import annotations

from django.db import models
from django.db.models import Q
from django.db.models.functions import Now

from apps.accounts.models import Account

from .types import OPEN_STATES, State


class Payment(models.Model):
    ref = models.CharField(max_length=11)  # PY-XXXXXXXX: the public id and our receipt at the gateway
    flow = models.CharField(max_length=13)
    target_type = models.CharField(max_length=25)
    target_id = models.BigIntegerField()  # the target's primary key; immutable
    payer = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="+")
    amount_paise = models.BigIntegerField()
    currency = models.CharField(max_length=3)
    state = models.CharField(max_length=9)
    provider = models.CharField(max_length=16)
    gateway_order_id = models.CharField(max_length=64, null=True)  # noqa: DJ001
    gateway_payment_id = models.CharField(max_length=64, null=True)  # noqa: DJ001
    gateway_signature = models.CharField(max_length=512, null=True)  # noqa: DJ001  (the webhook's, stored once)
    decided_by_receipt_id = models.BigIntegerField(null=True)  # composite FK in 0002
    expires_at = models.DateTimeField()
    deadline_source = models.CharField(max_length=7)
    settings_version = models.ForeignKey(
        "festival.PlatformSettingsHistory",
        to_field="version",
        db_column="settings_version",
        on_delete=models.PROTECT,
        related_name="+",
    )
    terminal_reason = models.CharField(max_length=20, null=True)  # noqa: DJ001
    applied_outcome = models.CharField(max_length=11, null=True)  # noqa: DJ001
    applied_reason = models.CharField(max_length=64, default="", db_default="")
    # Review H-3: the order-request lease. While it runs, one request owns the gateway call that creates this
    # payment's order. Taken or renewed only under the target lock (purpose INITIATE).
    order_lease_until = models.DateTimeField(null=True)
    correlation_id = models.UUIDField()
    created_at = models.DateTimeField(db_default=Now())
    state_changed_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["ref"], name="pay_ref_key"),
            # The target of each payable's link table FK (FR-DATA-3a, seam section 2).
            models.UniqueConstraint(fields=["id", "target_type", "target_id"], name="pay_target_key"),
            # FR-DATA-4. Partial, so setting the id is a non-key update (4.4b M-1): every payment lock stays
            # FOR NO KEY UPDATE.
            models.UniqueConstraint(
                fields=["gateway_payment_id"],
                condition=Q(gateway_payment_id__isnull=False),
                name="pay_gateway_payment_key",
            ),
            models.UniqueConstraint(
                fields=["provider", "gateway_order_id"],
                condition=Q(gateway_order_id__isnull=False),
                name="pay_gateway_order_key",
            ),
            models.UniqueConstraint(
                fields=["target_type", "target_id"],
                condition=Q(state__in=[s.value for s in OPEN_STATES]),
                name="pay_one_open",
            ),
            models.UniqueConstraint(
                fields=["target_type", "target_id"],
                condition=Q(state=State.SUCCESS.value),
                name="pay_one_success",
            ),
        ]
        indexes = [
            models.Index(
                fields=["expires_at", "id"],
                condition=Q(state__in=[s.value for s in OPEN_STATES]),
                name="pay_due_idx",
            ),
            models.Index(fields=["payer", "created_at"], name="pay_payer_idx"),
            models.Index(fields=["flow", "created_at"], name="pay_flow_created_idx"),
        ]

    def __str__(self) -> str:
        return self.ref


class WebhookReceipt(models.Model):
    provider = models.CharField(max_length=16)
    event_key = models.CharField(max_length=128)  # from the signed bytes only (review M-1)
    event_kind = models.CharField(max_length=14)
    gateway_order_id = models.CharField(max_length=64, null=True)  # noqa: DJ001
    gateway_payment_id = models.CharField(max_length=64, null=True)  # noqa: DJ001
    payment_ref = models.CharField(max_length=11, null=True)  # noqa: DJ001  (our receipt, as the event names it)
    amount_paise = models.BigIntegerField(null=True)
    currency = models.CharField(max_length=3, null=True)  # noqa: DJ001
    payment = models.ForeignKey(Payment, null=True, on_delete=models.PROTECT, related_name="receipts")
    raw_body = models.BinaryField(null=True)  # bytes, not text or jsonb: no NUL or \u0000 problem (PY-16)
    body_sha256 = models.CharField(max_length=64)
    body_bytes = models.IntegerField()
    signature = models.CharField(max_length=512, null=True)  # noqa: DJ001  (the verified header, WEBHOOK only)
    signed_at = models.DateTimeField(null=True)  # the gateway's timestamp (capture time for RECONCILIATION)
    source = models.CharField(max_length=14)
    outcome = models.CharField(max_length=17)
    received_at = models.DateTimeField(db_default=Now())
    processed_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["provider", "event_key"], name="rcpt_event_key"),
            models.UniqueConstraint(fields=["id", "payment"], name="rcpt_owner_key"),
        ]
        indexes = [
            models.Index(fields=["payment", "id"], name="rcpt_payment_idx"),
            models.Index(
                fields=["received_at", "id"], condition=Q(outcome="RECEIVED"), name="rcpt_received_idx"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.provider}:{self.event_key}"


class PaymentHistory(models.Model):
    payment = models.ForeignKey(Payment, on_delete=models.PROTECT, related_name="history")
    seq = models.IntegerField()
    prev_seq = models.IntegerField(null=True)
    from_state = models.CharField(max_length=9, null=True)  # noqa: DJ001
    to_state = models.CharField(max_length=9)
    source = models.CharField(max_length=14)
    reason = models.CharField(max_length=64, default="", db_default="")
    receipt_id = models.BigIntegerField(null=True)  # composite FK in 0002
    actor = models.ForeignKey(Account, null=True, on_delete=models.PROTECT, related_name="+")  # NULL = SYSTEM
    correlation_id = models.UUIDField()
    created_at = models.DateTimeField(db_default=Now())

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["payment", "seq"], name="hist_seq_key"),
            models.UniqueConstraint(fields=["payment", "to_state"], name="hist_state_once"),
            models.UniqueConstraint(fields=["payment", "seq", "to_state"], name="hist_chain_target"),
        ]

    def __str__(self) -> str:
        return f"{self.payment_id}#{self.seq}"
