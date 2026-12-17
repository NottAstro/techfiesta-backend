from django.apps import AppConfig


class SidequestConfig(AppConfig):
    name = "apps.sidequest"
    label = "sidequest"
    verbose_name = "SideQuest"

    def ready(self) -> None:
        from apps.core.db.privileges import register_append_only

        # TB-49 (SQ-2): the configuration snapshots are append-only; the counter that numbers them is not.
        register_append_only("sidequest_configversion")
        # 4.8b (FR-SQ-33): the raw result file record is never changed or removed. `ResultRow` is not
        # registered: its one-time bind needs UPDATE, which a trigger confines to the bind columns.
        register_append_only("sidequest_resultfile")
        # 4.8c (FR-DATA-10, TB-49): flags, resolutions, notes, review decisions and first completions are
        # append-only. `ReversalDue` is excluded because its one-time outcome columns UPDATE once.
        register_append_only("sidequest_proctorflag")
        register_append_only("sidequest_flagresolution")
        register_append_only("sidequest_attemptnote")
        register_append_only("sidequest_reviewdecision")
        register_append_only("sidequest_firstcompletion")
        register_append_only("sidequest_reversalrejectionwaiver")  # 4.14c
        # 4.8d (FR-SQ-63..66): settlements and published standings are append-only.
        register_append_only("sidequest_daysettlement")
        register_append_only("sidequest_boardstanding")
        register_append_only("sidequest_mysteryquestconfigversion")

        from apps.attendance.hooks import register_on_recorded
        from apps.events import blockers as event_blockers
        from apps.events.models import EventState
        from apps.festival import days as festival_days
        from apps.ledger import sources as ledger_sources

        from . import blockers, limits, mystery_verification, settlement

        limits.register_defaults()
        register_on_recorded(mystery_verification.on_session_attended)
        event_blockers.register(EventState.ADMIN_FINALIZED, blockers.unresolved_flags)
        event_blockers.register(EventState.SETTLED, blockers.unsettled_days)
        festival_days.register_day_reference_check(settlement.leaderboard_day_references)
        ledger_sources.register("quest_attempt", "A SideQuest attempt reward (4.8c)")
        ledger_sources.register("quest_first", "A participant's first-completion SideQuest reward (4.8c)")
        ledger_sources.register("leaderboard_rank", "A SideQuest daily leaderboard prize (4.8d)")
        ledger_sources.register_event_resolver("quest_attempt", _event_for_attempt)
        ledger_sources.register_event_resolver("quest_first", _event_for_first_completion)
        ledger_sources.register_event_resolver("leaderboard_rank", _event_for_leaderboard_rank)


def _event_for_attempt(source_id: str) -> int | None:
    from .models import Attempt

    return Attempt.objects.filter(ref=source_id).values_list("event_id", flat=True).first()


def _event_for_first_completion(source_id: str) -> int | None:
    from .models import FirstCompletion

    try:
        participant_id = int(source_id)
    except ValueError:
        return None
    return (
        FirstCompletion.objects.filter(participant_id=participant_id)
        .values_list("attempt__event_id", flat=True)
        .first()
    )


def _event_for_leaderboard_rank(source_id: str) -> int | None:
    from .models import QuestActivity

    # source_id shape: d{day}-a{activity_id}-t{tier_id}-r{rank}-v{cfg_ver}
    for part in source_id.split("-"):
        if part.startswith("a") and part[1:].isdigit():
            return QuestActivity.objects.filter(pk=int(part[1:])).values_list("event_id", flat=True).first()
    return None
