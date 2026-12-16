"""Orders, reservations and registrations (plan section 3; SRS section 16.2; CK-3, CK-5, CK-7).

* `RegistrationOrder`: one checkout. Persisted states AWAITING_PAYMENT, PAID, EXPIRED, FAILED and COMPLETED
  (CK-5); only 4.6a1's `checkout.py` and `expiry.py` create or advance it.
* `CapacityReservation`: one place of one event for one order, live while ACTIVE and unexpired (CK-7).
* `Registration`: one participant in one event, created PENDING_PAYMENT (FR-REG-4).
* `Team` and `TeamMembership` (4.6c1, ED-07): the team of a TEAM line and its slots; a member's own
  `Registration` row is created at acceptance and shares the leader's order.
* `OrderLineItem` and `OrderStateChange` (TB-28): append-only by privilege and trigger (SD-14).

Every CHECK that needs more than a column comparison, the guard triggers and the composite foreign keys are
SQL in the migrations (`0001`, `0002`); schema tests prove each. The only writer of `places_reserved` is
`capacity.py`. No unique column uses `unique=True`: every key has an explicit name (the integrity mapping).
"""

from __future__ import annotations

from django.db import models
from django.db.models import Q
from django.db.models.functions import Now

from apps.accounts.models import Account
from apps.events.models import EventOption, RegisterableEvent


class RegistrationOrder(models.Model):
    ref = models.CharField(max_length=11)  # OR-XXXXXXXX
    payer = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="+")
    state = models.CharField(max_length=16)
    total_amount = models.BigIntegerField()  # paise
    reservation_expires_at = models.DateTimeField()
    created_at = models.DateTimeField()  # the checkout instant, written explicitly
    paid_at = models.DateTimeField(null=True)
    expired_at = models.DateTimeField(null=True)
    failed_at = models.DateTimeField(null=True)
    completed_at = models.DateTimeField(null=True)
    settings_version = models.ForeignKey(
        "festival.PlatformSettingsHistory",
        to_field="version",
        db_column="settings_version",
        on_delete=models.PROTECT,
        related_name="+",
    )
    request_key = models.CharField(max_length=64)
    request_hash = models.CharField(max_length=64)
    correlation_id = models.UUIDField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["ref"], name="registrations_order_ref_key"),
            models.UniqueConstraint(fields=["payer", "request_key"], name="registrations_order_request_key"),
            models.UniqueConstraint(
                fields=["id", "reservation_expires_at"], name="registrations_order_expiry_key"
            ),
        ]
        indexes = [
            models.Index(
                fields=["reservation_expires_at", "id"],
                condition=Q(state="AWAITING_PAYMENT"),
                name="registrations_order_due_idx",
            ),
            models.Index(fields=["payer", "created_at", "id"], name="registrations_order_payer_idx"),
        ]

    def __str__(self) -> str:
        return self.ref


class CapacityReservation(models.Model):  # noqa: DJ008  (an internal row: it has no display name)
    event = models.ForeignKey(RegisterableEvent, on_delete=models.PROTECT, related_name="+", db_index=False)
    order = models.ForeignKey(RegistrationOrder, on_delete=models.PROTECT, related_name="+", db_index=False)
    state = models.CharField(max_length=9)
    places = models.SmallIntegerField()  # always 1 (FR-REG-9)
    expires_at = models.DateTimeField()  # the order's, by composite FK (0002)
    created_at = models.DateTimeField()
    resolved_at = models.DateTimeField(null=True)
    release_reason = models.CharField(max_length=16, null=True)  # noqa: DJ001  (NULL = not released, a CHECK)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["id", "order", "event"], name="registrations_reservation_owner_key"
            ),
            models.UniqueConstraint(
                fields=["order", "event"],
                condition=Q(state="ACTIVE"),
                name="registrations_reservation_one_active",  # FR-DATA-2d
            ),
        ]
        indexes = [
            models.Index(
                fields=["event", "expires_at"],
                condition=Q(state="ACTIVE"),
                name="registrations_resv_live_idx",  # FR-DATA-2c
            ),
            models.Index(fields=["order"], name="registrations_resv_order_idx"),
        ]


