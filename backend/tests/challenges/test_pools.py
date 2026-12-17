# ruff: noqa: S101, E501
"""Challenge pools, fee rules and the approval chain (slice 4.9a; SRS §8.2 to §8.4, FR-CHL-1 to 7f,
FR-DATA-11d; AT-CHL-02, 05a, 05b, 05c, 08a, 08b, 23, 24). Synthetic fixtures only."""

from __future__ import annotations

import pytest
from django.db import IntegrityError, connection, transaction

from apps.accounts.integrity import constraint_name
from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.challenges.models import ChallengeDefinition, ChallengePool, ChallengePoolVersion, PoolState
from apps.events.models import RegisterableEvent
from apps.festival import days as festival_days
from tests.challenges.world import POOLS
from tests.sidequest.world import person

pytestmark = pytest.mark.django_db


def detail(world, pool):
    return world.call(world.admin, "GET", f"{POOLS}/{pool['ref']}")["pool"]


# --- The acceptance cases ------------------------------------------------------------------------------------


@pytest.mark.srs(
    "AT-CHL-02", scope="infrastructure"
)  # activation; the assignment half is in test_assignments
def test_at_chl_02_an_unapproved_pool_cannot_be_activated(world):
    pool = world.add(world.pool())
    world.act(pool, "activate", status=409)
    pool = world.act(pool, "submit", by=world.sqm)
    world.act(pool, "activate", status=409)
    assert ChallengePool.objects.get(ref=pool["ref"]).state == PoolState.PENDING_APPROVAL


@pytest.mark.srs("AT-CHL-05a")
@pytest.mark.srs("FR-CHL-7e", scope="infrastructure")
def test_at_chl_05a_a_paid_challenge_with_a_fee_of_zero_is_refused_at_configuration(world):
    pool = world.pool()
    body = world.add(pool, is_free=False, acceptance_fee=0, status=400)
    assert "acceptance_fee" in body["errors"]
    assert not ChallengeDefinition.objects.exists()


@pytest.mark.srs("AT-CHL-05b")
@pytest.mark.srs("FR-CHL-7f", scope="infrastructure")
def test_at_chl_05b_a_challenge_with_neither_blocks_approval_and_is_named(world):
    pool = world.add(world.pool(), name="Left unset", is_free=...)
    pool = world.act(pool, "submit", by=world.sqm)
    body = world.act(pool, "approve", status=400)
    ref = pool["definitions"][0]["ref"]
    assert "Left unset" in body["errors"][f"definitions.{ref}"]
    assert ChallengePool.objects.get(ref=pool["ref"]).state == PoolState.PENDING_APPROVAL
    assert not ChallengePoolVersion.objects.exists()


@pytest.mark.srs("AT-CHL-05c")
@pytest.mark.srs("FR-CHL-7d", scope="infrastructure")
@pytest.mark.parametrize("fee", [2.5, "3", True, -1])
def test_at_chl_05c_a_fee_that_is_not_a_whole_number_of_coins_is_refused(world, fee):
    body = world.add(world.pool(), is_free=False, acceptance_fee=fee, status=400)
    assert "acceptance_fee" in body["errors"]
    assert not ChallengeDefinition.objects.exists()


@pytest.mark.srs("AT-CHL-08a")
@pytest.mark.srs("FR-CHL-7", "FR-CHL-7a", scope="infrastructure")
def test_at_chl_08a_a_proposed_fee_has_no_effect_until_admin_approves(world):
    pool = world.add(world.pool(), is_free=False, acceptance_fee=5)
    pool = world.act(pool, "submit", by=world.sqm)
    assert pool["state"] == "PENDING_APPROVAL"
    assert pool["last_approved"] is None
    world.act(pool, "activate", by=world.sqm, status=409)


@pytest.mark.srs("AT-CHL-08b")
@pytest.mark.srs("FR-CHL-7b", scope="infrastructure")
def test_at_chl_08b_changing_a_fee_returns_an_approved_pool_to_pending(world):
    pool = world.approved(is_free=False, acceptance_fee=3)
    pool = world.act(pool, "activate", by=world.sqm)
    ref = pool["definitions"][0]["ref"]
    changed = world.call(
        world.sqm,
        "PATCH",
        f"{POOLS}/{pool['ref']}/definitions/{ref}",
        {"version": pool["version"], "acceptance_fee": 4},
    )["pool"]
    assert changed["state"] == "PENDING_APPROVAL"
    assert changed["approved_at"] is None and changed["activated_at"] is None
    assert changed["version"] == pool["version"] + 1
    # what Admin approved stays on record, with the old fee
    assert changed["last_approved"]["definitions"][0]["acceptance_fee"] == 3


