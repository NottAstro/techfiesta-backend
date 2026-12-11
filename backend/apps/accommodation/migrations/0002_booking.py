# 4.13a1 (docs/phase-4/4.13-ACCOMMODATION-CP0-PLAN.md section 4 and 4.13a-CP0-ADOPTION.md; SRS section 12,
# FR-DATA-14, FR-DATA-15; SD-14, TD-41 (a), TD-42): the accommodation tables.
#
# * The REVOKE of UPDATE, DELETE and TRUNCATE on `accommodation_applicationpayment` from the runtime role is
#   inside this migration's own transaction, immediately after the table (SD-14). Self-contained on purpose.
# * No parametrised `db_default`: only `created_at` and `updated_at` use `Now()`; the services write every other
#   value. The settings row is seeded by literal SQL (closed, nothing invented: ED-C5, FR-ACM-10).
# * Every composite foreign key is in `0002_composite_keys` (TD-41 (a)). Every CHECK branch tests the nullable
#   columns with IS [NOT] NULL, so no CHECK can evaluate to NULL and let a row through.
# * PENDING_PAYMENT is not a stored state (adoption M-1): "awaiting payment" is derived from the payment.
# * Triggers: DELETE and TRUNCATE are refused on the settings, option, application, occupant and link tables;
#   the settings guard (one version at a time, no opening without an active gender option, no capacity below
#   the held places), the option guard (code immutable, the last active option stays while open), the
#   application guard (immutable columns, the state edges, decision columns set once, insert only as
#   SUBMITTED, the capacity re-count after an insert), the occupant guard (only `released_at`, once) and the
#   link refusal (append-only).
# * The reverse refuses while any application, occupant, option, gender, preference or link row exists, or the
#   settings row differs from its seed (TD-42): it locks the tables first, then checks.

import django.db.models.deletion
import django.db.models.functions.datetime
from django.conf import settings
from django.db import migrations, models

SEED = [
    "INSERT INTO accommodation_settings (id, version, intake_mode, charge_per_person_paise, first_night, "
    "last_night, opens_at, closes_at, capacity, nmims_eligible, instructions, review_required, "
    "privacy_approval_ref, welfare_retention_days) "
    "VALUES (1, 1, 'CLOSED', NULL, NULL, NULL, NULL, NULL, NULL, false, '', false, '', NULL)",
]

_NULL_DECISIONS = (
    "confirmed_at IS NULL AND confirmed_by_id IS NULL AND rejected_at IS NULL AND rejected_by_id IS NULL "
    "AND rejection_reason IS NULL AND expired_at IS NULL AND completed_at IS NULL"
)

