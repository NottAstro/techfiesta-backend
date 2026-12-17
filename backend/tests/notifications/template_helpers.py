"""TEST-ONLY helpers for the 4.7a email template tests (plan §12).

`ready_row(key)` builds, for every registered template, an account in the state its email needs to be
current and queues one `PENDING` email: the registry-parametrised tests use it, so a template added by a later
slice joins them once its builder is added here (the assertion at the end says so).
"""

from __future__ import annotations

import itertools
import uuid
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from apps.accounts.models import (
    Account,
    AccountState,
    OtpPurpose,
    ParticipantType,
    PendingProfileChange,
    Role,
    SecurityState,
)
from apps.notifications import service
from apps.notifications.models import EmailLog
from apps.notifications.service import queue_email
from apps.notifications.templates import Template

CID = uuid.UUID(int=4701)
_ids = itertools.count(1)
NEW_ADDRESS = "fresh.address@example.com"
REJECTION_REASON = "The ID document was unreadable."


def person(
    *,
    name: str = "Asha Student",
    role: str = Role.PARTICIPANT,
    state: str = AccountState.ACTIVE,
    security: str = SecurityState.NONE,
) -> Account:
    n = next(_ids)
    participant = role == Role.PARTICIPANT
    return Account.objects.create_account(
        f"tpl{n}@example.com",
        password="correct horse battery staple",
        full_name=name,
        role=role,
        participant_type=ParticipantType.EXTERNAL if participant else ParticipantType.STAFF,
        state=state,
        security_state=security,
        unique_user_id=f"TF26-{7000 + n:08d}" if participant and state == AccountState.ACTIVE else None,
    )


def deliver(email_id: int):
    """`service.deliver` one second after the process clock (a row is due from the database's `now()`)."""
    return service.deliver(email_id, now=timezone.now() + timedelta(seconds=1))


def queue(target, template, *, purpose: str = "", recipient: str | None = None) -> EmailLog:
    with transaction.atomic():
        return queue_email(
            template,
            account=target,
            trigger="test.template",
            correlation_id=CID,
            purpose=purpose,
            recipient=recipient,
        )


