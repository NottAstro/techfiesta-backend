"""FR-LDG-3, 4, 7 (4.4a plan 3.1, LG-2, LG-7, LG-8, LG-11): the entry fields, the amount rules, the key
format and
the type table against SRS section 3.3.2 and the deployed CHECK."""

from __future__ import annotations

import importlib
import re
from decimal import Decimal
from pathlib import Path

import pytest
from django.conf import settings
from django.db import connection

from apps.accounts.models import Role
from apps.ledger import keys, types
from apps.ledger.errors import LedgerMisuse
from apps.ledger.models import LedgerEntry
from apps.ledger.sources import Source
from apps.ledger.types import EntryType
from tests.ledger.helpers import Actor, cid, credit, make_participant, make_staff, posting, src

pytestmark = pytest.mark.django_db

SRS = Path(settings.BASE_DIR).parent / "docs" / "TECHFIESTA26-ADMIN-PORTAL-SRS.md"


@pytest.mark.srs("FR-LDG-3")
@pytest.mark.srs("FR-LDG-3", scope="infrastructure")
def test_every_fr_ldg_3_field_is_populated():
    a, staff = make_participant(), make_staff()
    correlation = cid()
    with posting([a], Actor.staff(staff.pk, roles={Role.COIN_MANAGER})) as session:
        entry = session.credit(
            participant=a.pk,
            type=EntryType.MANUAL_CREDIT,
            amount=25,
            source=Source("probe", "p-1"),
            correlation_id=correlation,
            reason="Goodwill gesture",
        )
    row = LedgerEntry.objects.get(pk=entry.id)
    assert re.fullmatch(r"TX-[0-9A-HJKMNP-TV-Z]{8}", row.ref)  # transaction ID
    assert (row.participant_id, row.type, row.amount, row.balance_after) == (a.pk, "MANUAL_CREDIT", 25, 25)
    assert row.idempotency_key == f"MANUAL_CREDIT:probe:p-1:{a.pk}"
    assert row.correlation_id == correlation
    assert (row.source_type, row.source_id) == ("probe", "p-1")
    assert (row.actor_type, row.actor_id, row.reason) == ("STAFF", staff.pk, "Goodwill gesture")
    assert row.created_at is not None and row.linked_entry_id is None and row.settings_version_id == 1
    assert (row.seq, row.prev_seq) == (1, None)


@pytest.mark.srs("FR-LDG-4", scope="infrastructure")
def test_amounts_are_bigint_and_only_whole_positive_ints_up_to_a_billion_are_accepted():
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT column_name, data_type FROM information_schema.columns WHERE table_name ="
            " 'ledger_ledgerentry'"
            " AND column_name IN"
            " ('amount','shortfall','balance_effect','held_effect','balance_after','held_after')"
        )
        assert {name: kind for name, kind in cursor.fetchall()} == dict.fromkeys(
            ("amount", "shortfall", "balance_effect", "held_effect", "balance_after", "held_after"), "bigint"
        )
    a = make_participant()
    for bad in (True, 1.0, Decimal(1), "5", None, 0, -1, 1_000_000_001):
        with pytest.raises(LedgerMisuse), posting([a]) as session:
            session.credit(
                participant=a.pk, type=EntryType.QUEST_REWARD, amount=bad, source=src(), correlation_id=cid()
            )
    assert credit(a, 1_000_000_000, EntryType.QUEST_REWARD).balance_after == 1_000_000_000


