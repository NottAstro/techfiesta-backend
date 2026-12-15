# 4.11a2 (docs/phase-4/SMALL-SLICES-4.6b2-4.7b2-4.11a2-4.12b2-CP0-PLAN.md §C.2; FR-TOP-15):
# add `gateway_reason` and `evidence_ref` to `ledger_reversalrequest` with `ledger_revreq_gateway_shape`,
# replace `ledger_request_guard` so INSERT enforces that both columns are present if and only if the target
# entry's type is `TOPUP_CREDIT` (both remain immutable afterwards), and refuse reverse while any row has
# `gateway_reason` or `evidence_ref` set (TD-42).

from django.db import migrations, models

STATE_COLUMNS = "'{state,decided_by_id,decided_at,decision_reason,applied_entry_id}'::text[]"

CREATE_REQUEST_GUARD_0009 = """
CREATE OR REPLACE FUNCTION ledger_request_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    target_type text;
BEGIN
    IF TG_OP IN ('DELETE', 'TRUNCATE') THEN
        RAISE EXCEPTION 'ledger requests are never deleted or truncated (FR-LDG-16): % refused', TG_OP
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF TG_OP = 'INSERT' THEN
        SELECT type INTO target_type FROM ledger_ledgerentry WHERE id = NEW.target_entry_id;
        IF target_type = 'TOPUP_CREDIT' AND (NEW.gateway_reason IS NULL OR NEW.evidence_ref IS NULL) THEN
            RAISE EXCEPTION 'a top-up reversal request requires gateway_reason and evidence_ref (FR-TOP-15)'
                USING ERRCODE = 'restrict_violation';
        END IF;
        IF target_type IS NOT NULL AND target_type <> 'TOPUP_CREDIT'
           AND (NEW.gateway_reason IS NOT NULL OR NEW.evidence_ref IS NOT NULL)
        THEN
            RAISE EXCEPTION 'only a top-up reversal request carries gateway_reason or evidence_ref (FR-TOP-15)'
                USING ERRCODE = 'restrict_violation';
        END IF;
        RETURN NEW;
    END IF;
    -- A request changes once: from PENDING_APPROVAL to another state, and only the decision columns move.
    IF OLD.state <> 'PENDING_APPROVAL' OR NEW.state = 'PENDING_APPROVAL'
       OR (to_jsonb(NEW) - @COLUMNS@) IS DISTINCT FROM (to_jsonb(OLD) - @COLUMNS@)
    THEN
        RAISE EXCEPTION 'a ledger request changes once, from PENDING_APPROVAL to a final state (FR-LDG-16)'
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$
""".replace("@COLUMNS@", STATE_COLUMNS)

# Exact 0003 text restored on reverse.
CREATE_REQUEST_GUARD_0003 = """
CREATE OR REPLACE FUNCTION ledger_request_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP IN ('DELETE', 'TRUNCATE') THEN
        RAISE EXCEPTION 'ledger requests are never deleted or truncated (FR-LDG-16): % refused', TG_OP
            USING ERRCODE = 'restrict_violation';
    END IF;
    -- A request changes once: from PENDING_APPROVAL to another state, and only the decision columns move.
    IF OLD.state <> 'PENDING_APPROVAL' OR NEW.state = 'PENDING_APPROVAL'
       OR (to_jsonb(NEW) - @COLUMNS@) IS DISTINCT FROM (to_jsonb(OLD) - @COLUMNS@)
    THEN
        RAISE EXCEPTION 'a ledger request changes once, from PENDING_APPROVAL to a final state (FR-LDG-16)'
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$
""".replace("@COLUMNS@", STATE_COLUMNS)

FORWARD_CHECK = [
    """
    ALTER TABLE ledger_reversalrequest
      ADD CONSTRAINT ledger_revreq_gateway_shape CHECK (
           (gateway_reason IS NULL AND evidence_ref IS NULL)
        OR (gateway_reason IS NOT NULL
            AND evidence_ref IS NOT NULL
            AND gateway_reason IN ('DUPLICATE_CHARGE', 'CHARGEBACK', 'GATEWAY_REVERSAL')
            AND evidence_ref ~ '^PY-[0-9A-HJKMNP-TV-Z]{8}$')
      )
    """
]
REVERSE_CHECK = ["ALTER TABLE ledger_reversalrequest DROP CONSTRAINT ledger_revreq_gateway_shape"]

FORWARD_TRIGGERS = [
    CREATE_REQUEST_GUARD_0009,
    "DROP TRIGGER ledger_request_guard ON ledger_reversalrequest",
    "CREATE TRIGGER ledger_request_guard BEFORE INSERT OR UPDATE OR DELETE ON ledger_reversalrequest "
    "FOR EACH ROW EXECUTE FUNCTION ledger_request_guard()",
]
REVERSE_TRIGGERS = [
    "DROP TRIGGER ledger_request_guard ON ledger_reversalrequest",
    "CREATE TRIGGER ledger_request_guard BEFORE UPDATE OR DELETE ON ledger_reversalrequest "
    "FOR EACH ROW EXECUTE FUNCTION ledger_request_guard()",
    CREATE_REQUEST_GUARD_0003,
]


def refuse_reverse_while_topup_reversals_exist(apps, schema_editor):
    """TD-42: cannot drop gateway_reason / evidence_ref while any row has them set."""
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE ledger_reversalrequest IN SHARE MODE")
        cursor.execute(
            "SELECT EXISTS (SELECT 1 FROM ledger_reversalrequest "
            "WHERE gateway_reason IS NOT NULL OR evidence_ref IS NOT NULL)"
        )
        if cursor.fetchone()[0]:
            raise RuntimeError(
                "Refusing to unapply ledger.0009_topup_reversal_evidence: "
                "top-up reversal requests exist (TD-42)."
            )


class Migration(migrations.Migration):
    dependencies = [("ledger", "0008_system_reversals")]

    operations = [
        migrations.AddField(
            model_name="reversalrequest",
            name="gateway_reason",
            field=models.CharField(max_length=16, null=True),
        ),
        migrations.AddField(
            model_name="reversalrequest",
            name="evidence_ref",
            field=models.CharField(max_length=11, null=True),
        ),
        migrations.RunSQL(sql=FORWARD_CHECK, reverse_sql=REVERSE_CHECK),
        migrations.RunSQL(sql=FORWARD_TRIGGERS, reverse_sql=REVERSE_TRIGGERS),
        # Last, so it runs first in reverse (TD-42).
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_topup_reversals_exist),
    ]