CHECKS = [
    "ALTER TABLE accommodation_settings "
    "ADD CONSTRAINT accommodation_settings_singleton CHECK (id = 1 AND version >= 1), "
    "ADD CONSTRAINT accommodation_settings_bounds CHECK ("
    "(charge_per_person_paise IS NULL OR (charge_per_person_paise BETWEEN 100 AND 250000000 "
    "AND charge_per_person_paise % 100 = 0)) "
    "AND ((first_night IS NULL) = (last_night IS NULL)) "
    "AND (first_night IS NULL OR (first_night <= last_night AND last_night - first_night <= 30)) "
    "AND (opens_at IS NULL OR closes_at IS NULL OR opens_at < closes_at) "
    "AND (capacity IS NULL OR capacity BETWEEN 1 AND 100000) "
    "AND char_length(instructions) <= 4000 AND char_length(privacy_approval_ref) <= 200 "
    "AND intake_mode IN ('CLOSED', 'REQUESTS', 'BOOKING') "
    "AND (welfare_retention_days IS NULL OR welfare_retention_days BETWEEN 1 AND 3650)), "
    # ED-34, ED-33 launch gate: BOOKING needs the institutional values and the privacy approval. The gender
    # list (ED-C5) is the trigger's part, because it lives in another table.
    "ADD CONSTRAINT accommodation_settings_booking_complete CHECK (intake_mode <> 'BOOKING' "
    "OR (charge_per_person_paise IS NOT NULL AND first_night IS NOT NULL AND opens_at IS NOT NULL "
    "AND closes_at IS NOT NULL AND capacity IS NOT NULL AND btrim(privacy_approval_ref) <> '' "
    "AND welfare_retention_days IS NOT NULL))",
    "ALTER TABLE accommodation_genderoption "
    "ADD CONSTRAINT accommodation_gender_option_shape CHECK (code ~ '^[A-Z][A-Z0-9_]{0,23}$' AND btrim(label) <> '' "
    "AND display_order BETWEEN 0 AND 1000 AND version >= 1)",
    "ALTER TABLE accommodation_participantgender "
    "ADD CONSTRAINT accommodation_pg_source CHECK (source IN ('SELF', 'ADMIN') "
    "AND (source <> 'SELF' OR set_by_id = account_id))",
    "ALTER TABLE accommodation_preference "
    "ADD CONSTRAINT accommodation_pref_answer CHECK (answer IN ('YES', 'NO'))",
    "ALTER TABLE accommodation_application "
    "ADD CONSTRAINT accommodation_app_formats CHECK (ref ~ '^AC-[0-9A-HJKMNP-TV-Z]{8}$' "
    "AND occupant_count BETWEEN 1 AND 4 AND consent_notice_version >= 1 AND hold_expires_at > created_at "
    "AND state IN ('SUBMITTED', 'PAID', 'CONFIRMED', 'REJECTED', 'EXPIRED', 'COMPLETED')), "
    "ADD CONSTRAINT accommodation_app_amounts CHECK (charge_per_person_paise BETWEEN 100 AND 250000000 "
    "AND total_paise = charge_per_person_paise * occupant_count), "
    "ADD CONSTRAINT accommodation_app_dates CHECK (covered_first_night <= covered_last_night "
    "AND arrival_date >= covered_first_night AND arrival_date <= covered_last_night "
    "AND departure_date > arrival_date AND departure_date <= covered_last_night + 1 "
    "AND nights = departure_date - arrival_date), "
    "ADD CONSTRAINT accommodation_app_state_shape CHECK (CASE state "
    "WHEN 'SUBMITTED' THEN paid_at IS NULL AND " + _NULL_DECISIONS + " "
    "WHEN 'PAID' THEN paid_at IS NOT NULL AND confirmed_at IS NULL AND confirmed_by_id IS NULL "
    "AND rejected_at IS NULL AND rejected_by_id IS NULL AND rejection_reason IS NULL "
    "AND expired_at IS NULL AND completed_at IS NULL "
    "WHEN 'CONFIRMED' THEN paid_at IS NOT NULL AND confirmed_at IS NOT NULL AND rejected_at IS NULL "
    "AND rejected_by_id IS NULL AND rejection_reason IS NULL AND expired_at IS NULL AND completed_at IS NULL "
    "WHEN 'REJECTED' THEN paid_at IS NOT NULL AND rejected_at IS NOT NULL AND rejected_by_id IS NOT NULL "
    "AND rejection_reason IS NOT NULL AND btrim(rejection_reason) <> '' AND expired_at IS NULL "
    "AND completed_at IS NULL "
    "WHEN 'EXPIRED' THEN paid_at IS NULL AND expired_at IS NOT NULL AND confirmed_at IS NULL "
    "AND confirmed_by_id IS NULL AND rejected_at IS NULL AND rejected_by_id IS NULL "
    "AND rejection_reason IS NULL AND completed_at IS NULL "
    "WHEN 'COMPLETED' THEN paid_at IS NOT NULL AND confirmed_at IS NOT NULL AND completed_at IS NOT NULL "
    "AND rejected_at IS NULL AND rejected_by_id IS NULL AND rejection_reason IS NULL AND expired_at IS NULL "
    "ELSE false END)",
    "ALTER TABLE accommodation_occupant "
    "ADD CONSTRAINT accommodation_occupant_shape CHECK (position BETWEEN 1 AND 4 "
    "AND is_applicant = (position = 1) AND identity_kind IN ('SELF', 'SAP', 'UUID') "
    "AND ((identity_kind = 'SELF') = is_applicant))",
    "ALTER TABLE accommodation_applicationpayment "
    "ADD CONSTRAINT accommodation_ap_type CHECK (target_type = 'ACCOMMODATION_APPLICATION')",
]

