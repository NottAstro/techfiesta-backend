"""Results submission, finalisation, unfinalisation, settlement and unsettlement (plan 4.6f RF-3 to RF-14,
sections 5 and 8; SRS FR-REG-38 to FR-REG-43, FR-CFG-16, FR-CFG-17; ED-11).

The ONLY caller of `events.lifecycle.move_locked` (an AST guard proves it) and the only module that creates an
`EventResult`, a placement, an `EventFinalisation` or an award. It posts `WINNER_REWARD` and nothing else;
every
reversal goes through `ledger.corrections.reverse_linked` (4.6d1's function, reached through `seams`): this
module posts no `REVERSAL` itself.

Lock order (4.3 plan 10.1; RF-10), never waiting on a lower level after a higher one:
  finalise, unfinalise: G1 and G3 through ONE `ledger.lock` (the Admin `FOR SHARE`, the recipients `FOR KEY
  SHARE`
  ascending, then their balances; with no recipient `scope.lock_actor` instead) -> G8 the event `FOR NO KEY
  UPDATE` -> G8g its gate `FOR NO KEY UPDATE` -> G12 the result row and the placed registrations `FOR SHARE`
  ascending (the finalisation row `FOR NO KEY UPDATE` to reverse) -> the ledger entries -> awards -> audit.
  Recipients are computed before the locks and again after them; a difference is 409.
  submit: G1 the actor -> G8 -> G8g -> G9 the Coordinator's assignment row `FOR SHARE` -> G12 the current
  result
  row `FOR NO KEY UPDATE`, the placed registrations `FOR SHARE` ascending -> rows, hooks, audit.
  settle, unsettle: G1 the Admin -> G8 -> G8g -> providers -> audit.
Nothing that holds G8 waits on G1 or G3. The clock is the database's (`Now()`), read after the locks.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass

from django.db import IntegrityError, transaction
from django.db.models.functions import Now

from apps.access.capabilities import Capability, role_has
from apps.accounts.models import Role
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.db.retry import retry_on_conflict
from apps.core.errors import ApiError, ErrorCode
from apps.events import blockers, lifecycle, locks, scope
from apps.events.models import EventState, ParticipationMode, RegisterableEvent
from apps.ledger import corrections, engine
from apps.ledger.models import LedgerEntry
from apps.ledger.sources import Source
from apps.ledger.types import EntryType
from apps.notifications.service import queue_email
from apps.notifications.templates import Template
from apps.predictions.models import Market, MarketState
from apps.registrations.models import OrderLineItem, Registration, Team
from apps.registrations.types import RegistrationState

from . import recipients as recipient_rules
from . import refs, seams, validation
from .models import EventFinalisation, EventResult, FinalisationAward, ResultPlacement

logger = logging.getLogger(__name__)

LIVE_STATES = (RegistrationState.CONFIRMED.value, RegistrationState.CHECKED_IN.value)
NOT_FOUND_EVENT = "There is no such event."
SETTLED_FIRST = "This event is settled. Unsettle it first."


# --- refusals
# ---------------------------------------------------------------------------------------------------


def refusal(
    field: str,
    message: str,
    reason: str,
    *,
    status: int = 409,
    code: ErrorCode = ErrorCode.VALIDATION_FAILED,
    extra: dict | None = None,
) -> ApiError:
    """A refusal with a catalogue `code` and the plan's error name as the top-level `reason` (CONVENTIONS)."""
    return ApiError(
        code, message, status=status, errors={field: message}, extra={"reason": reason, **(extra or {})}
    )


@dataclass(frozen=True)
class Context:
    correlation_id: uuid.UUID
    source_address: str | None = None


def _event_or_404(event_id: int) -> RegisterableEvent:
    event = RegisterableEvent.objects.filter(pk=event_id).first()
    if event is None:
        raise validation.not_found(NOT_FOUND_EVENT)
    return event


def after_event_locked() -> None:
    """Called once G8 and G8g are granted. A no-op; the committed race tests pause a holder here."""


def _lock_event_and_gate(event_id: int) -> RegisterableEvent:
    """G8 then G8g. The event is read after the row lock, in a new statement."""
    event = locks.lock_event(event_id)
    if event is None:
        raise validation.not_found(NOT_FOUND_EVENT)
    blockers.lock_gate_for_check(event)
    after_event_locked()
    return event


