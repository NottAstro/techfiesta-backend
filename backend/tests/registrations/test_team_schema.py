# ruff: noqa: E501  (long lines in test data and SQL text)
"""The team tables, CHECKs, indexes, guards and composite keys (4.6c1 plan section 4; ED-07; ED-C19 (c); TD-41 (a),
TD-42; the 4.4b M-1 lesson). Every CHECK is tried with its NULL variants. The migration round trips are the walk's
CP-1 (`TF_ISOLATED_CP1`)."""

from __future__ import annotations

import pytest
from django.db import IntegrityError, InternalError, connection, transaction

from apps.registrations.models import Registration, RegistrationOrder, TeamMembership
from tests.registrations.helpers import fire_deferred
from tests.registrations.team_world import make_team, mark_paid, new_sap, person, slot_of, team_event

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.usefixtures("team_on"),
]


def _world():
    leader, invitee = person(), person()
    team, lead = make_team(leader, team_event(), [invitee.sap_id, new_sap()])
    fire_deferred()
    return leader, invitee, team


def _refuse(sql, params=(), *, exc=(IntegrityError, InternalError)):
    with pytest.raises(exc), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(sql, list(params))


def _constraint(sql, params=()):
    with pytest.raises(IntegrityError) as info, transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(sql, list(params))
    return str(info.value)


@pytest.mark.srs("FR-DATA-3", scope="infrastructure")
def test_a_held_key_survives_no_terminal_state_and_exactly_one_of_account_and_key_is_set_while_live():
    leader, invitee, team = _world()
    held = TeamMembership.objects.get(team=team, held_sap_id__isnull=False)
    for sql in (
        "UPDATE registrations_teammembership SET account_id = %s WHERE id = %s",  # both set while INVITED
    ):
        assert "registrations_membership" in _constraint(sql, [invitee.pk, held.pk])
    # REMOVED with the key still set: the CHECK, never a silent 200
    msg = _constraint(
        "UPDATE registrations_teammembership SET state = 'REMOVED', removed_at = now(), removed_by_id = %s WHERE id = %s",
        [team.leader_id, held.pk],
    )
    assert "registrations_membership_held_shape" in msg
    # neither set while INVITED: NULL variants
    msg = _constraint("UPDATE registrations_teammembership SET held_sap_id = NULL WHERE id = %s", [held.pk])
    assert "registrations_membership_held_shape" in msg


def test_the_slot_state_machine_and_its_once_only_columns_are_enforced_by_the_guard():
    leader, invitee, team = _world()
    slot = slot_of(team, invitee)
    _refuse("UPDATE registrations_teammembership SET invited_by_id = %s WHERE id = %s", [invitee.pk, slot.pk])
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE registrations_teammembership SET state = 'DECLINED', responded_at = now() WHERE id = %s",
            [slot.pk],
        )
    _refuse(
        "UPDATE registrations_teammembership SET state = 'INVITED', responded_at = NULL WHERE id = %s",
        [slot.pk],
    )
    _refuse("UPDATE registrations_teammembership SET state = 'ACCEPTED' WHERE id = %s", [slot.pk])
    _refuse("DELETE FROM registrations_teammembership WHERE id = %s", [slot.pk])
    fire_deferred()  # a TRUNCATE is refused by PostgreSQL itself while trigger events are pending
    _refuse("TRUNCATE registrations_teammembership")
    with (
        connection.cursor() as cursor
    ):  # PostgreSQL's own FK check runs before a TRUNCATE trigger on a referenced table
        cursor.execute(
            "SELECT count(*) FROM pg_trigger WHERE tgname IN ('registrations_team_no_truncate', 'registrations_teammembership_no_truncate')"
        )
        assert cursor.fetchone()[0] == 2


def test_a_team_never_changes_or_goes_and_a_registrations_team_is_frozen():
    leader, invitee, team = _world()
    _refuse("UPDATE registrations_team SET name = 'Other' WHERE id = %s", [team.pk])
    _refuse("DELETE FROM registrations_team WHERE id = %s", [team.pk])
    row = Registration.objects.get(participant=leader)
    _refuse("UPDATE registrations_registration SET team_id = NULL WHERE id = %s", [row.pk])


def test_the_binding_edge_is_the_only_way_an_account_arrives_on_a_slot():
    leader, invitee, team = _world()
    held = TeamMembership.objects.get(team=team, held_sap_id__isnull=False)
    other = person()
    # an account without clearing the key and stamping bound_at: refused
    _refuse("UPDATE registrations_teammembership SET account_id = %s WHERE id = %s", [other.pk, held.pk])
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE registrations_teammembership SET account_id = %s, held_sap_id = NULL, bound_at = now() WHERE id = %s",
            [other.pk, held.pk],
        )
    _refuse("UPDATE registrations_teammembership SET held_sap_id = '12345678' WHERE id = %s", [held.pk])