HOLDING_SQL = "('SUBMITTED','PAID','CONFIRMED','COMPLETED')"

REFUSE_FUNCTION = """
CREATE FUNCTION accommodation_refuse_change() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'accommodation rows are never deleted or truncated here, and the payment links are append-only: % refused', TG_OP
        USING ERRCODE = 'restrict_violation';
END;
$$
"""

SETTINGS_GUARD = """
CREATE FUNCTION accommodation_settings_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    held bigint;
BEGIN
    IF NEW.id <> OLD.id OR NEW.version <> OLD.version + 1 THEN
        RAISE EXCEPTION 'accommodation settings change one version at a time'
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.intake_mode = 'BOOKING' AND NOT EXISTS (SELECT 1 FROM accommodation_genderoption WHERE active) THEN
        RAISE EXCEPTION 'BOOKING cannot open while no gender option is active (ED-C5)'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'accommodation_open_needs_gender';
    END IF;
    IF NEW.capacity IS NOT NULL THEN
        SELECT COALESCE(SUM(occupant_count), 0) INTO held FROM accommodation_application
            WHERE state IN __HOLDING__;
        IF held > NEW.capacity THEN
            RAISE EXCEPTION 'capacity may not be lower than the places held'
                USING ERRCODE = 'check_violation', CONSTRAINT = 'accommodation_capacity';
        END IF;
    END IF;
    RETURN NEW;
END;
$$
""".replace("__HOLDING__", HOLDING_SQL)

OPTION_GUARD = """
CREATE FUNCTION accommodation_option_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    booking boolean;
BEGIN
    IF NEW.code <> OLD.code THEN
        RAISE EXCEPTION 'a gender option code never changes' USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.active AND NOT NEW.active THEN
        SELECT intake_mode = 'BOOKING' INTO booking FROM accommodation_settings WHERE id = 1 FOR SHARE;
        IF booking AND NOT EXISTS (
            SELECT 1 FROM accommodation_genderoption WHERE active AND code <> NEW.code
        ) THEN
            RAISE EXCEPTION 'the last active gender option stays while BOOKING is open'
                USING ERRCODE = 'check_violation', CONSTRAINT = 'accommodation_open_needs_gender';
        END IF;
    END IF;
    RETURN NEW;
END;
$$
"""