def _require_open_for_results(event: RegisterableEvent) -> None:
    if event.archived_at is not None:
        raise refusal("event", lifecycle.ARCHIVED_MESSAGE, "EVENT_ARCHIVED")
    if seams.event_cancelled(event):
        raise refusal("event", "This event has been cancelled.", "EVENT_CANCELLED")


def _state_refusal(event: RegisterableEvent, wanted: str) -> ApiError:
    return refusal("event", f"The event is {event.state}; this needs {wanted}.", "EVENT_STATE")


def _new_row(model, build, constraint: str, make_ref):
    """Create a row whose `ref` may collide (LG-8 pattern): up to `MAX_ATTEMPTS` draws in a savepoint."""
    for attempt in range(refs.MAX_ATTEMPTS):
        try:
            with transaction.atomic():
                return build(make_ref())
        except IntegrityError as exc:
            if constraint in str(exc) and attempt + 1 < refs.MAX_ATTEMPTS:
                continue
            raise
    raise RuntimeError("unreachable")


def _current_result(event_id: int) -> EventResult | None:
    return EventResult.objects.filter(event_id=event_id, superseded_at__isnull=True).first()


def _held_voids(event_id: int) -> int:
    return Registration.objects.filter(event_id=event_id, void_reason="EVENT_ENDED").count()


# --- submission
# -------------------------------------------------------------------------------------------------


def submit(*, actor_id: int, event_id: int, body: dict, ctx: Context) -> dict:
    """FR-REG-38, 39: record the placements in order. From LIVE it creates revision 1 and moves the event to
    RESULTS_PENDING in the same transaction (closing markets, voiding held rows through the registered hooks);
    from RESULTS_PENDING it creates revision n + 1 and supersedes n. No coin moves."""

    def attempt() -> dict:
        _event_or_404(event_id)
        with transaction.atomic():
            actor = scope.lock_actor(actor_id)  # G1: the account as stored now (Admin or Coordinator)
            if not role_has(actor.role, Capability.SUBMIT_EVENT_RESULTS):
                raise validation.forbidden("You may not submit results.")
            event = _lock_event_and_gate(event_id)  # G8, G8g
            if actor.role != Role.ADMIN and not scope.is_assigned_under_share_lock(actor.pk, event.pk):  # G9
                raise validation.forbidden(scope.OWN_EVENTS_ONLY)
            if event.state not in (EventState.LIVE, EventState.RESULTS_PENDING):
                raise _state_refusal(event, "LIVE or RESULTS_PENDING")
            _require_open_for_results(event)
            _require_mode_placements(event, body["placements"])
            current = _current_result(event.pk)
            if current is not None:
                locks.lock_rows(EventResult, [current.pk], locks.NO_KEY_UPDATE)  # G12
                current = _current_result(event.pk)
            stored_revision = current.revision if current is not None else 0
            if (event.state == EventState.LIVE) != (current is None) or stored_revision != body[
                "expected_revision"
            ]:
                raise refusal(
                    "expected_revision",
                    "The results changed while you were editing. Reload them and try again.",
                    "STALE_REVISION",
                    extra={"current_revision": stored_revision},
                )
            if event.participation_mode == ParticipationMode.TEAM:
                placed_teams, team_checked_in = _placed_teams(event, body["placements"])
            else:
                placed = _placed_registrations(event, body["placements"])
            before = _held_voids(event.pk)
            superseded_ref = ""
            if current is not None:
                EventResult.objects.filter(pk=current.pk, superseded_at__isnull=True).update(
                    superseded_at=Now()
                )
                superseded_ref = current.ref
            result = _new_row(
                EventResult,
                lambda ref: EventResult.objects.create(
                    ref=ref,
                    event_id=event.pk,
                    revision=stored_revision + 1,
                    participation_mode=event.participation_mode,
                    notes=body["notes"],
                    submitted_by_id=actor.pk,
                    reason=body["reason"],
                    correlation_id=ctx.correlation_id,
                ),
                "results_result_ref_key",
                refs.new_result_ref,
            )
            if event.participation_mode == ParticipationMode.TEAM:
                placement_rows = [
                    ResultPlacement(
                        result_id=result.pk,
                        event_id=event.pk,
                        position=item["position"],
                        registration_id=None,
                        team_id=placed_teams[item["team"]].pk,
                        participant_id=None,
                        checked_in_at_submission=team_checked_in[item["team"]],
                    )
                    for item in body["placements"]
                ]
            else:
                placement_rows = [
                    ResultPlacement(
                        result_id=result.pk,
                        event_id=event.pk,
                        position=item["position"],
                        registration_id=placed[item["registration"]].pk,
                        team_id=None,
                        participant_id=placed[item["registration"]].participant_id,
                        checked_in_at_submission=placed[item["registration"]].state
                        == RegistrationState.CHECKED_IN.value,
                    )
                    for item in body["placements"]
                ]
            ResultPlacement.objects.bulk_create(placement_rows)
            if event.state == EventState.LIVE:
                lifecycle.move_locked(
                    event,
                    EventState.RESULTS_PENDING,
                    actor=actor,
                    reason=body["reason"],
                    correlation_id=ctx.correlation_id,
                    cause="results_submitted",
                    source_address=ctx.source_address,
                )
            audit.record(
                AuditAction.RESULTS_SUBMITTED,
                actor=actor,
                correlation_id=ctx.correlation_id,
                target=("event_result", result.ref),
                event_ref=event.ref,
                reason=body["reason"],
                source_address=ctx.source_address,
                metadata={
                    "revision": result.revision,
                    "placements": len(body["placements"]),
                    "supersedes": superseded_ref,
                    "voided_held": _held_voids(event.pk) - before,
                },
            )
            return {"result": result, "event": event, "replayed": False}

    return retry_on_conflict(attempt)


