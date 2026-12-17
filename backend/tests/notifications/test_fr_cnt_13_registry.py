# ruff: noqa: S101  (test assertions)
"""FR-CNT-13's trigger list against the template registry (4.7a plan §12; ET-19).

FR-CNT-13 is held at Partial (`scripts/srs_trace.py` HELD_PARTIAL) until every one of its 18 trigger rows maps
to a registered template. This test pins the mapping, so a later slice that builds a trigger must record it
here, and the hold's reason stays true."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from apps.notifications.templates import FR_CNT_13_TRIGGERS, REGISTRY

SRS = Path(__file__).resolve().parents[3] / "docs" / "TECHFIESTA26-ADMIN-PORTAL-SRS.md"
BUILT_IN_4_7A = {
    "OTP for signup (NMIMS and external)",
    "OTP for password reset",
    "Password changed confirmation",
    "Staff initial credentials",
    "External account approval or rejection",
    # Deliberate change (4.13a plan section 13.3): the accommodation confirmation and rejection emails.
    "Accommodation confirmed or rejected",
    # Deliberate change (4.11a plan section 13.3, TU-17): the top-up confirmation email.
    "Top-up confirmed, with terms",
}
# Deliberate change (4.7b1 plan 13.4, ET-19): "Announcements marked for email" maps to `announcement`, which
# the `content` app registers.
BUILT_IN_4_7B1 = {"Announcements marked for email"}
BUILT_IN_4_6D1 = {"Registration cancelled by Admin"}  # 4.6d1: the Admin's cancellation email
BUILT_IN_4_6D2 = {"Registration voided at roster lock"}  # 4.6d2: roster-lock void email
# Deliberate change (4.6f RF-17): "Winner notification on finalisation" maps to `event_winner`, which the
# `results` app registers.
BUILT_IN_4_6F = {"Winner notification on finalisation"}
# Deliberate change (4.9b): the two challenge emails, which the `challenges` app registers.
BUILT_IN_4_9B = {"Challenge assigned", "Challenge completion deadline approaching"}
BUILT_IN_4_6B2 = {
    "Registration confirmed, with the per-event QR code",
    "Payment confirmed (registration, top-up or accommodation)",
}
BUILT_IN_4_6C2 = {
    "Team invitation",
    "Team invitation accepted or declined (to the leader)",
    "Removal from a team",
}


def _srs_trigger_rows() -> list[str]:
    text = SRS.read_text(encoding="utf-8")
    block = text.split("**FR-CNT-13.**", 1)[1].split("**FR-CNT-14.**", 1)[0]
    rows = [line.strip("| ").strip() for line in block.splitlines() if line.startswith("|")]
    return [row for row in rows if row and row != "Trigger" and not set(row) <= {"-", " ", "|"}]


@pytest.mark.srs("FR-CNT-13", scope="infrastructure")
def test_the_mapping_has_one_entry_per_srs_trigger_row_in_order():
    """Mutation caught: a trigger row dropped or added without the SRS changing."""
    rows = _srs_trigger_rows()
    assert len(rows) == 18 == len(FR_CNT_13_TRIGGERS)
    first_words = [re.split(r"[ (,]", re.sub(r"[*]", "", row))[0].lower() for row in rows]
    mapped_words = [re.split(r"[ (,]", trigger)[0].lower() for trigger, _ in FR_CNT_13_TRIGGERS]
    assert first_words == mapped_words


@pytest.mark.srs("FR-CNT-13", scope="infrastructure")
def test_every_template_a_trigger_names_is_registered_and_the_built_rows_are_those_built_so_far():
    built = {trigger for trigger, names in FR_CNT_13_TRIGGERS if names}
    assert built == (
        BUILT_IN_4_7A
        | BUILT_IN_4_7B1
        | BUILT_IN_4_6D1
        | BUILT_IN_4_6D2
        | BUILT_IN_4_6F
        | BUILT_IN_4_6B2
        | BUILT_IN_4_6C2
        | BUILT_IN_4_9B
    )
    for trigger, names in FR_CNT_13_TRIGGERS:
        for name in names:
            assert name in REGISTRY, (trigger, name)
    named = {name for _, names in FR_CNT_13_TRIGGERS for name in names}
    # FR-TEAM-50 (profile_otp) and OD-42 / ED-02 (email_changed, the notice to the old address) are not
    # FR-CNT-13 rows; deliberate change for ED-02.
    # 4.13a (adoption L-5): `accommodation_paid` exists but claims no row, because the "Payment confirmed" row
    # is shared with registration and top-up, whose emails are not built yet.
    # 4.13b (WX-15): `accommodation_export_notice` is a security notice to the other Admin, not a trigger row.
    # Deliberate change (4.6b): the registration emails claim no row yet (the QR image is 4.6b2; "Payment
    # confirmed" is shared with top-up, 4.11a), like accommodation_paid.
    assert set(REGISTRY) - named == {
        "profile_otp",
        "email_changed",
        "accommodation_export_notice",
        "accommodation_sheet_notice",  # a security notice to the other Admin
        "accommodation_added",  # to a person named on a booking: not an FR-CNT-13 row
        "reconciliation_closeout_notice",  # 4.14b1 RC-8: a security notice to the other Admin
        "privacy_purge_notice",  # 4.15b PG-20: a security notice to the other Admin
        "temporary_password_notice",  # N-7: a security notice to the affected Admin
        "team_changed_by_admin",  # 4.6d2 ED-09: Admin team intervention notice (outside FR-CNT-13)
        "topup_not_credited",  # ED-C10: not an FR-CNT-13 row
    }
    # Deliberate change (4.13a, 4.11a plan section 13.3, 4.7b1): 13 -> 10 empty rows, the accommodation,
    # top-up and announcement emails are built (4.6b adds no row). Deliberate change (4.6d1): 10 -> 9, the
    # "Registration cancelled by Admin" email is built. Deliberate change (4.6f RF-17): 9 -> 8 empty rows,
    # the winner email is built. Deliberate change (4.6d2 RL-11): 8 -> 7 empty rows, voided at lock built.
    # Deliberate change (4.6b2): 7 -> 5 empty rows, QR confirmed and payment confirmed claimed.
    # Deliberate change (4.6c2): 5 -> 2 empty rows, the three team email trigger rows claimed.
    # Deliberate change (4.9b): 2 -> 0, both challenge emails are built.
    assert not [t for t, names in FR_CNT_13_TRIGGERS if not names]
