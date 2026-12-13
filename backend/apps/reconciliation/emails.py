# ruff: noqa: E501, S608  (long documentation lines and fixed SQL text)
"""The security notice to the OTHER Admin when reconciliation is closed or reopened (4.14b RC-8; ED-35).

Closing starts the personal-data retention clock, so each close and each reopen tells the other Admin: what
happened, who did it, when, and the counts. The notice carries no participant value. The email row's
`purpose` holds `ACTION:ADMIN_ID:SEQ` (at most 24 characters); the text is read from it at send time, and the
counts are read from the close-out event it names. It is a SECURITY email (the link and digit rules apply)."""

from __future__ import annotations

from apps.accounts.models import Account
from apps.notifications import rendering
from apps.notifications.service import CredentialNotCurrent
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

ACTIONS = {"CLOSED": "closed", "REOPENED": "reopened"}

BODY = (
    "{{ greeting }}\n\n"
    "Reconciliation was {{ action }} by {{ admin_name }} on {{ happened_at }}.\n\n"
    "{{ summary }}\n\n"
    "If you were not expecting this, contact the other Admin straight away.\n"
)


def purpose_for(action: str, admin_id: int, seq: int) -> str:
    """The email row's purpose; 24 characters at most (`notifications_emaillog.purpose`)."""
    return f"{action}:{admin_id}:{seq}"


def _parts(ctx: RenderContext) -> tuple[str, int, int]:
    try:
        action, admin, seq = str(ctx.row.purpose).split(":")
        if action not in ACTIONS:
            raise ValueError(action)
        return action, int(admin), int(seq)
    except ValueError:
        raise CredentialNotCurrent from None  # a row this text cannot describe is not sent


def _admin_name(ctx: RenderContext) -> str:
    _, admin, _ = _parts(ctx)
    name = Account.objects.filter(pk=admin).values_list("full_name", flat=True).first()
    return rendering.safe_name(name or "") or "an Admin"


def _summary(ctx: RenderContext) -> str:
    from .models import CloseoutEvent

    action, _, seq = _parts(ctx)
    if action == "REOPENED":
        return "Reconciliation is open again. Closing it again starts a new retention period."
    report = CloseoutEvent.objects.filter(seq=seq, kind="CLOSED").values_list("report", flat=True).first()
    counts = (report or {}).get("counts", {})
    return (
        f"{counts.get('checks_passed', 0)} checks passed and {counts.get('acknowledged', 0)} "
        "discrepancies were explained. Closing starts the personal-data retention period."
    )


PROVIDERS: dict[str, Provider] = {
    **COMMON,
    "action": lambda ctx: ACTIONS[_parts(ctx)[0]],
    "admin_name": _admin_name,
    "happened_at": lambda ctx: _local(ctx.row.created_at),
    "summary": _summary,
}

CLOSEOUT_NOTICE = register(
    TemplateSpec(
        key=str(Template.RECONCILIATION_CLOSEOUT_NOTICE),
        label="Reconciliation closed or reopened",
        trigger="Reconciliation was closed or reopened: notice to the other Admin (ED-35; not an FR-CNT-13 row)",
        kind=Kind.SECURITY,
        placeholders=(
            GREETING,
            NAME,
            Placeholder("action", "What happened: closed or reopened.", "closed"),
            Placeholder("admin_name", "The Admin who did it.", "Sample Admin"),
            Placeholder(
                "happened_at",
                "When it happened (Asia/Kolkata).",
                "01 Jan 2027, 10:00 IST",
                required=True,
                numeric=True,
            ),
            Placeholder(
                "summary",
                "The counts of the close-out, or that it is open again.",
                "12 checks passed and 3 discrepancies were explained.",
                numeric=True,
            ),
        ),
        subject="Techfiesta: reconciliation was closed or reopened",
        body=BODY,
        providers=PROVIDERS,
    )
)
