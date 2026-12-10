# ruff: noqa: S101, S608  (test assertions; fixed SQL text)
"""The correction workflow under concurrency, on real worker connections that commit (4.4b plan 11.1; reviews
M-1, L-1, L-6). Run as its own session: `pytest tests_committed`.

Each race uses NEW participants and staff (ledger and request rows can never be deleted) and reads every state
through the `observer` connection (autocommit, outside every transaction). Worker `first` is paused at a named
hook while it holds its locks, `second` must be seen blocked by it (or, where `second` shares no lock with it,
finish on its own), then `first` is released and one serial outcome is checked, with `ledger_verify`'s checks
(strict, so the converse of review M-3 too) clean for the participant.

Hooks: `locks.after_balances_locked` (G1 and G3 held) and `corrections.after_request_locked` (the request row
held, review L-6).

MUTATIONS. Where this file builds the mutation itself (races 5 to 7) the mutated run is a test of its own that
asserts the failure. The others are listed in each docstring as "expected": they were not run when this file
was written (the author had no database), and the slice record must say which were run."""

from __future__ import annotations

import pytest
from django.db import transaction
from django.db.backends.signals import connection_created

from apps.accounts.models import Account, Role, SecurityState
from apps.accounts.services import staff_accounts
from apps.festival import service as festival_service
from apps.festival.models import PlatformSettings
from apps.ledger import corrections, locks, releasers, sources, verify
from apps.ledger.corrections import Kind
from apps.ledger.errors import LedgerRefusal
from apps.ledger.types import EntryType
from tests.ledger.helpers import cid, credit, make_participant, posting, src
from tests_committed.race import active_admin, committed, new_staff, pause_race

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.srs("FR-LDG-16", "FR-LDG-17", "FR-RBAC-5", scope="infrastructure"),
]
sources.register("probe", "A test-only business event")
THRESHOLD = "manual_adjustment_approval_threshold"


@pytest.fixture(autouse=True)
def _probe_source_and_releaser():
    """This suite does not load tests/ledger/conftest.py: register what the helpers post with."""
    sources.register("probe", "A test-only business event")
    releasers.register("probe", releasers.default_releaser)
    yield
    releasers.unregister("probe")


@pytest.fixture(autouse=True)
def _lock_timeout():
    """No test can hang on a lock: every connection opened meanwhile gives up after 25 s."""

    def apply(sender, connection, **kwargs):
        with connection.cursor() as cursor:
            cursor.execute("SET lock_timeout = '25s'")

    connection_created.connect(apply)
    yield
    connection_created.disconnect(apply)


@pytest.fixture(autouse=True)
def cleanup(observer):
    yield
    observer.execute("SET lock_timeout = '15s'")
    # Race 10 sets the threshold through the service, so the version moves and a history row exists. Put the
    # threshold back the same way (a new version, never a rewrite): requests stamped with the earlier versions
    # can never be removed, and the festival race tests read the current version, so they do not mind.
    if scalar(observer, f"SELECT {THRESHOLD} FROM festival_platformsettings WHERE id = 1") is not None:
        set_threshold(None)


# --- Setup and helpers ----------------------------------------------------------------------------


def scalar(observer, statement: str, params=()):
    return observer.execute(statement, params).fetchone()[0]


def participant(amount: int = 500) -> tuple[int, str]:
    """A committed ACTIVE participant with `amount` coins: (id, Unique User ID)."""

    def make():
        account = make_participant()
        credit(account.pk, amount)
        return account.pk, account.unique_user_id

    return committed(make)


def target(pk: int, amount: int = 40) -> str:
    """A committed settled entry of `amount` coins that can be reversed: its transaction id."""
    return committed(lambda: credit(pk, amount, EntryType.WINNER_REWARD).ref)


def coin_manager() -> int:
    return new_staff(Role.COIN_MANAGER, security_state=SecurityState.NONE)


