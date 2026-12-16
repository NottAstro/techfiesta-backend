from django.apps import AppConfig


class ChallengesConfig(AppConfig):
    name = "apps.challenges"
    label = "challenges"
    verbose_name = "Challenges"

    def ready(self) -> None:
        from apps.core.db.privileges import register_append_only
        from apps.festival import days as festival_days

        from . import references

        # FR-CHL-4: the terms Admin approved are never changed or removed.
        register_append_only("challenges_challengepoolversion")
        festival_days.register_day_reference_check(references.pool_day_references)