APPLICATION_GUARD = """
CREATE FUNCTION accommodation_application_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.state <> 'SUBMITTED' THEN
            RAISE EXCEPTION 'an application starts as SUBMITTED' USING ERRCODE = 'restrict_violation';
        END IF;
        RETURN NEW;
    END IF;
    IF ROW(NEW.id, NEW.ref, NEW.applicant_id, NEW.occupant_count, NEW.gender_code,
           NEW.charge_per_person_paise, NEW.total_paise, NEW.arrival_date, NEW.departure_date, NEW.nights,
           NEW.covered_first_night, NEW.covered_last_night, NEW.settings_version, NEW.hold_expires_at,
           NEW.consent_notice_version, NEW.consented_at, NEW.correlation_id, NEW.created_at)
       IS DISTINCT FROM
       ROW(OLD.id, OLD.ref, OLD.applicant_id, OLD.occupant_count, OLD.gender_code,
           OLD.charge_per_person_paise, OLD.total_paise, OLD.arrival_date, OLD.departure_date, OLD.nights,
           OLD.covered_first_night, OLD.covered_last_night, OLD.settings_version, OLD.hold_expires_at,
           OLD.consent_notice_version, OLD.consented_at, OLD.correlation_id, OLD.created_at)
    THEN
        RAISE EXCEPTION 'an application keeps what it was submitted with' USING ERRCODE = 'restrict_violation';
    END IF;
    IF (OLD.paid_at IS NOT NULL AND NEW.paid_at IS DISTINCT FROM OLD.paid_at)
       OR (OLD.confirmed_at IS NOT NULL AND NEW.confirmed_at IS DISTINCT FROM OLD.confirmed_at)
       OR (OLD.confirmed_by_id IS NOT NULL AND NEW.confirmed_by_id IS DISTINCT FROM OLD.confirmed_by_id)
       OR (OLD.rejected_at IS NOT NULL AND NEW.rejected_at IS DISTINCT FROM OLD.rejected_at)
       OR (OLD.rejected_by_id IS NOT NULL AND NEW.rejected_by_id IS DISTINCT FROM OLD.rejected_by_id)
       OR (OLD.rejection_reason IS NOT NULL AND NEW.rejection_reason IS DISTINCT FROM OLD.rejection_reason)
       OR (OLD.expired_at IS NOT NULL AND NEW.expired_at IS DISTINCT FROM OLD.expired_at)
       OR (OLD.completed_at IS NOT NULL AND NEW.completed_at IS DISTINCT FROM OLD.completed_at)
    THEN
        RAISE EXCEPTION 'a decision of an application is set once' USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.state <> OLD.state AND (OLD.state, NEW.state) NOT IN (
        ('SUBMITTED', 'PAID'), ('SUBMITTED', 'EXPIRED'), ('PAID', 'CONFIRMED'), ('PAID', 'REJECTED'),
        ('CONFIRMED', 'REJECTED'), ('CONFIRMED', 'COMPLETED')
    ) THEN
        RAISE EXCEPTION 'an application may not move from % to %', OLD.state, NEW.state
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$
"""

CAPACITY_GUARD = """
CREATE FUNCTION accommodation_capacity_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    cap integer;
    held bigint;
BEGIN
    SELECT capacity INTO cap FROM accommodation_settings WHERE id = 1 FOR NO KEY UPDATE;
    IF cap IS NOT NULL THEN
        SELECT COALESCE(SUM(occupant_count), 0) INTO held FROM accommodation_application
            WHERE state IN __HOLDING__;
        IF held > cap THEN
            RAISE EXCEPTION 'accommodation capacity is exhausted (FR-ACM-12d)'
                USING ERRCODE = 'check_violation', CONSTRAINT = 'accommodation_capacity';
        END IF;
    END IF;
    RETURN NULL;
END;
$$
""".replace("__HOLDING__", HOLDING_SQL)

OCCUPANT_GUARD = """
CREATE FUNCTION accommodation_occupant_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.released_at IS NOT NULL
       OR ROW(NEW.id, NEW.application_id, NEW.account_id, NEW.position, NEW.is_applicant, NEW.gender_code,
              NEW.identity_kind, NEW.created_at)
          IS DISTINCT FROM
          ROW(OLD.id, OLD.application_id, OLD.account_id, OLD.position, OLD.is_applicant, OLD.gender_code,
              OLD.identity_kind, OLD.created_at)
    THEN
        RAISE EXCEPTION 'an occupant changes once: released_at, from NULL' USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$
"""

FUNCTIONS = ["accommodation_refuse_change()", "accommodation_settings_guard()", "accommodation_option_guard()",
             "accommodation_application_guard()", "accommodation_capacity_guard()",
             "accommodation_occupant_guard()"]

_NO_CHANGE = [
    ("accommodation_settings", "settings"),
    ("accommodation_genderoption", "option"),
    ("accommodation_application", "application"),
    ("accommodation_occupant", "occupant"),
]
TRIGGERS = [REFUSE_FUNCTION, SETTINGS_GUARD, OPTION_GUARD, APPLICATION_GUARD, CAPACITY_GUARD, OCCUPANT_GUARD]
for _table, _name in _NO_CHANGE:
    TRIGGERS.append(
        f"CREATE TRIGGER accommodation_{_name}_no_delete BEFORE DELETE ON {_table} "
        "FOR EACH ROW EXECUTE FUNCTION accommodation_refuse_change()"
    )
    TRIGGERS.append(
        f"CREATE TRIGGER accommodation_{_name}_no_truncate BEFORE TRUNCATE ON {_table} "
        "FOR EACH STATEMENT EXECUTE FUNCTION accommodation_refuse_change()"
    )
