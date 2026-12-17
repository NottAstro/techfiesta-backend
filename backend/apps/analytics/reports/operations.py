"""The 4.14a2 dashboard groups: teams, attendance and SideQuest (FR-ANL-2; plan 4.14a2).

Aggregates only; a FIXED number of grouped statements each (AN-3). The Challenges group is NOT here: slice 4.9
is not built, so it has no data and stays an unknown group (404), never an invented zero.

"At risk of voiding" (FR-TEAM-45) counts a pending team before its roster lock with an outstanding
invitation, an inactive member account or too few accepted members, the three reasons FR-TEAM-45 names and
`registrations.staff.at_risk_of_event` reports (a test holds the two together).
"""

from __future__ import annotations

from apps.registrations.types import CONFIRMED_STATES

from . import common
from .common import UNIT_PERCENT, UNIT_RATIO, Snapshot, figure, percent, records

TOP_EVENTS = 50
PENDING_ROWS = ("PENDING_PAYMENT", "PENDING_TEAM_CONFIRMATION")
METHODS = (("QR", "QR scan"), ("KEY", "typed key"), ("MANUAL", "manual"))
APPROVED_STATES = ["APPROVED", "REWARDED"]


def teams(snap: Snapshot):
    from .dashboard import Group

    ((live, confirmed, ever),) = common.fetch(
        """
        SELECT count(*) FILTER (WHERE live), count(*) FILTER (WHERE confirmed), count(*)
        FROM (
            SELECT t.id,
                   EXISTS (SELECT 1 FROM registrations_registration r
                           WHERE r.team_id = t.id AND r.state NOT IN ('CANCELLED', 'VOID')) AS live,
                   EXISTS (SELECT 1 FROM registrations_registration r
                           WHERE r.team_id = t.id AND r.state = ANY(%s)) AS confirmed
            FROM registrations_team t
        ) s
        """,
        [list(CONFIRMED_STATES)],
    )
    ((invited,),) = common.fetch("SELECT count(*) FROM registrations_teammembership WHERE state = 'INVITED'")
    at_risk = len(at_risk_ids(snap.computed_at))
    return Group(
        [
            figure(
                "teams.formed",
                "Teams formed (not void or cancelled)",
                live,
                drill=records("teams", set="live"),
            ),
            figure("teams.confirmed", "Teams confirmed", confirmed, drill=records("teams", set="confirmed")),
            figure("teams.ever_created", "Teams ever created", ever, drill=records("teams")),
            figure(
                "teams.invitations_outstanding",
                "Invitations outstanding",
                invited,
                drill=records("invitations"),
            ),
            figure(
                "teams.at_risk",
                "Teams at risk of voiding before roster lock",
                at_risk,
                drill=records("teams", set="at_risk", as_of=snap.iso()),
            ),
        ]
    )


def at_risk_ids(moment) -> list[int]:
    """The teams counted as at risk at `moment`: the figure and its listing."""
    rows = common.fetch(
        """
        SELECT t.id
        FROM registrations_team t JOIN events_registerableevent e ON e.id = t.event_id
        WHERE t.locked_at IS NULL AND (e.roster_lock_at IS NULL OR e.roster_lock_at > %s)
          AND EXISTS (SELECT 1 FROM registrations_registration r
                      WHERE r.team_id = t.id AND r.state = ANY(%s))
          AND (
            EXISTS (SELECT 1 FROM registrations_teammembership m
                    WHERE m.team_id = t.id AND m.state = 'INVITED')
            OR (SELECT count(*) FROM registrations_teammembership m
                WHERE m.team_id = t.id AND m.state = 'ACCEPTED') < e.min_team_size
            OR EXISTS (SELECT 1 FROM registrations_teammembership m
                       JOIN accounts_account a ON a.id = m.account_id
                       WHERE m.team_id = t.id AND m.state IN ('INVITED', 'ACCEPTED')
                         AND (a.state <> 'ACTIVE' OR a.security_state <> 'NONE'))
          )
        """,
        [moment, list(PENDING_ROWS)],
    )
    return [team_id for (team_id,) in rows]


