# 4.6c1 (docs/phase-4/4.6c-TEAMS-CP0-PLAN.md sections 3 and 4; ED-07; ED-C19 option (c); review H-2, M-3, M-4):
# teams, their slots and the team columns of registrations and line items.
#
# * `registrations_team` and `registrations_teammembership` (a slot: the LEADER, or an invitation that is INVITED,
#   ACCEPTED, DECLINED, REMOVED or EXPIRED; `account_id` NULL with `held_sap_id` is ED-07's held slot, bound at
#   activation and purged at every terminal state). `registrations_registration` gains `team_id` and
#   `held_reason`; `registrations_orderlineitem` gains `team_id`, set at INSERT and never updated (the table stays
#   append-only). `void_reason` admits MEMBER_REMOVED.
# * No database default except the `statement_timestamp()` columns, and no composite FK here: every composite FK is
#   `0005_team_keys` (TD-41 (a)). Every unique rule is a named constraint or index; every CHECK branch tests the
#   nullable columns with IS [NOT] NULL, so none can evaluate to NULL and let a row through.
# * ED-C19 (c): a registration may move CONFIRMED -> PENDING_TEAM_CONFIRMATION (a confirmed team that drops below
#   its minimum). Nothing in the guards or CHECKs forbids that edge, and `held_reason` may be set whenever the
#   state is PENDING_TEAM_CONFIRMATION (the CHECK is one-directional on purpose: another slice's rows written
#   before it knows `held_reason` must not fail; `registrations_verify` reports a pending team row with no
#   reason, and 4.6c1 CP-3 may tighten the CHECK in its own migration).
# * Guards (restrict_violation, every role): a team never changes or goes; a slot follows its state machine
#   (INVITED -> ACCEPTED | DECLINED | REMOVED | EXPIRED, ACCEPTED -> REMOVED | EXPIRED; a binding is INVITED ->
#   INVITED with `account_id` NULL -> value and the key cleared; keys, refs and times set once); the registration
#   guard also freezes `team_id`. Two DEFERRED constraint triggers (they fire at commit): a team has exactly one
#   LEADER slot whose registration, line item and reservation are the leader's, and a member's registration (no
#   reservation) has its slot.
# * THE GUARD IS THE MERGE of 0004_confirmation's text (the state edges and the set-once rules) and this slice's:
#   `team_id` is frozen, and ED-C19 (c) adds the edges CONFIRMED -> PENDING_TEAM_CONFIRMATION (a confirmed team
#   below its minimum; the row keeps `confirmed_at`, `qr_token` and `base_coins_awarded`: ED-37, the remaining
#   members keep their coins) and CONFIRMED -> VOID (a removed member, reward reversed). So
#   `registrations_registration_confirm_state` now lets PENDING_TEAM_CONFIRMATION and VOID carry `confirmed_at`.
#   The reverse restores 0004_confirmation's text and constraint.
# * `held_reason` is now REQUIRED exactly while PENDING_TEAM_CONFIRMATION (CP-3 tightened the one-directional
#   CHECK of CP-2; 4.6b1's confirmation sets it, and the backfill sets it on any older row).
# * The reverse refuses while any team, team registration, team line item or MEMBER_REMOVED void exists (TD-42),
#   with the tables locked first.
#
# NUMBERING: 0007, after 0006_checked_in (4.6e); 4.6d1's 0009_cancellation is re-parented on 0008_team_keys.

import django.db.models.deletion
import django.db.models.functions.datetime
from django.conf import settings
from django.db import migrations, models



TEAM = "registrations_team"
MEMBER = "registrations_teammembership"
REGISTRATION = "registrations_registration"
LINE_ITEM = "registrations_orderlineitem"

HELD_REASONS = (
    "'ROSTER_LOCKED', 'OUTSTANDING_INVITATIONS', 'TEAM_SIZE', 'ACCOUNT_NOT_ACTIVE', 'INELIGIBLE', "
    "'LOCK_SET_STALE', 'EVENT_CLOSED'"
)