def set_threshold(value: int | None, admin: int | None = None) -> str:
    """Commit the threshold through `update_settings` (the version moves, a history row is written)."""
    admin = admin or active_admin()

    def run():
        row = PlatformSettings.objects.get(pk=1)
        festival_service.update_settings(
            {THRESHOLD: value},
            expected_version=row.version,
            actor=Account.objects.get(pk=admin),
            reason="Race setup",
            correlation_id=cid(),
        )
        return "committed"

    return committed(run)


def request_adjustment(actor: int, uid: str, *, amount: int = 60, kind: str = "MANUAL_CREDIT", key=None):
    """A callable making the request and returning (ref, status, replayed)."""

    def run():
        out = corrections.request_adjustment(
            actor_id=actor,
            unique_user_id=uid,
            kind=kind,
            amount=amount,
            reason="Race",
            direction=None,
            linked_transaction_id=None,
            request_key=key or "key-" + cid().hex[:16],
            correlation_id=cid(),
        )
        return out.request.ref, out.status, out.replayed

    return run


def request_reversal(actor: int, ref: str, *, key=None):
    def run():
        out = corrections.request_reversal(
            actor_id=actor,
            transaction_id=ref,
            reason="Race",
            request_key=key or "key-" + cid().hex[:16],
            correlation_id=cid(),
        )
        return out.request.ref, out.status, out.replayed

    return run


def decide(verb: str, actor: int, ref: str, table: Kind = Kind.ADJUSTMENT):
    """A callable approving, rejecting or cancelling `ref`; it returns (verb, status)."""

    def run():
        if verb == "approve":
            out = corrections.approve(actor_id=actor, table=table, ref=ref, note="", correlation_id=cid())
        elif verb == "reject":
            out = corrections.reject(actor_id=actor, table=table, ref=ref, reason="No", correlation_id=cid())
        else:
            out = corrections.cancel(
                actor_id=actor, table=table, ref=ref, reason="Withdrawn", correlation_id=cid()
            )
        return verb, out.status

    return run


def spend(pk: int, amount: int):
    """A callable spending `amount` as a participant would (a fee); `("done", id)` or the refusal."""

    def run():
        try:
            with posting([pk]) as session:
                return (
                    "done",
                    session.debit(
                        participant=pk,
                        type=EntryType.CHALLENGE_ACCEPT_FEE,
                        amount=amount,
                        source=src(),
                        correlation_id=cid(),
                    ).id,
                )
        except LedgerRefusal as refusal:
            return ("refused", refusal.reason.value)

    return run


def request_state(observer, ref: str, table: str = "ledger_adjustmentrequest") -> str:
    return scalar(observer, f"SELECT state FROM {table} WHERE ref = %s", [ref])


def entries(observer, pk: int, entry_type: str) -> int:
    return scalar(
        observer,
        "SELECT count(*) FROM ledger_ledgerentry WHERE participant_id = %s AND type = %s",
        [pk, entry_type],
    )


def audits(observer, pk: int, action: str) -> int:
    return scalar(
        observer,
        "SELECT count(*) FROM audit_auditlog WHERE participant_id = %s AND action = %s",
        [pk, action],
    )


def balance(observer, pk: int) -> int:
    return scalar(observer, "SELECT balance FROM ledger_balance WHERE participant_id = %s", [pk])


def clean(*pks: int) -> None:
    """`ledger_verify`'s checks, strict (review M-3's converse included), for these participants."""
    assert committed(lambda: verify.problems(list(pks), strict_corrections=True)) == []


def at_request(monkeypatch, observer, first, second):
    """`first` pauses once it holds the request row; `second` must be blocked by it (review L-6)."""
    return pause_race(monkeypatch, observer, first, second, owner=corrections, name="after_request_locked")


def at_balances(monkeypatch, observer, first, second, **options):
    """`first` pauses once it holds G1 and G3 (the accounts and the balance row)."""
    return pause_race(
        monkeypatch, observer, first, second, owner=locks, name="after_balances_locked", **options
    )


