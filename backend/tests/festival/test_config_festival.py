# ruff: noqa: S101  (test assertions)
"""The 4.1 calendar, day labels, info and social links through `PATCH /api/admin/config` (4.1 plan 5.4, 5.6).

FR-SYS-4, FR-SYS-5, FR-SYS-6, FR-CFG-12 (4.1 rows, Partial), DP-2..DP-6, S-2, S-3 through the real endpoint.
"""

from __future__ import annotations

import json
import re

import pytest
from django.db import DatabaseError, connection, transaction

from apps.festival import days
from apps.festival.models import MAX_FESTIVAL_DAYS, FestivalDay, PlatformSettings, PlatformSettingsHistory
from tests.festival.fest_helpers import CONFIG, admin_client, config_changes, configure, configured, refused

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

CHECK_VIOLATION = "23514"
FOUR_DAYS = {"festival_start_date": "2027-02-18", "festival_end_date": "2027-02-21"}


def _nothing_written(version: int = 1) -> None:
    assert PlatformSettings.objects.get().version == version
    assert PlatformSettingsHistory.objects.count() == version
    assert config_changes().count() == version - 1


# --- FR-SYS-4: every item can be set and read back ----------------------------------------------------------


@pytest.mark.srs("FR-SYS-4")
def test_every_fr_sys_4_item_can_be_set_and_read_back():
    client = admin_client()
    configured(
        client,
        {**FOUR_DAYS, "provisional_timings": False, "day_labels": ["Opening", None, "Quiz day", "Finale"]},
    )
    body = client.get(CONFIG).json()
    config = body["config"]
    assert (config["festival_start_date"], config["festival_end_date"]) == ("2027-02-18", "2027-02-21")
    assert config["provisional_timings"] is False
    assert config["day_labels"] == ["Opening", None, "Quiz day", "Finale"]
    assert body["days"] == [
        {"day": 1, "date": "2027-02-18", "label": "Opening"},
        {"day": 2, "date": "2027-02-19", "label": None},
        {"day": 3, "date": "2027-02-20", "label": "Quiz day"},
        {"day": 4, "date": "2027-02-21", "label": "Finale"},
    ]


@pytest.mark.srs("FR-CFG-12", scope="infrastructure")
def test_the_4_1_rows_default_to_unset_and_provisional():
    row = PlatformSettings.objects.get()
    assert (row.festival_start_date, row.festival_end_date) == (None, None)
    assert row.provisional_timings is True  # FR-SYS-4 [SRS]: provisional until confirmed
    assert row.social_links == []
    assert not FestivalDay.objects.exists()


@pytest.mark.srs("FR-CFG-12", scope="infrastructure")
def test_an_admin_can_edit_every_4_1_row():
    client = admin_client()
    body = configured(
        client,
        {
            **FOUR_DAYS,
            "festival_name": "  Techfiesta  ",
            "edition": "26",
            "theme": "Theme",
            "tagline": "Tagline",
            "former_name": "Old Name",
            "host": "A host",
            "city": "A city",
            "contact_email": "Info@Example.COM",
            "social_links": [{"label": " Instagram ", "url": "https://example.test/tf"}],
        },
    )["config"]
    assert body["festival_name"] == "Techfiesta"  # trimmed
    assert body["contact_email"] == "info@example.com"  # lower-cased
    assert body["social_links"] == [{"label": "Instagram", "url": "https://example.test/tf"}]


# --- FR-SYS-5: the day count derives from the dates ---------------------------------------------------------

SPANS = [
    ("2027-02-18", "2027-02-18", 1),
    ("2027-02-18", "2027-02-20", 3),
    ("2027-02-18", "2027-02-21", 4),
    ("2027-01-01", "2027-01-31", 31),  # the cap itself
    ("2027-02-26", "2027-03-02", 5),  # month end
    ("2026-12-30", "2027-01-02", 4),  # year end
    ("2028-02-27", "2028-03-01", 4),  # leap day
]


@pytest.mark.srs("FR-SYS-5")
@pytest.mark.parametrize(("start", "end", "count"), SPANS)
def test_the_day_count_and_dates_derive_from_the_two_dates(start, end, count):
    client = admin_client()
    body = configured(client, {"festival_start_date": start, "festival_end_date": end})
    assert [d["day"] for d in body["days"]] == list(range(1, count + 1))
    assert body["days"][0]["date"] == start and body["days"][-1]["date"] == end
    assert FestivalDay.objects.count() == count


@pytest.mark.srs("FR-SYS-5")
def test_a_32_day_span_is_refused_and_nothing_is_written():
    """Mutation: raise the cap above 31 in `days.span_problem`."""
    client = admin_client()
    body = refused(
        configure(client, {"festival_start_date": "2027-01-01", "festival_end_date": "2027-02-01"})
    )
    assert "festival_end_date" in body["errors"]
    _nothing_written()