NEW_TABLE_CHECKS = [
    f"ALTER TABLE {TEAM} "
    "ADD CONSTRAINT registrations_team_ref_format CHECK (ref ~ '^TM-[0-9A-HJKMNP-TV-Z]{8}$'), "
    "ADD CONSTRAINT registrations_team_shape CHECK (participant_type IN ('NMIMS', 'EXTERNAL') "
    "AND char_length(name) BETWEEN 2 AND 60)",
    f"ALTER TABLE {MEMBER} "
    "ADD CONSTRAINT registrations_membership_ref_format CHECK (ref ~ '^IV-[0-9A-HJKMNP-TV-Z]{8}$'), "
    "ADD CONSTRAINT registrations_membership_enums CHECK (role IN ('LEADER', 'MEMBER') "
    "AND state IN ('INVITED', 'ACCEPTED', 'DECLINED', 'REMOVED', 'EXPIRED')), "
    # ED-07: exactly one of the account and the held key while the slot is live; no key survives a terminal state.
    "ADD CONSTRAINT registrations_membership_held_shape CHECK ("
    "(state = 'INVITED' AND (account_id IS NULL) <> (held_sap_id IS NULL)) "
    "OR (state <> 'INVITED' AND held_sap_id IS NULL)), "
    "ADD CONSTRAINT registrations_membership_sap_format CHECK (held_sap_id IS NULL OR held_sap_id ~ '^[0-9]{8,12}$'), "
    "ADD CONSTRAINT registrations_membership_state_shape CHECK ("
    "(state = 'INVITED' AND registration_id IS NULL AND responded_at IS NULL AND removed_at IS NULL "
    "AND removed_by_id IS NULL AND expired_at IS NULL) "
    "OR (state = 'ACCEPTED' AND account_id IS NOT NULL AND registration_id IS NOT NULL "
    "AND responded_at IS NOT NULL AND removed_at IS NULL AND removed_by_id IS NULL AND expired_at IS NULL) "
    "OR (state = 'DECLINED' AND account_id IS NOT NULL AND registration_id IS NULL AND responded_at IS NOT NULL "
    "AND removed_at IS NULL AND removed_by_id IS NULL AND expired_at IS NULL) "
    "OR (state = 'REMOVED' AND removed_at IS NOT NULL AND removed_by_id IS NOT NULL AND expired_at IS NULL "
    "AND (registration_id IS NULL) = (responded_at IS NULL)) "
    "OR (state = 'EXPIRED' AND expired_at IS NOT NULL AND removed_at IS NULL AND removed_by_id IS NULL "
    "AND (registration_id IS NULL) = (responded_at IS NULL))), "
    "ADD CONSTRAINT registrations_membership_expiry CHECK ((state = 'EXPIRED') = (expire_reason IS NOT NULL) "
    "AND (expire_reason IS NULL OR expire_reason IN "
    "('ORDER_EXPIRED', 'ORDER_FAILED', 'ROSTER_LOCK', 'TEAM_CANCELLED'))), "
    "ADD CONSTRAINT registrations_membership_leader_shape CHECK (role = 'MEMBER' OR (account_id IS NOT NULL "
    "AND account_id = invited_by_id AND registration_id IS NOT NULL AND state IN ('ACCEPTED', 'EXPIRED'))), "
    "ADD CONSTRAINT registrations_membership_bound_shape CHECK (bound_at IS NULL "
    "OR (account_id IS NOT NULL AND role = 'MEMBER'))",
]