def refused_state(results: dict, who: str) -> None:
    assert results[who] == ("refused", 409, "VALIDATION_FAILED"), results
    assert list(results[f"{who}_errors"]) == ["state"], results


# --- Race 1: two Admins approve one request -------------------------------------------------------


@pytest.mark.srs("AT-PAY-15", "FR-LDG-16", scope="infrastructure")
def test_race_1_two_admins_approving_one_request_give_one_entry_and_one_approved_row(monkeypatch, observer):
    """Mutation (expected, not yet run): removing `_require_pending` lets the second approval post again; the
    key replays, `_post` raises `LedgerMisuse` (a 500), and `_run` fails the test with that error."""
    pk, uid = participant()
    clerk, first_admin, second_admin = coin_manager(), active_admin(), active_admin()
    ref = committed(request_adjustment(clerk, uid))[0]

    results = at_request(
        monkeypatch, observer, decide("approve", first_admin, ref), decide("approve", second_admin, ref)
    )

    assert results["first"] == ("ok", ("approve", 200))
    refused_state(results, "second")
    assert request_state(observer, ref) == "APPLIED"
    assert entries(observer, pk, "MANUAL_CREDIT") == 1 and balance(observer, pk) == 560
    assert audits(observer, pk, "coins.adjustment_approved") == 1
    clean(pk)


# --- Races 2 and 3: approve against reject, approve against the requester's cancel (both orders) ---


@pytest.mark.srs("AT-PAY-15", "FR-LDG-16", scope="infrastructure")
@pytest.mark.parametrize(
    ("winner", "loser"),
    [
        ("approve", "reject"),
        ("reject", "approve"),
        ("approve", "cancel"),
        ("cancel", "approve"),
        ("reject", "cancel"),
        ("cancel", "reject"),
    ],
)
def test_races_2_and_3_one_decision_wins_the_request_and_an_entry_exists_only_when_it_was_applied(
    monkeypatch, observer, winner, loser
):
    """Exactly one terminal state, and an entry iff APPLIED. Mutation (expected, not yet run): taking the row
    with a plain read instead of `select_for_update` lets the loser read PENDING_APPROVAL while the winner
    holds the row; the loser's decision UPDATE is filtered on `state = PENDING_APPROVAL`, matches 0 rows and
    raises `LedgerMisuse` (a 500 that `_run` reports); for an approval the loser would have posted its entry
    first, which the same failure takes back."""
    pk, uid = participant()
    clerk, admin_one, admin_two = coin_manager(), active_admin(), active_admin()
    ref = committed(request_adjustment(clerk, uid))[0]
    actor = {"approve": admin_one, "reject": admin_one, "cancel": clerk}
    other = {"approve": admin_two, "reject": admin_two, "cancel": clerk}

    results = at_request(
        monkeypatch, observer, decide(winner, actor[winner], ref), decide(loser, other[loser], ref)
    )

    assert results["first"] == ("ok", (winner, 200))
    refused_state(results, "second")
    final = {"approve": "APPLIED", "reject": "REJECTED", "cancel": "CANCELLED"}[winner]
    assert request_state(observer, ref) == final
    assert entries(observer, pk, "MANUAL_CREDIT") == (1 if winner == "approve" else 0)
    assert balance(observer, pk) == (560 if winner == "approve" else 500)
    assert (
        audits(observer, pk, f"coins.adjustment_{final.lower() if final != 'APPLIED' else 'approved'}") == 1
    )
    clean(pk)


# --- Race 4: approving a debit against a spend that drains the funds (both orders) ----------------


def _pending_debit(observer, amount: int = 80):
    pk, uid = participant(100)
    clerk, boss = coin_manager(), active_admin()
    ref = committed(request_adjustment(clerk, uid, amount=amount, kind="MANUAL_DEBIT"))[0]
    return pk, ref, boss


