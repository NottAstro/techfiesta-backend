# 4.10 (docs/phase-4/4.10-PREDICTIONS-CP0-PLAN.md section 3; docs/phase-4/4.10-CP0-ADOPTION.md; SD-120): the
# markets, their outcomes and the stakes.
#
# * No parametrised `db_default`: only `created_at` uses `Now()`; the services write every other value. Every
#   composite foreign key is in `0002` (TD-41 (a)).
# * Every CHECK is SQL below, and every branch tests a nullable column with IS [NOT] NULL, so no CHECK can
#   evaluate to NULL and let a row through. A WON stake carries a bonus only on the participant's first winning
#   stake (SD-120 C2: one bonus per participant and market), so `bonus_entry_id` and `bonus_amount` are NULL
#   together or set together.
# * Guard triggers (every role, the runtime role included; no table is append-only by privilege, as
#   `ledger_hold`): a market is never deleted and moves along DRAFT, OPEN, CLOSED, SETTLED or VOIDED only; its
#   terms freeze at OPEN and its resolution is set once, on a CLOSED market; outcomes change only while the
#   market is DRAFT (or the rates while OPEN with no stake); a stake is inserted ACTIVE on an OPEN market and
#   changes once, to WON, LOST or RETURNED, in its resolution columns only (FR-PRD-13). TRUNCATE is refused on
#   all three tables.
# * The exclusion constraint `predictions_stake_one_outcome` (FR-PRD-12) needs `btree_gist` (installed by
#   `access.0002`).
# * The reverse refuses while any row exists (TD-42): it locks the three tables first, then checks.

import django.db.models.deletion
import django.db.models.functions.datetime
from django.conf import settings
from django.db import migrations, models

MARKET_CHECKS = [
    ("predictions_market_ref_format", "ref ~ '^PM-[0-9A-HJKMNP-TV-Z]{8}$'"),
    (
        "predictions_market_limits",
        "min_stake BETWEEN 1 AND 1000000000 AND max_stake BETWEEN min_stake AND 1000000000",
    ),
    (
        "predictions_market_window",
        "closes_at > opens_at AND opens_at >= '2000-01-01 00:00+00' AND closes_at < '2100-01-01 00:00+00'",
    ),
    (
        "predictions_market_text_shape",
        "btrim(question) <> '' AND char_length(description) <= 2000 AND char_length(resolution_reason) <= 2000 "
        "AND basis_version >= 1 AND revision >= 1",
    ),
    (
        "predictions_market_state_shape",
        "(state = 'DRAFT' AND opened_at IS NULL AND closed_at IS NULL AND resolution IS NULL "
        "AND completed_at IS NULL) "
        "OR (state = 'OPEN' AND opened_at IS NOT NULL AND closed_at IS NULL AND resolution IS NULL "
        "AND completed_at IS NULL) "
        "OR (state = 'CLOSED' AND opened_at IS NOT NULL AND closed_at IS NOT NULL AND completed_at IS NULL) "
        "OR (state = 'SETTLED' AND closed_at IS NOT NULL AND resolution IS NOT NULL AND resolution = 'OUTCOME' "
        "AND completed_at IS NOT NULL) "
        "OR (state = 'VOIDED' AND closed_at IS NOT NULL AND resolution IS NOT NULL AND resolution = 'VOID' "
        "AND completed_at IS NOT NULL)",
    ),
    (
        "predictions_market_resolution_shape",
        "(resolution IS NULL AND winning_outcome_id IS NULL AND resolved_by_id IS NULL AND resolved_at IS NULL "
        "AND resolution_correlation_id IS NULL AND resolution_reason = '') "
        "OR (resolution IS NOT NULL AND resolved_by_id IS NOT NULL AND resolved_at IS NOT NULL "
        "AND resolution_correlation_id IS NOT NULL "
        "AND ((resolution = 'OUTCOME' AND winning_outcome_id IS NOT NULL) "
        "OR (resolution = 'VOID' AND winning_outcome_id IS NULL AND btrim(resolution_reason) <> '')))",
    ),
]
OUTCOME_CHECKS = [
    (
        "predictions_outcome_shape",
        "position BETWEEN 1 AND 20 AND bonus_rate_x100 BETWEEN 1 AND 10000 AND btrim(label) <> ''",
    ),
]
STAKE_CHECKS = [
    ("predictions_stake_ref_format", "ref ~ '^PS-[0-9A-HJKMNP-TV-Z]{8}$'"),
    (
        "predictions_stake_key_format",
        "request_key ~ '^[A-Za-z0-9_-]{8,64}$' AND request_hash ~ '^[0-9a-f]{64}$'",
    ),
    (
        "predictions_stake_amount_range",
        "amount BETWEEN 1 AND 1000000000 AND bonus_rate_x100 BETWEEN 1 AND 10000 AND basis_version >= 1",
    ),
    (
        "predictions_stake_state_shape",
        "(state = 'ACTIVE' AND resolution_entry_id IS NULL AND bonus_entry_id IS NULL "
        "AND bonus_amount IS NULL AND resolved_at IS NULL) "
        "OR (state = 'WON' AND resolution_entry_id IS NOT NULL AND resolved_at IS NOT NULL "
        "AND (bonus_entry_id IS NULL) = (bonus_amount IS NULL)) "
        "OR (state IN ('LOST', 'RETURNED') AND resolution_entry_id IS NOT NULL AND bonus_entry_id IS NULL "
        "AND bonus_amount IS NULL AND resolved_at IS NOT NULL)",
    ),
    # FR-PRD-17: the carried bonus is at least the rounded-up bonus of the stake alone (it covers the
    # participant's whole total on the outcome, SD-120 C2); `predictions_verify` proves the exact figure.
    (
        "predictions_stake_bonus_floor",
        "bonus_amount IS NULL OR (bonus_amount BETWEEN 1 AND 1000000000 "
        "AND bonus_amount >= (amount * bonus_rate_x100 + 99) / 100)",
    ),
]


