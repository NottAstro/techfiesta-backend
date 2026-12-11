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
# NUMBERING: written as 0005 on `wip/4.6c1-teams`; the coordinator renumbers with 0004.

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


class Migration(migrations.Migration):

    dependencies = [
        ("registrations", "0004_teams"),
    ]

    operations = [migrations.RunSQL(sql=FORWARD, reverse_sql=REVERSE)]
