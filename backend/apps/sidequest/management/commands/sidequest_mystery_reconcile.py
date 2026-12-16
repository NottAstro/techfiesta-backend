"""Replay the Mystery `SESSION_ATTENDANCE` completion for recorded attendance (4.8e, MQ-06): the repair path
for a post-commit hook that failed. Run it before a festival day is settled; a settled day is never changed.
It covers quests retired since, for attendance recorded while they were live. Idempotent: a participant who
already holds an attempt is skipped. Prints counts only."""

from __future__ import annotations

import logging

from django.core.management.base import BaseCommand, CommandError

from apps.attendance.models import AttendanceRecord
from apps.sidequest import mystery_verification
from apps.sidequest.models import Attempt, MysteryActivityKind, MysteryConfigState, MysteryQuestConfig

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Replay missed Mystery Quest session-attendance completions."

    def handle(self, *args, **options) -> None:
        checked = completed = failed = 0
        quests = MysteryQuestConfig.objects.filter(
            state__in=[MysteryConfigState.ACTIVE, MysteryConfigState.RETIRED],
            activity_kind=MysteryActivityKind.SESSION_ATTENDANCE,
            activated_at__isnull=False,
        )
        for quest in quests:
            done = Attempt.objects.filter(mystery_config_id=quest.pk).values("participant_id")
            rows = AttendanceRecord.objects.filter(event_id=quest.target_event_id).exclude(
                participant_id__in=done
            )
            for row in rows.iterator():
                checked += 1
                try:
                    mystery_verification.on_session_attended(
                        registration_id=row.registration_id,
                        event_id=row.event_id,
                        participant_id=row.participant_id,
                        staff_id=row.staff_id,
                        attended_at=row.attended_at,
                        correlation_id=row.correlation_id,
                        repair_quest_id=quest.pk,
                    )
                except Exception:  # noqa: BLE001  (one bad row must not stop the repair of the rest)
                    failed += 1
                    logger.error("Mystery reconcile failed for attendance %s", row.pk, exc_info=True)
                else:
                    completed += done.filter(participant_id=row.participant_id).exists()
        self.stdout.write(f"checked={checked} completed={completed} failed={failed}")
        if failed:
            raise CommandError(f"{failed} attendance record(s) could not be replayed.")
