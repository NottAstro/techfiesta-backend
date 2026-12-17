"""4.15b1: the inventory, the holds registry, the database contract and the no-return layers."""

from __future__ import annotations

import uuid

import pytest
from django.db import connection, models, transaction
from django.test.utils import isolate_apps

from apps.accounts import identifiers, purge_hooks
from apps.accounts.models import Account, Role
from apps.accounts.services import approval, profile
from apps.ledger import corrections
from apps.notifications.models import EmailLog
from apps.notifications.service import queue_email
from apps.notifications.templates import Template
from apps.privacy import checks, holds, inventory
from apps.privacy.models import Attestation, PurgeRun
from apps.registrations import keys
from apps.sidequest import configuration, eligibility
from tests.access.helpers import signed_in
from tests.privacy.helpers import admin, approve_as_another_admin, person, pseudonymise, refused_by_database

pytestmark = pytest.mark.django_db

PURGE_BEGUN = ("COOLING_OFF", "PURGING", "HALTED", "COMPLETED", "CLOSED_INCOMPLETE")


@pytest.mark.srs("NFR-PRIV-3", scope="infrastructure")
def test_every_model_is_classified_and_the_system_check_is_clean():
    assert inventory.problems() == []
    assert checks.personal_data_inventory(None) == []
    assert set(inventory.held_fields()) == {"C-9", "ED-C22"}


@isolate_apps("apps.privacy")
def test_the_check_fails_for_an_unclassified_model_and_for_a_new_field(monkeypatch):
    class Probe(models.Model):  # noqa: DJ008
        secret = models.CharField(max_length=4)

        class Meta:
            app_label = "privacy"
            managed = False

    assert inventory.problems([Probe]) == ["privacy.Probe: not classified"]
    monkeypatch.setitem(inventory.INVENTORY, "privacy.Probe", inventory.kept("probe", keep="id"))
    assert inventory.problems([Probe]) == ["privacy.Probe: unclassified fields ['secret']"]


@isolate_apps("apps.privacy")
def test_every_hold_field_is_registered_and_an_unregistered_one_is_found():
    assert holds.unregistered_fields() == []
    assert holds.active() == []

    class ProbeSettings(models.Model):  # noqa: DJ008
        exports_legal_hold = models.BooleanField(default=False)

        class Meta:
            app_label = "privacy"
            managed = False

    assert holds.unregistered_fields([ProbeSettings]) == ["privacy.ProbeSettings.exports_legal_hold"]


# --- the database -------------------------------------------------------------------------------------------


@pytest.mark.srs("NFR-PRIV-3", scope="infrastructure")
def test_the_database_proves_the_purged_shape_and_freezes_it():
    subject = person()
    # a half-purged row is refused by the shape CHECK
    assert (
        refused_by_database(
            "UPDATE accounts_account SET personal_data_purged_at = now() WHERE id = %s", [subject.pk]
        )
        == "23514"
    )
    purged = pseudonymise(subject)
    assert purged.unique_user_id == subject.unique_user_id
    assert purged.email == f"purged-{subject.pk}@purged.invalid"
    assert not purged.has_usable_password()
    for assignment in (
        "full_name = 'back'",
        "email = 'back@example.com'",
        "password = 'pbkdf2$x'",
        "personal_data_purged_at = NULL",
        "personal_data_purged_at = now() + interval '1 day'",
    ):
        statement = f"UPDATE accounts_account SET {assignment} WHERE id = %s"  # noqa: S608
        assert refused_by_database(statement, [subject.pk]) == "23001", assignment
    assert (
        refused_by_database(
            "UPDATE accounts_account SET last_login = now(), updated_at = now() WHERE id = %s", [subject.pk]
        )
        == ""
    )


def _run_row(state: str, actor_id: int) -> None:
    """The minimal valid row of each state, as raw SQL (the contract is with a database function)."""
    started = state not in ("EXPORTED", "CANCELLED")
    ended = state in ("COMPLETED", "CANCELLED", "CLOSED_INCOMPLETE")
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO privacy_purgerun (ref, state, phase, cursor, pass_no, pass_purged, batch_no, "
            "purged_count, skipped, snapshot_max_account_id, reason, created_by_id, correlation_id, "
            "export_name, export_sha256, export_bytes, export_rows, export_snapshot_at, export_expires_at, "
            "halt_cause, halt_code, started_by_id, started_at, purge_not_before, purge_begun_at, halted_at, "
            "ended_by_id, ended_at) VALUES ('PG-AAAAAAAA', %s, 'ACCOUNTS', 0, 1, 0, 0, 0, '{}', 1, 'r', %s, "
            "%s, 'x', 'x', 1, 0, now(), now(), %s, '', %s, %s, %s, %s, %s, %s, %s)",
            [
                state,
                actor_id,
                str(uuid.uuid4()),
                "ADMIN" if state == "HALTED" else "",
                actor_id if started else None,
                "2027-01-01" if started else None,
                "2027-01-02" if started else None,
                "2027-01-03" if state in ("PURGING", "COMPLETED") else None,
                "2027-01-03" if state == "HALTED" else None,
                actor_id if ended else None,
                "2027-01-04" if ended else None,
            ],
        )