def _require_mode_placements(event: RegisterableEvent, placements: list[dict]) -> None:
    if not placements:
        return
    if event.participation_mode == ParticipationMode.TEAM:
        for index, item in enumerate(placements):
            if "team" not in item:
                raise validation.field_error(
                    f"placements[{index}].team", "A valid team reference is required."
                )
    else:
        for index, item in enumerate(placements):
            if "registration" not in item:
                raise validation.field_error(
                    f"placements[{index}].registration", "A valid registration reference is required."
                )


def _placed_registrations(event: RegisterableEvent, placements: list[dict]) -> dict[str, Registration]:
    """The placed registrations, locked `FOR SHARE` ascending (G12) and read again after the lock: each is
    a row of this event that is live (CONFIRMED or CHECKED_IN). A foreign or unknown ref is 400 at its path;
    a row that is not live is `ELIGIBILITY_FAILED` with `reason` `PLACEMENT_NOT_LIVE`."""
    wanted = {item["registration"]: index for index, item in enumerate(placements)}
    ids = list(Registration.objects.filter(ref__in=list(wanted)).values_list("pk", flat=True))
    locks.lock_rows(Registration, ids, locks.SHARE)
    found = {r.ref: r for r in Registration.objects.filter(ref__in=list(wanted))}
    for ref, index in sorted(wanted.items(), key=lambda kv: kv[1]):
        path = f"placements[{index}].registration"
        registration = found.get(ref)
        if registration is None or registration.event_id != event.pk:
            raise validation.field_error(path, "There is no such registration in this event.")
        if registration.state not in LIVE_STATES:
            raise refusal(
                path,
                "This registration is not confirmed, so it cannot be placed.",
                "PLACEMENT_NOT_LIVE",
                code=ErrorCode.ELIGIBILITY_FAILED,
            )
    return found


def _team_is_live(team: Team, anchor_id: int | None, regs: list[Registration]) -> bool:
    """RF-6: a team placement's liveness follows its anchor row (`OrderLineItem.registration_id`, never
    `leader_id` after a leadership transfer) and live member rows (`CONFIRMED`/`CHECKED_IN`, no row held
    `PENDING_TEAM_CONFIRMATION`)."""
    if anchor_id is None or not regs:
        return False
    anchor = next((r for r in regs if r.pk == anchor_id), None)
    if anchor is None or anchor.state not in LIVE_STATES:
        return False
    if any(r.state == RegistrationState.PENDING_TEAM_CONFIRMATION.value for r in regs):
        return False
    return any(r.state in LIVE_STATES for r in regs)