def attendance(snap: Snapshot):
    from .dashboard import Group

    rows = common.fetch(
        """
        SELECT e.ref, e.title, count(*), count(a.id),
               count(a.id) FILTER (WHERE a.method = 'QR'),
               count(a.id) FILTER (WHERE a.method = 'KEY'),
               count(a.id) FILTER (WHERE a.method = 'MANUAL')
        FROM registrations_registration r
        JOIN events_registerableevent e ON e.id = r.event_id
        LEFT JOIN attendance_attendancerecord a ON a.registration_id = r.id
        WHERE r.state = ANY(%s)
        GROUP BY e.id, e.ref, e.title ORDER BY count(a.id) DESC, e.ref
        """,
        [list(CONFIRMED_STATES)],
    )
    confirmed = sum(row[2] for row in rows)
    checked_in = sum(row[3] for row in rows)
    figures = [
        figure(
            "attendance.confirmed",
            "Confirmed registrations",
            confirmed,
            drill=records("registrations", set="confirmed"),
        ),
        figure("attendance.checked_in", "Checked in", checked_in, drill=records("check-ins")),
        figure(
            "attendance.rate",
            "Attendance rate against confirmed",
            percent(checked_in, confirmed),
            unit=UNIT_PERCENT,
            drill=records("registrations", set="confirmed"),
        ),
    ]
    for index, (method, label) in enumerate(METHODS):
        figures.append(
            figure(
                f"attendance.method.{method}",
                f"Check-ins by {label}",
                sum(row[4 + index] for row in rows),
                drill=records("check-ins", method=method),
            )
        )
    for row in rows[:TOP_EVENTS]:
        ref, title, event_confirmed, event_checked_in = row[:4]
        listed = records("check-ins", event=ref)
        figures.append(
            figure(f"attendance.event.{ref}", f"Checked in: {title}", event_checked_in, drill=listed)
        )
        figures.append(
            figure(
                f"attendance.event.{ref}.rate",
                f"Attendance rate: {title}",
                percent(event_checked_in, event_confirmed),
                unit=UNIT_PERCENT,
                drill=records("registrations", set="confirmed", event=ref),
            )
        )
    return Group(figures)


def sidequest(snap: Snapshot):
    from .dashboard import Group

    daily = common.fetch(
        "SELECT festival_day, count(DISTINCT participant_id) FROM sidequest_attempt "
        "GROUP BY festival_day ORDER BY festival_day"
    )
    tiers = common.fetch(
        "SELECT t.code, count(*) FROM sidequest_attempt a "
        "JOIN sidequest_difficultytier t ON t.id = a.tier_id GROUP BY t.code ORDER BY t.code"
    )
    ((total, approved, disqualified, flagged),) = common.fetch(
        """
        SELECT count(*), count(*) FILTER (WHERE a.state = ANY(%s)),
               count(*) FILTER (WHERE a.state = 'DISQUALIFIED'),
               count(*) FILTER (WHERE EXISTS
                   (SELECT 1 FROM sidequest_proctorflag f WHERE f.attempt_id = a.id))
        FROM sidequest_attempt a
        """,
        [APPROVED_STATES],
    )
    ((unresolved,),) = common.fetch(
        "SELECT count(*) FROM sidequest_proctorflag f WHERE NOT EXISTS "
        "(SELECT 1 FROM sidequest_flagresolution r WHERE r.flag_id = f.id)"
    )
    ((firsts,),) = common.fetch("SELECT count(*) FROM sidequest_firstcompletion WHERE reward_posted")
    figures = [
        figure("sidequest.attempts", "Attempts", total, drill=records("attempts")),
        figure(
            "sidequest.attempts_per_participant_day",
            "Attempts per active participant per day",
            round(total / sum(n for _d, n in daily), 2) if daily else None,
            unit=UNIT_RATIO,
            drill=records("participant-days"),
        ),
    ]
    figures += [
        figure(
            f"sidequest.active.day{day}",
            f"Active participants: day {day}",
            n,
            drill=records("participant-days", day=day),
        )
        for day, n in daily
    ]
    figures += [
        figure(f"sidequest.tier.{code}", f"Attempts at tier {code}", n, drill=records("attempts", tier=code))
        for code, n in tiers
    ]
    figures += [
        figure(
            f"sidequest.{key}",
            label,
            percent(part, total),
            unit=UNIT_PERCENT,
            drill=records("attempts", measure=measure),
        )
        for key, label, part, measure in (
            ("approved_share", "Share of all attempts approved", approved, "approved"),
            ("flag_rate", "Attempts flagged", flagged, "flagged"),
            ("disqualification_rate", "Attempts disqualified", disqualified, "disqualified"),
        )
    ]
    figures.append(
        figure(
            "sidequest.unresolved_flags",
            "Unresolved flags",
            unresolved,
            drill=records("unresolved-flags"),
        )
    )
    figures.append(
        figure(
            "sidequest.first_completions",
            "First-completion rewards issued",
            firsts,
            drill=records("first-completions"),
        )
    )
    return Group(figures)


GROUPS = {"teams": teams, "attendance": attendance, "sidequest": sidequest}