@pytest.mark.srs("NFR-PRIV-3", scope="infrastructure")
@pytest.mark.parametrize("state", [*PURGE_BEGUN, "EXPORTED", "CANCELLED"])
def test_reconciliation_reads_exactly_the_five_purge_begun_states(state):
    if state in ("COOLING_OFF", "PURGING"):
        approve_as_another_admin("PG-AAAAAAAA")
    _run_row(state, admin().pk)
    with connection.cursor() as cursor:
        cursor.execute("SELECT reconciliation_purge_begun()")
        assert cursor.fetchone()[0] is (state in PURGE_BEGUN)


def test_a_purged_account_alone_counts_as_purge_begun():
    pseudonymise(person())
    with connection.cursor() as cursor:
        cursor.execute("SELECT reconciliation_purge_begun()")
        assert cursor.fetchone()[0] is True


def test_only_one_run_can_be_active():
    who = admin()
    _run_row("EXPORTED", who.pk)
    assert PurgeRun.objects.count() == 1
    assert (
        refused_by_database(
            "INSERT INTO privacy_purgerun SELECT (jsonb_populate_record(r, "
            '\'{"id": 999999, "ref": "PG-BBBBBBBB"}\')).* FROM privacy_purgerun r'
        )
        == "23505"
    )


def test_attestations_are_append_only_for_every_role():
    who = admin()
    row = Attestation.objects.create(
        kind="SD92_NO_INSTITUTIONAL_HOLD", actor=who, reason="synthetic", correlation_id=uuid.uuid4()
    )
    for statement in (
        "UPDATE privacy_attestation SET reason = 'x' WHERE id = %s",
        "DELETE FROM privacy_attestation WHERE id = %s",
    ):
        assert refused_by_database(statement, [row.pk]) == "23001"


# --- no way back --------------------------------------------------------------------------------------------


def _refused(call) -> str:
    with pytest.raises(purge_hooks.AccountPurged) as caught:
        call()
    return caught.value.extra["detail_code"]


@pytest.mark.srs("NFR-PRIV-3", scope="infrastructure")
def test_the_account_services_and_queue_email_refuse_a_purged_account():
    who = admin()
    subject = person()
    stale = Account.objects.get(pk=subject.pk)  # loaded before the purge
    pseudonymise(subject)
    fresh = Account.objects.get(pk=subject.pk)
    assert _refused(lambda: profile.update_profile(fresh, {"name": "Back"}, source_address=None))
    assert _refused(
        lambda: approval.decide(subject.pk, approve=True, reason="x", admin=who, source_address=None)
    )

    def queue():
        with transaction.atomic():
            queue_email(Template.RESET_OTP, account=stale, trigger="t", correlation_id=uuid.uuid4())

    assert _refused(queue)
    assert not EmailLog.objects.filter(account_id=subject.pk).exists()
    assert identifiers.resolve(subject.unique_user_id) is None
    assert Account.objects.get(pk=subject.pk).full_name == ""


@pytest.mark.srs("NFR-PRIV-3", scope="infrastructure")
def test_staff_flows_that_resolve_a_participant_refuse_a_purged_one():
    who = admin()
    subject = person(sap="12345678")
    pseudonymise(subject)
    uid = subject.unique_user_id
    assert _refused(lambda: eligibility.participant_id_by_key("unique_user_id", uid))
    assert _refused(lambda: corrections._participant_id(uid))  # noqa: SLF001
    assert _refused(
        lambda: configuration.set_handle(
            actor=who, unique_user_id=uid, handle="x", correlation_id=uuid.uuid4()
        )
    )
    found = keys.resolve(keys.Key(keys.KeyType.UID, uid))
    assert found.outcome == keys.Outcome.NOT_ACTIVE
    assert Role.PARTICIPANT == subject.role


def test_a_session_that_outlives_the_purge_is_refused_and_deleted():
    subject = person()
    api = signed_in(subject)
    assert api.client.get("/api/auth/me").status_code == 200
    pseudonymise(subject)
    assert api.client.get("/api/auth/me").status_code == 401
    assert not subject.sessions.exists()
