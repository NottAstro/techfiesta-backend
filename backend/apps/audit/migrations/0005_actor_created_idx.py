# 4.14a1 (plan A.12, FR-ANL-8): the per-actor activity index. Adds an index only: the append-only triggers
# guard DML and the privileges are untouched. Partial, so the many SYSTEM and ANONYMOUS rows are not indexed.
# Reverse drops the index. Numbered 0005 here; renumbered at integration if another audit migration lands first.

from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('audit', '0004_event_ref_index'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddIndex(
            model_name='auditlog',
            index=models.Index(condition=models.Q(('actor__isnull', False)), fields=['actor', 'created_at'], name='audit_actor_created_idx'),
        ),
    ]
