# 4.3 plan E-6, C 4.3-5: the event's own `config_version` is tied to its snapshot row by a composite foreign key,
# checked at commit (DEFERRABLE INITIALLY DEFERRED), so the service can bump the version and insert the snapshot
# in either order inside one transaction.
#
# A separate migration on purpose (deviation from the plan's single `events.0001`, recorded in the slice record):
# when a model has a parametrised database default (`EventConfigVersion.reason`, `db_default=''`), Django defers
# that model's constraints, including the unique key `events_ecv_event_version_key` this foreign key references,
# to the end of the migration that creates it. Running after 0001 guarantees the key exists.

from django.db import migrations

CURRENT_CONFIG_FK = """
ALTER TABLE events_registerableevent
  ADD CONSTRAINT events_event_current_config_fk FOREIGN KEY (id, config_version)
      REFERENCES events_eventconfigversion (event_id, version) DEFERRABLE INITIALLY DEFERRED;
"""
CURRENT_CONFIG_FK_REVERSE = "ALTER TABLE events_registerableevent DROP CONSTRAINT events_event_current_config_fk;"


class Migration(migrations.Migration):
    dependencies = [
        ("events", "0001_initial"),
    ]

    operations = [
        migrations.RunSQL(CURRENT_CONFIG_FK, CURRENT_CONFIG_FK_REVERSE),
    ]
