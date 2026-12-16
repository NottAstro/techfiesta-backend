# 4.8d CP-1 (plan `docs/phase-4/4.8d-e-4.9-CP0-PLAN.md` §1; SRS §7.11 FR-SQ-59..66):
# Leaderboard configuration, day settlement and immutable standings.
#
# - `DaySettlement` and `BoardStanding` are append-only (TB-49 triggers + REVOKE UPDATE, DELETE, TRUNCATE
#   from the runtime role).
# - `sidequest_daysettle_txid` stamps `txid_current()` on INSERT.
# - `sidequest_standing_same_tx` refuses `BoardStanding` INSERT unless its `DaySettlement` was inserted in the
#   same database transaction (`s.txid = txid_current()` and matching `day_number`).
# - Deferred constraint triggers `sidequest_daysettle_count_chk` and `sidequest_standing_count_chk` assert
#   that the committed `DaySettlement.standing_count` matches `COUNT(*)` of its `BoardStanding` rows.
# - LAST, so it runs first in reverse (TD-42): refuses reverse while any 4.8d table holds rows.

import django.db.models.deletion
import django.db.models.functions.datetime
from django.conf import settings
from django.db import migrations, models

APPEND_ONLY_TABLES = (
    "sidequest_daysettlement",
    "sidequest_boardstanding",
)

ALL_TABLES = (
    "sidequest_boardstanding",
    "sidequest_daysettlement",
    "sidequest_leaderboardreward",
    "sidequest_leaderboardconfig",
)

APPEND_ONLY_FN = """
CREATE FUNCTION sidequest_leaderboard_append_only() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    RAISE EXCEPTION '% is append-only: % refused (TB-49)', TG_TABLE_NAME, TG_OP
        USING ERRCODE = 'restrict_violation';
END;
$$
"""

DAYSETTLE_TXID_FN = """
CREATE FUNCTION sidequest_daysettle_stamp_txid() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    NEW.txid := txid_current();
    RETURN NEW;
END;
$$
"""

STANDING_TX_GUARD_FN = """
CREATE FUNCTION sidequest_standing_insert_guard() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM sidequest_daysettlement s
        WHERE s.id = NEW.settlement_id
          AND s.txid = txid_current()
          AND s.day_number = NEW.day_number
    ) THEN
        RAISE EXCEPTION 'BoardStanding may only be inserted inside its DaySettlement transaction'
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$
"""

STANDING_COUNT_CHK_FN = """
CREATE FUNCTION sidequest_settlement_count_check() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    sid bigint;
    expected integer;
    actual integer;
BEGIN
    IF TG_TABLE_NAME = 'sidequest_daysettlement' THEN
        sid := NEW.id;
    ELSE
        sid := NEW.settlement_id;
    END IF;
    SELECT standing_count INTO expected FROM sidequest_daysettlement WHERE id = sid;
    IF expected IS NOT NULL THEN
        SELECT count(*) INTO actual FROM sidequest_boardstanding WHERE settlement_id = sid;
        IF actual <> expected THEN
            RAISE EXCEPTION 'DaySettlement % standing_count (%) does not match actual rows (%)',
                sid, expected, actual USING ERRCODE = 'restrict_violation';
        END IF;
    END IF;
    RETURN NULL;
END;
$$
"""

