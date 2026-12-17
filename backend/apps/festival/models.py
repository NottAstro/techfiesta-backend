"""Platform configuration: SRS §4.5 (FR-CFG-12–15), §16.2 "Configuration" (FR-DATA-18).

* `Campus` (TB-01): the Admin-maintained campus list (FR-TEAM-3, FR-CFG-12). Ships empty; content comes only
  from the owner's authoritative list (OD-14, SD-13).
* `PlatformSettings` (TB-02, Phase 2 subset): a versioned singleton holding the TB-54 security values that the
  SRS makes Admin-configurable. Later phases add their own fields.
* `PlatformSettingsHistory`: one append-only row per settings version (FR-CFG-15, FR-DATA-18). Protected by
  privilege removal only (SD-14).
* Phase 4.1 (festival configuration): the calendar, info and social-link columns on `PlatformSettings`
  (`FESTIVAL_SETTING_FIELDS`), `FestivalDay` (a row per derived day, FR-SYS-5, FR-DATA-24) and `EventCategory`
  (the Admin-maintained category list, FR-CFG-5).
"""

# ruff: noqa: DJ001  (4.1: the info columns are NULL until an Admin sets them, with a not-blank CHECK)
from __future__ import annotations

from datetime import UTC, datetime

from django.conf import settings
from django.db import models
from django.db.models import F, Func, Q, Value
from django.db.models.functions import Lower, Mod, Now
from django.db.models.lookups import Exact, LessThanOrEqual

# The editable TB-54 values (decision 1.12), as stored on PlatformSettings. Code constants are not columns.
SETTING_FIELDS: tuple[str, ...] = (
    "otp_validity_minutes",
    "otp_max_failed_verifications",
    "otp_cooldown_minutes",
    "otp_requests_per_window",
    "otp_request_window_minutes",
    "setup_link_validity_hours",
    "temporary_password_validity_hours",
    "reset_token_validity_minutes",
    "session_inactivity_staff_minutes",
    "session_inactivity_participant_minutes",
    "login_failures_per_account",
    "login_failures_per_ip",
    "login_failure_window_minutes",
    "reset_requests_per_account",
    "reset_requests_per_ip",
    "reset_request_window_minutes",
    "signups_per_ip",
    "signup_window_minutes",
    "id_document_max_bytes",
    # 4.2a CS-9 (SD-112, M-4): the anonymous public-content limits (NFR-SEC-8); festival.0003.
    "public_reads_per_ip",
    "public_image_reads_per_ip",
    "public_read_window_minutes",
    # 4.4a LG-13 (plan section 3.3): how long a redemption hold lasts before the expiry job releases it
    # (FR-LDG-19, FR-TOP-20); festival.0004.
    "redemption_hold_expiry_minutes",
    # 4.6a1 CK-13 (FR-REG-13 "Admin-configurable"): how long an unpaid order holds its places; 5 to 1,440
    # (CHECK `festival_ps_registration_hold_range`); festival.0008_registration_hold.
    "registration_hold_minutes",
    # 4.13a AC-16 (NFR-SEC-8, SD-40): the accommodation submission limit, per account; festival.0009.
    "accommodation_submissions_per_account",
    "accommodation_submission_window_minutes",
    # 4.6c1 TM-9 (NFR-SEC-10, SD-40): the team-member lookup budget per account, one window; festival.0010.
    "team_lookups_per_account",
    "team_lookup_window_minutes",
    # 4.12a RD-15 (NFR-SEC-8, SD-40): the redemption rate limits, one shared window; festival.0006.
    "redemption_scans_per_participant",
    "redemption_starts_per_participant",
    "redemption_code_misses_per_stall",
    "redemption_limit_window_minutes",
    # 4.5 PY-18 (FR-PAY-11, FR-CFG-12): how long a started payment may stay unconfirmed; 5 to 1,440;
    # festival.0007 (renumbered at integration after 4.12a's 0006).
    "payment_pending_timeout_minutes",
    # 4.11a TU-15 (NFR-SEC-8, SD-40): the top-up initiation limit per participant and its window;
    # festival.0010_topup_settings (renumbered at integration, CADO-02).
    "topup_initiations_per_participant",
    "topup_initiation_window_minutes",
    # 4.7b1 AN-9 (FR-CNT-11): announcement emails queued per minute, 1 to 100 (the sweep sends at most 100 per
    # minute); festival.0011_announcement_settings (renumbered at
    # integration).
    "announcement_emails_per_minute",
    # 4.9b (ED-14, FR-CHL-11e, 14; FR-CNT-13): the smallest usable window after the festival-end clamp,
    # the challenges a participant may be given per day, and how long before the completion deadline the
    # reminder goes; festival.0015.
    "challenge_min_window_minutes",
    "challenge_daily_allowance",
    "challenge_reminder_minutes",
)
MIN_TEAM_LOOKUPS = 5  # 4.6c1 TM-9 (festival_ps_team_lookup_range)
MAX_TEAM_LOOKUPS = 1000
MIN_TEAM_LOOKUP_WINDOW = 1
MAX_TEAM_LOOKUP_WINDOW = 1440  # one day
MIN_REGISTRATION_HOLD_MINUTES = 5
MAX_REGISTRATION_HOLD_MINUTES = 1440  # one day

