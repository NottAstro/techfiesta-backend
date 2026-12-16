"""The "Challenge assigned" and "Challenge completion deadline approaching" emails (FR-CNT-13, 15).

Registered from `ChallengesConfig.ready()`. A row is queued inside the transaction that assigns or reminds,
and the assignment keeps its id; the providers read the assignment by that column."""

from __future__ import annotations

from django.utils import timezone

from apps.notifications import templates
from apps.notifications.templates import GREETING, NAME, Kind, Placeholder, RenderContext, TemplateSpec

from .models import ACCEPTED_OPEN_STATES, AssignmentState, ChallengeAssignment

ASSIGNED_BODY = (
    "{{ greeting }}\n\n"
    "You have a new challenge: {{ challenge_name }} ({{ challenge_ref }}).\n\n"
    "Accept by: {{ accept_by }}\n"
    "Complete by: {{ complete_by }}\n\n"
    "Sign in to read what it asks for, then accept or reject it.\n"
)
REMINDER_BODY = (
    "{{ greeting }}\n\n"
    "Your challenge {{ challenge_name }} ({{ challenge_ref }}) is not complete yet.\n\n"
    "Complete by: {{ complete_by }}\n"
)


def _local(when) -> str:
    return timezone.localtime(when).strftime("%d %b %Y, %H:%M %Z")


# name: (value of the assignment, description, sample, numeric)
_FIELDS = {
    "challenge_name": (lambda a: a.terms_snapshot["name"], "The challenge's name.", "Sample", False),
    "challenge_ref": (lambda a: a.ref, "The assignment's reference.", "CA-SAMPLE01", True),
    "accept_by": (
        lambda a: _local(a.acceptance_deadline),
        "The acceptance deadline.",
        "01 Feb 2027, 12:00 IST",
        True,
    ),
    "complete_by": (
        lambda a: _local(a.completion_deadline),
        "The completion deadline.",
        "01 Feb 2027, 18:00 IST",
        True,
    ),
}


def _provider(column: str, value):
    def read(ctx: RenderContext) -> str:
        return value(ctx.once("assignment", lambda: ChallengeAssignment.objects.get(**{column: ctx.row.pk})))

    return read


def _spec(key, label, trigger, subject, body, column, current_states) -> TemplateSpec:
    names = [name for name in _FIELDS if f"{{{{ {name} }}}}" in body]

    def current(row) -> bool:
        # Stale once the challenge has moved on: a notice about a finished challenge is not sent.
        return ChallengeAssignment.objects.filter(**{column: row.pk}, state__in=current_states).exists()

    return TemplateSpec(
        key=str(key),
        label=label,
        trigger=trigger,
        kind=Kind.NOTICE,
        placeholders=(
            GREETING,
            NAME,
            *(
                Placeholder(n, _FIELDS[n][1], _FIELDS[n][2], required=True, numeric=_FIELDS[n][3])
                for n in names
            ),
        ),
        subject=subject,
        body=body,
        providers={**templates.COMMON, **{n: _provider(column, _FIELDS[n][0]) for n in names}},
        current=current,
    )


def register() -> None:
    specs = (
        _spec(
            templates.Template.CHALLENGE_ASSIGNED,
            "Challenge assigned",
            "Challenge assigned (FR-CNT-13)",
            "Techfiesta: you have a new challenge",
            ASSIGNED_BODY,
            "assigned_email_id",
            (AssignmentState.ASSIGNED,),
        ),
        _spec(
            templates.Template.CHALLENGE_DEADLINE_REMINDER,
            "Challenge deadline approaching",
            "Challenge completion deadline approaching (FR-CNT-13)",
            "Techfiesta: your challenge deadline is close",
            REMINDER_BODY,
            "reminder_email_id",
            ACCEPTED_OPEN_STATES,
        ),
    )
    for spec in specs:
        if spec.key not in templates.REGISTRY:
            templates.register(spec)