@pytest.mark.parametrize(
    "change",
    [{"reward_coins": 90}, {"completion_offset_minutes": 45}, {"description": "Other."}],
    ids=["reward", "deadline", "description"],
)
def test_any_participant_facing_change_returns_an_approved_pool_to_pending(world, change):
    pool = world.approved()
    ref = pool["definitions"][0]["ref"]
    changed = world.call(
        world.coin,
        "PATCH",
        f"{POOLS}/{pool['ref']}/definitions/{ref}",
        {"version": pool["version"], **change},
    )["pool"]
    assert changed["state"] == "PENDING_APPROVAL"


@pytest.mark.srs("AT-CHL-23")
@pytest.mark.srs("FR-CHL-7a", scope="infrastructure")
def test_at_chl_23_approval_covers_the_pool_its_rewards_and_its_fees_as_one_package(world):
    pool = world.add(world.pool(), name="Paid one", is_free=False, acceptance_fee=3, reward_coins=20)
    pool = world.add(pool, name="Free one", reward_coins=5)
    pool = world.act(pool, "submit", by=world.sqm)
    approved = world.act(pool, "approve")
    assert approved["state"] == "APPROVED"
    version = ChallengePoolVersion.objects.get()
    assert version.version == approved["version"]
    assert version.approved_by_id == world.admin.pk
    assert [(d["name"], d["acceptance_fee"], d["reward_coins"]) for d in version.snapshot["definitions"]] == [
        ("Paid one", 3, 20),
        ("Free one", 0, 5),
    ]
    assert AuditLog.objects.filter(action="challenges.pool_approved", target_id=approved["ref"]).exists()


@pytest.mark.srs("AT-CHL-24")
@pytest.mark.srs("FR-CHL-3", scope="infrastructure")
def test_at_chl_24_a_sidequest_manager_cannot_approve_their_own_pool(world):
    pool = world.add(world.pool(by=world.sqm), by=world.sqm)
    pool = world.act(pool, "submit", by=world.sqm)
    world.act(pool, "approve", by=world.sqm, status=403)
    world.act(pool, "reject", by=world.sqm, reason="no", status=403)
    assert ChallengePool.objects.get(ref=pool["ref"]).state == PoolState.PENDING_APPROVAL


# --- Permissions ---------------------------------------------------------------------------------------------


def test_who_may_manage_approve_and_activate(world):
    pool = world.add(world.pool(by=world.coin), by=world.coin)
    pool = world.act(pool, "submit", by=world.coin)
    world.act(pool, "approve", by=world.coin, status=403)
    pool = world.act(pool, "approve")
    world.act(pool, "activate", by=world.coin, status=403)
    world.act(pool, "retire", by=world.coin, status=403)
    for outsider in (world.coordinator, person(Role.VOLUNTEER), person(Role.PARTICIPANT, sap=True)):
        world.call(outsider, "GET", POOLS, status=403)
        world.call(outsider, "GET", f"{POOLS}/{pool['ref']}", status=403)
        world.call(outsider, "POST", POOLS, {"name": "x", "festival_day": 1}, status=403)


def test_an_account_that_is_not_signed_in_is_refused(client):
    assert client.get(POOLS).status_code == 401


# --- Versions, states and the one active pool ------------------------------------------------------------


def test_a_stale_version_cannot_approve_terms_the_admin_has_not_seen(world):
    pool = world.add(world.pool())
    seen = world.act(pool, "submit", by=world.sqm)
    ref = seen["definitions"][0]["ref"]
    world.call(
        world.sqm,
        "PATCH",
        f"{POOLS}/{seen['ref']}/definitions/{ref}",
        {"version": seen["version"], "reward_coins": 500},
    )
    body = world.act(seen, "approve", status=409)
    assert body["reason"] == "STALE_VERSION"


def test_rejection_needs_a_reason_and_returns_the_pool_to_draft(world):
    pool = world.act(world.add(world.pool()), "submit", by=world.sqm)
    world.act(pool, "reject", reason="", status=400)
    rejected = world.act(pool, "reject", reason="The reward is too high.")
    assert rejected["state"] == "DRAFT"
    assert rejected["rejection_reason"] == "The reward is too high."


def test_only_one_pool_is_active_for_a_day(world):
    first = world.act(world.approved(), "activate")
    second = world.approved()
    body = world.act(second, "activate", status=409)
    assert body["reason"] == "ALREADY_ACTIVE"
    world.act(first, "retire", by=world.sqm)
    assert world.act(second, "activate")["state"] == "ACTIVE"