TRIGGERS += [
    "CREATE TRIGGER accommodation_settings_guard BEFORE UPDATE ON accommodation_settings "
    "FOR EACH ROW EXECUTE FUNCTION accommodation_settings_guard()",
    "CREATE TRIGGER accommodation_option_guard BEFORE UPDATE ON accommodation_genderoption "
    "FOR EACH ROW EXECUTE FUNCTION accommodation_option_guard()",
    "CREATE TRIGGER accommodation_application_guard BEFORE INSERT OR UPDATE ON accommodation_application "
    "FOR EACH ROW EXECUTE FUNCTION accommodation_application_guard()",
    "CREATE CONSTRAINT TRIGGER accommodation_capacity_guard AFTER INSERT ON accommodation_application "
    "DEFERRABLE INITIALLY IMMEDIATE FOR EACH ROW EXECUTE FUNCTION accommodation_capacity_guard()",
    "CREATE TRIGGER accommodation_occupant_guard BEFORE UPDATE ON accommodation_occupant "
    "FOR EACH ROW EXECUTE FUNCTION accommodation_occupant_guard()",
    "CREATE TRIGGER accommodation_ap_append_only BEFORE UPDATE OR DELETE ON accommodation_applicationpayment "
    "FOR EACH ROW EXECUTE FUNCTION accommodation_refuse_change()",
    "CREATE TRIGGER accommodation_ap_no_truncate BEFORE TRUNCATE ON accommodation_applicationpayment "
    "FOR EACH STATEMENT EXECUTE FUNCTION accommodation_refuse_change()",
]
DROP_TRIGGERS = (
    [f"DROP TRIGGER accommodation_{n}_no_delete ON {t}" for t, n in _NO_CHANGE]
    + [f"DROP TRIGGER accommodation_{n}_no_truncate ON {t}" for t, n in _NO_CHANGE]
    + [
        "DROP TRIGGER accommodation_settings_guard ON accommodation_settings",
        "DROP TRIGGER accommodation_option_guard ON accommodation_genderoption",
        "DROP TRIGGER accommodation_application_guard ON accommodation_application",
        "DROP TRIGGER accommodation_capacity_guard ON accommodation_application",
        "DROP TRIGGER accommodation_occupant_guard ON accommodation_occupant",
        "DROP TRIGGER accommodation_ap_append_only ON accommodation_applicationpayment",
        "DROP TRIGGER accommodation_ap_no_truncate ON accommodation_applicationpayment",
    ]
    + [f"DROP FUNCTION {f}" for f in FUNCTIONS]
)

TABLES = (
    "accommodation_settings", "accommodation_genderoption", "accommodation_participantgender",
    "accommodation_preference", "accommodation_application", "accommodation_occupant",
    "accommodation_applicationpayment",
)


def revoke_link_mutation(apps, schema_editor):
    from psycopg import sql

    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    statement = sql.SQL("REVOKE UPDATE, DELETE, TRUNCATE ON {table} FROM {app}").format(
        table=sql.Identifier("accommodation_applicationpayment"), app=sql.Identifier(settings.DB_RUNTIME_ROLE)
    )
    with connection.cursor() as cursor:
        cursor.execute(statement.as_string(connection.connection))