# Constraints on tables that exist already: added here, and put back on the reverse.
ALTER_FORWARD = [
    f"ALTER TABLE {REGISTRATION} "
    "ADD CONSTRAINT registrations_registration_place_shape "
    "CHECK (capacity_reservation_id IS NOT NULL OR team_id IS NOT NULL), "
    f"ADD CONSTRAINT registrations_registration_held_reason_valid "
    f"CHECK (held_reason IS NULL OR held_reason IN ({HELD_REASONS})), "
    "ADD CONSTRAINT registrations_registration_held_shape "
    "CHECK ((state = 'PENDING_TEAM_CONFIRMATION') = (held_reason IS NOT NULL))",
    f"ALTER TABLE {REGISTRATION} DROP CONSTRAINT registrations_registration_confirm_state",
    f"ALTER TABLE {REGISTRATION} ADD CONSTRAINT registrations_registration_confirm_state CHECK ("
    "(state IN ('CONFIRMED', 'CHECKED_IN') AND confirmed_at IS NOT NULL) "
    "OR (state = 'PENDING_PAYMENT' AND confirmed_at IS NULL) "
    "OR state IN ('PENDING_TEAM_CONFIRMATION', 'VOID', 'CANCELLED'))",
    f"ALTER TABLE {LINE_ITEM} ADD CONSTRAINT registrations_lineitem_team_shape "
    "CHECK ((participation_mode = 'TEAM') = (team_id IS NOT NULL))",
]
ALTER_REVERSE = [
    f"ALTER TABLE {LINE_ITEM} DROP CONSTRAINT registrations_lineitem_team_shape",
    f"ALTER TABLE {REGISTRATION} DROP CONSTRAINT registrations_registration_confirm_state",
    f"ALTER TABLE {REGISTRATION} ADD CONSTRAINT registrations_registration_confirm_state CHECK ("
    "(state IN ('CONFIRMED', 'CHECKED_IN') AND confirmed_at IS NOT NULL) "
    "OR (state IN ('PENDING_PAYMENT', 'PENDING_TEAM_CONFIRMATION', 'VOID') AND confirmed_at IS NULL) "
    "OR state = 'CANCELLED')",
    f"ALTER TABLE {REGISTRATION} DROP CONSTRAINT registrations_registration_held_shape, "
    "DROP CONSTRAINT registrations_registration_held_reason_valid, "
    "DROP CONSTRAINT registrations_registration_place_shape",
]

REGISTRATION_INDEXES = [
    f"CREATE INDEX registrations_reg_team_idx ON {REGISTRATION} (team_id, id) WHERE team_id IS NOT NULL",
    f"CREATE INDEX registrations_reg_held_idx ON {REGISTRATION} (held_reason, id) "
    "WHERE state = 'PENDING_TEAM_CONFIRMATION'",
]
REGISTRATION_INDEXES_REVERSE = [
    "DROP INDEX registrations_reg_held_idx",
    "DROP INDEX registrations_reg_team_idx",
]

# 0006_checked_in's registration guard, as it is when this migration runs (and as the reverse restores it).
GUARD_0006 = """
CREATE OR REPLACE FUNCTION registrations_registration_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'registrations are never deleted' USING ERRCODE = 'restrict_violation';
    END IF;
    IF ROW(NEW.id, NEW.ref, NEW.event_id, NEW.participant_id, NEW.order_id, NEW.capacity_reservation_id,
           NEW.option_id, NEW.event_config_version, NEW.created_at)
       IS DISTINCT FROM
       ROW(OLD.id, OLD.ref, OLD.event_id, OLD.participant_id, OLD.order_id, OLD.capacity_reservation_id,
           OLD.option_id, OLD.event_config_version, OLD.created_at)
    THEN
        RAISE EXCEPTION 'a registration''s identity, event, participant, order and option never change'
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.state IS DISTINCT FROM OLD.state AND NOT (
           (OLD.state = 'PENDING_PAYMENT' AND NEW.state IN ('PENDING_TEAM_CONFIRMATION', 'CONFIRMED', 'VOID'))
        OR (OLD.state = 'PENDING_TEAM_CONFIRMATION' AND NEW.state IN ('CONFIRMED', 'VOID'))
        OR (OLD.state = 'CONFIRMED' AND NEW.state = 'CHECKED_IN'))
    THEN
        RAISE EXCEPTION 'a registration may not move from % to %', OLD.state, NEW.state
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF (OLD.is_paid AND NOT NEW.is_paid)
       OR (OLD.paid_at IS NOT NULL AND NEW.paid_at IS DISTINCT FROM OLD.paid_at)
       OR (OLD.confirmed_at IS NOT NULL AND NEW.confirmed_at IS DISTINCT FROM OLD.confirmed_at)
       OR (OLD.qr_token IS NOT NULL AND NEW.qr_token IS DISTINCT FROM OLD.qr_token)
       OR (OLD.base_coins_awarded IS NOT NULL AND NEW.base_coins_awarded IS DISTINCT FROM OLD.base_coins_awarded)
    THEN
        RAISE EXCEPTION 'a registration''s payment, confirmation, coins and QR are set once'
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$
"""