TRIGGERS_UP = [
    APPEND_ONLY_FN,
    DAYSETTLE_TXID_FN,
    STANDING_TX_GUARD_FN,
    STANDING_COUNT_CHK_FN,
    "CREATE TRIGGER sidequest_daysettle_stamp_txid BEFORE INSERT ON sidequest_daysettlement "
    "FOR EACH ROW EXECUTE FUNCTION sidequest_daysettle_stamp_txid()",
    "CREATE TRIGGER sidequest_daysettle_append_only BEFORE UPDATE OR DELETE ON sidequest_daysettlement "
    "FOR EACH ROW EXECUTE FUNCTION sidequest_leaderboard_append_only()",
    "CREATE TRIGGER sidequest_daysettle_no_truncate BEFORE TRUNCATE ON sidequest_daysettlement "
    "FOR EACH STATEMENT EXECUTE FUNCTION sidequest_leaderboard_append_only()",
    "CREATE TRIGGER sidequest_boardstanding_tx_guard BEFORE INSERT ON sidequest_boardstanding "
    "FOR EACH ROW EXECUTE FUNCTION sidequest_standing_insert_guard()",
    "CREATE TRIGGER sidequest_boardstanding_append_only BEFORE UPDATE OR DELETE ON sidequest_boardstanding "
    "FOR EACH ROW EXECUTE FUNCTION sidequest_leaderboard_append_only()",
    "CREATE TRIGGER sidequest_boardstanding_no_truncate BEFORE TRUNCATE ON sidequest_boardstanding "
    "FOR EACH STATEMENT EXECUTE FUNCTION sidequest_leaderboard_append_only()",
    "CREATE CONSTRAINT TRIGGER sidequest_daysettle_count_chk AFTER INSERT ON sidequest_daysettlement "
    "DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION sidequest_settlement_count_check()",
    "CREATE CONSTRAINT TRIGGER sidequest_boardstanding_count_chk AFTER INSERT ON sidequest_boardstanding "
    "DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION sidequest_settlement_count_check()",
]

TRIGGERS_DOWN = [
    "DROP TRIGGER sidequest_boardstanding_count_chk ON sidequest_boardstanding",
    "DROP TRIGGER sidequest_daysettle_count_chk ON sidequest_daysettlement",
    "DROP TRIGGER sidequest_boardstanding_no_truncate ON sidequest_boardstanding",
    "DROP TRIGGER sidequest_boardstanding_append_only ON sidequest_boardstanding",
    "DROP TRIGGER sidequest_boardstanding_tx_guard ON sidequest_boardstanding",
    "DROP TRIGGER sidequest_daysettle_no_truncate ON sidequest_daysettlement",
    "DROP TRIGGER sidequest_daysettle_append_only ON sidequest_daysettlement",
    "DROP TRIGGER sidequest_daysettle_stamp_txid ON sidequest_daysettlement",
    "DROP FUNCTION sidequest_settlement_count_check()",
    "DROP FUNCTION sidequest_standing_insert_guard()",
    "DROP FUNCTION sidequest_daysettle_stamp_txid()",
    "DROP FUNCTION sidequest_leaderboard_append_only()",
]


def revoke_runtime_mutation(apps, schema_editor):
    from django.conf import settings as dj_settings
    from psycopg import sql

    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        for table in APPEND_ONLY_TABLES:
            stmt = sql.SQL("REVOKE UPDATE, DELETE, TRUNCATE ON {table} FROM {app}").format(
                table=sql.Identifier(table), app=sql.Identifier(dj_settings.DB_RUNTIME_ROLE)
            )
            cursor.execute(stmt.as_string(connection.connection))