@pytest.mark.srs("AT-PAY-15", "FR-LDG-16", "FR-LDG-9", scope="infrastructure")
def test_race_4_a_spend_that_commits_first_leaves_the_debit_refused_and_the_request_waiting(
    monkeypatch, observer
):
    """Spend first: the approval is refused 409 `INSUFFICIENT_COINS`, the request stays pending, no entry.

    Mutation (expected, not yet run, review L-1): removing 4.4b's funds pre-check in `_approve`
    (`_check_funds`) leaves the engine's own `_need_funds`, which still refuses with INSUFFICIENT_COINS (the
    engine raises `LedgerRefusal` and `_post` maps it to the same 409), so this race passes with the
    mutation. It proves the refusal survives a missing pre-check; it does not catch the pre-check's removal
    alone."""
    pk, ref, boss = _pending_debit(observer)

    results = at_balances(monkeypatch, observer, spend(pk, 50), decide("approve", boss, ref))

    assert results["first"][1][0] == "done"
    assert results["second"] == ("refused", 409, "INSUFFICIENT_COINS"), results
    assert list(results["second_errors"]) == ["amount"]
    assert request_state(observer, ref) == "PENDING_APPROVAL" and entries(observer, pk, "MANUAL_DEBIT") == 0
    assert balance(observer, pk) == 50
    clean(pk)


@pytest.mark.srs("AT-PAY-15", "FR-LDG-16", "FR-LDG-9", scope="infrastructure")
def test_race_4_an_approval_that_commits_first_leaves_the_spend_refused(monkeypatch, observer):
    """Approval first: the debit applies, and the spend that waited for the balance lock is refused."""
    pk, ref, boss = _pending_debit(observer)

    results = at_balances(monkeypatch, observer, decide("approve", boss, ref), spend(pk, 50))

    assert results["first"] == ("ok", ("approve", 200))
    assert results["second"] == ("ok", ("refused", "INSUFFICIENT_COINS"))
    assert request_state(observer, ref) == "APPLIED" and balance(observer, pk) == 20
    clean(pk)


# --- Race 5: a double submit with one key and body ------------------------------------------------


def _double_submit(monkeypatch, observer):
    pk, uid = participant()
    boss = active_admin()
    key = "double-" + cid().hex[:16]
    results = at_balances(
        monkeypatch, observer, request_adjustment(boss, uid, key=key), request_adjustment(boss, uid, key=key)
    )
    return pk, results


@pytest.mark.srs("FR-API-6", "FR-LDG-6", scope="infrastructure")
def test_race_5_a_double_submit_gives_one_request_one_entry_and_a_replay(monkeypatch, observer):
    pk, results = _double_submit(monkeypatch, observer)
    (ref, status, replayed), (again, repeat_status, repeat_replayed) = (
        results["first"][1],
        results["second"][1],
    )
    assert (ref, status, replayed) == (again, 201, False) and (repeat_status, repeat_replayed) == (201, True)
    assert entries(observer, pk, "MANUAL_CREDIT") == 1 and balance(observer, pk) == 560
    assert scalar(observer, "SELECT count(*) FROM ledger_adjustmentrequest WHERE ref = %s", [ref]) == 1
    clean(pk)


@pytest.mark.srs("FR-API-6", "FR-LDG-6", scope="infrastructure")
def test_race_5_with_the_precheck_removed_the_constraint_still_gives_one_entry(monkeypatch, observer):
    monkeypatch.setattr(corrections, "_find_by_key", lambda model, actor_id, key: None)
    pk, results = _double_submit(monkeypatch, observer)
    assert results["first"][1][0] == results["second"][1][0] and results["second"][1][2] is True
    assert (
        entries(observer, pk, "MANUAL_CREDIT") == 1 and balance(observer, pk) == 560
    )  # the loser's entry went
    clean(pk)