def _placed_teams(
    event: RegisterableEvent, placements: list[dict]
) -> tuple[dict[str, Team], dict[str, bool]]:
    """The placed teams for a TEAM event (CP-5 / H-4), locked `FOR SHARE` ascending (Team then
    registrations) and read again after the lock."""
    wanted = {item["team"]: index for index, item in enumerate(placements)}
    team_ids = sorted(Team.objects.filter(ref__in=list(wanted)).values_list("pk", flat=True))
    if team_ids:
        locks.lock_rows(Team, team_ids, locks.SHARE)
        reg_ids = sorted(Registration.objects.filter(team_id__in=team_ids).values_list("pk", flat=True))
        if reg_ids:
            locks.lock_rows(Registration, reg_ids, locks.SHARE)
    found = {t.ref: t for t in Team.objects.filter(ref__in=list(wanted))}
    line_items = {
        li.team_id: li.registration_id
        for li in OrderLineItem.objects.filter(team_id__in=[t.pk for t in found.values()], event_id=event.pk)
    }
    regs_by_team: dict[int, list[Registration]] = {t.pk: [] for t in found.values()}
    if found:
        for reg in Registration.objects.filter(team_id__in=[t.pk for t in found.values()]).order_by("id"):
            if reg.team_id is not None:
                regs_by_team[reg.team_id].append(reg)

    checked_in: dict[str, bool] = {}
    for ref, index in sorted(wanted.items(), key=lambda kv: kv[1]):
        path = f"placements[{index}].team"
        team = found.get(ref)
        if team is None or team.event_id != event.pk or team.pk not in line_items:
            raise validation.field_error(path, "There is no such team in this event.")
        regs = regs_by_team.get(team.pk, [])
        if not _team_is_live(team, line_items[team.pk], regs):
            raise refusal(
                path,
                "This team is not confirmed, so it cannot be placed.",
                "PLACEMENT_NOT_LIVE",
                code=ErrorCode.ELIGIBILITY_FAILED,
            )
        checked_in[ref] = any(r.state == RegistrationState.CHECKED_IN.value for r in regs)
    return found, checked_in


# --- finalisation
# -----------------------------------------------------------------------------------------------


def _lock_admin(actor_id: int, participant_ids: list[int]):
    """G1 + G3 through one `ledger.lock` (the Admin `FOR SHARE`, the recipients `FOR KEY SHARE`, balances);
    with
    no recipient only the Admin. Returns `(session | None, admin)`."""
    if participant_ids:
        session = engine.lock(
            participants=participant_ids, actor=engine.Actor.staff(actor_id, roles={Role.ADMIN})
        )
        return session, session.actor_account
    return None, scope.lock_actor(actor_id, roles={Role.ADMIN})


def finalise(*, actor_id: int, event_id: int, body: dict, ctx: Context) -> dict:
    """FR-REG-40: after RESULTS_PENDING, an Admin finalises: the event moves to ADMIN_FINALIZED and the
    rewarded
    placements get `WINNER_REWARD` (position 1 only, C-1), each a separate entry, one correlation id. A
    repeat of
    the same revision while ADMIN_FINALIZED is a replay (200, nothing written)."""

    def attempt() -> dict:
        pre_event = _event_or_404(event_id)
        pre_result = _current_result(pre_event.pk)
        pre = recipient_rules.for_result(pre_result.pk, pre_event.winner_coin_reward) if pre_result else []
        paid = [r for r in pre if r.share > 0]
        with transaction.atomic():
            session, admin = _lock_admin(actor_id, sorted({r.participant_id for r in paid}))
            event = _lock_event_and_gate(event_id)  # G8, G8g
            current = _current_result(event.pk)
            replay = _replay_of_finalise(event, body)
            if replay is not None:
                return replay
            if event.state != EventState.RESULTS_PENDING:
                raise _state_refusal(event, "RESULTS_PENDING")
            _require_open_for_results(event)
            if current is None or current.revision != body["expected_revision"]:
                raise refusal(
                    "expected_revision",
                    "The results changed while you were reviewing them. Reload them and try again.",
                    "STALE_REVISION",
                    extra={"current_revision": current.revision if current else 0},
                )
            if event.winner_coin_reward != body["expected_reward"]:
                raise refusal(
                    "expected_reward",
                    "The winner reward changed; reload.",
                    "REWARD_CHANGED",
                    extra={"current_reward": event.winner_coin_reward},
                )
            locks.lock_rows(EventResult, [current.pk], locks.SHARE)  # G12
            placements = list(ResultPlacement.objects.filter(result_id=current.pk).order_by("position"))
            team_ids = sorted({p.team_id for p in placements if p.team_id is not None})
            reg_ids = {p.registration_id for p in placements if p.registration_id is not None}
            if team_ids:
                locks.lock_rows(Team, team_ids, locks.SHARE)
                reg_ids.update(Registration.objects.filter(team_id__in=team_ids).values_list("pk", flat=True))
            if reg_ids:
                locks.lock_rows(Registration, sorted(reg_ids), locks.SHARE)
            _require_placements_live(event, placements)
            now_recipients = recipient_rules.for_result(current.pk, event.winner_coin_reward)
            if now_recipients != pre:
                raise refusal("event", "The results changed; reload.", "RESULTS_CHANGED")
            lifecycle.move_locked(
                event,
                EventState.ADMIN_FINALIZED,
                actor=admin,
                reason=body["reason"],
                correlation_id=ctx.correlation_id,
                cause="finalised",
                source_address=ctx.source_address,
            )
            finalisation = _new_row(
                EventFinalisation,
                lambda ref: EventFinalisation.objects.create(
                    ref=ref,
                    event_id=event.pk,
                    result_id=current.pk,
                    finalised_by_id=admin.pk,
                    reward=event.winner_coin_reward,
                    event_config_version=event.config_version,
                    rewarded_positions=recipient_rules.rewarded_positions_text(),
                    reason=body["reason"],
                    correlation_id=ctx.correlation_id,
                ),
                "results_finalisation_ref_key",
                refs.new_finalisation_ref,
            )
            issued = _award(finalisation, now_recipients, event=event, session=session, ctx=ctx)
            audit.record(
                AuditAction.RESULTS_FINALISED,
                actor=admin,
                correlation_id=ctx.correlation_id,
                target=("event_finalisation", finalisation.ref),
                event_ref=event.ref,
                reason=body["reason"],
                source_address=ctx.source_address,
                metadata={
                    "revision": current.revision,
                    "reward": finalisation.reward,
                    "recipients": len(now_recipients),
                    "total_issued": issued,
                    "config_version": finalisation.event_config_version,
                },
            )
            return {"finalisation": finalisation, "event": event, "issued": issued, "replayed": False}

    return retry_on_conflict(attempt)