def refuse_reverse_while_rows_exist(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        for table in ALL_TABLES:
            cursor.execute(f"LOCK TABLE {table} IN SHARE MODE")
            cursor.execute(f"SELECT EXISTS (SELECT 1 FROM {table})")
            if cursor.fetchone()[0]:
                raise RuntimeError(f"Refusing to unapply sidequest.0004: {table} holds rows.")


class Migration(migrations.Migration):

    dependencies = [
        ("festival", "0013_leaderboard_name_display"),
        ("ledger", "0008_system_reversals"),
        ("sidequest", "0003_review"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddIndex(
            model_name="attempt",
            index=models.Index(
                condition=models.Q(("state__in", ["APPROVED", "REWARDED"])),
                fields=["festival_day", "activity", "tier"],
                name="sidequest_att_lb_qual_idx",
            ),
        ),
        migrations.CreateModel(
            name="LeaderboardConfig",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("ref", models.CharField(max_length=11)),
                (
                    "scope",
                    models.CharField(
                        choices=[("PER_TIER", "Per difficulty tier"), ("COMBINED", "Combined activity")],
                        max_length=12,
                    ),
                ),
                ("prizes_enabled", models.BooleanField(db_default=False, default=False)),
                ("rewarded_ranks", models.IntegerField(db_default=0, default=0)),
                (
                    "tie_breaker",
                    models.CharField(
                        choices=[
                            ("EARLIER_COMPLETION", "Earlier completion time"),
                            ("SHARED_RANK", "Shared rank"),
                        ],
                        db_default="EARLIER_COMPLETION",
                        default="EARLIER_COMPLETION",
                        max_length=24,
                    ),
                ),
                (
                    "tie_payout",
                    models.CharField(
                        choices=[
                            ("SHARE", "Split reward evenly (rounded up)"),
                            ("DUPLICATE", "Full reward to each tied participant"),
                        ],
                        db_default="SHARE",
                        default="SHARE",
                        max_length=16,
                    ),
                ),
                ("min_participation", models.IntegerField(db_default=1, default=1)),
                ("settlement_local_time", models.TimeField(blank=True, null=True)),
                ("version", models.IntegerField(db_default=1, default=1)),
                ("updated_at", models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                (
                    "activity",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="sidequest.questactivity",
                    ),
                ),
                (
                    "tier",
                    models.ForeignKey(
                        blank=True,
                        db_index=False,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="sidequest.difficultytier",
                    ),
                ),
                (
                    "updated_by",
                    models.ForeignKey(
                        blank=True,
                        db_index=False,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(fields=("ref",), name="sidequest_lbcfg_ref_key"),
                    models.UniqueConstraint(
                        condition=models.Q(("tier__isnull", False)),
                        fields=("activity", "tier"),
                        name="sidequest_lbcfg_tier_key",
                    ),
                    models.UniqueConstraint(
                        condition=models.Q(("tier__isnull", True)),
                        fields=("activity",),
                        name="sidequest_lbcfg_comb_key",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("scope__in", ["PER_TIER", "COMBINED"])),
                        name="sidequest_lbcfg_scope",
                    ),
                    models.CheckConstraint(
                        condition=(models.Q(("scope", "PER_TIER"), ("tier__isnull", False)))
                        | (models.Q(("scope", "COMBINED"), ("tier__isnull", True))),
                        name="sidequest_lbcfg_scope_tier",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("rewarded_ranks__gte", 0), ("rewarded_ranks__lte", 20)),
                        name="sidequest_lbcfg_ranks",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("tie_breaker__in", ["EARLIER_COMPLETION", "SHARED_RANK"])),
                        name="sidequest_lbcfg_tie_breaker",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("tie_payout__in", ["SHARE", "DUPLICATE"])),
                        name="sidequest_lbcfg_tie_payout",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("min_participation__gte", 1), ("min_participation__lte", 1000)),
                        name="sidequest_lbcfg_min_part",
                    ),
                    models.CheckConstraint(condition=models.Q(("version__gte", 1)), name="sidequest_lbcfg_version"),
                ],
            },
        ),
        migrations.CreateModel(
            name="LeaderboardReward",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("rank", models.IntegerField()),
                ("coins", models.BigIntegerField()),
                (
                    "config",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="rewards",
                        to="sidequest.leaderboardconfig",
                    ),
                ),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(fields=("config", "rank"), name="sidequest_lbreward_rank_key"),
                    models.CheckConstraint(
                        condition=models.Q(("rank__gte", 1), ("rank__lte", 20)),
                        name="sidequest_lbreward_rank",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("coins__gte", 1), ("coins__lte", 1000000)),
                        name="sidequest_lbreward_coins",
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="DaySettlement",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("ref", models.CharField(max_length=11)),
                (
                    "settled_mode",
                    models.CharField(
                        choices=[("MANUAL", "Manual staff settlement"), ("AUTO", "Scheduled end-of-day settlement")],
                        max_length=8,
                    ),
                ),
                ("settled_at", models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ("standing_count", models.IntegerField(default=0)),
                ("payout_count", models.IntegerField(db_default=0, default=0)),
                ("payout_coins", models.BigIntegerField(db_default=0, default=0)),
                ("txid", models.BigIntegerField(db_default=0, default=0)),
                ("reason", models.TextField(blank=True, db_default="", default="")),
                ("config_snapshot", models.JSONField(default=dict)),
                (
                    "day",
                    models.ForeignKey(
                        db_column="day_number",
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="festival.festivalday",
                        to_field="day_number",
                    ),
                ),
                (
                    "settled_by",
                    models.ForeignKey(
                        blank=True,
                        db_index=False,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(fields=("ref",), name="sidequest_daysettle_ref_key"),
                    models.UniqueConstraint(fields=("day",), name="sidequest_daysettle_day_key"),
                    models.CheckConstraint(
                        condition=models.Q(("settled_mode__in", ["MANUAL", "AUTO"])),
                        name="sidequest_daysettle_mode",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("settled_by__isnull", True), ("settled_mode", "AUTO"))
                        | models.Q(("settled_by__isnull", False), ("settled_mode", "MANUAL")),
                        name="sidequest_daysettle_actor_shape",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            ("payout_coins__gte", 0), ("payout_count__gte", 0), ("standing_count__gte", 0)
                        ),
                        name="sidequest_daysettle_counts",
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="BoardStanding",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                (
                    "scope",
                    models.CharField(
                        choices=[("PER_TIER", "Per difficulty tier"), ("COMBINED", "Combined activity")],
                        max_length=12,
                    ),
                ),
                ("config_version", models.IntegerField(default=1)),
                ("rank", models.IntegerField()),
                ("tied_count", models.IntegerField(default=1)),
                ("accuracy", models.DecimalField(decimal_places=2, max_digits=5)),
                ("time_taken_ms", models.BigIntegerField()),
                ("completed_at", models.DateTimeField()),
                ("reward_coins", models.BigIntegerField(db_default=0, default=0)),
                (
                    "activity",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="sidequest.questactivity",
                    ),
                ),
                (
                    "attempt",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="sidequest.attempt",
                    ),
                ),
                (
                    "config",
                    models.ForeignKey(
                        blank=True,
                        db_index=False,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="sidequest.leaderboardconfig",
                    ),
                ),
                (
                    "day",
                    models.ForeignKey(
                        db_column="day_number",
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="festival.festivalday",
                        to_field="day_number",
                    ),
                ),
                (
                    "participant",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "reward_entry",
                    models.ForeignKey(
                        blank=True,
                        db_index=False,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="ledger.ledgerentry",
                    ),
                ),
                (
                    "settlement",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="standings",
                        to="sidequest.daysettlement",
                    ),
                ),
                (
                    "tier",
                    models.ForeignKey(
                        blank=True,
                        db_index=False,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="sidequest.difficultytier",
                    ),
                ),
            ],
            options={
                "indexes": [
                    models.Index(
                        fields=["day", "activity", "scope", "tier", "rank"],
                        name="sidequest_standing_board_idx",
                    ),
                    models.Index(fields=["settlement", "id"], name="sidequest_standing_settle_idx"),
                    models.Index(fields=["attempt"], name="sidequest_standing_attempt_idx"),
                ],
                "constraints": [
                    models.UniqueConstraint(
                        condition=models.Q(("tier__isnull", False)),
                        fields=("settlement", "activity", "scope", "tier", "attempt"),
                        name="sidequest_standing_tier_att_key",
                    ),
                    models.UniqueConstraint(
                        condition=models.Q(("tier__isnull", True)),
                        fields=("settlement", "activity", "scope", "attempt"),
                        name="sidequest_standing_comb_att_key",
                    ),
                    models.UniqueConstraint(fields=("reward_entry",), name="sidequest_standing_reward_key"),
                    models.CheckConstraint(
                        condition=models.Q(("scope__in", ["PER_TIER", "COMBINED"])),
                        name="sidequest_standing_scope",
                    ),
                    models.CheckConstraint(
                        condition=(models.Q(("scope", "PER_TIER"), ("tier__isnull", False)))
                        | (models.Q(("scope", "COMBINED"), ("tier__isnull", True))),
                        name="sidequest_standing_scope_tier",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            ("config_version__gte", 1),
                            ("rank__gte", 1),
                            ("reward_coins__gte", 0),
                            ("tied_count__gte", 1),
                        ),
                        name="sidequest_standing_positive",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("reward_coins", 0), ("reward_entry__isnull", True))
                        | models.Q(("reward_coins__gt", 0), ("reward_entry__isnull", False)),
                        name="sidequest_standing_reward_shape",
                    ),
                ],
            },
        ),
        migrations.RunSQL(TRIGGERS_UP, reverse_sql=TRIGGERS_DOWN),
        migrations.RunPython(revoke_runtime_mutation, migrations.RunPython.noop),
        # LAST, so it runs first in reverse (TD-42).
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_rows_exist),
    ]
