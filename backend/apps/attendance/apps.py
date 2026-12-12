from django.apps import AppConfig


class AttendanceConfig(AppConfig):
    """Event check-in and attendance (SRS section 5.7; slice 4.6e; docs/phase-4/4.6e-CHECKIN-CP0-PLAN.md)."""

    name = "apps.attendance"
    label = "attendance"

    def ready(self) -> None:
        from apps.core.db.privileges import register_append_only

        # CI-2: an attendance record is never changed or removed (FR-REG-26, 28). `attendance.0001` revokes
        # UPDATE, DELETE and TRUNCATE in its own transaction; the reconciliation after every migrate asserts
        # it again, so this registration is required.
        register_append_only("attendance_attendancerecord")