@pytest.mark.srs("FR-SYS-5")
def test_the_database_refuses_a_32_day_span_on_the_span_cap_constraint():
    """Mutation: drop `festival_ps_span_cap` (C 4.1-2)."""
    ok = "UPDATE festival_platformsettings SET festival_start_date = '2027-01-01', festival_end_date = %s"
    with pytest.raises(DatabaseError) as raised, transaction.atomic():
        connection.cursor().execute(ok, ["2027-02-01"])
    assert getattr(raised.value.__cause__, "sqlstate", None) == CHECK_VIOLATION
    assert "festival_ps_span_cap" in str(raised.value)
    with transaction.atomic():  # 31 days is accepted
        connection.cursor().execute(ok, ["2027-01-31"])


# --- FR-SYS-6 and DP-1..DP-3 --------------------------------------------------------------------------------


@pytest.mark.srs("FR-SYS-6")
def test_a_start_date_alone_publishes_no_days_until_the_end_date_is_set():
    client = admin_client()
    body = configured(client, {"festival_start_date": "2027-02-18"})
    assert body["days"] == [] and body["config"]["day_labels"] == []
    assert not FestivalDay.objects.exists()
    body = configured(client, {"festival_end_date": "2027-02-19"})  # nothing else changes
    assert [d["date"] for d in body["days"]] == ["2027-02-18", "2027-02-19"]
    assert body["config"]["festival_start_date"] == "2027-02-18"


@pytest.mark.srs("FR-SYS-6")
def test_an_end_date_without_a_start_date_is_refused():
    client = admin_client()
    body = refused(configure(client, {"festival_end_date": "2027-02-19"}))
    assert body["errors"] == {"festival_end_date": "Set the start date first."}
    _nothing_written()


@pytest.mark.srs("FR-SYS-4")
def test_an_end_date_before_the_start_date_is_refused():
    client = admin_client()
    body = refused(
        configure(client, {"festival_start_date": "2027-02-18", "festival_end_date": "2027-02-17"})
    )
    assert body["errors"] == {"festival_end_date": "Must not be before the start date."}
    _nothing_written()


@pytest.mark.srs("FR-SYS-4")
def test_moving_only_the_start_past_a_stored_end_is_refused():
    client = admin_client()
    configured(client, FOUR_DAYS)
    refused(configure(client, {"festival_start_date": "2027-03-01"}))
    assert PlatformSettings.objects.get().festival_start_date.isoformat() == "2027-02-18"


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE festival_platformsettings SET festival_end_date = '2027-02-19'",  # end without start (DP-3)
        "UPDATE festival_platformsettings SET festival_start_date = '2027-02-19',"
        " festival_end_date = '2027-02-18'",
    ],
)
def test_the_database_backs_the_calendar_rules(statement):
    with pytest.raises(DatabaseError) as raised, transaction.atomic():
        connection.cursor().execute(statement)
    assert getattr(raised.value.__cause__, "sqlstate", None) == CHECK_VIOLATION


# --- Day labels: DP-5, DP-6, S-3 ----------------------------------------------------------------------------


@pytest.mark.srs("FR-SYS-4")
def test_labels_survive_a_start_date_shift_that_keeps_the_count():
    """Mutation: rewrite the day rows on every date change (S-3)."""
    client = admin_client()
    configured(client, {**FOUR_DAYS, "day_labels": ["A", "B", None, "D"]})
    ids = list(FestivalDay.objects.order_by("day_number").values_list("pk", flat=True))
    body = configured(client, {"festival_start_date": "2027-03-04", "festival_end_date": "2027-03-07"})
    assert body["config"]["day_labels"] == ["A", "B", None, "D"]
    assert [d["date"] for d in body["days"]][0] == "2027-03-04"
    assert list(FestivalDay.objects.order_by("day_number").values_list("pk", flat=True)) == ids  # same rows


@pytest.mark.srs("FR-SYS-4")
def test_a_shrink_drops_the_labels_of_removed_days_and_a_growth_adds_unlabelled_days():
    client = admin_client()
    configured(client, {**FOUR_DAYS, "day_labels": ["A", "B", "C", "D"]})
    body = configured(client, {"festival_end_date": "2027-02-19"})
    assert body["config"]["day_labels"] == ["A", "B"]
    assert list(FestivalDay.objects.order_by("day_number").values_list("day_number", flat=True)) == [1, 2]
    body = configured(client, {"festival_end_date": "2027-02-21"})
    assert body["config"]["day_labels"] == ["A", "B", None, None]
    history = PlatformSettingsHistory.objects.order_by("-version").first()
    shrink = PlatformSettingsHistory.objects.get(version=3)
    assert shrink.before["day_labels"] == ["A", "B", "C", "D"]  # history keeps what the shrink dropped (DP-5)
    assert history.version == 4


