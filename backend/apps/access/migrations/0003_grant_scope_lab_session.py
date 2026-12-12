# 4.8a CP-1 (plan `docs/phase-4/4.8a-c-SIDEQUEST-CP0-PLAN.md` A.2; SQB-15; FR-RBAC-3c): the lab-session scope
# of a PROCTOR grant.
#
# 1. the nullable `scope_lab_session_id` column (catalogue-only, no table rewrite) and its partial index;
# 2. CHECK `access_grant_one_scope` (at most one of the two scopes) and `access_grant_session_scope_proctor`
#    (only PROCTOR may carry a lab-session scope);
# 3. the exclusion constraint `access_grant_one_live_per_scope` REBUILT with the new column in its key (the
#    0002 `RunSQL`, regenerated): drop and create run in this one transaction, so no committed state has none;
# 4. LAST: the reverse guard. Unapplying runs the operations backwards, so the guard runs first and refuses
#    while any row has `scope_lab_session_id` set: dropping the column would turn every session-scoped grant
#    into a platform-wide one.

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


DROP_EXCLUSION = "ALTER TABLE access_permissiongrant DROP CONSTRAINT access_grant_one_live_per_scope;"
_RANGE = """tstzrange(granted_at,
            CASE WHEN revoked_at IS NULL AND expires_at IS NULL THEN NULL
                 ELSE GREATEST(granted_at, LEAST(revoked_at, expires_at)) END,
            '[)') WITH &&);"""
ADD_EXCLUSION_OLD = (
    "ALTER TABLE access_permissiongrant ADD CONSTRAINT access_grant_one_live_per_scope EXCLUDE USING gist ("
    "account_id WITH =, permission WITH =, (COALESCE(scope_event_id, 0)) WITH =, " + _RANGE
)
ADD_EXCLUSION_NEW = (
    "ALTER TABLE access_permissiongrant ADD CONSTRAINT access_grant_one_live_per_scope EXCLUDE USING gist ("
    "account_id WITH =, permission WITH =, (COALESCE(scope_event_id, 0)) WITH =, "
    "(COALESCE(scope_lab_session_id, 0)) WITH =, " + _RANGE
)

GUARD = """
DO $$
BEGIN
  LOCK TABLE access_permissiongrant IN SHARE MODE;
  IF EXISTS (SELECT 1 FROM access_permissiongrant WHERE scope_lab_session_id IS NOT NULL) THEN
    RAISE EXCEPTION 'access.0003 cannot be reversed while any grant, live or revoked, is limited to a lab session: removing the column would make it platform-wide and erase which session a past grant covered.';
  END IF;
END $$;
"""


class Migration(migrations.Migration):

    dependencies = [
        ('access', '0002_grant_scope_event'),
        ('sidequest', '0001_initial'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='permissiongrant',
            name='scope_lab_session',
            field=models.ForeignKey(blank=True, db_column='scope_lab_session_id', db_index=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='sidequest.labsession'),
        ),
        migrations.AddIndex(
            model_name='permissiongrant',
            index=models.Index(condition=models.Q(('scope_lab_session__isnull', False)), fields=['scope_lab_session'], name='access_grant_scope_session_idx'),
        ),
        migrations.AddConstraint(
            model_name='permissiongrant',
            constraint=models.CheckConstraint(condition=models.Q(('scope_event__isnull', True), ('scope_lab_session__isnull', True), _connector='OR'), name='access_grant_one_scope'),
        ),
        migrations.AddConstraint(
            model_name='permissiongrant',
            constraint=models.CheckConstraint(condition=models.Q(('scope_lab_session__isnull', True), ('permission', 'PROCTOR'), _connector='OR'), name='access_grant_session_scope_proctor'),
        ),
        migrations.RunSQL(
            sql=[DROP_EXCLUSION, ADD_EXCLUSION_NEW], reverse_sql=[DROP_EXCLUSION, ADD_EXCLUSION_OLD]
        ),
        # LAST (SQB-15): nothing on the way forward, the refusal on the way back.
        migrations.RunSQL(sql=migrations.RunSQL.noop, reverse_sql=GUARD),
    ]
