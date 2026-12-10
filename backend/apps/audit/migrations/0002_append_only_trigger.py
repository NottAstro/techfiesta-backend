"""Audit rows are append-only for every role, the migration owner included (FR-AUD-3; TB-49, approved).

The SRS-required layer is privileges: the runtime role has no UPDATE, DELETE or TRUNCATE on the table (revoked
in 0001's own transaction, and re-asserted by apps.core.db.privileges after every migrate). These triggers add
the second layer, refusing for every role:
  * UPDATE and DELETE, per row;
  * TRUNCATE, per statement (TRUNCATE fires no row triggers).
Corrections are new `audit.correction` rows.
"""

from django.db import migrations

CREATE_FUNCTION = """
CREATE FUNCTION audit_auditlog_refuse_change() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'audit records are append-only: % refused (FR-AUD-3)', TG_OP
        USING ERRCODE = 'restrict_violation';
END;
$$
"""

CREATE_ROW_TRIGGER = """
CREATE TRIGGER audit_auditlog_append_only
    BEFORE UPDATE OR DELETE ON audit_auditlog
    FOR EACH ROW EXECUTE FUNCTION audit_auditlog_refuse_change()
"""

CREATE_TRUNCATE_TRIGGER = """
CREATE TRIGGER audit_auditlog_no_truncate
    BEFORE TRUNCATE ON audit_auditlog
    FOR EACH STATEMENT EXECUTE FUNCTION audit_auditlog_refuse_change()
"""


class Migration(migrations.Migration):
    dependencies = [("audit", "0001_initial")]

    operations = [
        migrations.RunSQL(
            sql=[CREATE_FUNCTION, CREATE_ROW_TRIGGER, CREATE_TRUNCATE_TRIGGER],
            reverse_sql=[
                "DROP TRIGGER audit_auditlog_no_truncate ON audit_auditlog",
                "DROP TRIGGER audit_auditlog_append_only ON audit_auditlog",
                "DROP FUNCTION audit_auditlog_refuse_change()",
            ],
        ),
    ]