# THE MERGE: 0004_confirmation's edges and set-once rules, `team_id` frozen, and ED-C19 (c)'s two edges.
GUARD_0007 = """
CREATE OR REPLACE FUNCTION registrations_registration_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'registrations are never deleted' USING ERRCODE = 'restrict_violation';
    END IF;
    IF ROW(NEW.id, NEW.ref, NEW.event_id, NEW.participant_id, NEW.order_id, NEW.capacity_reservation_id,
           NEW.option_id, NEW.event_config_version, NEW.created_at, NEW.team_id)
       IS DISTINCT FROM
       ROW(OLD.id, OLD.ref, OLD.event_id, OLD.participant_id, OLD.order_id, OLD.capacity_reservation_id,
           OLD.option_id, OLD.event_config_version, OLD.created_at, OLD.team_id)
    THEN
        RAISE EXCEPTION 'a registration''s identity, event, participant, order, option and team never change'
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.state IS DISTINCT FROM OLD.state AND NOT (
           (OLD.state = 'PENDING_PAYMENT' AND NEW.state IN ('PENDING_TEAM_CONFIRMATION', 'CONFIRMED', 'VOID'))
        OR (OLD.state = 'PENDING_TEAM_CONFIRMATION' AND NEW.state IN ('CONFIRMED', 'VOID'))
        OR (OLD.state = 'CONFIRMED' AND NEW.state IN ('CHECKED_IN', 'PENDING_TEAM_CONFIRMATION', 'VOID')))
    THEN
        RAISE EXCEPTION 'a registration may not move from % to %', OLD.state, NEW.state
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.state = 'CONFIRMED' AND NEW.state IN ('PENDING_TEAM_CONFIRMATION', 'VOID') AND OLD.team_id IS NULL
    THEN
        RAISE EXCEPTION 'only a team registration may leave CONFIRMED for PENDING_TEAM_CONFIRMATION or VOID'
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF (OLD.is_paid AND NOT NEW.is_paid)
       OR (OLD.paid_at IS NOT NULL AND NEW.paid_at IS DISTINCT FROM OLD.paid_at)
       OR (OLD.confirmed_at IS NOT NULL AND NEW.confirmed_at IS DISTINCT FROM OLD.confirmed_at)
       OR (OLD.qr_token IS NOT NULL AND NEW.qr_token IS DISTINCT FROM OLD.qr_token)
       OR (OLD.base_coins_awarded IS NOT NULL AND NEW.base_coins_awarded IS DISTINCT FROM OLD.base_coins_awarded)
    THEN
        RAISE EXCEPTION 'a registration''s payment, confirmation, coins and QR are set once'
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$
"""

TEAM_GUARD = """
CREATE FUNCTION registrations_team_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'teams are never deleted' USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW IS DISTINCT FROM OLD THEN
        RAISE EXCEPTION 'a team never changes' USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$
"""

