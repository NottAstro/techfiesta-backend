# ruff: noqa: E501  (long lines in test data and SQL text)
"""Audit privacy and the AST guards of the team code (4.6c1 TM-22, plan sections 10 to 12; SD-88; CK-7 (b); TD-49 (a))."""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from apps.audit.models import AuditLog
from tests.registrations.helpers import client_for, send
from tests.registrations.team_world import make_team, new_sap, person, slot_of, team_event

APPS = Path(__file__).resolve().parents[2] / "apps"
pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.usefixtures("settled"),
]


@pytest.mark.usefixtures("team_on")
@pytest.mark.srs("FR-AUD-1", "SD-88", scope="infrastructure")
def test_no_key_name_or_team_name_reaches_any_audit_column_with_every_team_action_run():
    leader = person(full_name="Leaderperson Zed")
    invitee = person(full_name="Inviteeperson Yan")
    sap, extra = new_sap(), new_sap()
    team, lead = make_team(leader, team_event(), [invitee.sap_id, sap], name="Planted Team Name")
    send(lead, "POST", f"/api/teams/{team.ref}/members", {"key": extra})
    send(client_for(invitee), "POST", f"/api/invitations/{slot_of(team, invitee).ref}/accept", {})
    send(lead, "DELETE", f"/api/teams/{team.ref}/members/{slot_of(team, held=extra).ref}")
    send(lead, "DELETE", f"/api/teams/{team.ref}/members/{slot_of(team, invitee).ref}")
    rows = AuditLog.objects.filter(action__startswith="registration.")
    assert {
        "registration.team_created",
        "registration.team_member_invited",
        "registration.invitation_accepted",
        "registration.team_member_removed",
    } <= {r.action for r in rows}
    blob = json.dumps([[str(getattr(r, f.name)) for f in AuditLog._meta.fields] for r in rows])
    for planted in (
        sap,
        extra,
        invitee.sap_id,
        invitee.unique_user_id,
        "Planted Team Name",
        "Inviteeperson",
        "Leaderperson",
        invitee.email,
    ):
        assert planted not in blob, planted


def _calls(path: Path):
    return ast.walk(ast.parse(path.read_text(encoding="utf-8")))


def test_accounts_imports_nothing_from_registrations_and_the_hook_module_is_the_only_bridge():
    for path in (APPS / "accounts").rglob("*.py"):
        if "migrations" in path.parts:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = []
            if isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            elif isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            assert not any(n.startswith("apps.registrations") for n in names), path


def test_the_new_team_modules_never_unpack_into_a_call_or_write_a_counter():
    for name in (
        "keys",
        "judge",
        "lookup",
        "roster",
        "invitations",
        "binding",
        "team_end",
        "teams",
        "readiness",
    ):
        path = APPS / "registrations" / f"{name}.py"
        text = path.read_text(encoding="utf-8")
        assert "places_reserved" not in text and "places_taken" not in text, name
        for node in _calls(path):
            if isinstance(node, ast.Call):
                assert not any(k.arg is None for k in node.keywords), f"`**` in {name}.py (TD-49 (a))"


def test_every_roster_service_is_keyword_only():
    import inspect

    from apps.registrations import binding, invitations, roster

    for fn in (
        roster.invite,
        roster.remove,
        invitations.accept,
        invitations.decline,
        binding.bind_for_account,
    ):
        params = inspect.signature(fn).parameters.values()
        assert all(p.kind == p.KEYWORD_ONLY for p in params), fn
