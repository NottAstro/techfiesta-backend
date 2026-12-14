# 4.6d2 CP-1 (docs/phase-4/4.6d-ROSTER-LOCK-CP0-PLAN.md section 4; RL-11, RL-14; review H1):
# `Team.locked_at`, `Team.leader_changed_at`, partial index `registrations_team_open_idx`, updated
# `registrations_team_guard` (letting `locked_at` set once and `leader_id` move only with an advancing
# `leader_changed_at`), and two DEFERRABLE INITIALLY DEFERRED constraint triggers keeping `Team.leader_id` on a
# live LEADER or ACCEPTED slot while any registration of the team is live.

from django.db import migrations, models

TEAM = "registrations_team"
MEMBER = "registrations_teammembership"

TEAM_GUARD_0007 = """
CREATE OR REPLACE FUNCTION registrations_team_guard() RETURNS trigger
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

TEAM_GUARD_0010 = """
CREATE OR REPLACE FUNCTION registrations_team_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'teams are never deleted' USING ERRCODE = 'restrict_violation';
    END IF;
    IF ROW(NEW.id, NEW.ref, NEW.event_id, NEW.order_id, NEW.name, NEW.participant_type, NEW.created_at)
       IS DISTINCT FROM
       ROW(OLD.id, OLD.ref, OLD.event_id, OLD.order_id, OLD.name, OLD.participant_type, OLD.created_at)
    THEN
        RAISE EXCEPTION 'a team''s identity, order, event and name never change'
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.locked_at IS NOT NULL AND NEW.locked_at IS DISTINCT FROM OLD.locked_at THEN
        RAISE EXCEPTION 'a team''s roster lock timestamp is set once' USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.leader_id IS DISTINCT FROM OLD.leader_id THEN
        IF NEW.leader_changed_at IS NULL
           OR (OLD.leader_changed_at IS NOT NULL AND NEW.leader_changed_at <= OLD.leader_changed_at)
        THEN
            RAISE EXCEPTION 'a leader change must set an advancing leader_changed_at'
                USING ERRCODE = 'restrict_violation';
        END IF;
    ELSIF NEW.leader_changed_at IS DISTINCT FROM OLD.leader_changed_at THEN
        RAISE EXCEPTION 'leader_changed_at moves only with leader_id'
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$
"""

LEADER_MEMBER_FN = """
CREATE FUNCTION registrations_check_team_leader() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM registrations_teammembership m
         WHERE m.team_id = NEW.id AND m.account_id = NEW.leader_id AND m.state = 'ACCEPTED'
    ) THEN
        RAISE EXCEPTION 'team % leader % must hold a LEADER or ACCEPTED slot', NEW.ref, NEW.leader_id
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NULL;
END;
$$
"""

LEADER_KEPT_FN = """
CREATE FUNCTION registrations_check_leader_kept() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    t_leader bigint;
    t_ref text;
BEGIN
    IF OLD.state = 'ACCEPTED' AND NEW.state <> 'ACCEPTED' THEN
        SELECT t.leader_id, t.ref INTO t_leader, t_ref FROM registrations_team t WHERE t.id = NEW.team_id;
        IF t_leader IS NOT NULL AND t_leader = NEW.account_id
           AND EXISTS (
               SELECT 1 FROM registrations_registration r
                WHERE r.team_id = NEW.team_id AND r.state NOT IN ('VOID', 'CANCELLED')
           )
           AND NOT EXISTS (
               SELECT 1 FROM registrations_teammembership m
                WHERE m.team_id = NEW.team_id AND m.account_id = t_leader AND m.state = 'ACCEPTED'
           )
        THEN
            RAISE EXCEPTION 'team % leader % slot cannot leave ACCEPTED while the team is live', t_ref, t_leader
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    RETURN NULL;
END;
$$
"""

FORWARD_TRIGGERS = [
    TEAM_GUARD_0010,
    LEADER_MEMBER_FN,
    LEADER_KEPT_FN,
    f"CREATE CONSTRAINT TRIGGER registrations_team_leader_member AFTER UPDATE OF leader_id ON {TEAM} "
    "DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION registrations_check_team_leader()",
    f"CREATE CONSTRAINT TRIGGER registrations_membership_leader_kept AFTER UPDATE OF state ON {MEMBER} "
    "DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION registrations_check_leader_kept()",
]

REVERSE_TRIGGERS = [
    f"DROP TRIGGER registrations_membership_leader_kept ON {MEMBER}",
    f"DROP TRIGGER registrations_team_leader_member ON {TEAM}",
    "DROP FUNCTION registrations_check_leader_kept()",
    "DROP FUNCTION registrations_check_team_leader()",
    TEAM_GUARD_0007,
]


def refuse_reverse_while_rows_exist(apps, schema_editor):
    """TD-42: never drop locked_at / leader_changed_at while any team carries either."""
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute(f"LOCK TABLE {TEAM} IN SHARE MODE")
        cursor.execute(
            f"SELECT EXISTS (SELECT 1 FROM {TEAM} "  # noqa: S608
            "WHERE locked_at IS NOT NULL OR leader_changed_at IS NOT NULL)"
        )
        if cursor.fetchone()[0]:
            raise RuntimeError(
                "Refusing to unapply registrations.0010_roster_lock: locked or leader-transferred teams exist (TD-42)."
            )


class Migration(migrations.Migration):
    dependencies = [
        ("registrations", "0009_cancellation"),
    ]

    operations = [
        migrations.AddField(
            model_name="team",
            name="locked_at",
            field=models.DateTimeField(null=True),
        ),
        migrations.AddField(
            model_name="team",
            name="leader_changed_at",
            field=models.DateTimeField(null=True),
        ),
        migrations.AddIndex(
            model_name="team",
            index=models.Index(
                condition=models.Q(("locked_at__isnull", True)),
                fields=["event", "id"],
                name="registrations_team_open_idx",
            ),
        ),
        migrations.RunSQL(sql=FORWARD_TRIGGERS, reverse_sql=REVERSE_TRIGGERS),
        # Last, so it runs first in reverse (TD-42).
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_rows_exist),
    ]
