"""SideQuest routes (plan A.3): thin. Capability first (a role gate that runs before any body is read or any
lookup made), then parse, then one service. Envelopes: `{ok, <object>}` or `{ok, results}`."""

from __future__ import annotations

from decimal import Decimal

from rest_framework import status as http
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from apps.access.capabilities import Capability
from apps.access.permissions import requires
from apps.audit import service as audit
from apps.audit.service import client_address
from apps.core.responses import ok
from apps.idempotency import records

from . import configuration, errors, lab, lookup, payloads, scope, selectors
from . import validation as v
from .models import Dimension, LabSession, QuestType, TerminalStatus

CanConfigure = requires(Capability.CONFIGURE_SIDEQUEST, "You may not configure SideQuest.")
CanApproveLimits = requires(Capability.APPROVE_SIDEQUEST_LIMITS, "Only an Admin approves attempt limits.")
CanOperate = requires(Capability.OPERATE_LAB, "You may not operate the lab.")
CanRetro = requires(
    Capability.RECORD_RETROSPECTIVE_ATTEMPT, "Only a SideQuest Manager or an Admin may do this."
)
MAX_VERSION = v.MAX_INT


def _cid():
    return audit.new_correlation_id()


def _version(data: dict) -> int:
    return v.whole("version", data.get("version"), low=1, high=MAX_VERSION)


class _Configure(APIView):
    permission_classes = [IsAuthenticated, CanConfigure]

    def initial(self, request, *args, **kwargs):
        """After the role gate and before any body is read: an Event Coordinator configures only while holding
        a live, unscoped `SIDEQUEST_MANAGE` (FR-RBAC-3b, AT-RBAC-03); `SIDEQUEST_REVIEW` confers nothing."""
        super().initial(request, *args, **kwargs)
        scope.require_configurer(request.user)

    def _guard(self, request) -> None:
        return None


# --- settings ---------------------------------------------------------------------------------------------

SETTING_KEYS = frozenset({"version", *configuration.SETTINGS_BOUNDS})


class SettingsView(_Configure):
    def get(self, request):
        self._guard(request)
        return ok(
            {
                "settings": payloads.settings_payload(
                    selectors.settings_row(), config_version=selectors.config_version()
                )
            }
        )

    def patch(self, request):
        data = v.body_of(request, SETTING_KEYS)
        version = _version(data)
        changes = {}
        for name, (low, high) in configuration.SETTINGS_BOUNDS.items():
            if name in data:
                if name in configuration.SETTINGS_NULLABLE:
                    changes[name] = v.whole_or_null(name, data[name], low=low, high=high)
                else:
                    changes[name] = v.whole(name, data[name], low=low, high=high)
        row, config_version = configuration.update_settings(
            actor=request.user,
            changes=changes,
            version=version,
            correlation_id=_cid(),
            source_address=client_address(request),
        )
        return ok({"settings": payloads.settings_payload(row, config_version=config_version)})


# --- activities and tiers ---------------------------------------------------------------------------------


class ActivitiesView(_Configure):
    def get(self, request):
        self._guard(request)
        return ok(
            {"results": [payloads.activity_payload(a, event_ref=a.event.ref) for a in selectors.activities()]}
        )

    def post(self, request):
        data = v.body_of(request, frozenset({"quest_type", "event_id", "title"}))
        # 4.8a builds the Typing activity; a Mystery activity is 4.8e's (FR-SQ-54a).
        quest_type = v.choice("quest_type", data.get("quest_type"), (QuestType.TYPING.value,))
        event_id = v.whole("event_id", data.get("event_id"), low=1, high=2**63 - 1)
        title = v.text("title", data.get("title"), high=120)
        activity, ref = configuration.create_activity(
            actor=request.user,
            quest_type=quest_type,
            event_id=event_id,
            title=title,
            correlation_id=_cid(),
            source_address=client_address(request),
        )
        return ok(
            {"activity": payloads.activity_payload(activity, event_ref=ref)}, status=http.HTTP_201_CREATED
        )


class ActivityView(_Configure):
    def patch(self, request, pk: int):
        data = v.body_of(request, frozenset({"version", "title", "active", "event_id"}))
        changes = {}
        if "title" in data:
            changes["title"] = v.text("title", data["title"], high=120)
        if "active" in data:
            changes["active"] = v.boolean("active", data["active"])
        if "event_id" in data:
            changes["event_id"] = v.whole("event_id", data["event_id"], low=1, high=2**63 - 1)
        activity, ref = configuration.update_activity(
            actor=request.user,
            activity_id=pk,
            changes=changes,
            version=_version(data),
            correlation_id=_cid(),
            source_address=client_address(request),
        )
        return ok({"activity": payloads.activity_payload(activity, event_ref=ref)})