class Registration(models.Model):
    ref = models.CharField(max_length=11)  # RG-XXXXXXXX
    event = models.ForeignKey(RegisterableEvent, on_delete=models.PROTECT, related_name="+", db_index=False)
    participant = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="+", db_index=False)
    order = models.ForeignKey(RegistrationOrder, on_delete=models.PROTECT, related_name="+", db_index=False)
    capacity_reservation = models.ForeignKey(
        CapacityReservation, null=True, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    option = models.ForeignKey(
        EventOption, null=True, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    state = models.CharField(max_length=25)
    is_paid = models.BooleanField()
    paid_at = models.DateTimeField(null=True)
    confirmed_at = models.DateTimeField(null=True)
    base_coins_awarded = models.IntegerField(null=True)  # FR-REG-15, FR-CFG-15: the effective value
    qr_token = models.CharField(max_length=26, null=True)  # noqa: DJ001  (NULL = not confirmed, a CHECK)
    voided_at = models.DateTimeField(null=True)
    void_reason = models.CharField(max_length=16, null=True)  # noqa: DJ001  (NULL = not void, a CHECK)
    # 4.6d1 (SRS 16.2): an Admin's cancellation (FR-REG-35). Set together once, only by `cancellation`.
    cancelled_at = models.DateTimeField(null=True)
    cancelled_by = models.ForeignKey(
        Account, null=True, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    cancellation_reason = models.TextField(null=True)  # noqa: DJ001  (NULL = not cancelled, a CHECK)
    qr_invalidated_at = models.DateTimeField(null=True)  # FR-REG-23: the token is kept, the scan refuses it
    event_config_version = models.IntegerField()
    # 4.6c1 (TM-3, TM-13): the team of a team registration (NULL for a solo one; immutable). A leader's row
    # carries the reservation; a member's row, created at acceptance, carries none. `held_reason` says why a
    # PENDING_TEAM_CONFIRMATION row waits (ED-C19 (c): a confirmed team that drops below its minimum returns
    # to that state, so CONFIRMED -> PENDING_TEAM_CONFIRMATION is an allowed edge); NULL in every other state.
    team = models.ForeignKey(
        "registrations.Team", null=True, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    held_reason = models.CharField(max_length=24, null=True)  # noqa: DJ001  (NULL = not held, a CHECK)
    # ED-C20 (4.6d handover): when the row last entered, or changed, its held reason (CP-3 stamps it when it
    # defers with LOCK_SET_STALE), so the owner's answer to ED-C20 is one branch. NULL while not held.
    held_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(db_default=Now())
    updated_at = models.DateTimeField(db_default=Now())

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["ref"], name="registrations_registration_ref_key"),
            # 4.6c1 (0004): the composite-FK target of a membership slot's row (immutable columns only).
            models.UniqueConstraint(
                fields=["id", "participant", "event", "order"], name="registrations_registration_member_key"
            ),
            models.UniqueConstraint(
                fields=["capacity_reservation"], name="registrations_registration_reservation_key"
            ),
            models.UniqueConstraint(
                fields=["id", "order", "event"], name="registrations_registration_owner_key"
            ),
            models.UniqueConstraint(
                fields=["id", "event", "participant"],
                name="registrations_registration_attendee_key",  # 4.6e: the composite FK target (4.6f too)
            ),
            models.UniqueConstraint(
                fields=["participant", "event"],
                condition=~Q(state__in=["CANCELLED", "VOID"]),
                name="registrations_registration_one_active",  # FR-DATA-2, AT-REG-13
            ),
            models.UniqueConstraint(
                fields=["qr_token"],
                condition=Q(qr_token__isnull=False),
                name="registrations_registration_qr_key",  # partial: a non-key update (4.4b M-1)
            ),
        ]
        indexes = [
            models.Index(fields=["participant", "created_at", "id"], name="registrations_reg_partic_idx"),
            models.Index(fields=["order"], name="registrations_reg_order_idx"),
            models.Index(fields=["event", "state"], name="registrations_reg_event_idx"),
            models.Index(  # 4.6d1: counts and verify of cancellations
                fields=["event", "cancelled_at"],
                condition=Q(state="CANCELLED"),
                name="registrations_reg_cancel_idx",
            ),
        ]

    def __str__(self) -> str:
        return self.ref


class Team(models.Model):  # noqa: DJ008
    """A team of one TEAM line of one order (slice 4.6c1; ED-07, TM-3). Created inside the checkout
    transaction, with its leader (the order's payer), the leader's registration and the LEADER slot. Every
    column is immutable (a trigger); there is no state column: the team's state is its leader registration's
    (`selectors.team_state`). 4.6d adds `locked_at`."""

    ref = models.CharField(max_length=11)  # TM-XXXXXXXX
    event = models.ForeignKey(RegisterableEvent, on_delete=models.PROTECT, related_name="+", db_index=False)
    order = models.ForeignKey(RegistrationOrder, on_delete=models.PROTECT, related_name="+", db_index=False)
    leader = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="+", db_index=False)
    name = models.CharField(max_length=60)
    participant_type = models.CharField(max_length=8)  # NMIMS or EXTERNAL, from the leader (FR-TEAM-33)
    locked_at = models.DateTimeField(null=True)  # 4.6d2 RL-11: stamped once at roster lock
    leader_changed_at = models.DateTimeField(null=True)  # 4.6d2 RL-14: monotonic on leader transfer
    created_at = models.DateTimeField(db_default=Now())

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["ref"], name="registrations_team_ref_key"),
            models.UniqueConstraint(fields=["order", "event"], name="registrations_team_order_event_key"),
            models.UniqueConstraint(  # the composite-FK target (0005)
                fields=["id", "event", "order"], name="registrations_team_owner_key"
            ),
        ]
        indexes = [
            models.Index(fields=["event", "id"], name="registrations_team_event_idx"),
            models.Index(
                fields=["event", "id"],
                condition=Q(locked_at__isnull=True),
                name="registrations_team_open_idx",
            ),
        ]

    def __str__(self) -> str:
        return self.ref


