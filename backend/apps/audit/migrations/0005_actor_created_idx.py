# 4.14a1 (plan A.12, FR-ANL-8; review L3): the per-actor activity index, built CONCURRENTLY so that audited writes
# never wait behind the build (an ordinary CREATE INDEX blocks every INSERT into the audit table for its whole
# duration). A concurrent build cannot run inside a transaction, hence `atomic = False`. Adds an index only: the
# append-only triggers guard DML and the privileges are untouched. Partial, so the many SYSTEM and ANONYMOUS rows
# are not indexed. The reverse drops it concurrently. Numbered 0005 here; renumber at integration if another audit
# migration lands first.

from django.conf import settings
from django.contrib.postgres.operations import AddIndexConcurrently
from django.db import migrations, models


class AddIndexConcurrentlyWhenPossible(AddIndexConcurrently):
    """Concurrent in production (`atomic = False`, no open transaction). A test that migrates inside its own
    transaction cannot run CREATE INDEX CONCURRENTLY, so there, and only there, the same index is built plainly."""

    def database_forwards(self, app_label, schema_editor, from_state, to_state):
        model = to_state.apps.get_model(app_label, self.model_name)
        if self.allow_migrate_model(schema_editor.connection.alias, model):
            schema_editor.add_index(model, self.index, concurrently=not schema_editor.connection.in_atomic_block)

    def database_backwards(self, app_label, schema_editor, from_state, to_state):
        model = from_state.apps.get_model(app_label, self.model_name)
        if self.allow_migrate_model(schema_editor.connection.alias, model):
            schema_editor.remove_index(model, self.index, concurrently=not schema_editor.connection.in_atomic_block)


class Migration(migrations.Migration):
    atomic = False

    dependencies = [
        ('audit', '0004_event_ref_index'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        AddIndexConcurrentlyWhenPossible(
            model_name='auditlog',
            index=models.Index(condition=models.Q(('actor__isnull', False)), fields=['actor', 'created_at'], name='audit_actor_created_idx'),
        ),
    ]