def _tier_fields(data: dict, *, creating: bool) -> dict:
    out: dict = {}
    if "code" in data or creating:
        out["code"] = v.code("code", data.get("code"))
    if "label" in data or creating:
        out["label"] = v.text("label", data.get("label"), high=60)
    if "sort" in data:
        out["sort"] = v.whole("sort", data["sort"], low=0, high=10000)
    if "reward_coins" in data:
        out["reward_coins"] = v.whole("reward_coins", data["reward_coins"], low=0, high=1_000_000)
    if "daily_limit" in data:
        out["daily_limit"] = v.whole_or_null("daily_limit", data["daily_limit"], low=0, high=100)
    for name, high in (
        ("min_score", Decimal("99999999")),
        ("min_speed", Decimal("99999999")),
        ("min_accuracy", Decimal("100")),
    ):
        if name in data:
            out[name] = v.decimal_or_null(name, data[name], high=high)
    if "active" in data:
        out["active"] = v.boolean("active", data["active"])
    return out


TIER_KEYS = frozenset(
    {
        "code",
        "label",
        "sort",
        "reward_coins",
        "daily_limit",
        "min_score",
        "min_speed",
        "min_accuracy",
        "active",
    }
)


class TiersView(_Configure):
    def get(self, request):
        self._guard(request)
        return ok({"results": [payloads.tier_payload(t) for t in selectors.tiers()]})

    def post(self, request):
        data = v.body_of(request, TIER_KEYS | {"activity_id"})
        activity_id = v.whole("activity_id", data.get("activity_id"), low=1, high=2**63 - 1)
        tier = configuration.create_tier(
            actor=request.user,
            activity_id=activity_id,
            fields=_tier_fields(data, creating=True),
            correlation_id=_cid(),
            source_address=client_address(request),
        )
        return ok({"tier": payloads.tier_payload(tier)}, status=http.HTTP_201_CREATED)


class TierView(_Configure):
    def patch(self, request, pk: int):
        data = v.body_of(request, (TIER_KEYS - {"code"}) | {"version"})
        tier = configuration.update_tier(
            actor=request.user,
            tier_id=pk,
            changes=_tier_fields(data, creating=False),
            version=_version(data),
            correlation_id=_cid(),
            source_address=client_address(request),
        )
        return ok({"tier": payloads.tier_payload(tier)})


# --- terminals and windows --------------------------------------------------------------------------------


class TerminalsView(_Configure):
    def get(self, request):
        self._guard(request)
        return ok(
            {
                "results": [
                    payloads.terminal_payload(t, occupied=a is not None)
                    for t, a in selectors.terminals_with_occupancy()
                ]
            }
        )

    def post(self, request):
        data = v.body_of(request, frozenset({"code", "label"}))
        terminal = configuration.create_terminal(
            actor=request.user,
            code=v.text("code", data.get("code"), high=24),
            label=v.text("label", data.get("label"), high=60, required=False),
            correlation_id=_cid(),
            source_address=client_address(request),
        )
        return ok(
            {"terminal": payloads.terminal_payload(terminal, occupied=False)}, status=http.HTTP_201_CREATED
        )


class TerminalView(_Configure):
    def patch(self, request, pk: int):
        data = v.body_of(request, frozenset({"version", "code", "label", "status"}))
        changes = {}
        if "code" in data:
            changes["code"] = v.text("code", data["code"], high=24)
        if "label" in data:
            changes["label"] = v.text("label", data["label"], high=60, required=False)
        if "status" in data:
            changes["status"] = v.choice("status", data["status"], tuple(TerminalStatus.values))
        terminal = configuration.update_terminal(
            actor=request.user,
            terminal_id=pk,
            changes=changes,
            version=_version(data),
            correlation_id=_cid(),
            source_address=client_address(request),
        )
        occupied = any(a is not None for t, a in selectors.terminals_with_occupancy() if t.pk == terminal.pk)
        return ok({"terminal": payloads.terminal_payload(terminal, occupied=occupied)})


class WindowsView(_Configure):
    def get(self, request):
        self._guard(request)
        return ok({"results": [payloads.window_payload(w) for w in selectors.windows()]})