def ready_row(key: str, *, name: str = "Asha Student") -> tuple[Account, EmailLog]:
    """An account and a queued email for template `key` that the worker will send."""
    template = Template(key) if key in Template._value2member_map_ else None
    assert template is not None, (
        f"add a builder for template {key!r} to tests/notifications/template_helpers.py"
    )
    if template == Template.SIGNUP_OTP:
        target = person(name=name, state=AccountState.PENDING_OTP)
        return target, queue(target, template, purpose=OtpPurpose.SIGNUP_VERIFICATION)
    if template == Template.RESET_OTP:
        target = person(name=name)
        return target, queue(target, template, purpose=OtpPurpose.PASSWORD_RESET)
    if template == Template.PROFILE_OTP:
        target = person(name=name)
        PendingProfileChange.objects.create(account=target, field="EMAIL", new_value=NEW_ADDRESS)
        return target, queue(target, template, purpose=OtpPurpose.EMAIL_CHANGE, recipient=NEW_ADDRESS)
    if template == Template.STAFF_SETUP_LINK:
        target = person(
            name=name,
            role=Role.VOLUNTEER,
            security=SecurityState.PENDING_PASSWORD_SETUP,
        )
        return target, queue(target, template)
    if template == Template.EXTERNAL_REJECTED:
        target = person(name=name, state=AccountState.REJECTED)
        Account.objects.filter(pk=target.pk).update(approval_reason=REJECTION_REASON)
        target.refresh_from_db()
        return target, queue(target, template)
    if template in (Template.CHALLENGE_ASSIGNED, Template.CHALLENGE_DEADLINE_REMINDER):  # 4.9b
        from apps.challenges.models import ChallengeAssignment
        from tests.challenges.assignment_world import emailed_assignment

        reminder = template == Template.CHALLENGE_DEADLINE_REMINDER
        target, assigned = emailed_assignment(name=name, accept=reminder)
        row = queue(target, template)
        column = "reminder_email_id" if reminder else "assigned_email_id"
        ChallengeAssignment.objects.filter(pk=assigned.pk).update(**{column: row.pk})
        return target, row
    if template == Template.ACCOMMODATION_EXPORT_NOTICE:  # 4.13b: the other Admin
        target = person(name=name, role=Role.ADMIN)
        exporter = person(name="Export Person", role=Role.ADMIN)
        return target, queue(target, template, purpose=f"FULL:12:{exporter.pk}")
    if template == Template.ACCOMMODATION_SHEET_NOTICE:  # the other Admin
        target = person(name=name, role=Role.ADMIN)
        actor = person(name="Export Person", role=Role.ADMIN)
        return target, queue(target, template, purpose=f"12:{actor.pk}")
    if template == Template.PRIVACY_PURGE_NOTICE:  # 4.15b PG-20: the other Admin
        target = person(name=name, role=Role.ADMIN)
        actor = person(name="Export Person", role=Role.ADMIN)
        return target, queue(target, template, purpose=f"EXPORT:{actor.pk}:0")
    if template == Template.TEMPORARY_PASSWORD_NOTICE:  # N-7: the affected Admin
        target = person(name=name, role=Role.ADMIN)
        issuer = person(name="Issue Person", role=Role.ADMIN)
        return target, queue(target, template, purpose=str(issuer.pk))
    if template == Template.RECONCILIATION_CLOSEOUT_NOTICE:  # 4.14b1 RC-8: the other Admin
        target = person(name=name, role=Role.ADMIN)
        actor = person(name="Close Person", role=Role.ADMIN)
        return target, queue(target, template, purpose=f"REOPENED:{actor.pk}:2")
    if str(template).startswith("accommodation_"):  # 4.13a: the email reads the application at send time
        from tests.accommodation.world import make_application

        target = person(name=name)
        state = {"accommodation_confirmed": "CONFIRMED", "accommodation_rejected": "REJECTED"}.get(
            str(template), "PAID"
        )
        application = make_application(target, state=state)
        return target, queue(target, template, purpose=application.ref)
    if (
        template == Template.TOPUP_CONFIRMED
    ):  # 4.11a: the email belongs to a CREDITED top-up (read by its provider)
        from tests.topups.world import credited_topup_with_email

        target = person(name=name)
        row = queue(target, template)
        credited_topup_with_email(target, row)
        return target, row
    if template == Template.TOPUP_NOT_CREDITED:  # ED-C10: the top-up is found by the email's correlation id
        from tests.topups.world import raw_topup

        target = person(name=name)
        row = queue(target, template)
        code, _ = raw_topup(target, correlation_id=str(row.correlation_id))
        assert code is None, code
        return target, row
    if template == Template.ANNOUNCEMENT:  # 4.7b1: a live announcement, its dispatch and one queued email
        from tests.content.announcement_helpers import make_announcement, make_dispatch

        dispatch = make_dispatch(make_announcement(title="Venue change", email=True))
        target = person(name=name)
        with transaction.atomic():
            row = queue_email(
                template,
                account=target,
                trigger="test.template",
                correlation_id=dispatch.correlation_id,
            )
        return target, row
    if template == Template.EVENT_WINNER:  # 4.6f RF-17: the email belongs to a live finalisation's award
        from tests.results.world import finalised_winner

        target = person(name=name, role=Role.PARTICIPANT)
        return target, finalised_winner(target)
    if template == Template.TEAM_CHANGED_BY_ADMIN:  # 4.6d2 ED-09: Admin removed member or changed leader
        from apps.audit import service as audit
        from apps.audit.actions import AuditAction
        from apps.registrations import checkout, features
        from apps.registrations import selection as reg_selection
        from apps.registrations.models import Team
        from tests.registrations.helpers import make_participant
        from tests.registrations.team_world import team_event

        target = make_participant(sap_id=f"{90000000 + next(_ids)}", full_name=name)
        mate = make_participant(sap_id=f"{90000000 + next(_ids)}")
        event = team_event(title="Walk Team Event", fee=10000)
        prev = features.TEAM_CHECKOUT_ENABLED
        features.TEAM_CHECKOUT_ENABLED = True
        try:
            entries = reg_selection.parse(
                {
                    "events": [
                        {
                            "event": event.slug,
                            "team": {"name": "Walk Team", "members": [{"key": mate.sap_id}]},
                        }
                    ]
                },
                require_total=False,
            )
            outcome = checkout.submit(
                payer_id=target.pk,
                entries=entries,
                request_key=f"tpl-team-{next(_ids)}",
                correlation_id=CID,
            )
        finally:
            features.TEAM_CHECKOUT_ENABLED = prev
        team = Team.objects.get(order=outcome.order)
        audit.record(
            AuditAction.REGISTRATION_TEAM_LEADER_TRANSFERRED,
            actor=admin(),
            correlation_id=CID,
            participant=target,
            target=("team", team.ref),
            event_ref=event.ref,
            reason="Leader stepped down.",
        )
        return target, queue(target, template, purpose=team.ref)
    if template in (
        Template.TEAM_INVITED,
        Template.TEAM_INVITATION_RESPONDED,
        Template.TEAM_MEMBER_REMOVED,
    ):  # 4.6c2: team emails read live team/slot state
        from apps.registrations import checkout, features, roster
        from apps.registrations import selection as reg_selection
        from apps.registrations.models import Team, TeamMembership
        from tests.registrations.helpers import make_participant
        from tests.registrations.team_world import team_event

        leader = make_participant(sap_id=f"{90000000 + next(_ids)}", full_name=name)
        mate = make_participant(sap_id=f"{90000000 + next(_ids)}", full_name=name)
        event = team_event(title="Walk Team Event", fee=10000)
        prev = features.TEAM_CHECKOUT_ENABLED
        features.TEAM_CHECKOUT_ENABLED = True
        try:
            entries = reg_selection.parse(
                {
                    "events": [
                        {
                            "event": event.slug,
                            "team": {"name": "Walk Team", "members": [{"key": mate.sap_id}]},
                        }
                    ]
                },
                require_total=False,
            )
            outcome = checkout.submit(
                payer_id=leader.pk,
                entries=entries,
                request_key=f"tpl-team-ev-{next(_ids)}",
                correlation_id=CID,
            )
        finally:
            features.TEAM_CHECKOUT_ENABLED = prev
        team = Team.objects.get(order=outcome.order)
        slot = TeamMembership.objects.get(team=team, account=mate, role="MEMBER")
        if template == Template.TEAM_INVITED:
            return mate, queue(mate, template, purpose=slot.ref)
        if template == Template.TEAM_INVITATION_RESPONDED:
            from apps.registrations import invitations

            invitations.accept(account_id=mate.pk, ref=slot.ref, correlation_id=CID)
            return leader, queue(leader, template, purpose=f"{slot.ref}:ACCEPTED")
        roster.remove(leader_id=leader.pk, team_ref=team.ref, member_ref=slot.ref, correlation_id=CID)
        return mate, queue(mate, template, purpose=slot.ref)
    if str(template).startswith(
        "registration_"
    ):  # 4.6b: the email reads the registration or order at send time
        from tests.registrations.helpers import make_event, set_confirmed

        target = person(name=name, role=Role.PARTICIPANT)
        registration = set_confirmed(target, make_event(title="Walk Event", fee=10000))
        if (
            template == Template.REGISTRATION_CANCELLED
        ):  # 4.6d1: it reads a CANCELLED registration and its reason
            from tests.registrations.helpers import planted

            planted(
                [
                    (
                        "UPDATE registrations_registration SET state = 'CANCELLED', cancelled_at = now(), "
                        "cancelled_by_id = (SELECT id FROM accounts_account WHERE role = 'ADMIN' LIMIT 1), "
                        "cancellation_reason = 'The venue is unavailable.' WHERE id = %s",
                        [registration.pk],
                    )
                ]
            )
        elif template == Template.REGISTRATION_VOIDED:  # 4.6d2: it reads a VOID registration
            from tests.registrations.helpers import planted

            planted(
                [
                    (
                        "UPDATE registrations_registration SET state = 'VOID', voided_at = now(), "
                        "void_reason = 'ROSTER_LOCK' WHERE id = %s",
                        [registration.pk],
                    )
                ]
            )
        purpose = (
            registration.ref
            if template
            in (
                Template.REGISTRATION_CONFIRMED,
                Template.REGISTRATION_CANCELLED,
                Template.REGISTRATION_VOIDED,
            )
            else registration.order.ref
        )
        return target, queue(target, template, purpose=purpose)
    target = person(name=name)  # external_approved, password_changed
    return target, queue(target, template)


