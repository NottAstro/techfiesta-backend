# 4.3 (E-20): the per-event audit history index. Adds an index only; triggers and privileges are untouched.
# Reverse drops the index.

from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('audit', '0003_target_index'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddIndex(
            model_name='auditlog',
            index=models.Index(condition=models.Q(('event_ref', ''), _negated=True), fields=['event_ref', 'created_at'], name='audit_event_ref_idx'),
        ),
    ]