class TeamMembership(models.Model):  # noqa: DJ008
    """One slot of a team (SRS section 16.2 TeamMember / Invitation; ED-07): the LEADER, or an invitation
    that is INVITED, ACCEPTED, DECLINED, REMOVED or EXPIRED. A slot with `account` NULL holds a SAP ID for a
    person with no ACTIVE account yet (`held_sap_id`); the key is bound at activation and purged at every
    terminal state (a CHECK). Written only by a holder of the team's order lock."""

    ref = models.CharField(max_length=11)  # IV-XXXXXXXX
    team = models.ForeignKey(Team, on_delete=models.PROTECT, related_name="+", db_index=False)
    event = models.ForeignKey(RegisterableEvent, on_delete=models.PROTECT, related_name="+", db_index=False)
    order = models.ForeignKey(RegistrationOrder, on_delete=models.PROTECT, related_name="+", db_index=False)
    role = models.CharField(max_length=6)
    state = models.CharField(max_length=8)
    account = models.ForeignKey(
        Account, null=True, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    held_sap_id = models.CharField(max_length=12, null=True)  # noqa: DJ001  (NULL = no key held, a CHECK)
    registration = models.ForeignKey(
        Registration, null=True, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    invited_by = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="+", db_index=False)
    invited_at = models.DateTimeField()
    responded_at = models.DateTimeField(null=True)
    bound_at = models.DateTimeField(null=True)
    removed_by = models.ForeignKey(
        Account, null=True, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    removed_at = models.DateTimeField(null=True)
    expired_at = models.DateTimeField(null=True)
    expire_reason = models.CharField(max_length=16, null=True)  # noqa: DJ001  (NULL = not expired, a CHECK)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["ref"], name="registrations_membership_ref_key"),
            # FR-DATA-3, MEMBER_ALREADY_ON_TEAM: a person is on at most one team of an event while ACCEPTED.
            models.UniqueConstraint(
                fields=["account", "event"],
                condition=Q(state="ACCEPTED"),
                name="registrations_membership_one_per_event",
            ),
            models.UniqueConstraint(
                fields=["team", "account"],
                condition=Q(state__in=["INVITED", "ACCEPTED"], account__isnull=False),
                name="registrations_membership_once_per_team",
            ),
            models.UniqueConstraint(
                fields=["team", "held_sap_id"],
                condition=Q(held_sap_id__isnull=False),
                name="registrations_membership_held_once",
            ),
            models.UniqueConstraint(
                fields=["team"], condition=Q(role="LEADER"), name="registrations_membership_one_leader"
            ),
            # Partial: setting it at acceptance is a non-key update (the 4.4b M-1 lesson).
            models.UniqueConstraint(
                fields=["registration"],
                condition=Q(registration__isnull=False),
                name="registrations_membership_registration_key",
            ),
        ]
        indexes = [
            models.Index(
                fields=["account", "invited_at", "id"],
                condition=Q(account__isnull=False),
                name="registrations_member_acct_idx",
            ),
            models.Index(
                fields=["held_sap_id"],
                condition=Q(held_sap_id__isnull=False),
                name="registrations_member_held_idx",
            ),
            models.Index(fields=["team", "id"], name="registrations_member_team_idx"),
        ]

    def __str__(self) -> str:
        return self.ref


class OrderLineItem(models.Model):  # noqa: DJ008
    """Append-only. `registration` is the payer's own (the leader's, for a TEAM line); `team` is set at
    INSERT and never updated (4.6c1, FR-PAY-3d)."""

    order = models.ForeignKey(RegistrationOrder, on_delete=models.PROTECT, related_name="+", db_index=False)
    event = models.ForeignKey(RegisterableEvent, on_delete=models.PROTECT, related_name="+", db_index=False)
    registration = models.ForeignKey(Registration, on_delete=models.PROTECT, related_name="+", db_index=False)
    position = models.SmallIntegerField()  # submission order
    fee_amount = models.BigIntegerField()
    participation_mode = models.CharField(max_length=4)
    event_config_version = models.IntegerField()
    team = models.ForeignKey(Team, null=True, on_delete=models.PROTECT, related_name="+", db_index=False)
    created_at = models.DateTimeField(db_default=Now())

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["order", "event"], name="registrations_lineitem_order_event_key"),
            models.UniqueConstraint(fields=["registration"], name="registrations_lineitem_registration_key"),
            models.UniqueConstraint(fields=["order", "position"], name="registrations_lineitem_position_key"),
        ]
        indexes = [models.Index(fields=["event", "order"], name="registrations_lineitem_ev_idx")]  # 4.6d1