# The slot state machine (plan section 4). A terminal slot never changes again; the identity columns, the order
# and the invitation's author never change; a time or a reference is set once.
MEMBERSHIP_GUARD = """
CREATE FUNCTION registrations_membership_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'team slots are never deleted' USING ERRCODE = 'restrict_violation';
    END IF;
    IF ROW(NEW.id, NEW.ref, NEW.team_id, NEW.event_id, NEW.order_id, NEW.role, NEW.invited_by_id, NEW.invited_at)
       IS DISTINCT FROM
       ROW(OLD.id, OLD.ref, OLD.team_id, OLD.event_id, OLD.order_id, OLD.role, OLD.invited_by_id, OLD.invited_at)
    THEN
        RAISE EXCEPTION 'a slot''s identity, team, role and invitation never change'
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.state IN ('DECLINED', 'REMOVED', 'EXPIRED') AND NEW IS DISTINCT FROM OLD THEN
        RAISE EXCEPTION 'a % slot never changes', OLD.state USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.state IS DISTINCT FROM OLD.state AND NOT (
           (OLD.state = 'INVITED' AND NEW.state IN ('ACCEPTED', 'DECLINED', 'REMOVED', 'EXPIRED'))
        OR (OLD.state = 'ACCEPTED' AND NEW.state IN ('REMOVED', 'EXPIRED')))
    THEN
        RAISE EXCEPTION 'a slot may not move from % to %', OLD.state, NEW.state
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.account_id IS DISTINCT FROM OLD.account_id AND NOT (
           OLD.account_id IS NULL AND NEW.account_id IS NOT NULL AND OLD.state = 'INVITED'
           AND NEW.state = 'INVITED' AND NEW.held_sap_id IS NULL AND NEW.bound_at IS NOT NULL)
    THEN
        RAISE EXCEPTION 'a slot''s account is set only by binding a held invitation'
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.held_sap_id IS DISTINCT FROM OLD.held_sap_id AND NOT (OLD.held_sap_id IS NOT NULL AND NEW.held_sap_id IS NULL)
    THEN
        RAISE EXCEPTION 'a held key is only ever cleared' USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.registration_id IS DISTINCT FROM OLD.registration_id AND NOT (
           OLD.registration_id IS NULL AND NEW.registration_id IS NOT NULL
           AND OLD.state = 'INVITED' AND NEW.state = 'ACCEPTED')
    THEN
        RAISE EXCEPTION 'a slot''s registration is set once, at acceptance' USING ERRCODE = 'restrict_violation';
    END IF;
    IF (OLD.responded_at IS NOT NULL AND NEW.responded_at IS DISTINCT FROM OLD.responded_at)
       OR (OLD.bound_at IS NOT NULL AND NEW.bound_at IS DISTINCT FROM OLD.bound_at)
       OR (OLD.removed_at IS NOT NULL AND NEW.removed_at IS DISTINCT FROM OLD.removed_at)
       OR (OLD.removed_by_id IS NOT NULL AND NEW.removed_by_id IS DISTINCT FROM OLD.removed_by_id)
       OR (OLD.expired_at IS NOT NULL AND NEW.expired_at IS DISTINCT FROM OLD.expired_at)
       OR (OLD.expire_reason IS NOT NULL AND NEW.expire_reason IS DISTINCT FROM OLD.expire_reason)
    THEN
        RAISE EXCEPTION 'a slot''s stamped times and reasons never change' USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$
"""

TEAM_CONSISTENCY = """
CREATE FUNCTION registrations_check_team() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    leaders integer;
    good integer;
    payer bigint;
BEGIN
    SELECT count(*) INTO leaders FROM registrations_teammembership WHERE team_id = NEW.id AND role = 'LEADER';
    SELECT count(*) INTO good
      FROM registrations_teammembership m
      JOIN registrations_registration r ON r.id = m.registration_id
      JOIN registrations_orderlineitem li ON li.registration_id = r.id
     WHERE m.team_id = NEW.id AND m.role = 'LEADER' AND m.account_id = NEW.leader_id
       AND r.team_id = NEW.id AND r.participant_id = NEW.leader_id AND r.capacity_reservation_id IS NOT NULL
       AND li.team_id = NEW.id AND li.participation_mode = 'TEAM';
    SELECT payer_id INTO payer FROM registrations_registrationorder WHERE id = NEW.order_id;
    IF leaders <> 1 OR good <> 1 OR payer IS DISTINCT FROM NEW.leader_id THEN
        RAISE EXCEPTION 'team % must have its leader slot, registration, reservation and line item', NEW.ref
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NULL;
END;
$$
"""

MEMBER_ROW_CONSISTENCY = """
CREATE FUNCTION registrations_check_member_row() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM registrations_teammembership m
         WHERE m.registration_id = NEW.id AND m.team_id = NEW.team_id AND m.role = 'MEMBER'
           AND m.account_id = NEW.participant_id AND m.state IN ('ACCEPTED', 'REMOVED', 'EXPIRED'))
    THEN
        RAISE EXCEPTION 'a team member''s registration % must have its accepted slot', NEW.ref
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NULL;
END;
$$
"""