def _add_checks(table, checks):
    clauses = ",\n    ".join(f"ADD CONSTRAINT {name} CHECK ({expression})" for name, expression in checks)
    return f"ALTER TABLE {table}\n    {clauses}"


REFUSE_TRUNCATE = """
CREATE FUNCTION predictions_refuse_truncate() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'prediction tables are never truncated' USING ERRCODE = 'restrict_violation';
END;
$$
"""

MARKET_GUARD = """
CREATE FUNCTION predictions_market_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE outcomes integer;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'prediction markets are never deleted' USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.id <> OLD.id OR NEW.ref <> OLD.ref OR NEW.event_id <> OLD.event_id
       OR NEW.created_by_id <> OLD.created_by_id OR NEW.created_at <> OLD.created_at THEN
        RAISE EXCEPTION 'a market''s reference, event and creator never change'
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF NOT ((OLD.state = 'DRAFT' AND NEW.state IN ('DRAFT', 'OPEN'))
         OR (OLD.state = 'OPEN' AND NEW.state IN ('OPEN', 'CLOSED'))
         OR (OLD.state = 'CLOSED' AND NEW.state IN ('CLOSED', 'SETTLED', 'VOIDED'))) THEN
        RAISE EXCEPTION 'a market cannot move from % to %', OLD.state, NEW.state
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.state <> 'DRAFT' THEN
        IF ROW(NEW.question, NEW.description, NEW.min_stake, NEW.max_stake, NEW.opens_at, NEW.multiple_outcomes,
               NEW.exclude_registered, NEW.show_totals)
           IS DISTINCT FROM
           ROW(OLD.question, OLD.description, OLD.min_stake, OLD.max_stake, OLD.opens_at, OLD.multiple_outcomes,
               OLD.exclude_registered, OLD.show_totals) THEN
            RAISE EXCEPTION 'a market''s terms freeze when it opens (FR-PRD-4)'
                USING ERRCODE = 'restrict_violation';
        END IF;
        IF OLD.state <> 'OPEN' AND (NEW.closes_at IS DISTINCT FROM OLD.closes_at
                                    OR NEW.basis_version IS DISTINCT FROM OLD.basis_version) THEN
            RAISE EXCEPTION 'only an OPEN market''s closing time and basis change (FR-PRD-4)'
                USING ERRCODE = 'restrict_violation';
        END IF;
        IF NEW.basis_version < OLD.basis_version THEN
            RAISE EXCEPTION 'a market''s basis version only increases' USING ERRCODE = 'restrict_violation';
        END IF;
    END IF;
    IF OLD.opened_at IS NOT NULL AND NEW.opened_at IS DISTINCT FROM OLD.opened_at THEN
        RAISE EXCEPTION 'opened_at is set once' USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.closed_at IS NOT NULL AND (NEW.closed_at IS DISTINCT FROM OLD.closed_at
                                      OR NEW.closed_by_id IS DISTINCT FROM OLD.closed_by_id) THEN
        RAISE EXCEPTION 'the close is recorded once' USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.resolution IS NOT NULL THEN
        IF ROW(NEW.resolution, NEW.winning_outcome_id, NEW.resolution_reason, NEW.resolved_by_id, NEW.resolved_at,
               NEW.resolution_correlation_id)
           IS DISTINCT FROM
           ROW(OLD.resolution, OLD.winning_outcome_id, OLD.resolution_reason, OLD.resolved_by_id, OLD.resolved_at,
               OLD.resolution_correlation_id) THEN
            RAISE EXCEPTION 'a market''s resolution is declared once (FR-PRD-18)'
                USING ERRCODE = 'restrict_violation';
        END IF;
    ELSIF NEW.resolution IS NOT NULL AND OLD.state <> 'CLOSED' THEN
        RAISE EXCEPTION 'a resolution is declared on a CLOSED market only' USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.state = 'DRAFT' AND NEW.state = 'OPEN' THEN
        SELECT count(*) INTO outcomes FROM predictions_outcome WHERE market_id = NEW.id;
        IF outcomes NOT BETWEEN 2 AND 20 THEN
            RAISE EXCEPTION 'a market opens with 2 to 20 outcomes' USING ERRCODE = 'restrict_violation';
        END IF;
    END IF;
    IF OLD.state = 'CLOSED' AND NEW.state IN ('SETTLED', 'VOIDED') THEN
        IF EXISTS (SELECT 1 FROM predictions_stake WHERE market_id = NEW.id AND state = 'ACTIVE') THEN
            RAISE EXCEPTION 'a market completes only when no stake is ACTIVE (FR-PRD-19)'
                USING ERRCODE = 'restrict_violation';
        END IF;
    END IF;
    RETURN NEW;
END;
$$
"""