@pytest.mark.srs("FR-LDG-7")
def test_the_key_is_deterministic_and_matches_the_format_the_database_checks():
    one = keys.build("QUEST_REWARD", Source("probe", "abc-1"), 12)
    assert one == keys.build("QUEST_REWARD", Source("probe", "abc-1"), 12) == "QUEST_REWARD:probe:abc-1:12"
    assert keys.KEY_PATTERN.fullmatch(one)
    for bad_id in ("has space", "x" * 65, "", "a:b"):
        with pytest.raises(LedgerMisuse):
            Source("probe", bad_id)
    for bad_type in ("Probe", "unregistered_type", "x" * 33):
        with pytest.raises(LedgerMisuse):
            Source(bad_type, "1")
    with pytest.raises(LedgerMisuse):
        keys.build("QUEST_REWARD", Source("probe", "1"), 0)
    assert re.fullmatch(r"TX-[0-9A-HJKMNP-TV-Z]{8}", keys.new_ref(keys.ENTRY_PREFIX))
    assert re.fullmatch(r"HD-[0-9A-HJKMNP-TV-Z]{8}", keys.new_ref(keys.HOLD_PREFIX))


@pytest.mark.srs("FR-LDG-3", scope="infrastructure")
def test_the_type_table_matches_srs_3_3_2_plus_the_one_decided_addition():
    """SRS 3.3.2 lists 22 types; SD-114 (1) adds REDEMPTION_RETURN (the 3.3.7 diagram's name, for the v1.5
    errata). Mutation (expected, not yet run): a type missing from `TYPE_TABLE` or from the CHECK fails
    here."""
    text = SRS.read_text(encoding="utf-8")
    section = text.split("### 3.3.2 Transaction types")[1].split("### 3.3.3")[0]
    listed = set(re.findall(r"^\| `([A-Z_]+)` \|", section, re.MULTILINE))
    assert len(listed) == 22
    assert (
        listed | {"REDEMPTION_RETURN"} == {t.value for t in EntryType} == {t.value for t in types.TYPE_TABLE}
    )


@pytest.mark.srs("FR-LDG-3", scope="infrastructure")
def test_the_deployed_checks_equal_the_generated_text_and_name_exactly_the_types():
    migration = importlib.import_module("apps.ledger.migrations.0001_initial")
    deployed = dict(migration.ENTRY_CHECKS)
    assert deployed["ledger_entry_effects"] == types.effects_check_sql()
    assert deployed["ledger_entry_type_valid"] == types.type_valid_check_sql()
    # Deliberate change (4.10 plan PR-14, review M-5): the 0001 text of `ledger_entry_linked_shape` is
    # frozen (it predates PREDICTION_BONUS being a link-required type); `ledger.0005` replaces it, and its
    # text is the generated one. Both are checked: 0001 stays what it was, 0005 equals the generator.
    bonus_migration = importlib.import_module("apps.ledger.migrations.0005_prediction_bonus_link")
    assert deployed["ledger_entry_linked_shape"] == bonus_migration.OLD_CHECK
    # Deliberate change (4.11b, ED-12): `ledger.0006` replaces the 0005 text so that an EXPIRY may link the
    # release or bonus it follows (source type `after`); 0005 stays what it was, 0006 equals the generator.
    expiry_migration = importlib.import_module("apps.ledger.migrations.0006_coin_expiry")
    assert expiry_migration.OLD_CHECK == bonus_migration.NEW_CHECK
    assert expiry_migration.NEW_CHECK == types.linked_shape_check_sql()
    assert deployed["ledger_entry_reason_shape"] == types.reason_shape_check_sql()
    assert keys.KEY_FORMAT_SQL == deployed["ledger_entry_key_format"]
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid ="
            " 'ledger_ledgerentry'::regclass"
            " AND contype = 'c'"
        )
        in_database = dict(cursor.fetchall())
    assert set(in_database) == {name for name, _ in migration.ENTRY_CHECKS}
    assert set(re.findall(r"'([A-Z_]+)'", in_database["ledger_entry_type_valid"])) == {
        t.value for t in EntryType
    }
    for type_name in EntryType:  # every type appears in the deployed effects CHECK
        assert f"'{type_name.value}'" in in_database["ledger_entry_effects"], type_name
    assert "PREDICTION_BONUS" in in_database["ledger_entry_linked_shape"]  # ledger.0005 (4.10 PR-14)