TRIGGERS = [
    GUARD_0007,
    TEAM_GUARD,
    MEMBERSHIP_GUARD,
    TEAM_CONSISTENCY,
    MEMBER_ROW_CONSISTENCY,
    f"CREATE TRIGGER registrations_team_guard BEFORE UPDATE OR DELETE ON {TEAM} "
    "FOR EACH ROW EXECUTE FUNCTION registrations_team_guard()",
    f"CREATE TRIGGER registrations_membership_guard BEFORE UPDATE OR DELETE ON {MEMBER} "
    "FOR EACH ROW EXECUTE FUNCTION registrations_membership_guard()",
    f"CREATE TRIGGER registrations_team_no_truncate BEFORE TRUNCATE ON {TEAM} "
    "FOR EACH STATEMENT EXECUTE FUNCTION registrations_refuse_change()",
    f"CREATE TRIGGER registrations_teammembership_no_truncate BEFORE TRUNCATE ON {MEMBER} "
    "FOR EACH STATEMENT EXECUTE FUNCTION registrations_refuse_change()",
    f"CREATE CONSTRAINT TRIGGER registrations_team_consistency AFTER INSERT ON {TEAM} "
    "DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION registrations_check_team()",
    f"CREATE CONSTRAINT TRIGGER registrations_member_row_consistency AFTER INSERT ON {REGISTRATION} "
    "DEFERRABLE INITIALLY DEFERRED FOR EACH ROW "
    "WHEN (NEW.team_id IS NOT NULL AND NEW.capacity_reservation_id IS NULL) "
    "EXECUTE FUNCTION registrations_check_member_row()",
]
DROP_TRIGGERS = [
    f"DROP TRIGGER registrations_member_row_consistency ON {REGISTRATION}",
    f"DROP TRIGGER registrations_team_consistency ON {TEAM}",
    f"DROP TRIGGER registrations_teammembership_no_truncate ON {MEMBER}",
    f"DROP TRIGGER registrations_team_no_truncate ON {TEAM}",
    f"DROP TRIGGER registrations_membership_guard ON {MEMBER}",
    f"DROP TRIGGER registrations_team_guard ON {TEAM}",
    "DROP FUNCTION registrations_check_member_row()",
    "DROP FUNCTION registrations_check_team()",
    "DROP FUNCTION registrations_membership_guard()",
    "DROP FUNCTION registrations_team_guard()",
    GUARD_0006,
]

# 4.6b's B-1 rows (a paid solo registration that waits for an ACTIVE account) carry their reason from now on.
BACKFILL = [
    f"UPDATE {REGISTRATION} SET held_reason = 'ACCOUNT_NOT_ACTIVE' "
    "WHERE state = 'PENDING_TEAM_CONFIRMATION' AND held_reason IS NULL AND team_id IS NULL"
]


def _body(sql_text: str) -> str:
    """The function body between the `$$` delimiters, whitespace-normalised."""
    return " ".join(sql_text.split("$$")[1].split())


def _installed_body(schema_editor) -> str | None:
    with schema_editor.connection.cursor() as cursor:
        cursor.execute("SELECT prosrc FROM pg_proc WHERE proname = 'registrations_registration_guard'")
        row = cursor.fetchone()
    return None if row is None else " ".join(row[0].split())


def refuse_unless_predecessor(apps, schema_editor):
    """Never overwrite a guard text this migration did not expect: refuse unless the installed body is exactly
    `0006_checked_in`'s (4.6d1's `0009` is re-parented on top of this migration, so nothing else is possible)."""
    if schema_editor.connection.vendor == "postgresql" and _installed_body(schema_editor) != _body(GUARD_0006):
        raise RuntimeError(
            "Refusing registrations.0007: registrations_registration_guard is not the text 0006 installed; "
            "re-base this migration's edges onto the text in force."
        )


def refuse_unless_successor(apps, schema_editor):
    """The reverse restores 0006's text only over this migration's own text."""
    if schema_editor.connection.vendor == "postgresql" and _installed_body(schema_editor) != _body(GUARD_0007):
        raise RuntimeError(
            "Refusing to unapply registrations.0007: the guard function was changed after it; "
            "re-base before reversing."
        )


# The void vocabulary is DATA read from the installed constraint (a later slice may have widened it): this
# migration adds MEMBER_REMOVED to what is in force, and its reverse takes only that value out. A token it does
# not know makes it refuse.
VOID_UNIVERSE = frozenset({"ORDER_EXPIRED", "ORDER_FAILED", "ROSTER_LOCK", "MEMBER_REMOVED", "EVENT_ENDED"})


def _void_values(cursor) -> list[str]:
    import re

    cursor.execute(
        "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'registrations_registration_void_shape'"
    )
    found = set(re.findall(r"'([A-Z][A-Z_]+)'", cursor.fetchone()[0])) - {"VOID"}
    if found - VOID_UNIVERSE:
        raise RuntimeError(f"registrations.0007: an unknown void reason in force: {sorted(found - VOID_UNIVERSE)}")
    return sorted(found)


