"""T-11 (§A.4; AN-8, AN-8a; ED-33, ED-36): aggregates only, no welfare data, small-cell suppression."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from apps.analytics.reports import common
from tests.accommodation.world import ensure_options, make_application, nmims, set_capacity
from tests.analytics.world import BASE, GROUPS, RECORD_LISTS, admin_api, by_key, fetch, group, seed_world

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]
ROOT = Path(__file__).resolve().parents[2] / "apps" / "analytics"
FORBIDDEN_NAMES = ("OccupantWelfare", "WelfareAccessNote", "ParticipantGender")
FORBIDDEN_TABLES = (
    "accommodation_occupantwelfare",
    "accommodation_welfareaccessnote",
    "accommodation_participantgender",
)
PERSONAL_KEYS = {"email", "mobile", "sap_id", "sap", "full_name", "college", "campus", "phone", "emergency"}


def test_no_analytics_file_touches_the_welfare_tables_or_module():
    for path in ROOT.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert "accommodation.welfare" not in text and "accommodation import welfare" not in text, path
        for token in (*FORBIDDEN_NAMES, *FORBIDDEN_TABLES):
            assert token not in text, (path, token)


def walk_keys(node):
    if isinstance(node, dict):
        for key, child in node.items():
            yield key
            yield from walk_keys(child)
    elif isinstance(node, list):
        for child in node:
            yield from walk_keys(child)


@pytest.mark.srs("NFR-PRIV-1")
def test_no_personal_value_or_key_appears_in_any_analytics_response():
    seed_world()
    api = admin_api()
    bodies = [group(api, g) for g in GROUPS]
    bodies += [
        fetch(api, p)
        for p in (
            "funnel",
            "circulation",
            "holds",
            "staff-activity",
            "coin-managers",
            "indicators",
            "oversight",
            "redemptions",
            "issued-coins",
            *RECORD_LISTS,
        )
    ]
    from apps.accounts.models import Account

    personal = set()
    for account in Account.objects.filter(role="PARTICIPANT"):
        personal |= {account.email, account.sap_id or "", account.mobile or ""}
    staff_names = set(Account.objects.exclude(role="PARTICIPANT").values_list("full_name", flat=True))
    personal |= (
        set(Account.objects.filter(role="PARTICIPANT").values_list("full_name", flat=True)) - staff_names
    )
    personal.discard("")
    for body in bodies:
        assert not (set(walk_keys(body)) & PERSONAL_KEYS)
        text = json.dumps(body)
        for value in personal:
            assert value not in text, value
        assert not re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", text)  # no email address anywhere


def housed(counts: dict[str, int]):
    ensure_options()
    for code in counts:  # 4.13d: a limit per gender; these counts are larger than the builder's default
        set_capacity(1000, code)
    for code, n in counts.items():
        while n > 0:  # an application holds at most four people
            size = min(4, n)
            make_application(
                nmims(), tuple(nmims() for _ in range(size - 1)), state="CONFIRMED", gender_id=code
            )
            n -= size


@pytest.mark.parametrize("count,shown", [(1, "<5"), (4, "<5"), (5, 5)])
def test_a_gender_count_below_five_is_suppressed_with_its_complement(count, shown):
    housed({"TEST_G1": count, "TEST_G2": 6})
    body = group(admin_api(), "accommodation")
    figs = by_key(body)
    assert figs["accommodation.housed.gender.TEST_G1"]["value"] == shown
    if shown == "<5":
        # the complement cannot be subtracted out: the other visible cell is hidden too
        assert figs["accommodation.housed.gender.TEST_G2"]["value"] == "suppressed"
        for key in ("TEST_G1", "TEST_G2"):
            assert figs[f"accommodation.housed.gender.{key}"]["drill"] is None
    else:
        assert figs["accommodation.housed.gender.TEST_G2"]["value"] == 6
    assert not any("gender" in str(f["drill"]) for f in body["figures"] if f["drill"])


def test_suppress_split_rules_and_a_null_gender_is_kept_and_counted():
    # a complement is marked "suppressed", never "<5": the 7 is not below 5
    shown, total_ok = common.suppress_split({"A": 2, "B": 9, None: 7})
    assert shown == {"A": "<5", "B": 9, None: "suppressed"} and total_ok
    shown, total_ok = common.suppress_split({"A": 3, "B": 0})
    assert shown == {"A": "<5", "B": 0} and total_ok is False
    shown, total_ok = common.suppress_split({None: 3, "B": 8})
    assert shown == {None: "<5", "B": "suppressed"} and total_ok is False  # nothing visible: hide the total
    shown, total_ok = common.suppress_split({"A": 5, "B": 6})
    assert shown == {"A": 5, "B": 6} and total_ok


def test_a_small_cell_is_never_recoverable_from_the_visible_cells_or_the_total():
    # M1 (review): {M:50, F:1, X:1}: both small cells and the large one are hidden
    shown, total_ok = common.suppress_split({"M": 50, "F": 1, "X": 1})
    assert shown == {"M": "suppressed", "F": "<5", "X": "<5"} and total_ok is False
    # {A:4, B:4, C:20}: two hidden 4s would be pinned by the total (28 - 20 = 8): C and the total are hidden
    shown, total_ok = common.suppress_split({"A": 4, "B": 4, "C": 20})
    assert shown == {"A": "<5", "B": "<5", "C": "suppressed"} and total_ok is False
    # with a second visible cell the total may show: the hidden pair cannot be separated from the complement
    shown, total_ok = common.suppress_split({"A": 4, "B": 4, "C": 20, "D": 30})
    assert shown["C"] == "suppressed" and shown["D"] == 30 and total_ok is True


@pytest.mark.parametrize("cells", [{"M": 50, "F": 1, "X": 1}, {"A": 4, "B": 4, "C": 20}])
def test_the_accommodation_group_applies_the_complement_rule(cells):
    from apps.accommodation.models import GenderOption

    ensure_options()
    GenderOption.objects.get_or_create(
        code="TEST_G3",
        defaults={"label": "Test group three", "display_order": 3, "active": True, "version": 1},
    )
    housed(dict(zip(("TEST_G1", "TEST_G2", "TEST_G3"), cells.values(), strict=True)))
    body = group(admin_api(), "accommodation")
    figs = by_key(body)
    shown = [f["value"] for k, f in figs.items() if k.startswith("accommodation.housed.gender.")]
    assert set(shown) <= {"<5", "suppressed"}
    assert (
        figs["accommodation.housed"]["value"] == "suppressed"
        and figs["accommodation.housed"]["drill"] is None
    )


def test_the_routes_are_documented_as_admin_only_base():
    assert BASE == "/api/admin/analytics"