# 4.4a LG-13: the coin settings that are not positive integers. `coin_expiry_at` is nullable (null means no
# coin expiry, FR-TOP-19b), so it stays out of SETTING_FIELDS, whose `> 0` CHECK would pass it as NULL.
# 4.4b AJ-15 (SD-114 (3)): `manual_adjustment_approval_threshold` is also nullable (null means unset: every
# Coin Manager adjustment waits for Admin approval; 0 makes every one wait too).
# 4.11a TU-4, TU-6 (FR-TOP-1, 2, 6): the top-up rate (whole coins per rupee, null = unset = top-ups
# closed), the minimum per top-up and the maximum total per participant (null = no limit, B-05), in
# whole rupees of paise.
COIN_SETTING_FIELDS: tuple[str, ...] = (
    "coin_expiry_at",
    "manual_adjustment_approval_threshold",
    "topup_coins_per_rupee",
    "topup_min_amount_paise",
    "topup_max_total_paise",
    "topup_closed",
    "topup_stock_guard_margin_coins",
)
# 4.8d LB-C1: SideQuest leaderboard display setting. Enum, not a > 0 integer, so it stays outside
# SETTING_FIELDS (following COIN_SETTING_FIELDS).
SIDEQUEST_SETTING_FIELDS: tuple[str, ...] = ("leaderboard_name_display",)
# 4.15b PG-5 (NFR-PRIV-3, ED-C1): the personal-data retention period in days. NULL (the only value this code
# ever writes) means unset, and every purge action refuses. The institution supplies it (ED-C14).
PRIVACY_SETTING_FIELDS: tuple[str, ...] = ("personal_data_retention_days",)
MIN_RETENTION_DAYS, MAX_RETENTION_DAYS = 1, 3650  # the database's typing-error bound, not the policy
# Owner decision of 17 December 2026: participant data, welfare included, is kept at least this long. Applied
# where a value is written; the database constraints still carry the wider bound above.
RETENTION_FLOOR_DAYS = 180
# ED-C32 (owner, 17 December): the daily challenge's go-live marker. Null means not live: an approval before
# the marker gives no challenge, so it is not a > 0 integer and stays outside SETTING_FIELDS.
CHALLENGE_SETTING_FIELDS: tuple[str, ...] = ("challenges_live_since",)


class LeaderboardNameDisplay(models.TextChoices):
    NONE = "NONE", "None (Participant)"
    FIRST_NAME_INITIAL = "FIRST_NAME_INITIAL", "First name and last initial"