@pytest.mark.srs("FR-API-6", "FR-LDG-6", scope="infrastructure")
def test_race_5_mutation_with_the_precheck_and_the_constraint_mapping_removed_fails(monkeypatch, observer):
    """The mutation bypasses the pre-check AND removes the constraint mapping, so the loser's IntegrityError
    is not turned into a replay."""
    monkeypatch.setattr(corrections, "_find_by_key", lambda model, actor_id, key: None)
    monkeypatch.setattr(corrections, "constraint_of", lambda exc: "")
    with pytest.raises(RuntimeError, match="IntegrityError"):
        _double_submit(monkeypatch, observer)


# --- Race 6: one key, two participants, one requester ---------------------------------------------


def _one_key_two_participants(monkeypatch, observer):
    (a, uid_a), (b, uid_b) = participant(), participant()
    boss = active_admin()
    key = "shared-" + cid().hex[:16]
    # `second` (participant b) shares no lock with `first` (a) and finishes while `first` is paused.
    results = at_balances(
        monkeypatch,
        observer,
        request_adjustment(boss, uid_a, key=key),
        request_adjustment(boss, uid_b, key=key),
        second_blocks=False,
    )
    return a, b, results


@pytest.mark.srs("FR-API-6", scope="infrastructure")
def test_race_6_one_key_for_two_participants_gives_one_request_and_a_409_for_the_other(monkeypatch, observer):
    a, b, results = _one_key_two_participants(monkeypatch, observer)
    assert results["second"][1][1] == 201  # the one that committed first
    assert results["first"] == ("refused", 409, "VALIDATION_FAILED") and list(results["first_errors"]) == [
        "idempotency_key"
    ]
    assert entries(observer, a, "MANUAL_CREDIT") == 0 and entries(observer, b, "MANUAL_CREDIT") == 1
    clean(a, b)


@pytest.mark.srs("FR-API-6", scope="infrastructure")
def test_race_6_with_the_precheck_removed_the_loser_takes_its_entry_back_with_its_savepoint(
    monkeypatch, observer
):
    """Mutation (expected, not yet run): posting the entry outside the savepoint leaves participant a with an
    entry and no request, and `_run` reports the aborted transaction."""
    monkeypatch.setattr(corrections, "_find_by_key", lambda model, actor_id, key: None)
    a, b, results = _one_key_two_participants(monkeypatch, observer)
    assert results["first"] == ("refused", 409, "VALIDATION_FAILED") and list(results["first_errors"]) == [
        "idempotency_key"
    ]
    assert entries(observer, a, "MANUAL_CREDIT") == 0 and balance(observer, a) == 500  # taken back
    assert entries(observer, b, "MANUAL_CREDIT") == 1
    clean(a, b)


# --- Races 7 and 8: two requests for one entry's reversal -----------------------------------------


@pytest.mark.srs("AT-PAY-16", "FR-LDG-17", scope="infrastructure")
def test_race_7_two_coin_managers_requesting_one_reversal_give_one_202_and_one_409(monkeypatch, observer):
    pk, _ = participant()
    entry = target(pk)
    one, two = coin_manager(), coin_manager()

    results = at_balances(monkeypatch, observer, request_reversal(one, entry), request_reversal(two, entry))

    assert results["first"][1][1] == 202
    assert results["second"] == ("refused", 409, "VALIDATION_FAILED") and list(results["second_errors"]) == [
        "transaction_id"
    ]
    assert (
        scalar(observer, "SELECT count(*) FROM ledger_reversalrequest WHERE participant_id = %s", [pk]) == 1
    )
    assert entries(observer, pk, "REVERSAL") == 0
    clean(pk)