def test_a_retired_pool_cannot_be_changed(world):
    pool = world.act(world.approved(), "retire")
    world.add(pool, status=409)


def test_an_empty_pool_cannot_be_submitted(world):
    world.act(world.pool(), "submit", by=world.sqm, status=400)


def test_apply_fee_writes_every_active_challenge(world):
    pool = world.add(world.add(world.pool(), name="One"), name="Two", is_free=...)
    changed = world.act(pool, "apply-fee", by=world.sqm, is_free=False, acceptance_fee=7)
    assert [(d["is_free"], d["acceptance_fee"]) for d in changed["definitions"]] == [(False, 7), (False, 7)]
    world.act(changed, "apply-fee", by=world.sqm, is_free=False, status=400)
    world.act(changed, "apply-fee", by=world.sqm, is_free=True, acceptance_fee=1, status=400)


def test_making_a_paid_challenge_free_sets_its_fee_to_zero(world):
    pool = world.add(world.pool(), is_free=False, acceptance_fee=4)
    ref = pool["definitions"][0]["ref"]
    changed = world.call(
        world.sqm,
        "PATCH",
        f"{POOLS}/{pool['ref']}/definitions/{ref}",
        {"version": pool["version"], "is_free": True},
    )["pool"]
    assert changed["definitions"][0]["acceptance_fee"] == 0


@pytest.mark.parametrize(
    ("fields", "field"),
    [
        ({"completion_offset_minutes": 10}, "completion_offset_minutes"),
        ({"requires_registration": True}, "required_event_id"),
        ({"requires_payment": True}, "requires_registration"),
        ({"verification_method": "AUTOMATIC"}, "verification_method"),
        ({"requires_evidence": True}, "requires_evidence"),
        ({"verification_method": "EVIDENCE_REVIEWED"}, "requires_evidence"),
        ({"reward_coins": 0}, "reward_coins"),
        ({"acceptance_offset_minutes": 0}, "acceptance_offset_minutes"),
        ({"required_event_id": 999999}, "required_event_id"),
        ({"eligibility_rules": {"nonsense": 1}}, "eligibility_rules.nonsense"),
    ],
)
def test_terms_that_contradict_each_other_are_refused(world, fields, field):
    body = world.add(world.pool(), status=400, **fields)
    assert field in body["errors"]
    assert not ChallengeDefinition.objects.exists()


def test_a_payment_requirement_needs_a_paid_event(world):
    from tests.attendance.helpers import live_event

    free = live_event()
    RegisterableEvent.objects.filter(pk=free.pk).update(fee_type="FREE", fee_amount=0)
    body = world.add(
        world.pool(),
        requires_registration=True,
        requires_payment=True,
        required_event_id=free.pk,
        status=400,
    )
    assert "required_event_id" in body["errors"]
    RegisterableEvent.objects.filter(pk=free.pk).update(fee_type="PAID", fee_amount=10_000)
    world.add(world.pool(), requires_registration=True, requires_payment=True, required_event_id=free.pk)


def test_a_festival_day_with_a_pool_is_reported_as_referenced(world):
    pool = world.pool(day=2)
    found = [check([2]) for check in festival_days._REFERENCE_CHECKS]
    assert {2: [f"Challenge pool {pool['ref']}"]} in found


# --- The database holds the invariant without the service -------------------------------------------------


def refused(write, constraint: str) -> None:
    with pytest.raises(IntegrityError) as caught, transaction.atomic():
        write()
    assert constraint_name(caught.value) == constraint


def test_the_database_refuses_to_approve_a_pool_with_an_undecided_fee(world):
    pool = world.act(world.add(world.pool(), is_free=...), "submit", by=world.sqm)
    row = ChallengePool.objects.get(ref=pool["ref"])
    refused(
        lambda: ChallengePool.objects.filter(pk=row.pk).update(
            state="APPROVED", approved_by=world.admin, approved_at=row.created_at
        ),
        "challenges_pool_fees_valid",
    )


@pytest.mark.parametrize(
    "terms",
    [{"is_free": None, "acceptance_fee": None}, {"is_free": True, "acceptance_fee": None}],
    ids=["undecided", "free-without-a-fee"],
)
def test_the_database_refuses_an_invalid_fee_inside_an_approved_pool(world, terms):
    world.approved()
    refused(lambda: ChallengeDefinition.objects.update(**terms), "challenges_def_pool_approved")