OUTCOME_GUARD = """
CREATE FUNCTION predictions_outcome_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE market_state text;
BEGIN
    IF TG_OP = 'INSERT' THEN
        SELECT state INTO market_state FROM predictions_market WHERE id = NEW.market_id;
        IF market_state IS DISTINCT FROM 'DRAFT' THEN
            RAISE EXCEPTION 'outcomes are added to a DRAFT market only' USING ERRCODE = 'restrict_violation';
        END IF;
        RETURN NEW;
    END IF;
    SELECT state INTO market_state FROM predictions_market WHERE id = OLD.market_id;
    IF TG_OP = 'DELETE' THEN
        IF market_state IS DISTINCT FROM 'DRAFT' THEN
            RAISE EXCEPTION 'outcomes are removed from a DRAFT market only' USING ERRCODE = 'restrict_violation';
        END IF;
        RETURN OLD;
    END IF;
    IF NEW.market_id <> OLD.market_id THEN
        RAISE EXCEPTION 'an outcome never changes market' USING ERRCODE = 'restrict_violation';
    END IF;
    IF market_state = 'DRAFT' THEN
        RETURN NEW;
    END IF;
    IF market_state = 'OPEN'
       AND ROW(NEW.id, NEW.position, NEW.label) IS NOT DISTINCT FROM ROW(OLD.id, OLD.position, OLD.label)
       AND NOT EXISTS (SELECT 1 FROM predictions_stake WHERE market_id = OLD.market_id) THEN
        RETURN NEW;  -- a rate before the first stake (FR-PRD-4)
    END IF;
    RAISE EXCEPTION 'an outcome cannot change now (FR-PRD-4)' USING ERRCODE = 'restrict_violation';
END;
$$
"""

