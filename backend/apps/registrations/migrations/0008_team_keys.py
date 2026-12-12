# 4.6c1 (plan section 4; TD-41 (a)): the composite foreign keys of teams, all `NOT DEFERRABLE` and `MATCH SIMPLE`
# (a NULL column - a solo registration, an invited slot, a held key - switches the key off). None is deferred
# behind a parametrised default.
#
# * a registration or a line item that names a team belongs to the team's own event and order;
# * a slot belongs to the team's event and order;
# * a slot's registration is that person's, in that event and order (`registrations_registration_member_key`,
#   made by 0004, is the target).
#
# What the database does not prove (each is checked by `registrations_verify`, with a planted-row test): that a
# team's live slots fit the event's current `max_team_size`, and that no INVITED held key belongs to an ACTIVE
# account. The reverse drops the constraints in the opposite order.
#
# NUMBERING: 0008, after 0007_teams.

from django.db import migrations

FORWARD = [
    "ALTER TABLE registrations_registration "
    "ADD CONSTRAINT registrations_registration_team_fk FOREIGN KEY (team_id, event_id, order_id) "
    "REFERENCES registrations_team (id, event_id, order_id)",
    "ALTER TABLE registrations_orderlineitem "
    "ADD CONSTRAINT registrations_lineitem_team_fk FOREIGN KEY (team_id, event_id, order_id) "
    "REFERENCES registrations_team (id, event_id, order_id)",
    "ALTER TABLE registrations_teammembership "
    "ADD CONSTRAINT registrations_membership_team_fk FOREIGN KEY (team_id, event_id, order_id) "
    "REFERENCES registrations_team (id, event_id, order_id), "
    "ADD CONSTRAINT registrations_membership_registration_fk "
    "FOREIGN KEY (registration_id, account_id, event_id, order_id) "
    "REFERENCES registrations_registration (id, participant_id, event_id, order_id)",
]
REVERSE = [
    "ALTER TABLE registrations_teammembership DROP CONSTRAINT registrations_membership_registration_fk, "
    "DROP CONSTRAINT registrations_membership_team_fk",
    "ALTER TABLE registrations_orderlineitem DROP CONSTRAINT registrations_lineitem_team_fk",
    "ALTER TABLE registrations_registration DROP CONSTRAINT registrations_registration_team_fk",
]


def refuse_reverse_while_teams_exist(apps, schema_editor):
    """TD-42: dropping these keys while teams exist would let a later re-apply accept rows that no longer match
    their team, so the reverse refuses; the tables are locked first."""
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE registrations_team, registrations_teammembership IN SHARE MODE")
        cursor.execute(
            "SELECT EXISTS (SELECT 1 FROM registrations_team) OR EXISTS (SELECT 1 FROM registrations_teammembership)"
        )
        if cursor.fetchone()[0]:
            raise RuntimeError("Refusing to unapply registrations.0008: team rows exist (TD-42).")


class Migration(migrations.Migration):

    dependencies = [
        ("registrations", "0007_teams"),
    ]

    operations = [
        migrations.RunSQL(sql=FORWARD, reverse_sql=REVERSE),
        # Last, so it runs first in reverse (TD-42).
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_teams_exist),
    ]