MAX_ADJUSTMENT_THRESHOLD = 1_000_000_000  # TD-14: the same ceiling as one coin amount (ledger MAX_AMOUNT)
MIN_TOPUP_RATE, MAX_TOPUP_RATE = 1, 10_000  # coins per rupee (B-1)
MIN_TOPUP_PAISE, MAX_TOPUP_PAISE = 100, 1_000_000_000  # whole rupees, up to the payments ceiling (TU-5, TU-6)
TOPUP_PAISE_STEP = 100
MAX_STOCK_GUARD_MARGIN = 1_000_000_000  # coins (FR-TOP-6b): the ceiling of one coin amount

# 4.1 S-1: the calendar, info and social-link columns. NOT part of SETTING_FIELDS, which generates
# the `> 0` CHECK `festival_ps_values_positive` and must stay exactly the integer columns (19 in Phase 2,
# 22 since 4.2a CS-9).
FESTIVAL_SETTING_FIELDS: tuple[str, ...] = (
    "festival_start_date",
    "festival_end_date",
    "provisional_timings",
    "festival_name",
    "edition",
    "theme",
    "tagline",
    "former_name",
    "host",
    "city",
    "contact_email",
    "social_links",
)
INFO_TEXT_FIELDS: tuple[str, ...] = (
    "festival_name",
    "edition",
    "theme",
    "tagline",
    "former_name",
    "host",
    "city",
    "contact_email",
)
MIN_PAYMENT_TIMEOUT = 5  # 4.5 PY-18: minutes; also the CHECK `festival_ps_payment_timeout_range`
MAX_PAYMENT_TIMEOUT = 1440
MIN_ANNOUNCEMENT_RATE = 1  # 4.7b1 AN-9: also the CHECK `festival_ps_announcement_rate_range`
MAX_ANNOUNCEMENT_RATE = 100
MAX_FESTIVAL_DAYS = 31  # DP-4: a technical guard (TD-14 precedent), also the CHECK `festival_ps_span_cap`


class Campus(models.Model):
    name = models.CharField(max_length=100)
    display_order = models.IntegerField(default=0)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(db_default=Now())
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = "campuses"
        constraints = [
            models.UniqueConstraint(Lower("name"), name="festival_campus_name_ci_unique"),
            models.CheckConstraint(condition=~Q(name=""), name="festival_campus_name_not_empty"),
        ]

    def __str__(self) -> str:
        return self.name