STAKE_GUARD = """
CREATE FUNCTION predictions_stake_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE market_state text;
        resolution_columns text[] := ARRAY['state', 'resolution_entry_id', 'bonus_amount', 'bonus_entry_id',
                                           'resolved_at'];
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'a stake is never deleted (FR-PRD-13)' USING ERRCODE = 'restrict_violation';
    END IF;
    IF TG_OP = 'INSERT' THEN
        IF NEW.state <> 'ACTIVE' THEN
            RAISE EXCEPTION 'a stake is placed ACTIVE' USING ERRCODE = 'restrict_violation';
        END IF;
        SELECT state INTO market_state FROM predictions_market WHERE id = NEW.market_id;
        IF market_state IS DISTINCT FROM 'OPEN' THEN
            RAISE EXCEPTION 'a stake is placed on an OPEN market only (FR-PRD-8)'
                USING ERRCODE = 'restrict_violation';
        END IF;
        RETURN NEW;
    END IF;
    IF OLD.state <> 'ACTIVE' OR NEW.state = 'ACTIVE' THEN
        RAISE EXCEPTION 'a stake changes once, from ACTIVE to WON, LOST or RETURNED (FR-PRD-13)'
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF (to_jsonb(NEW) - resolution_columns) IS DISTINCT FROM (to_jsonb(OLD) - resolution_columns) THEN
        RAISE EXCEPTION 'a placed stake cannot be amended (FR-PRD-13)' USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$
"""

TRIGGERS = [
    REFUSE_TRUNCATE,
    MARKET_GUARD,
    OUTCOME_GUARD,
    STAKE_GUARD,
    "CREATE TRIGGER predictions_market_guard BEFORE UPDATE OR DELETE ON predictions_market "
    "FOR EACH ROW EXECUTE FUNCTION predictions_market_guard()",
    "CREATE TRIGGER predictions_outcome_guard BEFORE INSERT OR UPDATE OR DELETE ON predictions_outcome "
    "FOR EACH ROW EXECUTE FUNCTION predictions_outcome_guard()",
    "CREATE TRIGGER predictions_stake_guard BEFORE INSERT OR UPDATE OR DELETE ON predictions_stake "
    "FOR EACH ROW EXECUTE FUNCTION predictions_stake_guard()",
    "CREATE TRIGGER predictions_market_no_truncate BEFORE TRUNCATE ON predictions_market "
    "FOR EACH STATEMENT EXECUTE FUNCTION predictions_refuse_truncate()",
    "CREATE TRIGGER predictions_outcome_no_truncate BEFORE TRUNCATE ON predictions_outcome "
    "FOR EACH STATEMENT EXECUTE FUNCTION predictions_refuse_truncate()",
    "CREATE TRIGGER predictions_stake_no_truncate BEFORE TRUNCATE ON predictions_stake "
    "FOR EACH STATEMENT EXECUTE FUNCTION predictions_refuse_truncate()",
]
DROP_TRIGGERS = [
    "DROP TRIGGER predictions_stake_no_truncate ON predictions_stake",
    "DROP TRIGGER predictions_outcome_no_truncate ON predictions_outcome",
    "DROP TRIGGER predictions_market_no_truncate ON predictions_market",
    "DROP TRIGGER predictions_stake_guard ON predictions_stake",
    "DROP TRIGGER predictions_outcome_guard ON predictions_outcome",
    "DROP TRIGGER predictions_market_guard ON predictions_market",
    "DROP FUNCTION predictions_stake_guard()",
    "DROP FUNCTION predictions_outcome_guard()",
    "DROP FUNCTION predictions_market_guard()",
    "DROP FUNCTION predictions_refuse_truncate()",
]

