# 4.3 CP-6 (plan sections 3.9 and 4; E-19, E-30; C 4.3-2, C 4.3-6, H H-2, H H-3): the scope of a grant.
#
# 1. the btree_gist extension (the owner role installs it; CP-1 checks the privilege);
# 2. the nullable `scope_event_id` column (catalogue-only, no table rewrite) and its partial index;
# 3. the exclusion constraint `access_grant_one_live_per_scope`, by RunSQL (Django cannot declare the range
#    expression): one live grant per (account, permission, scope), "no scope" compared as 0;
# 4. LAST: the reverse guard. Unapplying runs the operations backwards, so the guard runs first and refuses
#    while any row has `scope_event_id` set: dropping the column would turn every scoped grant into a
#    platform-wide one and erase which event a revoked or expired grant covered.
# The selector split (access.selectors.listed_grants / has_permission with a required context) lands in the
# same change set, so no build ever has the column without the filter.

import django.db.models.deletion
from django.db import migrations, models

CREATE_EXTENSION = "CREATE EXTENSION IF NOT EXISTS btree_gist;"
DROP_EXTENSION = "DROP EXTENSION IF EXISTS btree_gist;"

ADD_EXCLUSION = """
ALTER TABLE access_permissiongrant ADD CONSTRAINT access_grant_one_live_per_scope EXCLUDE USING gist (
  account_id WITH =,
  permission WITH =,
  (COALESCE(scope_event_id, 0)) WITH =,
  tstzrange(granted_at,
            CASE WHEN revoked_at IS NULL AND expires_at IS NULL THEN NULL
                 ELSE GREATEST(granted_at, LEAST(revoked_at, expires_at)) END,
            '[)') WITH &&);
"""
DROP_EXCLUSION = "ALTER TABLE access_permissiongrant DROP CONSTRAINT access_grant_one_live_per_scope;"

GUARD = """
DO $$
BEGIN
  -- 4.3 security review L-3: SHARE blocks every concurrent insert, update and delete until this migration's
  -- transaction ends, so no scoped grant can commit between this check and DROP COLUMN.
  LOCK TABLE access_permissiongrant IN SHARE MODE;
  IF EXISTS (SELECT 1 FROM access_permissiongrant WHERE scope_event_id IS NOT NULL) THEN
    RAISE EXCEPTION 'access.0002 cannot be reversed while scoped grants exist: dropping scope_event_id would make them platform-wide. Revoke them first.';
  END IF;
END $$;
"""


class Migration(migrations.Migration):

    atomic = True

    dependencies = [
        ("access", "0001_initial"),
        ("events", "0001_initial"),
    ]

    operations = [
        migrations.RunSQL(sql=CREATE_EXTENSION, reverse_sql=DROP_EXTENSION),
        migrations.AddField(
            model_name="permissiongrant",
            name="scope_event",
            field=models.ForeignKey(
                blank=True,
                db_column="scope_event_id",
                db_index=False,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to="events.registerableevent",
            ),
        ),
        migrations.AddIndex(
            model_name="permissiongrant",
            index=models.Index(
                condition=models.Q(("scope_event__isnull", False)),
                fields=["scope_event"],
                name="access_grant_scope_event_idx",
            ),
        ),
        migrations.RunSQL(sql=ADD_EXCLUSION, reverse_sql=DROP_EXCLUSION),
        # LAST (C 4.3-2 / H H-3): nothing on the way forward, the refusal on the way back.
        migrations.RunSQL(sql=migrations.RunSQL.noop, reverse_sql=GUARD),
    ]
