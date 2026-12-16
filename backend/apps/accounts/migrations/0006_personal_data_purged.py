# 4.15b CP-1 (NFR-PRIV-3; plan PG-25, section 7.1): the purge marker, the purged-row shape CHECK, the set-once and
# freeze trigger and the partial index. Additive: no existing row changes. The column name is read by
# reconciliation_purge_begun(). The reverse refuses while any account has been purged (TD-42): the data cannot
# come back and the marker is the only record that it is gone.

from django.db import migrations, models

GUARD = """
CREATE FUNCTION accounts_account_purged_guard() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    IF OLD.personal_data_purged_at IS NULL THEN
        RETURN NEW;
    END IF;
    IF NEW.personal_data_purged_at IS DISTINCT FROM OLD.personal_data_purged_at THEN
        RAISE EXCEPTION 'personal_data_purged_at is set once' USING ERRCODE = 'restrict_violation';
    END IF;
    IF ROW(NEW.full_name, NEW.email, NEW.sap_id, NEW.mobile, NEW.institution_name, NEW.city, NEW.programme,
           NEW.year_of_study, NEW.campus_id, NEW.campus_other, NEW.id_document_ref, NEW.approval_reason,
           NEW.password)
       IS DISTINCT FROM
       ROW(OLD.full_name, OLD.email, OLD.sap_id, OLD.mobile, OLD.institution_name, OLD.city, OLD.programme,
           OLD.year_of_study, OLD.campus_id, OLD.campus_other, OLD.id_document_ref, OLD.approval_reason,
           OLD.password) THEN
        RAISE EXCEPTION 'a purged account keeps its cleared columns' USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$
"""
TRIGGER = """
CREATE TRIGGER accounts_account_purged_guard BEFORE UPDATE ON accounts_account
    FOR EACH ROW EXECUTE FUNCTION accounts_account_purged_guard()
"""
TRIGGER_REVERSE = [
    "DROP TRIGGER accounts_account_purged_guard ON accounts_account",
    "DROP FUNCTION accounts_account_purged_guard()",
]


def refuse_reverse_once_purged(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE accounts_account IN SHARE MODE")
        cursor.execute("SELECT EXISTS (SELECT 1 FROM accounts_account WHERE personal_data_purged_at IS NOT NULL)")
        if cursor.fetchone()[0]:
            raise RuntimeError("Refusing to unapply accounts.0006: an account has been purged.")


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0005_account_campus_other'),
    ]

    operations = [
        migrations.AddField(
            model_name='account',
            name='personal_data_purged_at',
            field=models.DateTimeField(blank=True, editable=False, null=True),
        ),
        migrations.AddIndex(
            model_name='account',
            index=models.Index(condition=models.Q(('personal_data_purged_at__isnull', True), ('role', 'PARTICIPANT')), fields=['id'], name='accounts_unpurged_part_idx'),
        ),
        migrations.AddConstraint(
            model_name='account',
            constraint=models.CheckConstraint(condition=models.Q(('personal_data_purged_at__isnull', True), models.Q(('approval_reason', ''), ('campus__isnull', True), ('campus_other', ''), ('city', ''), ('email__regex', '^purged-[0-9]+@purged\\.invalid$'), ('full_name', ''), ('id_document_ref', ''), ('institution_name', ''), ('mobile', ''), ('password__startswith', '!'), ('programme', ''), ('sap_id__isnull', True), ('year_of_study', '')), _connector='OR'), name='accounts_account_purged_shape'),
        ),
        migrations.RunSQL([GUARD, TRIGGER], reverse_sql=TRIGGER_REVERSE),
        # LAST, so it runs first in reverse (TD-42).
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_once_purged),
    ]