def _replay_of_finalise(event: RegisterableEvent, body: dict) -> dict | None:
    """RF-14: the same revision finalised again while ADMIN_FINALIZED answers the stored finalisation."""
    if event.state != EventState.ADMIN_FINALIZED:
        return None
    live = (
        EventFinalisation.objects.filter(event_id=event.pk, reversed_at__isnull=True)
        .select_related("result")
        .first()
    )
    if live is None or live.result.revision != body["expected_revision"]:
        return None
    issued = sum(FinalisationAward.objects.filter(finalisation_id=live.pk).values_list("share", flat=True))
    return {"finalisation": live, "event": event, "issued": issued, "replayed": True}


def _require_placements_live(event: RegisterableEvent, placements: list[ResultPlacement]) -> None:
    """B-5: a placed registration or team that is no longer live blocks finalisation until resubmission."""
    solo_ids = [p.registration_id for p in placements if p.registration_id is not None]
    team_ids = [p.team_id for p in placements if p.team_id is not None]
    solo_rows = {r.pk: r for r in Registration.objects.filter(pk__in=solo_ids)} if solo_ids else {}
    teams = {t.pk: t for t in Team.objects.filter(pk__in=team_ids)} if team_ids else {}
    anchors = (
        {
            li.team_id: li.registration_id
            for li in OrderLineItem.objects.filter(team_id__in=team_ids, event_id=event.pk)
        }
        if team_ids
        else {}
    )
    regs_by_team: dict[int, list[Registration]] = {tid: [] for tid in team_ids}
    if team_ids:
        for reg in Registration.objects.filter(team_id__in=team_ids).order_by("id"):
            if reg.team_id is not None:
                regs_by_team[reg.team_id].append(reg)

    stale: list[str] = []
    for p in placements:
        if p.registration_id is not None:
            reg = solo_rows[p.registration_id]
            if reg.state not in LIVE_STATES:
                stale.append(reg.ref)
        elif p.team_id is not None:
            team = teams[p.team_id]
            if not _team_is_live(team, anchors.get(team.pk), regs_by_team.get(team.pk, [])):
                stale.append(team.ref)
    if stale:
        message = (
            "A placed team is no longer confirmed. Resubmit the results without it."
            if event.participation_mode == ParticipationMode.TEAM
            else "A placed registration is no longer confirmed. Resubmit the results without it."
        )
        raise refusal(
            "placements",
            message,
            "PLACEMENT_NOT_LIVE",
            code=ErrorCode.ELIGIBILITY_FAILED,
            extra={
                "blockers": [
                    {
                        "kind": "results.placement_not_live",
                        "count": len(stale),
                        "message": message,
                        "refs": stale[: blockers.MAX_REFS],
                        "link": f"/events/{event.pk}/results",
                    }
                ]
            },
        )