def test_the_database_refuses_a_fee_that_contradicts_is_free(world):
    world.add(world.pool())
    refused(
        lambda: ChallengeDefinition.objects.update(is_free=False, acceptance_fee=0),
        "challenges_def_fee_matches_is_free",
    )


def test_the_approved_snapshot_cannot_be_changed_even_by_the_runtime_role(world, as_runtime_role):
    world.approved()
    for statement in (
        "UPDATE challenges_challengepoolversion SET version = 99",
        "DELETE FROM challenges_challengepoolversion",
    ):
        with pytest.raises(Exception, match="append-only|permission denied"), transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(statement)
        with as_runtime_role():
            with pytest.raises(Exception, match="permission denied"), transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(statement)


# --- What the approver is shown -----------------------------------------------------------------------------


def edit(world, pool, ref, *, by=None, status=200, **change):
    data = world.call(
        by or world.sqm,
        "PATCH",
        f"{POOLS}/{pool['ref']}/definitions/{ref}",
        {"version": pool["version"], **change},
        status=status,
    )
    return data.get("pool", data)


@pytest.mark.parametrize(
    ("change", "label"),
    [
        ({"eligibility_rules": {"years": ["3"]}}, "Who may receive it"),
        ({"description": "Something else."}, "Description"),
        ({"failure_conditions": "Other."}, "Failure conditions"),
        ({"acceptance_offset_minutes": 20}, "Accept within"),
        ({"verification_method": "EVIDENCE_REVIEWED", "requires_evidence": True}, "Verification"),
    ],
    ids=["eligibility", "description", "failure", "accept-window", "method"],
)
def test_every_changed_term_is_named_to_the_approver(world, change, label):
    pool = world.approved()
    assert pool["changes"] == []
    changed = edit(world, pool, pool["definitions"][0]["ref"], **change)
    assert changed["state"] == "PENDING_APPROVAL"
    assert any(line.startswith(f"Visit the stall: {label} was") for line in changed["changes"])


def test_an_added_a_withdrawn_and_a_moved_challenge_are_named_to_the_approver(world):
    pool = world.approved()
    pool = world.add(pool, name="Second")
    pool = edit(world, pool, pool["definitions"][0]["ref"], active=False)
    pool = world.call(
        world.sqm, "PATCH", f"{POOLS}/{pool['ref']}", {"version": pool["version"], "festival_day": 2}
    )["pool"]
    assert pool["changes"] == [
        "Festival day: was 1, now 2",
        "Second: new in this pool",
        "Visit the stall: no longer offered",
    ]


def test_the_detail_describes_every_term(world):
    pool = world.add(world.pool(), eligibility_rules={"participant_types": ["NMIMS"], "years": ["3"]})
    described = dict(pool["definitions"][0]["described"])
    assert described["Who may receive it"] == "NMIMS only; year 3"
    assert set(described) == {
        "Name",
        "Description",
        "Failure conditions",
        "Who may receive it",
        "Acceptance fee",
        "Reward",
        "Accept within",
        "Complete within",
        "Verification",
        "Required event",
        "Needs",
    }


# --- An edit of nothing -------------------------------------------------------------------------------------


def test_an_edit_that_changes_nothing_leaves_an_active_pool_in_use(world):
    pool = world.act(world.approved(is_free=False, acceptance_fee=3), "activate")
    ref = pool["definitions"][0]["ref"]
    edit(world, pool, ref, by=world.coin, status=400, reward_coins=8, acceptance_fee=3)
    world.call(
        world.coin,
        "PATCH",
        f"{POOLS}/{pool['ref']}",
        {"version": pool["version"], "name": pool["name"], "festival_day": 1},
        status=400,
    )
    world.act(pool, "apply-fee", by=world.coin, is_free=False, acceptance_fee=3, status=400)
    row = ChallengePool.objects.get(ref=pool["ref"])
    assert (row.state, row.version) == (PoolState.ACTIVE, pool["version"])


def test_apply_fee_records_references_as_values_never_as_audit_keys(world):
    pool = world.add(world.pool())
    ChallengeDefinition.objects.update(ref="CD-PWDPWDPW")
    pool = detail(world, pool)
    world.act(pool, "apply-fee", by=world.sqm, is_free=False, acceptance_fee=2)