@pytest.mark.srs("AT-PAY-16", "FR-LDG-17", scope="infrastructure")
def test_race_7_with_the_precheck_removed_the_partial_unique_index_still_gives_one_request(
    monkeypatch, observer
):
    monkeypatch.setattr(corrections, "open_obstacle", lambda target_id, own_request_id=None: None)
    pk, _ = participant()
    entry = target(pk)
    one, two = coin_manager(), coin_manager()

    results = at_balances(monkeypatch, observer, request_reversal(one, entry), request_reversal(two, entry))

    assert results["first"][1][1] == 202
    assert results["second"] == ("refused", 409, "VALIDATION_FAILED") and list(results["second_errors"]) == [
        "transaction_id"
    ]
    assert (
        scalar(observer, "SELECT count(*) FROM ledger_reversalrequest WHERE participant_id = %s", [pk]) == 1
    )
    clean(pk)


@pytest.mark.srs("AT-PAY-16", "FR-LDG-17", scope="infrastructure")
def test_race_7_mutation_with_the_precheck_and_the_constraint_mapping_removed_fails(monkeypatch, observer):
    monkeypatch.setattr(corrections, "open_obstacle", lambda target_id, own_request_id=None: None)
    monkeypatch.setattr(corrections, "constraint_of", lambda exc: "")
    pk, _ = participant()
    entry = target(pk)
    with pytest.raises(RuntimeError, match="IntegrityError"):
        at_balances(
            monkeypatch,
            observer,
            request_reversal(coin_manager(), entry),
            request_reversal(coin_manager(), entry),
        )


@pytest.mark.srs("AT-PAY-16", "FR-LDG-17", scope="infrastructure")
@pytest.mark.parametrize("first_is_admin", [False, True])
def test_race_8_an_admins_direct_reversal_and_a_coin_managers_request_for_one_entry_give_one_409(
    monkeypatch, observer, first_is_admin
):
    """Whichever commits first wins the entry: a waiting request blocks the Admin's direct reversal, and a
    direct reversal leaves nothing for a request to reverse."""
    pk, _ = participant()
    entry = target(pk)
    admin, clerk = active_admin(), coin_manager()
    first, second = (
        (request_reversal(admin, entry), request_reversal(clerk, entry))
        if first_is_admin
        else (request_reversal(clerk, entry), request_reversal(admin, entry))
    )

    results = at_balances(monkeypatch, observer, first, second)

    assert results["first"][1][1] == (201 if first_is_admin else 202)
    assert results["second"] == ("refused", 409, "VALIDATION_FAILED") and list(results["second_errors"]) == [
        "transaction_id"
    ]
    assert entries(observer, pk, "REVERSAL") == (1 if first_is_admin else 0)
    assert (
        scalar(observer, "SELECT count(*) FROM ledger_reversalrequest WHERE participant_id = %s", [pk]) == 1
    )
    clean(pk)


# --- Race 9: a Coin Manager's request against their demotion --------------------------------------


def _demote(account_id: int, by: int):
    def run():
        return staff_accounts.change_role(
            account_id,
            role=Role.VOLUNTEER,
            reason="Race",
            actor=Account.objects.get(pk=by),
            source_address=None,
        ).pk

    return run


@pytest.mark.srs("FR-RBAC-5", "FR-LDG-16", scope="infrastructure")
def test_race_9_a_request_made_before_the_demotion_is_stored_with_its_role_and_an_admin_still_decides_it(
    monkeypatch, observer
):
    pk, uid = participant()
    clerk, boss = coin_manager(), active_admin()

    results = at_balances(monkeypatch, observer, request_adjustment(clerk, uid), _demote(clerk, boss))

    ref = results["first"][1][0]
    assert results["first"][1][1] == 202
    assert results["second"] == ("ok", clerk)
    assert scalar(observer, "SELECT role FROM accounts_account WHERE id = %s", [clerk]) == "VOLUNTEER"
    assert (
        scalar(observer, "SELECT requested_role FROM ledger_adjustmentrequest WHERE ref = %s", [ref])
        == "COIN_MANAGER"
    )
    assert request_state(observer, ref) == "PENDING_APPROVAL"
    assert committed(decide("approve", boss, ref)) == ("approve", 200)  # decidable by an Admin though demoted
    clean(pk)