class WindowView(_Configure):
    def get(self, request, day: int):
        self._guard(request)
        window = next((w for w in selectors.windows() if w.day_id == day), None)
        if window is None:
            raise errors.not_found("This day has no operating window; the lab is closed.")
        return ok({"window": payloads.window_payload(window)})

    def put(self, request, day: int):
        data = v.body_of(request, frozenset({"opens_local", "closes_local", "version"}))
        version = None if data.get("version") is None else _version(data)
        window = configuration.set_window(
            actor=request.user,
            day_number=day,
            opens=v.clock_time("opens_local", data.get("opens_local")),
            closes=v.clock_time("closes_local", data.get("closes_local")),
            version=version,
            correlation_id=_cid(),
            source_address=client_address(request),
        )
        return ok({"window": payloads.window_payload(window)})


# --- limits and overrides ---------------------------------------------------------------------------------


class LimitsView(_Configure):
    def get(self, request):
        self._guard(request)
        state = request.query_params.get("state")
        return ok({"results": [payloads.rule_payload(r) for r in selectors.rules(state=state or None)]})

    def post(self, request):
        scope.require_limit_proposer(request.user)  # refused before the body is read (SQB-5)
        data = v.body_of(
            request, frozenset({"dimension", "activity_id", "tier_id", "day_number", "limit", "reason"})
        )
        dimension = v.choice("dimension", data.get("dimension"), tuple(Dimension.values))
        activity_id = v.whole_or_null("activity_id", data.get("activity_id"), low=1, high=2**63 - 1)
        tier_id = v.whole_or_null("tier_id", data.get("tier_id"), low=1, high=2**63 - 1)
        day = v.whole_or_null("day_number", data.get("day_number"), low=1, high=1000)
        problems = {}
        if dimension == Dimension.DAY and (day is None or tier_id is not None):
            problems["day_number"] = "A day rule names a day and no tier."
        if dimension == Dimension.ACTIVITY and (activity_id is None or tier_id is not None):
            problems["activity_id"] = "An activity rule names an activity and no tier."
        if dimension == Dimension.TIER and (tier_id is None or activity_id is not None):
            problems["tier_id"] = "A tier rule names a tier and no activity."
        if dimension == Dimension.FESTIVAL_TOTAL and (tier_id is not None or day is not None):
            problems["dimension"] = "A festival total names an activity at most."
        if problems:
            raise errors.invalid_many(problems)
        rule = configuration.propose_limit(
            actor=request.user,
            dimension=dimension,
            activity_id=activity_id,
            tier_id=tier_id,
            day_number=day,
            limit=v.whole("limit", data.get("limit"), low=0, high=1000),
            reason=v.reason_text(data.get("reason")),
            correlation_id=_cid(),
            source_address=client_address(request),
        )
        return ok({"limit": payloads.rule_payload(rule)}, status=http.HTTP_201_CREATED)


class LimitDecisionView(APIView):
    permission_classes = [IsAuthenticated, CanApproveLimits]
    approve = True

    def post(self, request, pk: int):
        data = v.body_of(request, frozenset({"reason"}))
        rule = configuration.decide_limit(
            actor=request.user,
            rule_id=pk,
            approve=self.approve,
            reason=v.reason_text(data.get("reason")),
            correlation_id=_cid(),
            source_address=client_address(request),
        )
        return ok({"limit": payloads.rule_payload(rule)})


class LimitRejectView(LimitDecisionView):
    approve = False


class OverridesView(_Configure):
    def get(self, request):
        self._guard(request)
        state = request.query_params.get("state")
        return ok(
            {"results": [payloads.override_payload(o) for o in selectors.overrides(state=state or None)]}
        )

    def post(self, request):
        scope.require_limit_proposer(request.user)
        data = v.body_of(
            request,
            frozenset({"sap_id", "unique_user_id", "activity_id", "day_number", "extra_attempts", "reason"}),
        )
        override = configuration.request_override(
            actor=request.user,
            participant_key=v.identity_key(data),
            activity_id=v.whole("activity_id", data.get("activity_id"), low=1, high=2**63 - 1),
            day_number=v.whole("day_number", data.get("day_number"), low=1, high=1000),
            extra_attempts=v.whole("extra_attempts", data.get("extra_attempts"), low=1, high=3),
            reason=v.reason_text(data.get("reason")),
            correlation_id=_cid(),
            source_address=client_address(request),
        )
        return ok({"override": payloads.override_payload(override)}, status=http.HTTP_201_CREATED)


