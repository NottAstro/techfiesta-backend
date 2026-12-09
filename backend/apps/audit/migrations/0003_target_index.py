# 4.1 S-5: per-target audit history index. Adds an index only; triggers and privileges are untouched.
# Reverse drops the index. (Phase 7: a large production table would need CREATE INDEX CONCURRENTLY.)

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('audit', '0002_append_only_trigger'),
    ]

    operations = [
        migrations.AddIndex(
            model_name='auditlog',
            index=models.Index(condition=models.Q(('target_type', ''), _negated=True), fields=['target_type', 'target_id', 'created_at'], name='audit_target_idx'),
        ),
    ]