class PlatformSettings(models.Model):
    """The single settings row (id = 1). Every change bumps `version` and writes a history row (Task 4)."""

    id = models.BigIntegerField(primary_key=True, default=1)
    version = models.IntegerField(default=1)

    otp_validity_minutes = models.IntegerField(db_default=10)  # SRS §4.5
    otp_max_failed_verifications = models.IntegerField(db_default=5)
    otp_cooldown_minutes = models.IntegerField(db_default=15)
    otp_requests_per_window = models.IntegerField(db_default=3)
    otp_request_window_minutes = models.IntegerField(db_default=15)
    setup_link_validity_hours = models.IntegerField(db_default=24)  # FR-RBAC-14b recommendation
    temporary_password_validity_hours = models.IntegerField(db_default=24)
    reset_token_validity_minutes = models.IntegerField(db_default=10)
    session_inactivity_staff_minutes = models.IntegerField(db_default=30)
    session_inactivity_participant_minutes = models.IntegerField(db_default=1440)
    login_failures_per_account = models.IntegerField(db_default=5)
    login_failures_per_ip = models.IntegerField(db_default=100)
    login_failure_window_minutes = models.IntegerField(db_default=15)
    reset_requests_per_account = models.IntegerField(db_default=3)
    reset_requests_per_ip = models.IntegerField(db_default=30)
    reset_request_window_minutes = models.IntegerField(db_default=15)
    signups_per_ip = models.IntegerField(db_default=50)
    signup_window_minutes = models.IntegerField(db_default=60)
    id_document_max_bytes = models.IntegerField(db_default=5_242_880)
    # 4.2a CS-9 (M-4): the public-content read limits per address; one window setting is shared.
    public_reads_per_ip = models.IntegerField(db_default=6000)
    public_image_reads_per_ip = models.IntegerField(db_default=20000)
    public_read_window_minutes = models.IntegerField(db_default=1)
    # 4.4a LG-13: the default of 10 minutes follows the TB-54 precedent (FR-LDG-19 leaves it Admin-defined).
    redemption_hold_expiry_minutes = models.IntegerField(db_default=10)
    # 4.6a1 CK-13: the unpaid-order hold (FR-REG-13); the default of 20 minutes is the team's (TB-54
    # precedent).
    registration_hold_minutes = models.IntegerField(db_default=20)
    # 4.13a AC-16: submissions per account over one window (10 per 60 minutes).
    accommodation_submissions_per_account = models.IntegerField(db_default=10)
    accommodation_submission_window_minutes = models.IntegerField(db_default=60)
    # 4.6c1 TM-9: distinct team-member keys one participant may resolve per window (100 per 15 minutes).
    team_lookups_per_account = models.IntegerField(db_default=100)
    team_lookup_window_minutes = models.IntegerField(db_default=15)
    # 4.12a RD-15: scans and starts per participant, code misses per stall, over one window (10 minutes).
    redemption_scans_per_participant = models.IntegerField(db_default=60)
    redemption_starts_per_participant = models.IntegerField(db_default=20)
    redemption_code_misses_per_stall = models.IntegerField(db_default=30)
    redemption_limit_window_minutes = models.IntegerField(db_default=10)
    # 4.5 PY-18 (FR-PAY-11, FR-CFG-12 "Payment pending timeout"): minutes a payment may stay INITIATED or
    # PENDING before the expiry job moves it to EXPIRED. The default of 30 follows the TB-54 precedent; the
    # range 5 to 1,440 is the CHECK `festival_ps_payment_timeout_range`.
    payment_pending_timeout_minutes = models.IntegerField(db_default=30)
    # 4.11a TU-15: top-up initiations per participant over one window; defaults 10 per 60 minutes (TB-54).
    topup_initiations_per_participant = models.IntegerField(db_default=10)
    topup_initiation_window_minutes = models.IntegerField(db_default=60)
    # 4.7b1 AN-9 (FR-CNT-11 "rate-controlled"): announcement emails queued per minute. 100 is the ceiling
    # because
    # the retry sweep sends at most 100 due rows per run; 60 leaves room for transactional retries. Technical,
    # not institutional. The range 1 to 100 is the CHECK `festival_ps_announcement_rate_range`.
    announcement_emails_per_minute = models.IntegerField(db_default=60)
    # 4.4a LG-13 (FR-TOP-17, 19b, 20): the instant after which participant coin spending closes; null = none.
    coin_expiry_at = models.DateTimeField(null=True, blank=True)
    # 4.4b AJ-15 (SD-114 (3), FR-CFG-12): a Coin Manager adjustment of more than this many coins (strictly,
    # per request) waits for an Admin; null = unset = every one waits. 0 to 10^9.
    manual_adjustment_approval_threshold = models.BigIntegerField(null=True, blank=True)
    personal_data_retention_days = models.IntegerField(null=True, blank=True)
    # 4.11a TU-4 (FR-TOP-1 to 4): "1 rupee = N coins", a whole number of coins from 1 to 10,000; null = unset,
    # and top-ups are refused until an Admin sets it (FR-TOP-3). Nothing is seeded.
    topup_coins_per_rupee = models.IntegerField(null=True, blank=True)
    # 4.11a TU-6 (FR-TOP-6, B-05, TB-60): whole rupees in paise; null = no limit.
    topup_min_amount_paise = models.BigIntegerField(null=True, blank=True)
    topup_max_total_paise = models.BigIntegerField(null=True, blank=True)
    # 4.11b2 (FR-TOP-6c): the Admin's manual close. It keeps the rate; `sales_gate` orders it against sales.
    topup_closed = models.BooleanField(default=False, db_default=False)
    # 4.11b2 (FR-TOP-6b, ED-C23): top-ups close while spendable coins exceed the coin value of free stock
    # by this many coins or more; null = the guard is off (the default). Nothing is seeded.
    topup_stock_guard_margin_coins = models.BigIntegerField(null=True, blank=True)
    # 4.8d LB-C1: whether participant-facing SideQuest leaderboards show names.
    challenges_live_since = models.DateTimeField(null=True, blank=True)
    leaderboard_name_display = models.CharField(
        max_length=24,
        choices=LeaderboardNameDisplay.choices,
        default=LeaderboardNameDisplay.NONE,
        db_default=LeaderboardNameDisplay.NONE,
    )

    # 4.1 (S-1): calendar, info and social links. Json-native snapshots are built in service.py (S-2).
    festival_start_date = models.DateField(null=True, blank=True)  # FR-SYS-4; plain dates (DP-8)
    festival_end_date = models.DateField(null=True, blank=True)
    provisional_timings = models.BooleanField(db_default=True)  # FR-SYS-4, FR-CFG-12 (C 4.1-1)
    festival_name = models.CharField(max_length=100, null=True, blank=True)
    edition = models.CharField(max_length=40, null=True, blank=True)
    theme = models.CharField(max_length=200, null=True, blank=True)
    tagline = models.CharField(max_length=200, null=True, blank=True)
    former_name = models.CharField(max_length=100, null=True, blank=True)
    host = models.CharField(max_length=200, null=True, blank=True)
    city = models.CharField(max_length=100, null=True, blank=True)
    contact_email = models.CharField(max_length=254, null=True, blank=True)
    social_links = models.JSONField(db_default=Value([], output_field=models.JSONField()))  # [{label, url}]

    # 4.9b (ED-14, FR-CHL-14): see SETTING_FIELDS.
    challenge_min_window_minutes = models.IntegerField(db_default=60)
    challenge_daily_allowance = models.IntegerField(db_default=1)
    challenge_reminder_minutes = models.IntegerField(db_default=60)

    updated_at = models.DateTimeField(db_default=Now())
    updated_by = models.ForeignKey(  # NULL = SYSTEM
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        verbose_name_plural = "platform settings"
        constraints = [
            models.CheckConstraint(condition=Q(id=1), name="festival_ps_singleton"),
            models.CheckConstraint(condition=Q(version__gte=1), name="festival_ps_version_positive"),
            models.CheckConstraint(
                condition=Q(**{f"{field}__gt": 0 for field in SETTING_FIELDS}),
                name="festival_ps_values_positive",
            ),
            # NFR-SEC-3: staff sessions time out sooner than participant sessions.
            models.CheckConstraint(
                condition=Q(session_inactivity_staff_minutes__lt=F("session_inactivity_participant_minutes")),
                name="festival_ps_staff_timeout_shorter",
            ),
            # 4.1 (DP-2, DP-3, DP-4, S-1): the calendar rules, backed by the database.
            models.CheckConstraint(
                condition=Q(festival_end_date__isnull=True) | Q(festival_start_date__isnull=False),
                name="festival_ps_end_needs_start",
            ),
            models.CheckConstraint(
                condition=Q(festival_end_date__isnull=True)
                | Q(festival_end_date__gte=F("festival_start_date")),
                name="festival_ps_end_not_before_start",
            ),
            models.CheckConstraint(  # date - date is a whole number of days; 30 means 31 festival days
                condition=Q(festival_end_date__isnull=True)
                | Q(
                    LessThanOrEqual(
                        Func(
                            F("festival_end_date"),
                            F("festival_start_date"),
                            arg_joiner=" - ",
                            output_field=models.IntegerField(),
                            template="(%(expressions)s)",
                        ),
                        MAX_FESTIVAL_DAYS - 1,
                    )
                ),
                name="festival_ps_span_cap",
            ),
            models.CheckConstraint(
                condition=Q(
                    *[Q(**{f"{f}__isnull": True}) | ~Q(**{f: ""}) for f in INFO_TEXT_FIELDS],
                ),
                name="festival_ps_info_not_blank",
            ),
            models.CheckConstraint(
                condition=Q(
                    registration_hold_minutes__gte=MIN_REGISTRATION_HOLD_MINUTES,
                    registration_hold_minutes__lte=MAX_REGISTRATION_HOLD_MINUTES,
                ),
                name="festival_ps_registration_hold_range",
            ),
            models.CheckConstraint(
                condition=Q(coin_expiry_at__isnull=True)
                | Q(
                    coin_expiry_at__gte=datetime(2000, 1, 1, tzinfo=UTC),
                    coin_expiry_at__lt=datetime(2100, 1, 1, tzinfo=UTC),
                ),
                name="festival_ps_coin_expiry_range",
            ),
            models.CheckConstraint(
                condition=Q(personal_data_retention_days__isnull=True)
                | Q(
                    personal_data_retention_days__gte=MIN_RETENTION_DAYS,
                    personal_data_retention_days__lte=MAX_RETENTION_DAYS,
                ),
                name="festival_ps_retention_range",
            ),
            models.CheckConstraint(
                condition=Q(challenges_live_since__isnull=True)
                | Q(
                    challenges_live_since__gte=datetime(2000, 1, 1, tzinfo=UTC),
                    challenges_live_since__lt=datetime(2100, 1, 1, tzinfo=UTC),
                ),
                name="festival_ps_challenges_live_range",
            ),
            models.CheckConstraint(
                condition=Q(manual_adjustment_approval_threshold__isnull=True)
                | Q(
                    manual_adjustment_approval_threshold__gte=0,
                    manual_adjustment_approval_threshold__lte=MAX_ADJUSTMENT_THRESHOLD,
                ),
                name="festival_ps_adjust_threshold_range",
            ),
            models.CheckConstraint(
                condition=Q(topup_stock_guard_margin_coins__isnull=True)
                | Q(
                    topup_stock_guard_margin_coins__gte=0,
                    topup_stock_guard_margin_coins__lte=MAX_STOCK_GUARD_MARGIN,
                ),
                name="festival_ps_stock_guard_range",
            ),
            models.CheckConstraint(
                condition=Q(
                    team_lookups_per_account__gte=MIN_TEAM_LOOKUPS,
                    team_lookups_per_account__lte=MAX_TEAM_LOOKUPS,
                    team_lookup_window_minutes__gte=MIN_TEAM_LOOKUP_WINDOW,
                    team_lookup_window_minutes__lte=MAX_TEAM_LOOKUP_WINDOW,
                ),
                name="festival_ps_team_lookup_range",
            ),
            models.CheckConstraint(
                condition=Q(
                    payment_pending_timeout_minutes__gte=MIN_PAYMENT_TIMEOUT,
                    payment_pending_timeout_minutes__lte=MAX_PAYMENT_TIMEOUT,
                ),
                name="festival_ps_payment_timeout_range",
            ),
            # 4.11a TU-4, TU-6: every branch tests its nullable column with IS NULL, so no CHECK evaluates to
            # NULL and lets a row through.
            models.CheckConstraint(
                condition=Q(topup_coins_per_rupee__isnull=True)
                | Q(
                    topup_coins_per_rupee__gte=MIN_TOPUP_RATE,
                    topup_coins_per_rupee__lte=MAX_TOPUP_RATE,
                ),
                name="festival_ps_topup_rate_range",
            ),
            models.CheckConstraint(
                condition=(
                    (
                        Q(topup_min_amount_paise__isnull=True)
                        | (
                            Q(
                                topup_min_amount_paise__gte=MIN_TOPUP_PAISE,
                                topup_min_amount_paise__lte=MAX_TOPUP_PAISE,
                            )
                            & Q(Exact(Mod(F("topup_min_amount_paise"), TOPUP_PAISE_STEP), 0))
                        )
                    )
                    & (
                        Q(topup_max_total_paise__isnull=True)
                        | (
                            Q(
                                topup_max_total_paise__gte=MIN_TOPUP_PAISE,
                                topup_max_total_paise__lte=MAX_TOPUP_PAISE,
                            )
                            & Q(Exact(Mod(F("topup_max_total_paise"), TOPUP_PAISE_STEP), 0))
                        )
                    )
                    & (
                        Q(topup_min_amount_paise__isnull=True)
                        | Q(topup_max_total_paise__isnull=True)
                        | Q(topup_min_amount_paise__lte=F("topup_max_total_paise"))
                    )
                ),
                name="festival_ps_topup_amounts",
            ),
            models.CheckConstraint(
                condition=Q(
                    announcement_emails_per_minute__gte=MIN_ANNOUNCEMENT_RATE,
                    announcement_emails_per_minute__lte=MAX_ANNOUNCEMENT_RATE,
                ),
                name="festival_ps_announcement_rate_range",
            ),
            models.CheckConstraint(
                condition=Q(
                    Exact(
                        Func(F("social_links"), function="jsonb_typeof", output_field=models.CharField()),
                        "array",
                    )
                ),
                name="festival_ps_social_links_array",
            ),
            models.CheckConstraint(
                condition=Q(leaderboard_name_display__in=LeaderboardNameDisplay.values),
                name="festival_ps_leaderboard_name_display",
            ),
        ]

    def __str__(self) -> str:
        return f"PlatformSettings v{self.version}"


class PlatformSettingsHistory(models.Model):
    version = models.IntegerField(unique=True)
    changed_at = models.DateTimeField(db_default=Now(), db_index=True)
    changed_by = models.ForeignKey(  # NULL = SYSTEM
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    reason = models.TextField()
    before = models.JSONField(null=True, blank=True)
    after = models.JSONField()

    class Meta:
        verbose_name_plural = "platform settings history"
        constraints = [
            models.CheckConstraint(condition=Q(version__gte=1), name="festival_psh_version_positive"),
            models.CheckConstraint(condition=~Q(reason=""), name="festival_psh_reason_not_empty"),
        ]

    def __str__(self) -> str:
        return f"PlatformSettingsHistory v{self.version}"


class FestivalDay(models.Model):
    """One row per festival day (S-3, TB-03 narrowed). The date is derived (start + day_number - 1), never
    stored, so moving the festival rewrites no row. Written only by the settings service, under the settings
    row lock; 4.3 slots and 4.8 windows reference `day_number` (FR-DATA-24)."""

    day_number = models.IntegerField(unique=True)
    label = models.CharField(max_length=40, null=True, blank=True)
    created_at = models.DateTimeField(db_default=Now())
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(day_number__gte=1), name="festival_fd_day_positive"),
            models.CheckConstraint(
                condition=Q(label__isnull=True) | ~Q(label=""), name="festival_fd_label_not_blank"
            ),
        ]

    def __str__(self) -> str:
        return f"Day {self.day_number}"


class EventCategory(models.Model):
    """The Admin-maintained event-category list (TB-04, FR-CFG-5). Mirrors `Campus`: deactivate, never delete
    (DP-16)."""

    name = models.CharField(max_length=100)
    display_order = models.IntegerField(default=0)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(db_default=Now())
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = "event categories"
        constraints = [
            models.UniqueConstraint(Lower("name"), name="festival_eventcategory_name_ci_unique"),
            models.CheckConstraint(condition=~Q(name=""), name="festival_eventcategory_name_not_empty"),
        ]

    def __str__(self) -> str:
        return self.name