@pytest.mark.srs("FR-SYS-4")
def test_a_day_label_can_be_cleared_with_null():
    client = admin_client()
    configured(client, {**FOUR_DAYS, "day_labels": ["A", "B", "C", "D"]})
    body = configured(client, {"day_labels": ["A", None, "C", "D"]})
    assert body["days"][1]["label"] is None


@pytest.mark.srs("FR-SYS-4")
@pytest.mark.parametrize(
    ("labels", "key"),
    [
        (["A", "B"], "day_labels"),  # wrong length: 4 days
        (["A", "B", "C", "D", "E"], "day_labels"),
        ("A", "day_labels"),
        ([1, None, None, None], "day_labels[0]"),
        (["", None, None, None], "day_labels[0]"),
        (["   ", None, None, None], "day_labels[0]"),
        ([None, "x" * 41, None, None], "day_labels[1]"),
        ([None, None, "bad\nlabel", None], "day_labels[2]"),
    ],
)
def test_day_labels_must_match_the_day_count_and_be_clean(labels, key):
    client = admin_client()
    configured(client, FOUR_DAYS)
    body = refused(configure(client, {"day_labels": labels}))
    assert key in body["errors"]
    assert PlatformSettings.objects.get().version == 2


@pytest.mark.srs("FR-SYS-6")
def test_clearing_the_dates_takes_no_labels_and_omitting_them_clears_the_days():
    """TD-34 (b), 4.1 re-review N-2: a request that leaves no days may not send `day_labels`, not even `[]`;
    the dates are cleared by omitting it, and the stored days go with them."""
    client = admin_client()
    configured(client, {**FOUR_DAYS, "day_labels": ["A", "B", "C", "D"]})
    cleared = {"festival_start_date": None, "festival_end_date": None}
    body = refused(configure(client, {**cleared, "day_labels": []}))
    assert set(body["errors"]) == {"day_labels"}
    assert PlatformSettings.objects.get().version == 2 and FestivalDay.objects.count() == 4
    config = configured(client, cleared)["config"]
    assert config["festival_start_date"] is None and config["day_labels"] == []
    assert not FestivalDay.objects.exists()


@pytest.mark.srs("FR-SYS-4")
def test_labels_are_refused_while_there_are_no_days():
    """DP-6, also for an empty list."""
    client = admin_client()
    for labels in (["A"], []):
        body = refused(configure(client, {"day_labels": labels}))
        assert "day_labels" in body["errors"]
    _nothing_written()


@pytest.mark.srs("FR-SYS-5")
def test_a_mistyped_huge_range_is_refused_without_sizing_anything_by_it(monkeypatch):
    """4.1 review H L-1. Mutation caught: building the label list (or anything sized by the day count) before
    the span is judged; 0001-01-01..9999-12-31 would size it at about 3.65 million days under the row lock."""
    client = admin_client()
    real = days.day_count
    counted: list[int] = []
    monkeypatch.setattr(
        days, "day_count", lambda start, end: counted.append(real(start, end)) or real(start, end)
    )
    body = refused(
        configure(client, {"festival_start_date": "0001-01-01", "festival_end_date": "9999-12-31"})
    )
    assert set(body["errors"]) == {"festival_end_date"}
    assert all(count <= MAX_FESTIVAL_DAYS for count in counted), counted
    _nothing_written()


@pytest.mark.srs("FR-SYS-4")
def test_more_day_labels_than_any_festival_has_are_refused_before_they_are_read():
    """4.1 security review (info): the list is capped at the 31-day maximum before its entries are checked."""
    client = admin_client()
    body = refused(configure(client, {"day_labels": [None] * (MAX_FESTIVAL_DAYS + 1)}))
    assert body["errors"] == {"day_labels": f"At most {MAX_FESTIVAL_DAYS} entries."}
    _nothing_written()


@pytest.mark.srs("FR-SYS-4")
def test_a_label_of_40_characters_is_accepted():
    client = admin_client()
    configured(
        client,
        {"festival_start_date": "2027-02-18", "festival_end_date": "2027-02-18", "day_labels": ["x" * 40]},
    )