def _award(finalisation: EventFinalisation, items, *, event, session, ctx: Context) -> int:
    """One award row per recipient ascending; a share above 0 posts one `WINNER_REWARD` entry (RF-8)."""
    issued = 0
    for item in items:
        entry_id = None
        if item.share > 0:
            entry = session.credit(
                participant=item.participant_id,
                type=EntryType.WINNER_REWARD,
                amount=item.share,
                source=Source("event_finalisation", finalisation.ref),
                correlation_id=ctx.correlation_id,
            )
            entry_id = entry.id
            issued += item.share
        if item.share > 0:  # the outbox: an EmailLog row in this transaction (a rollback queues nothing)
            queue_email(
                Template.EVENT_WINNER,
                account=session.accounts[item.participant_id],
                trigger="results.finalised",
                correlation_id=ctx.correlation_id,
                purpose=finalisation.ref,
            )
        FinalisationAward.objects.create(
            finalisation_id=finalisation.pk,
            event_id=event.pk,
            position=item.position,
            registration_id=item.registration_id,
            participant_id=item.participant_id,
            team_size=item.team_size,
            share=item.share,
            entry_id=entry_id,
        )
    return issued


# --- unfinalisation
# ---------------------------------------------------------------------------------------------


def unfinalise(*, actor_id: int, event_id: int, body: dict, ctx: Context) -> dict:
    """FR-REG-43: an Admin reverses a finalisation. Every award entry is reversed through 4.6d1's linked
    reversal (clamped; the shortfall is recorded, FR-LDG-18), the finalisation is marked reversed and the
    event
    returns to RESULTS_PENDING, all in one transaction. Settled prediction markets stand (4.10 L-6) and are
    listed. Refused from SETTLED (unsettle first)."""

    def attempt() -> dict:
        pre_event = _event_or_404(event_id)
        pre_live = EventFinalisation.objects.filter(event_id=pre_event.pk, reversed_at__isnull=True).first()
        pre_awards = list(FinalisationAward.objects.filter(finalisation_id=pre_live.pk)) if pre_live else []
        pre_paid = sorted({a.participant_id for a in pre_awards if a.entry_id is not None})
        with transaction.atomic():
            session, admin = _lock_admin(actor_id, pre_paid)
            event = _lock_event_and_gate(event_id)  # G8, G8g
            if event.state == EventState.SETTLED:
                raise refusal("event", SETTLED_FIRST, "EVENT_SETTLED")
            if event.state != EventState.ADMIN_FINALIZED:
                raise _state_refusal(event, "ADMIN_FINALIZED")
            live = EventFinalisation.objects.filter(event_id=event.pk, reversed_at__isnull=True).first()
            if live is None:
                raise refusal("event", "This event has no live finalisation.", "NOT_FINALISED")
            locks.lock_rows(EventFinalisation, [live.pk], locks.NO_KEY_UPDATE)  # G12
            awards = list(
                FinalisationAward.objects.filter(finalisation_id=live.pk).order_by("participant_id", "id")
            )
            if (
                live.pk != (pre_live.pk if pre_live else None)
                or sorted({a.participant_id for a in awards if a.entry_id is not None}) != pre_paid
            ):
                raise refusal("event", "The results changed; reload.", "RESULTS_CHANGED")
            reversals = _reverse_awards(
                live, awards, admin=admin, session=session, reason=body["reason"], ctx=ctx
            )
            EventFinalisation.objects.filter(pk=live.pk, reversed_at__isnull=True).update(
                reversed_at=Now(),
                reversed_by_id=admin.pk,
                reversal_reason=body["reason"],
                reversal_correlation_id=ctx.correlation_id,
            )
            lifecycle.move_locked(
                event,
                EventState.RESULTS_PENDING,
                actor=admin,
                reason=body["reason"],
                correlation_id=ctx.correlation_id,
                cause="finalisation_reversed",
                source_address=ctx.source_address,
            )
            settled = list(
                Market.objects.filter(event_id=event.pk, state=MarketState.SETTLED.value)
                .order_by("id")
                .values_list("ref", flat=True)
            )
            shortfall_total = sum(r["shortfall"] for r in reversals)
            audit.record(
                AuditAction.RESULTS_FINALISATION_REVERSED,
                actor=admin,
                correlation_id=ctx.correlation_id,
                target=("event_finalisation", live.ref),
                event_ref=event.ref,
                reason=body["reason"],
                source_address=ctx.source_address,
                metadata={
                    "reversed": len(reversals),
                    "shortfall_total": shortfall_total,
                    "settled_markets": settled[: blockers.MAX_REFS],
                },
            )
            live.refresh_from_db()
            return {
                "finalisation": live,
                "event": event,
                "reversals": reversals,
                "shortfall_total": shortfall_total,
                "settled_markets": settled,
            }

    return retry_on_conflict(attempt)