def test_every_version_checked_action_refuses_a_stale_version(world):
    pool = world.act(world.approved(), "activate")
    stale = {**pool, "version": pool["version"] - 1}
    for action, extra in (
        ("activate", {}),
        ("retire", {}),
        ("approve", {}),
        ("submit", {}),
        ("reject", {"reason": "No."}),
        ("apply-fee", {"is_free": True}),
    ):
        assert world.act(stale, action, status=409, **extra)["reason"] == "STALE_VERSION"
    body = world.call(
        world.sqm,
        "PATCH",
        f"{POOLS}/{pool['ref']}",
        {"version": stale["version"], "name": "Other"},
        status=409,
    )
    assert body["reason"] == "STALE_VERSION"


def test_no_role_outside_the_three_reaches_any_write(world):
    pool = world.add(world.pool())
    ref = pool["definitions"][0]["ref"]
    base = f"{POOLS}/{pool['ref']}"
    routes = [("PATCH", base), ("POST", f"{base}/definitions"), ("PATCH", f"{base}/definitions/{ref}")]
    routes += [
        ("POST", f"{base}/{a}") for a in ("apply-fee", "submit", "approve", "reject", "activate", "retire")
    ]
    for outsider in (world.coordinator, person(Role.VOLUNTEER), person(Role.PARTICIPANT, sap=True)):
        for method, path in routes:
            world.call(outsider, method, path, {"version": pool["version"]}, status=403)
    world.call(
        world.coin, "POST", f"{base}/reject", {"version": pool["version"], "reason": "No."}, status=403
    )


# --- The database keeps an approval honest -------------------------------------------------------------------


@pytest.mark.parametrize(
    "terms",
    [{"reward_coins": 900}, {"description": "Changed."}, {"eligibility_rules": {}}, {"active": False}],
    ids=["reward", "description", "eligibility", "withdrawn"],
)
def test_the_database_refuses_any_change_to_a_challenge_of_an_active_pool(world, terms):
    world.act(world.approved(), "activate")
    refused(lambda: ChallengeDefinition.objects.update(**terms), "challenges_def_pool_approved")


def test_the_database_refuses_to_add_or_remove_a_challenge_of_an_approved_pool(world):
    world.approved()
    row = ChallengeDefinition.objects.get()
    refused(lambda: ChallengeDefinition.objects.all().delete(), "challenges_def_pool_approved")
    row.pk, row.ref = None, "CD-ADDED000"
    refused(lambda: row.save(force_insert=True), "challenges_def_pool_approved")


def test_the_database_holds_the_approval_chain_and_the_approved_terms(world):
    draft = world.add(world.pool())
    rows = ChallengePool.objects.filter(ref=draft["ref"])
    stamp = {"approved_by": world.admin, "approved_at": rows.get().created_at}
    for state in ("APPROVED", "ACTIVE"):
        refused(lambda state=state: rows.update(state=state, **stamp), "challenges_pool_transition")
    approved = world.approved()
    rows = ChallengePool.objects.filter(ref=approved["ref"])
    for change in (
        {"name": "Other"},
        {"festival_day": 2},
        {"version": approved["version"] + 1},
        {"version": 1},
    ):
        refused(lambda change=change: rows.update(**change), "challenges_pool_terms_frozen")


def test_an_approval_without_its_snapshot_is_refused_at_commit(world):
    pool = world.act(world.add(world.pool()), "submit", by=world.sqm)
    rows = ChallengePool.objects.filter(ref=pool["ref"])

    def approve_without_a_snapshot():
        rows.update(state="APPROVED", approved_by=world.admin, approved_at=rows.get().created_at)
        with connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")

    refused(approve_without_a_snapshot, "challenges_pool_snapshot_required")


@pytest.mark.parametrize("day", [None, "1", 99], ids=["null", "text", "no-such-day"])
def test_a_day_that_is_not_a_festival_day_is_refused_on_edit(world, day):
    pool = world.approved()
    body = world.call(
        world.sqm,
        "PATCH",
        f"{POOLS}/{pool['ref']}",
        {"version": pool["version"], "festival_day": day},
        status=400,
    )
    assert "festival_day" in body["errors"]
    assert ChallengePool.objects.get(ref=pool["ref"]).state == PoolState.APPROVED


def test_a_switch_to_another_event_with_the_same_title_is_named_to_the_approver(world):
    from tests.attendance.helpers import live_event

    one, two = live_event("Same title"), live_event("Same title")
    pool = world.approved(requires_registration=True, required_event_id=one.pk)
    changed = edit(world, pool, pool["definitions"][0]["ref"], required_event_id=two.pk)
    assert changed["changes"] == [
        f"Visit the stall: Required event was “Same title (#{one.pk})”, now “Same title (#{two.pk})”"
    ]
