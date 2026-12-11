# 4.6a1 (plan section 4; TD-41 (a)): the composite foreign keys, all `NOT DEFERRABLE` and `MATCH SIMPLE` (a NULL
# column, a member row or no option, switches the key off). None is deferred behind a parametrised default.
#
# * a line item's registration belongs to the same order and event;
# * line item and registration carry the event's config snapshot (4.3 section 3.11 form, FR-CFG-14, 15);
# * a registration's reservation belongs to the same order and event;
# * a registration's option belongs to the same event (`events.0003` adds the target key);
# * every place of an order lapses at one instant ("released at once", FR-REG-13): the reservation's
#   `expires_at` is the order's `reservation_expires_at`.
#
# What the database does not prove: that a line item's registration belongs to the payer, and that `fee_amount`
# equals the fee in its config snapshot. `registrations_verify` checks both (plan 7.3), each with a planted-row
# test. Reverse drops the constraints in the opposite order.

from django.db import migrations

FORWARD = [
    "ALTER TABLE registrations_registration "
    "ADD CONSTRAINT registrations_registration_reservation_fk FOREIGN KEY (capacity_reservation_id, order_id, event_id) "
    "REFERENCES registrations_capacityreservation (id, order_id, event_id), "
    "ADD CONSTRAINT registrations_registration_option_fk FOREIGN KEY (option_id, event_id) "
    "REFERENCES events_eventoption (id, event_id), "
    "ADD CONSTRAINT registrations_registration_config_fk FOREIGN KEY (event_id, event_config_version) "
    "REFERENCES events_eventconfigversion (event_id, version)",
    "ALTER TABLE registrations_orderlineitem "
    "ADD CONSTRAINT registrations_lineitem_registration_fk FOREIGN KEY (registration_id, order_id, event_id) "
    "REFERENCES registrations_registration (id, order_id, event_id), "
    "ADD CONSTRAINT registrations_lineitem_config_fk FOREIGN KEY (event_id, event_config_version) "
    "REFERENCES events_eventconfigversion (event_id, version)",
    "ALTER TABLE registrations_capacityreservation "
    "ADD CONSTRAINT registrations_reservation_expiry_fk FOREIGN KEY (order_id, expires_at) "
    "REFERENCES registrations_registrationorder (id, reservation_expires_at)",
]
REVERSE = [
    "ALTER TABLE registrations_capacityreservation DROP CONSTRAINT registrations_reservation_expiry_fk",
    "ALTER TABLE registrations_orderlineitem DROP CONSTRAINT registrations_lineitem_config_fk, "
    "DROP CONSTRAINT registrations_lineitem_registration_fk",
    "ALTER TABLE registrations_registration DROP CONSTRAINT registrations_registration_config_fk, "
    "DROP CONSTRAINT registrations_registration_option_fk, "
    "DROP CONSTRAINT registrations_registration_reservation_fk",
]


class Migration(migrations.Migration):

    dependencies = [
        ("registrations", "0001_initial"),
    ]

    operations = [migrations.RunSQL(sql=FORWARD, reverse_sql=REVERSE)]