def _set_void_values(schema_editor, values: list[str]) -> None:
    listed = ", ".join(f"'{value}'" for value in values)
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(f"ALTER TABLE {REGISTRATION} DROP CONSTRAINT registrations_registration_void_shape")
        cursor.execute(
            f"ALTER TABLE {REGISTRATION} ADD CONSTRAINT registrations_registration_void_shape CHECK ("
            "(state = 'VOID' AND voided_at IS NOT NULL AND void_reason IS NOT NULL "
            f"AND void_reason IN ({listed})) "
            "OR (state <> 'VOID' AND voided_at IS NULL AND void_reason IS NULL))"
        )


def widen_void_shape(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    with schema_editor.connection.cursor() as cursor:
        values = _void_values(cursor)
    _set_void_values(schema_editor, sorted({*values, "MEMBER_REMOVED"}))


def narrow_void_shape(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    with schema_editor.connection.cursor() as cursor:
        values = _void_values(cursor)
    _set_void_values(schema_editor, sorted(set(values) - {"MEMBER_REMOVED"}))


def refuse_reverse_while_rows_exist(apps, schema_editor):
    """TD-42: never unapply while any team data exists. The tables are locked first."""
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute(f"LOCK TABLE {TEAM}, {MEMBER}, {REGISTRATION}, {LINE_ITEM} IN SHARE MODE")
        for label, query in (
            ("a team", f"SELECT EXISTS (SELECT 1 FROM {TEAM})"),
            ("a team slot", f"SELECT EXISTS (SELECT 1 FROM {MEMBER})"),
            ("a team registration", f"SELECT EXISTS (SELECT 1 FROM {REGISTRATION} WHERE team_id IS NOT NULL)"),
            ("a team line item", f"SELECT EXISTS (SELECT 1 FROM {LINE_ITEM} WHERE team_id IS NOT NULL)"),
            (
                "a MEMBER_REMOVED void",
                f"SELECT EXISTS (SELECT 1 FROM {REGISTRATION} WHERE void_reason = 'MEMBER_REMOVED')",
            ),
        ):
            cursor.execute(query)
            if cursor.fetchone()[0]:
                raise RuntimeError(f"Refusing to unapply registrations.0007: {label} exists (TD-42).")


class Migration(migrations.Migration):


    dependencies = [
        ('events', '0003_option_owner_key'),
        ('registrations', '0006_checked_in'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='TeamMembership',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('ref', models.CharField(max_length=11)),
                ('role', models.CharField(max_length=6)),
                ('state', models.CharField(max_length=8)),
                ('held_sap_id', models.CharField(max_length=12, null=True)),
                ('invited_at', models.DateTimeField()),
                ('responded_at', models.DateTimeField(null=True)),
                ('bound_at', models.DateTimeField(null=True)),
                ('removed_at', models.DateTimeField(null=True)),
                ('expired_at', models.DateTimeField(null=True)),
                ('expire_reason', models.CharField(max_length=16, null=True)),
            ],
        ),
        migrations.AddField(
            model_name='registration',
            name='held_reason',
            field=models.CharField(max_length=24, null=True),
        ),
        migrations.AddField(
            model_name='registration',
            name='held_at',
            field=models.DateTimeField(null=True),
        ),
        migrations.CreateModel(
            name='Team',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('ref', models.CharField(max_length=11)),
                ('name', models.CharField(max_length=60)),
                ('participant_type', models.CharField(max_length=8)),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('event', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='events.registerableevent')),
                ('leader', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('order', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='registrations.registrationorder')),
            ],
        ),
        migrations.AddField(
            model_name='orderlineitem',
            name='team',
            field=models.ForeignKey(db_index=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='registrations.team'),
        ),
        migrations.AddField(
            model_name='registration',
            name='team',
            field=models.ForeignKey(db_index=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='registrations.team'),
        ),
        migrations.AddConstraint(
            model_name='registration',
            constraint=models.UniqueConstraint(fields=('id', 'participant', 'event', 'order'), name='registrations_registration_member_key'),
        ),
        migrations.AddField(
            model_name='teammembership',
            name='account',
            field=models.ForeignKey(db_index=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name='teammembership',
            name='event',
            field=models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='events.registerableevent'),
        ),
        migrations.AddField(
            model_name='teammembership',
            name='invited_by',
            field=models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name='teammembership',
            name='order',
            field=models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='registrations.registrationorder'),
        ),
        migrations.AddField(
            model_name='teammembership',
            name='registration',
            field=models.ForeignKey(db_index=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='registrations.registration'),
        ),
        migrations.AddField(
            model_name='teammembership',
            name='removed_by',
            field=models.ForeignKey(db_index=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name='teammembership',
            name='team',
            field=models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='registrations.team'),
        ),
        migrations.AddIndex(
            model_name='team',
            index=models.Index(fields=['event', 'id'], name='registrations_team_event_idx'),
        ),
        migrations.AddConstraint(
            model_name='team',
            constraint=models.UniqueConstraint(fields=('ref',), name='registrations_team_ref_key'),
        ),
        migrations.AddConstraint(
            model_name='team',
            constraint=models.UniqueConstraint(fields=('order', 'event'), name='registrations_team_order_event_key'),
        ),
        migrations.AddConstraint(
            model_name='team',
            constraint=models.UniqueConstraint(fields=('id', 'event', 'order'), name='registrations_team_owner_key'),
        ),
        migrations.AddIndex(
            model_name='teammembership',
            index=models.Index(condition=models.Q(('account__isnull', False)), fields=['account', 'invited_at', 'id'], name='registrations_member_acct_idx'),
        ),
        migrations.AddIndex(
            model_name='teammembership',
            index=models.Index(condition=models.Q(('held_sap_id__isnull', False)), fields=['held_sap_id'], name='registrations_member_held_idx'),
        ),
        migrations.AddIndex(
            model_name='teammembership',
            index=models.Index(fields=['team', 'id'], name='registrations_member_team_idx'),
        ),
        migrations.AddConstraint(
            model_name='teammembership',
            constraint=models.UniqueConstraint(fields=('ref',), name='registrations_membership_ref_key'),
        ),
        migrations.AddConstraint(
            model_name='teammembership',
            constraint=models.UniqueConstraint(condition=models.Q(('state', 'ACCEPTED')), fields=('account', 'event'), name='registrations_membership_one_per_event'),
        ),
        migrations.AddConstraint(
            model_name='teammembership',
            constraint=models.UniqueConstraint(condition=models.Q(('account__isnull', False), ('state__in', ['INVITED', 'ACCEPTED'])), fields=('team', 'account'), name='registrations_membership_once_per_team'),
        ),
        migrations.AddConstraint(
            model_name='teammembership',
            constraint=models.UniqueConstraint(condition=models.Q(('held_sap_id__isnull', False)), fields=('team', 'held_sap_id'), name='registrations_membership_held_once'),
        ),
        migrations.AddConstraint(
            model_name='teammembership',
            constraint=models.UniqueConstraint(condition=models.Q(('role', 'LEADER')), fields=('team',), name='registrations_membership_one_leader'),
        ),
        migrations.AddConstraint(
            model_name='teammembership',
            constraint=models.UniqueConstraint(condition=models.Q(('registration__isnull', False)), fields=('registration',), name='registrations_membership_registration_key'),
        ),

        migrations.RunSQL(sql=BACKFILL, reverse_sql=migrations.RunSQL.noop),  # before the CHECK that needs it
        migrations.RunSQL(sql=NEW_TABLE_CHECKS, reverse_sql=migrations.RunSQL.noop),  # dropped with the tables
        migrations.RunSQL(sql=ALTER_FORWARD, reverse_sql=ALTER_REVERSE),
        migrations.RunSQL(sql=REGISTRATION_INDEXES, reverse_sql=REGISTRATION_INDEXES_REVERSE),
        migrations.RunPython(widen_void_shape, narrow_void_shape),
        migrations.RunPython(refuse_unless_predecessor, migrations.RunPython.noop),
        migrations.RunSQL(sql=TRIGGERS, reverse_sql=DROP_TRIGGERS),
        migrations.RunPython(migrations.RunPython.noop, refuse_unless_successor),
        # Last, so it runs first in reverse (TD-42): no team data may exist when this is unapplied.
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_rows_exist),
    ]
