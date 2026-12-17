# ED-C35 and ED-C34 (owner, 17 December): a COMPLETED challenge whose reward has not issued may still fail
# (its registration cancelled or payment refunded, or its event cancelled). One more move in the transition
# guard of 0004; nothing else changes. FAILED stays terminal, and a REWARDED row stays final.

from importlib import import_module

from django.db import migrations

BEFORE = import_module("apps.challenges.migrations.0004_assignment_guards").ASSIGNMENT_FN.replace(
    "CREATE FUNCTION", "CREATE OR REPLACE FUNCTION"
)
OLD_MOVE = "(OLD.state = 'COMPLETED' AND NEW.state = 'REWARDED')"
assert OLD_MOVE in BEFORE  # noqa: S101
AFTER = BEFORE.replace(OLD_MOVE, "(OLD.state = 'COMPLETED' AND NEW.state IN ('REWARDED', 'FAILED'))")


class Migration(migrations.Migration):
    dependencies = [("challenges", "0007_evidence_and_reward_guards")]

    operations = [migrations.RunSQL(sql=[AFTER], reverse_sql=[BEFORE])]