class OrderStateChange(models.Model):  # noqa: DJ008
    """Append-only history (TB-28). Each state is entered once, so `UNIQUE (order, to_state)`."""

    order = models.ForeignKey(RegistrationOrder, on_delete=models.PROTECT, related_name="+", db_index=False)
    from_state = models.CharField(max_length=16, null=True)  # noqa: DJ001  (NULL = the first entry)
    to_state = models.CharField(max_length=16)
    cause = models.CharField(max_length=20)
    actor_type = models.CharField(max_length=11)
    correlation_id = models.UUIDField()
    created_at = models.DateTimeField(db_default=Now())

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["order", "to_state"], name="registrations_history_once")
        ]


class OrderPayment(models.Model):  # noqa: DJ008
    """The link between an order and a payment (adoption section 2: a link table only; append-only). The
    payments core inserts a payment; `on_initiated` (S-5) writes this row in the same transaction. An
    order may
    have several payments over time; the database proves both directions (one link per payment, and the
    payment's
    own target is this order)."""

    order = models.ForeignKey(RegistrationOrder, on_delete=models.PROTECT, related_name="+", db_index=False)
    payment_id = models.BigIntegerField()  # composite key to payments_payment (0003)
    target_type = models.CharField(max_length=25)  # always REGISTRATION_ORDER (CHECK)
    created_at = models.DateTimeField(db_default=Now())

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["payment_id"], name="registrations_orderpayment_payment_key")
        ]
        indexes = [models.Index(fields=["order", "id"], name="registrations_opay_order_idx")]


class RegistrationReviewFlag(models.Model):  # noqa: DJ008
    """4.6c2 (FR-TEAM-51): an append-only Admin review flag created when a profile edit (year, campus or
    programme) makes an existing CONFIRMED registration ineligible. An Admin resolves it with a reason; it
    never changes or cancels the registration."""

    ref = models.CharField(max_length=11)  # RF-XXXXXXXX
    registration = models.ForeignKey(Registration, on_delete=models.PROTECT, related_name="+", db_index=False)
    event = models.ForeignKey(RegisterableEvent, on_delete=models.PROTECT, related_name="+", db_index=False)
    participant = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="+", db_index=False)
    changed_fields = models.JSONField()
    reasons = models.JSONField()
    state = models.CharField(max_length=10)
    created_at = models.DateTimeField(db_default=Now())
    resolved_at = models.DateTimeField(null=True)
    resolved_by = models.ForeignKey(
        Account, null=True, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    resolution_reason = models.TextField(null=True)  # noqa: DJ001  (NULL while OPEN, CHECK when RESOLVED)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["ref"], name="registrations_reviewflag_ref_key"),
            models.UniqueConstraint(
                fields=["registration"],
                condition=Q(state="OPEN"),
                name="registrations_reviewflag_one_open",
            ),
        ]
        indexes = [
            models.Index(fields=["state", "created_at", "id"], name="registrations_rflag_state_idx"),
            models.Index(fields=["registration", "id"], name="registrations_rflag_reg_idx"),
            models.Index(fields=["event", "state", "id"], name="registrations_rflag_ev_idx"),
        ]

    def __str__(self) -> str:
        return self.ref