EXTRAS = [
    # One label per outcome within a market, ignoring case (FR-PRD-2).
    "CREATE UNIQUE INDEX predictions_outcome_label_key ON predictions_outcome (market_id, lower(label))",
    # FR-PRD-12: on a single-outcome market a participant has stakes on one outcome only.
    "ALTER TABLE predictions_stake ADD CONSTRAINT predictions_stake_one_outcome "
    "EXCLUDE USING gist (market_id WITH =, participant_id WITH =, outcome_id WITH <>) "
    "WHERE (NOT multiple_outcomes)",
]
DROP_EXTRAS = [
    "ALTER TABLE predictions_stake DROP CONSTRAINT predictions_stake_one_outcome",
    "DROP INDEX predictions_outcome_label_key",
]


def refuse_reverse_while_rows_exist(apps, schema_editor):
    """The reverse drops the markets: never while any row exists (TD-42). The three tables are locked first, so
    nothing slips in between the check and the drop."""
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    tables = ("predictions_market", "predictions_outcome", "predictions_stake")
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE " + ", ".join(tables) + " IN SHARE MODE")
        for table in tables:
            cursor.execute(f"SELECT EXISTS (SELECT 1 FROM {table})")
            if cursor.fetchone()[0]:
                raise RuntimeError(f"Refusing to unapply predictions.0001: {table} holds rows (TD-42).")


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ('events', '0002_current_config_fk'),
        ('ledger', '0005_prediction_bonus_link'),
        ('access', '0002_grant_scope_event'),  # btree_gist
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='Market',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('ref', models.CharField(max_length=11)),
                ('question', models.CharField(max_length=300)),
                ('description', models.TextField()),
                ('min_stake', models.BigIntegerField()),
                ('max_stake', models.BigIntegerField()),
                ('opens_at', models.DateTimeField()),
                ('closes_at', models.DateTimeField()),
                ('multiple_outcomes', models.BooleanField()),
                ('exclude_registered', models.BooleanField()),
                ('show_totals', models.BooleanField()),
                ('state', models.CharField(max_length=7)),
                ('basis_version', models.IntegerField()),
                ('revision', models.IntegerField()),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('opened_at', models.DateTimeField(null=True)),
                ('closed_at', models.DateTimeField(null=True)),
                ('resolution', models.CharField(max_length=7, null=True)),
                ('winning_outcome_id', models.BigIntegerField(null=True)),
                ('resolution_reason', models.TextField()),
                ('resolved_at', models.DateTimeField(null=True)),
                ('resolution_correlation_id', models.UUIDField(null=True)),
                ('completed_at', models.DateTimeField(null=True)),
                ('closed_by', models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('created_by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('event', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='events.registerableevent')),
                ('resolved_by', models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
        ),
        migrations.CreateModel(
            name='Outcome',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('position', models.SmallIntegerField()),
                ('label', models.CharField(max_length=120)),
                ('bonus_rate_x100', models.IntegerField()),
                ('market', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='predictions.market')),
            ],
        ),
        migrations.CreateModel(
            name='Stake',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('ref', models.CharField(max_length=11)),
                ('amount', models.BigIntegerField()),
                ('bonus_rate_x100', models.IntegerField()),
                ('basis_version', models.IntegerField()),
                ('multiple_outcomes', models.BooleanField()),
                ('state', models.CharField(max_length=8)),
                ('bonus_amount', models.BigIntegerField(null=True)),
                ('request_key', models.CharField(max_length=64)),
                ('request_hash', models.CharField(max_length=64)),
                ('correlation_id', models.UUIDField()),
                ('placed_at', models.DateTimeField()),
                ('resolved_at', models.DateTimeField(null=True)),
                ('bonus_entry', models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='ledger.ledgerentry')),
                ('hold_entry', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='ledger.ledgerentry')),
                ('market', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='predictions.market')),
                ('outcome', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='predictions.outcome')),
                ('participant', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('resolution_entry', models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='ledger.ledgerentry')),
            ],
        ),
        migrations.AddIndex(
            model_name='market',
            index=models.Index(condition=models.Q(('state', 'OPEN')), fields=['closes_at', 'id'], name='predictions_market_due_idx'),
        ),
        migrations.AddIndex(
            model_name='market',
            index=models.Index(condition=models.Q(('resolution__isnull', False), ('state', 'CLOSED')), fields=['id'], name='predictions_market_pending_idx'),
        ),
        migrations.AddIndex(
            model_name='market',
            index=models.Index(fields=['event', 'state'], name='predictions_market_event_idx'),
        ),
        migrations.AddConstraint(
            model_name='market',
            constraint=models.UniqueConstraint(fields=('ref',), name='predictions_market_ref_key'),
        ),
        migrations.AddConstraint(
            model_name='market',
            constraint=models.UniqueConstraint(fields=('id', 'basis_version'), name='predictions_market_basis_key'),
        ),
        migrations.AddConstraint(
            model_name='market',
            constraint=models.UniqueConstraint(fields=('id', 'multiple_outcomes'), name='predictions_market_mode_key'),
        ),
        migrations.AddConstraint(
            model_name='outcome',
            constraint=models.UniqueConstraint(fields=('market', 'position'), name='predictions_outcome_position_key'),
        ),
        migrations.AddConstraint(
            model_name='outcome',
            constraint=models.UniqueConstraint(fields=('market', 'id'), name='predictions_outcome_market_key'),
        ),
        migrations.AddConstraint(
            model_name='outcome',
            constraint=models.UniqueConstraint(fields=('market', 'id', 'bonus_rate_x100'), name='predictions_outcome_rate_key'),
        ),
        migrations.AddIndex(
            model_name='stake',
            index=models.Index(condition=models.Q(('state', 'ACTIVE')), fields=['market', 'participant', 'id'], name='predictions_stake_open_idx'),
        ),
        migrations.AddIndex(
            model_name='stake',
            index=models.Index(fields=['participant', '-placed_at', '-id'], name='predictions_stake_mine_idx'),
        ),
        migrations.AddConstraint(
            model_name='stake',
            constraint=models.UniqueConstraint(fields=('ref',), name='predictions_stake_ref_key'),
        ),
        migrations.AddConstraint(
            model_name='stake',
            constraint=models.UniqueConstraint(fields=('participant', 'request_key'), name='predictions_stake_request_key'),
        ),
        migrations.AddConstraint(
            model_name='stake',
            constraint=models.UniqueConstraint(fields=('hold_entry',), name='predictions_stake_hold_key'),
        ),
        migrations.AddConstraint(
            model_name='stake',
            constraint=models.UniqueConstraint(condition=models.Q(('resolution_entry__isnull', False)), fields=('resolution_entry',), name='predictions_stake_resolution_key'),
        ),
        migrations.AddConstraint(
            model_name='stake',
            constraint=models.UniqueConstraint(condition=models.Q(('bonus_entry__isnull', False)), fields=('bonus_entry',), name='predictions_stake_bonus_key'),
        ),
            migrations.RunSQL(
            sql=[
                _add_checks("predictions_market", MARKET_CHECKS),
                _add_checks("predictions_outcome", OUTCOME_CHECKS),
                _add_checks("predictions_stake", STAKE_CHECKS),
                *EXTRAS,
            ],
            reverse_sql=DROP_EXTRAS,  # the tables, and with them the checks, go with the reverse of CreateModel
        ),
        migrations.RunSQL(sql=TRIGGERS, reverse_sql=DROP_TRIGGERS),
        # Last, so it runs first in reverse (TD-42): no row may exist when the markets are unapplied.
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_rows_exist),
    ]