class OverrideDecisionView(APIView):
    permission_classes = [IsAuthenticated, CanApproveLimits]
    approve = True

    def post(self, request, pk: int):
        data = v.body_of(request, frozenset({"reason"}))
        override = configuration.decide_override(
            actor=request.user,
            override_id=pk,
            approve=self.approve,
            reason=v.reason_text(data.get("reason")),
            correlation_id=_cid(),
            source_address=client_address(request),
        )
        return ok({"override": payloads.override_payload(override)})


class OverrideRejectView(OverrideDecisionView):
    approve = False


class HandleView(_Configure):
    def put(self, request, uid: str):
        data = v.body_of(request, frozenset({"external_handle"}))
        unique_user_id = v.UID_PATTERN.fullmatch(uid.upper()) and uid.upper()
        if not unique_user_id:
            raise errors.not_found("There is no such participant.")
        configuration.set_handle(
            actor=request.user,
            unique_user_id=unique_user_id,
            handle=v.handle(data.get("external_handle")),
            correlation_id=_cid(),
            source_address=client_address(request),
        )
        return ok({"set": True})


# --- sessions and the lab desk ----------------------------------------------------------------------------


def _session_body(session: LabSession) -> dict:
    return payloads.session_payload(session, activity=session.activity, event_ref=session.activity.event.ref)


class SessionsView(APIView):
    permission_classes = [IsAuthenticated, CanOperate]

    def get(self, request):
        return ok({"results": [_session_body(s) for s in selectors.sessions_for(request.user)]})

    def post(self, request):
        # Opening a session is configuration (CONFIGURE_SIDEQUEST): judged here on top of the lab capability.
        scope.require_configurer(request.user)
        data = v.body_of(request, frozenset({"activity_id", "day_number", "label"}))
        session, activity = configuration.open_session(
            actor=request.user,
            activity_id=v.whole("activity_id", data.get("activity_id"), low=1, high=2**63 - 1),
            day_number=v.whole("day_number", data.get("day_number"), low=1, high=1000),
            label=v.text("label", data.get("label"), high=80),
            correlation_id=_cid(),
            source_address=client_address(request),
        )
        session.activity = activity
        return ok({"session": _session_body(session)}, status=http.HTTP_201_CREATED)


class SessionCloseView(_Configure):
    def post(self, request, ref: str):
        v.session_ref_or_404(ref)
        v.body_of(request, frozenset())
        session = configuration.close_session(
            actor=request.user, ref=ref, correlation_id=_cid(), source_address=client_address(request)
        )
        return ok({"session": _session_body(session)})


class BoardView(APIView):
    """The terminal grid of a session: free, in use (attempt ref and start time). No participant names."""

    permission_classes = [IsAuthenticated, CanOperate]

    def get(self, request, ref: str):
        v.session_ref_or_404(ref)
        session = LabSession.objects.select_related("activity__event").filter(ref=ref).first()
        if session is None:
            raise errors.not_found("There is no such lab session.")
        from apps.accounts.services.actors import current_actor
        from apps.events.scope import STAFF_ROLES  # noqa: F401

        me = current_actor(request.user.pk, roles=scope.OPERATOR_ROLES)
        scope.require_operator(me, session, event=session.activity.event)
        grid = []
        for terminal, attempt in selectors.terminals_with_occupancy():
            body = payloads.terminal_payload(terminal, occupied=attempt is not None)
            body["attempt"] = (
                {
                    "ref": attempt.ref,
                    "started_at": attempt.started_at.isoformat(),
                    "tier": attempt.tier.code,
                    "in_this_session": attempt.session_id == session.pk,
                }
                if attempt
                else None
            )
            grid.append(body)
        return ok({"session": _session_body(session), "terminals": grid})


def _session_context(ref: str):
    """A claim of the session id only; the desk rebuilds the context from the row it locks (E-29)."""
    session_id = LabSession.objects.filter(ref=ref).values_list("pk", flat=True).first()
    if session_id is None:
        raise errors.not_found("There is no such lab session.")
    return scope.session_claim(session_id)


def _refusal_body(result) -> dict:
    return {
        "ok": False,
        "code": str(result.error.code),
        "reason": result.refusal,
        "message": result.error.message,
    }


class LookupView(APIView):
    permission_classes = [IsAuthenticated, CanOperate]

    def post(self, request):
        data = v.body_of(request, frozenset({"session", "sap_id", "unique_user_id", "qr"}))
        ref = v.session_ref(data.get("session"))
        if "qr" in data:
            lookup.resolve_key(qr=data["qr"])  # dark until 4.6b1a (CP-Q): refused 400
        key_type, value = v.identity_key({k: data[k] for k in ("sap_id", "unique_user_id") if k in data})
        result = lookup.find(
            request.user.pk,
            context=_session_context(ref),
            correlation_id=_cid(),
            source_address=client_address(request),
            **{key_type: value},
        )
        if not result.ok:
            raise result.error
        return ok({"card": result.card})


