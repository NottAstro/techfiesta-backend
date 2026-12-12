# 4.14a1 (plan A.12, FR-ANL-8; review L3): the per-actor activity index, built CONCURRENTLY so that audited writes
# never wait behind the build (an ordinary CREATE INDEX blocks every INSERT into the audit table for its whole
# duration). A concurrent build cannot run inside a transaction, hence `atomic = False`. Adds an index only: the
# append-only triggers guard DML and the privileges are untouched. Partial, so the many SYSTEM and ANONYMOUS rows
# are not indexed. The reverse drops it concurrently. Numbered 0005 here; renumber at integration if another audit
# migration lands first.

from django.conf import settings
from django.contrib.postgres.operations import AddIndexConcurrently
from django.db import migrations, models


class Migration(migrations.Migration):
    atomic = False

    dependencies = [
        ('audit', '0004_event_ref_index'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        AddIndexConcurrently(
            model_name='auditlog',
            index=models.Index(condition=models.Q(('actor__isnull', False)), fields=['actor', 'created_at'], name='audit_actor_created_idx'),
        ),
    ]
