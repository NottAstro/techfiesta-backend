from django.apps import AppConfig


class EventsConfig(AppConfig):
    """The event catalogue and lifecycle core (SRS §4.1, §4.6, §16.2; slice 4.3, E-1)."""

    name = "apps.events"
    label = "events"

    def ready(self) -> None:
        from apps.core.db.privileges import register_append_only
        from apps.festival import days

        from . import schedule

        # SD-14 pattern (C 4.3-8): the snapshots and the retired-slug aliases are append-only by privilege
        # removal. `events.0001` revokes them; reconciliation after every migrate re-asserts it.
        register_append_only("events_eventconfigversion")
        register_append_only("events_eventslugalias")
        # 4.1 S-3 / TD-34 (c): a festival-date change that removes a day that slots use is refused.
        days.register_day_reference_check(schedule.day_reference_check)