class CheckinView(APIView):
    permission_classes = [IsAuthenticated, CanOperate]

    def post(self, request):
        data = v.body_of(request, frozenset({"session", "sap_id", "unique_user_id", "qr"}))
        ref = v.session_ref(data.get("session"))
        if "qr" in data:
            lookup.resolve_key(qr=data["qr"])
        key_type, value = v.identity_key({k: data[k] for k in ("sap_id", "unique_user_id") if k in data})
        done = lab.check_in(
            operator_id=request.user.pk,
            session_ref=ref,
            key_type=key_type,
            key_value=value,
            correlation_id=_cid(),
            source_address=client_address(request),
        )
        return ok(
            {"checkin": {"ref": done.checkin.ref, "created": done.created}, "card": done.card},
            status=http.HTTP_201_CREATED if done.created else http.HTTP_200_OK,
        )


class AttemptsView(APIView):
    permission_classes = [IsAuthenticated, CanOperate]

    def post(self, request):
        data = v.body_of(request, frozenset({"checkin", "terminal", "tier", "external_handle"}))
        key = v.idempotency_key(request.headers.get("Idempotency-Key"))
        checkin = v.checkin_ref(data.get("checkin"))
        terminal = v.text("terminal", data.get("terminal"), high=24)
        tier = v.code("tier", data.get("tier"))
        handle = None if data.get("external_handle") in (None, "") else v.handle(data["external_handle"])
        digest = records.request_hash(
            {"checkin": checkin, "terminal": terminal, "tier": tier, "external_handle": handle}
        )
        started = lab.start_attempt(
            operator_id=request.user.pk,
            checkin_ref=checkin,
            terminal_code=terminal,
            tier_code=tier,
            external_handle=handle,
            idempotency_key=key,
            request_digest=digest,
            correlation_id=_cid(),
            source_address=client_address(request),
        )
        attempt = started.attempt
        body = payloads.attempt_payload(
            attempt, tier_code=attempt.tier.code, terminal_code=attempt.terminal_assigned.code
        )
        return ok({"attempt": body, "replayed": started.replayed}, status=http.HTTP_201_CREATED)


class AttemptFinishView(APIView):
    permission_classes = [IsAuthenticated, CanOperate]

    def post(self, request, ref: str):
        v.attempt_ref_or_404(ref)
        v.body_of(request, frozenset())
        attempt = lab.finish_attempt(
            operator_id=request.user.pk,
            attempt_ref=ref,
            correlation_id=_cid(),
            source_address=client_address(request),
        )
        return ok(
            {
                "attempt": payloads.attempt_payload(
                    attempt, tier_code=attempt.tier.code, terminal_code=attempt.terminal_assigned.code
                )
            }
        )


class RetrospectiveView(APIView):
    permission_classes = [IsAuthenticated, CanRetro]

    def post(self, request):
        data = v.body_of(
            request,
            frozenset(
                {
                    "sap_id",
                    "unique_user_id",
                    "tier_id",
                    "terminal",
                    "external_handle",
                    "started_at",
                    "completed_at",
                    "reason",
                    "session",
                }
            ),
        )
        key = v.identity_key({k: data[k] for k in ("sap_id", "unique_user_id") if k in data})
        attempt = lab.record_retrospective(
            operator_id=request.user.pk,
            participant_key=key,
            tier_id=v.whole("tier_id", data.get("tier_id"), low=1, high=2**63 - 1),
            terminal_code=v.text("terminal", data.get("terminal"), high=24),
            external_handle=None
            if data.get("external_handle") in (None, "")
            else v.handle(data["external_handle"]),
            started_at=v.instant("started_at", data.get("started_at")),
            completed_at=v.instant("completed_at", data.get("completed_at")),
            reason=v.reason_text(data.get("reason")),
            session_ref=None if data.get("session") is None else v.session_ref(data["session"]),
            correlation_id=_cid(),
            source_address=client_address(request),
        )
        return ok(
            {
                "attempt": payloads.attempt_payload(
                    attempt, tier_code=attempt.tier.code, terminal_code=attempt.terminal_assigned.code
                )
            },
            status=http.HTTP_201_CREATED,
        )