@pytest.mark.srs("FR-RBAC-5", "FR-LDG-16", scope="infrastructure")
def test_race_9_a_request_made_after_the_demotion_is_refused_and_writes_nothing(monkeypatch, observer):
    """Mutation (expected, not yet run): reading the actor's role from the request-start instance instead of
    the re-read under G1 stores a demoted actor's request, which fails the zero-row line."""
    pk, uid = participant()
    clerk, boss = coin_manager(), active_admin()

    results = pause_race(
        monkeypatch,
        observer,
        _demote(clerk, boss),
        request_adjustment(clerk, uid),
        owner=staff_accounts,
        name="guard_last_active_admin",
    )

    assert results["first"] == ("ok", clerk)
    assert results["second"] == ("refused", 403, "FORBIDDEN")
    assert (
        scalar(observer, "SELECT count(*) FROM ledger_adjustmentrequest WHERE participant_id = %s", [pk]) == 0
    )
    assert entries(observer, pk, "MANUAL_CREDIT") == 0
    clean(pk)


# --- Race 10: a Coin Manager's request against a threshold change ---------------------------------


@pytest.mark.srs("FR-LDG-16", "FR-CFG-15", scope="infrastructure")
def test_race_10_the_request_is_judged_and_stamped_from_one_version_while_the_threshold_changes(
    monkeypatch, observer
):
    """`first` holds its locks and has not yet read the settings; `second` commits a threshold of 100 through
    `update_settings` (the version moves). The request then reads the version and the threshold in one
    statement: 60 coins are within 100, so it applies at once, stores `threshold_seen` 100 and the new
    version, and the `after` snapshot of that version says 100 (`ledger_verify`'s check, review M-2).
    Mutation (expected, not yet run): reading the version and the threshold in two statements could stamp the
    old version beside the new threshold, which `clean` reports as a mismatch."""
    pk, uid = participant()
    clerk, boss = coin_manager(), active_admin()
    before = scalar(observer, "SELECT version FROM festival_platformsettings WHERE id = 1")

    results = at_balances(
        monkeypatch,
        observer,
        request_adjustment(clerk, uid),
        lambda: set_threshold(100, boss),
        second_blocks=False,
    )

    ref, status, _ = results["first"][1]
    assert (status, results["second"]) == (201, ("ok", "committed"))
    seen, version = observer.execute(
        "SELECT threshold_seen, settings_version FROM ledger_adjustmentrequest WHERE ref = %s", [ref]
    ).fetchone()
    assert (seen, version) == (100, before + 1)
    assert request_state(observer, ref) == "APPLIED" and balance(observer, pk) == 560
    clean(pk)  # threshold_seen equals the snapshot of the version it is stamped with


# --- Review L-4: a decision holds the participant's row from G1 ---------------------------------


@pytest.mark.srs("FR-LDG-16", scope="infrastructure")
@pytest.mark.parametrize("verb", ["approve", "reject", "cancel"])
def test_l_4_every_decision_holds_the_participant_row_for_key_share_while_it_holds_the_request(
    monkeypatch, observer, verb
):
    """The audit row names the participant, so its foreign key would take `FOR KEY SHARE` on the participant
    implicitly, an unheld wait; the decision takes it at G1 instead. A key update of the participant must
    therefore wait for a paused decision. Mutation (expected, not yet run): taking only the actor in
    `_close` (or none in `engine.lock`) lets the key update finish while the decision is paused, and
    `pause_race` reports that it never saw the second operation wait."""
    pk, uid = participant()
    clerk, boss = coin_manager(), active_admin()
    ref = committed(request_adjustment(clerk, uid))[0]

    def key_update():
        with transaction.atomic():
            Account.objects.select_for_update().get(pk=pk)
        return pk

    actor = clerk if verb == "cancel" else boss
    results = at_request(monkeypatch, observer, decide(verb, actor, ref), key_update)

    assert results["first"] == ("ok", (verb, 200)) and results["second"] == ("ok", pk)
    clean(pk)