def _reverse_awards(live, awards, *, admin, session, reason: str, ctx: Context) -> list[dict]:
    """RF-9: for each award with an entry, ascending, `corrections.reverse_linked` (clamped, shortfall
    recorded);
    an APPLIED request already on the entry is a replay, a PENDING one refuses the whole unfinalisation (the
    transaction rolls back)."""
    with_entry = [a for a in awards if a.entry_id is not None]
    if not with_entry:
        return []
    if not seams.available():
        raise refusal(
            "event",
            "Reversing winner rewards needs the coin reversal that arrives with the cancellation release.",
            "REVERSAL_UNAVAILABLE",
        )
    done: list[dict] = []
    authority = corrections.Authority.admin(admin.pk)
    for award in with_entry:
        try:
            answer = corrections.reverse_linked(
                session=session,
                target_entry_id=award.entry_id,
                authority=authority,
                reason=reason,
                request_key=f"unfin-{live.ref}-{award.participant_id}",
                correlation_id=ctx.correlation_id,
            )
        except corrections.ReversalPending as pending:
            raise refusal(
                "finalisation",
                "A reversal request for a winner reward is pending; approve or reject it first.",
                "REVERSAL_PENDING",
                extra={"request": pending.request_ref},
            ) from pending
        reversal_id = LedgerEntry.objects.filter(ref=answer.entry_ref).values_list("pk", flat=True).get()
        FinalisationAward.objects.filter(pk=award.pk, reversal_entry_id__isnull=True).update(
            reversal_entry_id=reversal_id
        )
        done.append(
            {
                "position": award.position,
                "amount": answer.amount,
                "recovered": answer.recovered,
                "shortfall": answer.shortfall,
                "already_reversed": answer.already_reversed,
            }
        )
    return done


# --- settlement
# -------------------------------------------------------------------------------------------------


def settle(*, actor_id: int, event_id: int, body: dict, ctx: Context) -> dict:
    """ED-11: an Admin settles the event, with a reason, under G8 and G8g; refused while any
    ADMIN_FINALIZED or
    SETTLED blocker remains (the move runs both sets). Nothing moves on a timer."""

    def attempt() -> dict:
        _event_or_404(event_id)
        with transaction.atomic():
            admin = scope.lock_actor(actor_id, roles={Role.ADMIN})  # G1
            event = _lock_event_and_gate(event_id)  # G8, G8g
            if event.state != EventState.ADMIN_FINALIZED:
                raise _state_refusal(event, "ADMIN_FINALIZED")
            _require_open_for_results(event)
            lifecycle.move_locked(
                event,
                EventState.SETTLED,
                actor=admin,
                reason=body["reason"],
                correlation_id=ctx.correlation_id,
                cause="settled",
                source_address=ctx.source_address,
            )
            return {"event": event}

    return retry_on_conflict(attempt)


def unsettle(*, actor_id: int, event_id: int, body: dict, ctx: Context) -> dict:
    """ED-11: an Admin reverts SETTLED to ADMIN_FINALIZED, with a reason; corrections are open again."""

    def attempt() -> dict:
        _event_or_404(event_id)
        with transaction.atomic():
            admin = scope.lock_actor(actor_id, roles={Role.ADMIN})
            event = _lock_event_and_gate(event_id)
            if event.state != EventState.SETTLED:
                raise _state_refusal(event, "SETTLED")
            lifecycle.move_locked(
                event,
                EventState.ADMIN_FINALIZED,
                actor=admin,
                reason=body["reason"],
                correlation_id=ctx.correlation_id,
                cause="unsettled",
                source_address=ctx.source_address,
            )
            return {"event": event}

    return retry_on_conflict(attempt)
