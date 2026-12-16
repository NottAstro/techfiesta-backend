"""`privacy_purge_notice` (PG-20): every step is told to the other ACTIVE Admin. The text carries the run
ref, what happened, who did it, when and counts; never a participant value. The row's `purpose` holds
`ACTION:ADMIN_ID:RUN_ID` (at most 24 characters)."""

from __future__ import annotations

import uuid

from apps.accounts.models import Account
from apps.notifications import rendering
from apps.notifications.service import CredentialNotCurrent, queue_email
from apps.notifications.templates import (
    COMMON,
    GREETING,
    NAME,
    Kind,
    Placeholder,
    Provider,
    RenderContext,
    Template,
    TemplateSpec,
    _local,
    register,
)

from . import gates

ACTIONS = {
    "ATTEST": "An institutional statement was recorded",
    "REVOKE": "An institutional statement was withdrawn",
    "PWFAIL": "A wrong password was entered for a purge step",
    "EXPORT": "A personal-data export was created",
    "GOT": "The personal-data export was downloaded",
    "START": "A personal-data purge was started",
    "BEGIN": "The purge began",
    "HALT": "The purge was halted",
    "RESUME": "The purge was resumed",
    "CANCEL": "The purge run was cancelled",
    "CLOSE": "The purge run was closed incomplete",
    "DONE": "The purge was completed",
}
SYSTEM_ACTOR = 0

BODY = (
    "{{ greeting }}\n\n"
    "{{ action }}, by {{ actor_name }}, on {{ happened_at }}.\n\n"
    "{{ summary }}\n\n"
    "If you were not expecting this, contact the other Admin straight away. Either Admin can halt a purge "
    "from the Data retention page.\n"
)


def notify(action: str, *, actor_id: int | None, run_id: int, correlation_id: uuid.UUID) -> int:
    """Queue one notice per other active Admin, in the caller's transaction. A system step (no actor) tells
    every active Admin."""
    others = gates.active_admins()
    if actor_id is not None:
        others = others.exclude(pk=actor_id)
    count = 0
    for admin in others.order_by("pk"):
        queue_email(
            Template.PRIVACY_PURGE_NOTICE,
            account=admin,
            trigger="privacy_purge",
            correlation_id=correlation_id,
            purpose=f"{action}:{actor_id or SYSTEM_ACTOR}:{run_id}",
        )
        count += 1
    return count


def _parts(ctx: RenderContext) -> tuple[str, int, int]:
    try:
        action, actor, run = str(ctx.row.purpose).split(":")
        if action not in ACTIONS:
            raise ValueError(action)
        return action, int(actor), int(run)
    except ValueError:
        raise CredentialNotCurrent from None


def _actor_name(ctx: RenderContext) -> str:
    _, actor, _ = _parts(ctx)
    if actor == SYSTEM_ACTOR:
        return "the system"
    name = Account.objects.filter(pk=actor).values_list("full_name", flat=True).first()
    return rendering.safe_name(name or "") or "an Admin"


def _summary(ctx: RenderContext) -> str:
    from .models import PurgeRun

    _, _, run_id = _parts(ctx)
    run = PurgeRun.objects.filter(pk=run_id).first()
    if run is None:
        return "No purge run is involved."
    text = f"Run {run.ref}: {run.export_rows} people in the export, {run.purged_count} purged."
    if run.state == "COOLING_OFF":
        text += f" The purge begins no earlier than {_local(run.purge_not_before)}."
    return text


PROVIDERS: dict[str, Provider] = {
    **COMMON,
    "action": lambda ctx: ACTIONS[_parts(ctx)[0]],
    "actor_name": _actor_name,
    "happened_at": lambda ctx: _local(ctx.row.created_at),
    "summary": _summary,
}

PURGE_NOTICE = register(
    TemplateSpec(
        key=str(Template.PRIVACY_PURGE_NOTICE),
        label="Personal-data export and purge notice",
        trigger="Personal-data export or purge step: notice to the other Admin (not an FR-CNT-13 row)",
        kind=Kind.SECURITY,
        placeholders=(
            GREETING,
            NAME,
            Placeholder("action", "What happened.", "The purge began"),
            Placeholder("actor_name", "Who did it.", "Sample Admin"),
            Placeholder(
                "happened_at",
                "When it happened (Asia/Kolkata).",
                "01 Jan 2027, 10:00 IST",
                required=True,
                numeric=True,
            ),
            Placeholder(
                "summary",
                "The run and its counts.",
                "Run PG-7K3M9Q2X: 1200 people in the export, 0 purged.",
                numeric=True,
            ),
        ),
        subject="Techfiesta: personal-data purge notice",
        body=BODY,
        providers=PROVIDERS,
    )
)