@pytest.mark.srs("FR-CFG-14", scope="infrastructure")
def test_a_shrink_that_removes_a_referenced_day_is_refused_and_leaves_everything_unchanged(monkeypatch):
    """Mutation: skip the reference check, or ignore what it returns (S-3). That it runs after the day-row
    locks is proven in test_day_reconcile.py and by race test 3a (4.1 review H L-6)."""
    client = admin_client()
    configured(client, {**FOUR_DAYS, "day_labels": ["A", "B", "C", "D"]})
    seen: list = []

    def check(day_numbers):
        seen.append(list(day_numbers))
        return {4: ["Quiz", "Hackathon"]} if 4 in day_numbers else {}

    monkeypatch.setattr(days, "_REFERENCE_CHECKS", [check])
    body = refused(configure(client, {"festival_end_date": "2027-02-19"}))
    assert body["errors"]["festival_end_date"] == (
        "Day 4 has schedule slots for: Quiz, Hackathon. Move or remove them first."
    )
    assert seen == [[3, 4]]
    assert PlatformSettings.objects.get().festival_end_date.isoformat() == "2027-02-21"
    assert PlatformSettings.objects.get().version == 2 and PlatformSettingsHistory.objects.count() == 2
    assert FestivalDay.objects.count() == 4
    assert [d.label for d in FestivalDay.objects.order_by("day_number")] == ["A", "B", "C", "D"]
    assert config_changes().count() == 1  # only the setup change


@pytest.mark.srs("FR-CFG-14", scope="infrastructure")
@pytest.mark.parametrize(
    "clear", [{"festival_end_date": None}, {"festival_start_date": None, "festival_end_date": None}]
)
def test_clearing_the_dates_while_a_day_is_referenced_is_refused(monkeypatch, clear):
    client = admin_client()
    configured(client, FOUR_DAYS)
    monkeypatch.setattr(days, "_REFERENCE_CHECKS", [lambda ds: {1: ["Quiz"]}])
    refused(configure(client, clear))
    assert FestivalDay.objects.count() == 4
    monkeypatch.setattr(days, "_REFERENCE_CHECKS", [])
    configured(client, clear)  # nothing references a day: the dates clear and the days go
    assert not FestivalDay.objects.exists()


@pytest.mark.srs("FR-CFG-14", scope="infrastructure")
def test_a_date_shift_that_keeps_the_count_never_runs_the_reference_check(monkeypatch):
    client = admin_client()
    configured(client, FOUR_DAYS)
    monkeypatch.setattr(days, "_REFERENCE_CHECKS", [lambda ds: pytest.fail("a day was removed")])
    configured(client, {"festival_start_date": "2027-03-01", "festival_end_date": "2027-03-04"})


# --- Refusals that follow the generic rules -----------------------------------------------------------------


@pytest.mark.srs("FR-CFG-12", scope="infrastructure")
def test_the_derived_days_cannot_be_sent():
    client = admin_client()
    body = refused(configure(client, {"days": []}))
    assert body["errors"] == {"days": "Not an editable setting."}


@pytest.mark.srs("FR-CFG-12", scope="infrastructure")
def test_resending_the_current_4_1_values_is_a_no_op_and_writes_nothing():
    client = admin_client()
    configured(client, {**FOUR_DAYS, "festival_name": "Techfiesta"})
    refused(configure(client, {**FOUR_DAYS, "festival_name": "  Techfiesta ", "day_labels": [None] * 4}))
    assert PlatformSettings.objects.get().version == 2


# --- S-2: JSON-native snapshots -----------------------------------------------------------------------------


@pytest.mark.srs("FR-CFG-13", scope="infrastructure")
def test_every_history_snapshot_round_trips_through_json_and_dates_are_iso_strings():
    """Mutation: store `date` objects in the snapshot (S-2)."""
    client = admin_client()
    configured(
        client,
        {
            **FOUR_DAYS,
            "day_labels": ["A", None, None, "D"],
            "social_links": [{"label": "X", "url": "https://example.test/x"}],
            "provisional_timings": False,
            "contact_email": "a@example.test",
        },
    )
    configured(client, {"festival_end_date": "2027-02-19"})
    for entry in PlatformSettingsHistory.objects.filter(version__gt=1):
        for snapshot in (entry.before, entry.after):
            assert json.loads(json.dumps(snapshot)) == snapshot
            for key in ("festival_start_date", "festival_end_date"):
                assert snapshot[key] is None or re.fullmatch(r"\d{4}-\d{2}-\d{2}", snapshot[key])
    last = PlatformSettingsHistory.objects.get(version=3)
    assert last.after["festival_end_date"] == "2027-02-19" and last.after["day_labels"] == ["A", None]
    audit_entry = config_changes().last()
    json.dumps(audit_entry.metadata)
    assert {c["field"] for c in audit_entry.metadata["changes"]} == {"festival_end_date", "day_labels"}