def test_unique_rules_one_leader_one_accepted_place_per_event_and_the_key_once_per_team():
    leader, invitee, team = _world()
    held = TeamMembership.objects.get(team=team, held_sap_id__isnull=False)
    assert "registrations_membership_held_once" in _constraint(
        "INSERT INTO registrations_teammembership (ref, team_id, event_id, order_id, role, state, held_sap_id, invited_by_id, invited_at) "
        "VALUES ('IV-AAAAAAAA', %s, %s, %s, 'MEMBER', 'INVITED', %s, %s, now())",
        [team.pk, team.event_id, team.order_id, held.held_sap_id, leader.pk],
    )
    assert "registrations_membership_one_" in _constraint(
        "INSERT INTO registrations_teammembership (ref, team_id, event_id, order_id, role, state, account_id, registration_id, responded_at, invited_by_id, invited_at) "
        "SELECT 'IV-AAAAAAAB', team_id, event_id, order_id, 'LEADER', 'ACCEPTED', account_id, registration_id, now(), invited_by_id, now() "
        "FROM registrations_teammembership WHERE team_id = %s AND role = 'LEADER'",
        [team.pk],
    )


def test_the_team_and_member_row_consistency_triggers_fire_at_commit():
    leader, invitee, team = _world()
    order = RegistrationOrder.objects.get()
    # a member row (no reservation) with no accepted slot
    with pytest.raises(IntegrityError), transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL DEFERRED")
            cursor.execute(
                "INSERT INTO registrations_registration (ref, event_id, participant_id, order_id, state, is_paid, event_config_version, team_id, created_at, updated_at) "
                "VALUES ('RG-AAAAAAAA', %s, %s, %s, 'PENDING_PAYMENT', false, 1, %s, now(), now())",
                [team.event_id, invitee.pk, order.pk, team.pk],
            )
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
    # a registration with neither a place nor a team
    assert "registrations_registration_place_shape" in _constraint(
        "INSERT INTO registrations_registration (ref, event_id, participant_id, order_id, state, is_paid, event_config_version, created_at, updated_at) "
        "VALUES ('RG-AAAAAAAB', %s, %s, %s, 'PENDING_PAYMENT', false, 1, now(), now())",
        [team.event_id, invitee.pk, order.pk],
    )


def test_the_held_reason_rules_and_the_confirmed_to_pending_edge_of_ed_c19():
    leader, invitee, team = _world()
    row = Registration.objects.get(participant=leader)
    assert "registrations_registration_held_shape" in _constraint(
        "UPDATE registrations_registration SET held_reason = 'TEAM_SIZE' WHERE id = %s", [row.pk]
    )  # a reason only while PENDING_TEAM_CONFIRMATION
    assert "registrations_registration_held_reason_valid" in _constraint(
        "UPDATE registrations_registration SET state = 'PENDING_TEAM_CONFIRMATION', held_reason = 'NOPE' WHERE id = %s",
        [row.pk],
    )
    mark_paid(team)
    with (
        connection.cursor() as cursor
    ):  # CONFIRMED, then back: nothing in the guards or CHECKs forbids the edge
        cursor.execute(
            "UPDATE registrations_registration SET state = 'CONFIRMED', held_reason = NULL, confirmed_at = paid_at, base_coins_awarded = 0, qr_token = 'ABCDEFGHJKMNPQRSTVWXYZ0001' WHERE id = %s",
            [row.pk],
        )
        cursor.execute(
            "UPDATE registrations_registration SET state = 'PENDING_TEAM_CONFIRMATION', held_reason = 'TEAM_SIZE', held_at = now() WHERE id = %s",
            [row.pk],
        )
    assert Registration.objects.get(pk=row.pk).held_reason == "TEAM_SIZE"
    assert "void_shape" in _constraint(
        "UPDATE registrations_registration SET state = 'VOID', voided_at = now(), void_reason = 'NOPE', held_reason = NULL WHERE id = %s",
        [row.pk],
    )


def test_the_line_item_names_its_team_exactly_when_it_is_a_team_line():
    leader, invitee, team = _world()
    assert "lineitem" in _constraint(
        "INSERT INTO registrations_orderlineitem (order_id, event_id, registration_id, position, fee_amount, participation_mode, event_config_version, created_at) SELECT order_id, event_id, registration_id, 5, 1, 'TEAM', 1, now() FROM registrations_orderlineitem"
    )
    _refuse("UPDATE registrations_orderlineitem SET team_id = NULL")  # append-only


def test_the_partial_indexes_have_their_predicates():
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT indexname, indexdef FROM pg_indexes WHERE tablename = 'registrations_teammembership'"
        )
        defs = dict(cursor.fetchall())
    assert "(state)::text = 'ACCEPTED'" in defs["registrations_membership_one_per_event"]
    assert "held_sap_id IS NOT NULL" in defs["registrations_membership_held_once"]
    assert "registration_id IS NOT NULL" in defs["registrations_membership_registration_key"]
    assert (
        "(role)::text = 'LEADER'" in defs["registrations_membership_one_leader"]
        or "role = 'LEADER'" in defs["registrations_membership_one_leader"]
    )
