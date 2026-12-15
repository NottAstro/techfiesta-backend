# 4.6f CP-5 (handover H-4, docs/phase-4/4.6f-RESULTS-CP0-PLAN.md section 4; FR-REG-38, FR-REG-41):
# team placements on ResultPlacement.
#
# * Adds `team` (FK to `registrations.Team`, nullable) and `UNIQUE (result, team)`.
# * Widens `results_placement_one_entrant` to require either (registration + participant, team NULL) or
#   (team set, registration and participant NULL).
# * Adds trigger `results_placement_entrant_guard` (pinned `search_path`) proving a team placement's
#   team belongs to the placement's event and matches the parent EventResult's `participation_mode`.
# * TD-42 reverse guard (runs first in reverse) locks `results_resultplacement` and refuses while any row
#   with `team_id IS NOT NULL` exists.

import django.db.models.deletion
from django.db import migrations, models

PLACEMENT = "results_resultplacement"

ONE_ENTRANT_OLD = "registration_id IS NOT NULL AND participant_id IS NOT NULL"
ONE_ENTRANT_NEW = (
    "(team_id IS NULL AND registration_id IS NOT NULL AND participant_id IS NOT NULL) "
    "OR (team_id IS NOT NULL AND registration_id IS NULL AND participant_id IS NULL)"
)

FORWARD_SQL = [
    f"ALTER TABLE {PLACEMENT} DROP CONSTRAINT results_placement_one_entrant, "
    f"ADD CONSTRAINT results_placement_one_entrant CHECK ({ONE_ENTRANT_NEW})",
    """
    CREATE FUNCTION results_guard_placement_entrant() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
    DECLARE
        mode text;
    BEGIN
        SELECT r.participation_mode INTO mode FROM results_eventresult r WHERE r.id = NEW.result_id;
        IF mode = 'TEAM' AND NEW.team_id IS NULL THEN
            RAISE EXCEPTION 'a TEAM result placement must name a team'
                USING ERRCODE = 'check_violation';
        END IF;
        IF mode = 'SOLO' AND NEW.registration_id IS NULL THEN
            RAISE EXCEPTION 'a SOLO result placement must name a registration'
                USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.team_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM registrations_team t WHERE t.id = NEW.team_id AND t.event_id = NEW.event_id
        ) THEN
            RAISE EXCEPTION 'a placement team must belong to the placement event'
                USING ERRCODE = 'foreign_key_violation';
        END IF;
        RETURN NEW;
    END;
    $$
    """,
    f"CREATE TRIGGER results_placement_entrant_guard BEFORE INSERT OR UPDATE ON {PLACEMENT} "
    "FOR EACH ROW EXECUTE FUNCTION results_guard_placement_entrant()",
]

REVERSE_SQL = [
    f"DROP TRIGGER results_placement_entrant_guard ON {PLACEMENT}",
    "DROP FUNCTION results_guard_placement_entrant()",
    f"ALTER TABLE {PLACEMENT} DROP CONSTRAINT results_placement_one_entrant, "
    f"ADD CONSTRAINT results_placement_one_entrant CHECK ({ONE_ENTRANT_OLD})",
]


def refuse_reverse_while_team_placements_exist(apps, schema_editor):
    """TD-42: dropping `team_id` while team placements exist would lose winning team records."""
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute(f"LOCK TABLE {PLACEMENT} IN SHARE MODE")
        cursor.execute(f"SELECT EXISTS (SELECT 1 FROM {PLACEMENT} WHERE team_id IS NOT NULL)")
        if cursor.fetchone()[0]:
            raise RuntimeError("Refusing to unapply results.0002: team placements exist (TD-42).")


class Migration(migrations.Migration):

    atomic = True

    dependencies = [
        ("registrations", "0007_teams"),
        ("results", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="resultplacement",
            name="team",
            field=models.ForeignKey(
                db_index=False,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to="registrations.team",
            ),
        ),
        migrations.AddConstraint(
            model_name="resultplacement",
            constraint=models.UniqueConstraint(fields=("result", "team"), name="results_placement_team_key"),
        ),
        migrations.RunSQL(sql=FORWARD_SQL, reverse_sql=REVERSE_SQL),
        # Last, so it runs first on reverse (TD-42).
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_team_placements_exist),
    ]
