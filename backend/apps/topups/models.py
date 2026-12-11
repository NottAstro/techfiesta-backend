"""The top-up record and its payment link (SRS section 10, 16.2 "TopUp"; plan sections 3 and 4; TB-14).

* `TopUp` (TU-3): the participant's purchase of coins. It is created `AWAITING_PAYMENT` by initiation
  (with its `TOPUP_PENDING` ledger note) and changes once, to `CREDITED` or `UNFULFILLED`, under a guard
  trigger. Every money column is immutable. DELETE and TRUNCATE are refused for every role.
* `TopUpPayment`: the link table of the payable seam (adoption section 2), append-only (REVOKE plus triggers,
  SD-14). The composite key to `payments_payment` proves both directions of the link (FR-DATA-3a).

Only the unique constraints and indexes are declared here. The CHECK constraints, the triggers and the
composite foreign keys are written in the migrations as SQL (`0001`, `0002`; TD-41 (a)). The ledger-entry
columns are plain integers: their composite keys to the ledger are in `0002`. Only `created_at` of the
link has a database default; the service sets the top-up's `created_at` (the posting instant, TU-11).
"""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.db.models.functions import Now

_ACCOUNT = settings.AUTH_USER_MODEL


class TopUp(models.Model):
    ref = models.CharField(max_length=11)  # TU-XXXXXXXX: the public id and the ledger source id
    payer = models.ForeignKey(_ACCOUNT, on_delete=models.PROTECT, related_name="+")
    amount_paise = models.BigIntegerField()  # whole rupees (B-2)
    rate_coins_per_rupee = models.IntegerField()  # the rate in force at initiation (FR-TOP-4)
    coins = models.BigIntegerField()  # a quote, not holdings: (amount_paise / 100) * rate, proved by a CHECK
    settings_version = models.ForeignKey(
        "festival.PlatformSettingsHistory",
        to_field="version",
        db_column="settings_version",
        on_delete=models.PROTECT,
        related_name="+",
    )
    terms_version = models.SmallIntegerField()
    disclosed_expiry_at = models.DateTimeField(null=True)  # the coin expiry the participant was shown
    state = models.CharField(max_length=16)
    close_reason = models.CharField(max_length=17, null=True)  # noqa: DJ001
    expires_at = models.DateTimeField()
    pending_entry_id = models.BigIntegerField()  # the TOPUP_PENDING entry; composite FK in 0002
    credit_entry_id = models.BigIntegerField(null=True)  # the TOPUP_CREDIT entry; composite FK in 0002
    confirmation_email = models.ForeignKey(
        "notifications.EmailLog", null=True, on_delete=models.PROTECT, related_name="+"
    )
    correlation_id = models.UUIDField()
    created_at = models.DateTimeField()  # the posting instant, set by the service (TU-11)
    resolved_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["ref"], name="topups_ref_key"),
            models.UniqueConstraint(fields=["pending_entry_id"], name="topups_pending_entry_key"),
            # Partial: setting them at resolution is a non-key update (4.4b M-1), so every top-up lock stays
            # FOR NO KEY UPDATE.
            models.UniqueConstraint(
                fields=["credit_entry_id"],
                condition=Q(credit_entry_id__isnull=False),
                name="topups_credit_entry_key",
            ),
            models.UniqueConstraint(
                fields=["confirmation_email"],
                condition=Q(confirmation_email__isnull=False),
                name="topups_email_key",
            ),
        ]
        indexes = [
            models.Index(fields=["payer", "state", "expires_at"], name="topups_payer_idx"),
            models.Index(
                fields=["expires_at", "id"], condition=Q(state="AWAITING_PAYMENT"), name="topups_due_idx"
            ),
        ]

    def __str__(self) -> str:
        return self.ref


class TopUpPayment(models.Model):
    """One payment of one top-up (the seam's link table, adoption section 2). Append-only."""

    topup = models.ForeignKey(TopUp, on_delete=models.PROTECT, related_name="+")
    payment_id = models.BigIntegerField()  # composite FK (payment_id, target_type, topup_id) in 0002
    target_type = models.CharField(max_length=25)  # always TOPUP (a CHECK)
    created_at = models.DateTimeField(db_default=Now())

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["payment_id"], name="topups_topuppayment_payment_key"),
        ]
        indexes = [models.Index(fields=["topup", "id"], name="topups_topuppayment_topup_idx")]

    def __str__(self) -> str:
        return f"{self.topup_id}:{self.payment_id}"
