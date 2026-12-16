"""Recompute the attendance book and report every disagreement (plan 4.6e section 12; CI-2, CI-10, CI-11).

The database proves the record's shape, its composite key to the registration and that a registration ends a
transaction `CHECKED_IN` only with a record. This proves what it cannot, in one read-only snapshot:

* every `CHECKED_IN` registration has exactly one record, and every record's registration is `CHECKED_IN` or
  `CANCELLED` (a check-in is never undone, B-5; a later cancellation keeps the record, 4.6d);
* every record has its check-in audit row, and the role that row recorded AT THE TIME may check in (Admin,
  Coordinator or Volunteer; Admin or Coordinator for a MANUAL record, FR-REG-32). The account's role today is
  not evidence: a later `change_role` is normal;
* no check-in is dated before the registration was confirmed.

Messages name `CI-`/`RG-` references and counts only, never a person.
"""

from __future__ import annotations

from django.db import connection

from apps.core.db.snapshot import read_snapshot


def problems() -> list[str]:
    found: list[str] = []
    with read_snapshot(), connection.cursor() as cursor:
        cursor.execute(
            "SELECT g.ref FROM registrations_registration g "
            "LEFT JOIN attendance_attendancerecord a ON a.registration_id = g.id "
            "WHERE g.state = 'CHECKED_IN' AND a.id IS NULL ORDER BY g.id"
        )
        found += [f"registration {ref}: CHECKED_IN with no attendance record" for (ref,) in cursor.fetchall()]
        cursor.execute(
            "SELECT a.ref, g.ref, g.state FROM attendance_attendancerecord a "
            "JOIN registrations_registration g ON g.id = a.registration_id "
            "WHERE g.state NOT IN ('CHECKED_IN', 'CANCELLED') ORDER BY a.id"
        )
        found += [
            f"record {ref}: its registration {rg} is {state}, not CHECKED_IN"
            for ref, rg, state in cursor.fetchall()
        ]
        cursor.execute(
            "SELECT a.ref, a.method, l.actor_role FROM attendance_attendancerecord a "
            "JOIN registrations_registration g ON g.id = a.registration_id "
            "LEFT JOIN audit_auditlog l ON l.target_type = 'registration' AND l.target_id = g.ref "
            "  AND l.actor_id = a.staff_id AND l.action = CASE a.method "
            "  WHEN 'MANUAL' THEN 'attendance.manual_checkin' ELSE 'attendance.checked_in' END "
            "WHERE l.id IS NULL OR l.actor_role NOT IN ('ADMIN', 'EVENT_COORDINATOR', 'VOLUNTEER') "
            "   OR (a.method = 'MANUAL' AND l.actor_role = 'VOLUNTEER') ORDER BY a.id"
        )
        found += [
            f"record {ref}: no check-in audit row"
            if role is None
            else f"record {ref}: a {method} check-in by an account with role {role}"
            for ref, method, role in cursor.fetchall()
        ]
        cursor.execute(
            "SELECT a.ref FROM attendance_attendancerecord a "
            "JOIN registrations_registration g ON g.id = a.registration_id "
            "WHERE g.confirmed_at IS NULL OR a.attended_at < g.confirmed_at ORDER BY a.id"
        )
        found += [
            f"record {ref}: dated before its registration was confirmed" for (ref,) in cursor.fetchall()
        ]
    return found