def admin() -> Account:
    return person(name="Admin Person", role=Role.ADMIN)


def save_version(
    key: str, subject: str, body: str, *, actor: Account | None = None, reason: str = "Test edit"
):
    """Save the next version of a template through the real service; returns the new state."""
    from apps.audit import service as audit
    from apps.notifications import template_versions

    actor = actor or admin()
    current = template_versions.current_state(key).version
    return template_versions.save(
        key,
        expected_version=current,
        subject=subject,
        body=body,
        reason=reason,
        actor_id=actor.pk,
        correlation_id=audit.new_correlation_id(),
    )


# --- the API (requests go through the real middleware with CSRF; use pytest.mark.urls probe_urls) -----------

TEMPLATES = "/api/admin/email-templates"
EMAIL_LOG = "/api/admin/email-log"


def template_url(key: str, suffix: str = "") -> str:
    return f"{TEMPLATES}/{key}{suffix}"


def current_version(client, key: str) -> int:
    return client.get(template_url(key)).json()["template"]["current"]["version"]


def put_template(client, key: str, subject: str, body: str, *, reason: str = "Wording", version=None):
    from tests.festival.fest_helpers import send

    version = current_version(client, key) if version is None else version
    return send(
        client,
        "PUT",
        template_url(key),
        {"version": version, "subject": subject, "body": body, "reason": reason},
    )