def refuse_reverse_while_rows_exist(apps, schema_editor):
    """The reverse drops the tables: never while they hold a row, or the settings differ from their seed
    (TD-42). The tables are locked first, so no write slips in between the check and the drop."""
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE " + ", ".join(TABLES) + " IN SHARE MODE")
        for table in TABLES[1:]:
            cursor.execute(f"SELECT EXISTS (SELECT 1 FROM {table})")
            if cursor.fetchone()[0]:
                raise RuntimeError(f"Refusing to unapply accommodation.0002: {table} holds rows (TD-42).")
        cursor.execute(
            "SELECT EXISTS (SELECT 1 FROM accommodation_settings WHERE (version, intake_mode, "
            "charge_per_person_paise, first_night, last_night, opens_at, closes_at, capacity, nmims_eligible, "
            "instructions, review_required, privacy_approval_ref, welfare_retention_days) "
            "IS DISTINCT FROM (1, 'CLOSED', NULL::bigint, NULL::date, NULL::date, NULL::timestamptz, "
            "NULL::timestamptz, NULL::integer, false, '', false, '', NULL::integer))"
        )
        if cursor.fetchone()[0]:
            raise RuntimeError("Refusing to unapply accommodation.0002: the settings differ from the seed (TD-42).")


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0005_account_campus_other'),
        ('accommodation', '0001_initial'),
        ('payments', '0002_composite_keys'),  # L-8: the link table's key targets pay_target_key
        ('festival', '0009_accommodation_limits'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='AccommodationPreference',
            fields=[
                ('account', models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, primary_key=True, related_name='+', serialize=False, to=settings.AUTH_USER_MODEL)),
                ('answer', models.CharField(max_length=3)),
                ('updated_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
            ],
            options={
                'db_table': 'accommodation_preference',
            },
        ),
        migrations.CreateModel(
            name='GenderOption',
            fields=[
                ('code', models.CharField(max_length=24, primary_key=True, serialize=False)),
                ('label', models.CharField(max_length=60)),
                ('display_order', models.IntegerField()),
                ('active', models.BooleanField()),
                ('version', models.IntegerField()),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('updated_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
            ],
            options={
                'db_table': 'accommodation_genderoption',
            },
        ),
        migrations.CreateModel(
            name='Application',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('ref', models.CharField(max_length=11)),
                ('state', models.CharField(max_length=15)),
                ('occupant_count', models.SmallIntegerField()),
                ('charge_per_person_paise', models.BigIntegerField()),
                ('total_paise', models.BigIntegerField()),
                ('arrival_date', models.DateField()),
                ('departure_date', models.DateField()),
                ('nights', models.SmallIntegerField()),
                ('covered_first_night', models.DateField()),
                ('covered_last_night', models.DateField()),
                ('settings_version', models.IntegerField()),
                ('hold_expires_at', models.DateTimeField()),
                ('consent_notice_version', models.SmallIntegerField()),
                ('consented_at', models.DateTimeField()),
                ('paid_at', models.DateTimeField(null=True)),
                ('confirmed_at', models.DateTimeField(null=True)),
                ('rejected_at', models.DateTimeField(null=True)),
                ('rejection_reason', models.TextField(null=True)),
                ('expired_at', models.DateTimeField(null=True)),
                ('completed_at', models.DateTimeField(null=True)),
                ('correlation_id', models.UUIDField()),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('applicant', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('confirmed_by', models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('rejected_by', models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('gender', models.ForeignKey(db_column='gender_code', on_delete=django.db.models.deletion.PROTECT, related_name='+', to='accommodation.genderoption')),
            ],
            options={
                'db_table': 'accommodation_application',
            },
        ),
        migrations.CreateModel(
            name='Occupant',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('position', models.SmallIntegerField()),
                ('is_applicant', models.BooleanField()),
                ('gender_code', models.CharField(max_length=24)),
                ('identity_kind', models.CharField(max_length=4)),
                ('released_at', models.DateTimeField(null=True)),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('account', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('application', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='occupants', to='accommodation.application')),
            ],
            options={
                'db_table': 'accommodation_occupant',
            },
        ),
        migrations.CreateModel(
            name='ParticipantGender',
            fields=[
                ('account', models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, primary_key=True, related_name='+', serialize=False, to=settings.AUTH_USER_MODEL)),
                ('source', models.CharField(max_length=8)),
                ('set_at', models.DateTimeField()),
                ('gender', models.ForeignKey(db_column='gender_code', on_delete=django.db.models.deletion.PROTECT, related_name='+', to='accommodation.genderoption')),
                ('set_by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'db_table': 'accommodation_participantgender',
            },
        ),
        migrations.CreateModel(
            name='Settings',
            fields=[
                ('id', models.SmallIntegerField(primary_key=True, serialize=False)),
                ('version', models.IntegerField()),
                ('intake_mode', models.CharField(max_length=10)),
                ('charge_per_person_paise', models.BigIntegerField(null=True)),
                ('first_night', models.DateField(null=True)),
                ('last_night', models.DateField(null=True)),
                ('opens_at', models.DateTimeField(null=True)),
                ('closes_at', models.DateTimeField(null=True)),
                ('capacity', models.IntegerField(null=True)),
                ('nmims_eligible', models.BooleanField()),
                ('instructions', models.TextField()),
                ('review_required', models.BooleanField()),
                ('privacy_approval_ref', models.TextField()),
                ('welfare_retention_days', models.IntegerField(null=True)),
                ('updated_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('updated_by', models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'db_table': 'accommodation_settings',
            },
        ),
        migrations.CreateModel(
            name='ApplicationPayment',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('payment_id', models.BigIntegerField()),
                ('target_type', models.CharField(max_length=25)),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('application', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='accommodation.application')),
            ],
            options={
                'db_table': 'accommodation_applicationpayment',
                'indexes': [models.Index(fields=['application', 'id'], name='accom_ap_application_idx')],
                'constraints': [models.UniqueConstraint(fields=('payment_id',), name='accommodation_ap_payment_key')],
            },
        ),
        # SD-14: the REVOKE inside this migration's transaction, immediately after the link table.
        migrations.RunPython(revoke_link_mutation, migrations.RunPython.noop),
        migrations.AddIndex(
            model_name='application',
            index=models.Index(condition=models.Q(('state', 'SUBMITTED')), fields=['hold_expires_at', 'id'], name='accom_app_due_idx'),
        ),
        migrations.AddIndex(
            model_name='application',
            index=models.Index(fields=['applicant', '-created_at'], name='accom_app_applicant_idx'),
        ),
        migrations.AddIndex(
            model_name='application',
            index=models.Index(fields=['state', '-created_at'], name='accom_app_state_idx'),
        ),
        migrations.AddIndex(
            model_name='application',
            index=models.Index(condition=models.Q(('confirmed_at__isnull', False)), fields=['confirmed_at', 'id'], name='accom_app_confirmed_idx'),
        ),
        migrations.AddConstraint(
            model_name='application',
            constraint=models.UniqueConstraint(fields=('ref',), name='accommodation_app_ref_key'),
        ),
        migrations.AddConstraint(
            model_name='application',
            constraint=models.UniqueConstraint(fields=('id', 'gender'), name='accommodation_app_gender_key'),
        ),
        migrations.AddConstraint(
            model_name='occupant',
            constraint=models.UniqueConstraint(fields=('application', 'account'), name='accommodation_occupant_person_key'),
        ),
        migrations.AddConstraint(
            model_name='occupant',
            constraint=models.UniqueConstraint(fields=('application', 'position'), name='accommodation_occupant_position_key'),
        ),
        migrations.AddConstraint(
            model_name='occupant',
            constraint=models.UniqueConstraint(condition=models.Q(('released_at__isnull', True)), fields=('account',), name='accommodation_occupant_one_active'),
        ),
        migrations.RunSQL(SEED, reverse_sql=migrations.RunSQL.noop),
        migrations.RunSQL(CHECKS, reverse_sql=migrations.RunSQL.noop),
        migrations.RunSQL(TRIGGERS, reverse_sql=DROP_TRIGGERS),
        # Last, so it runs first in reverse (TD-42).
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_rows_exist),
    ]
