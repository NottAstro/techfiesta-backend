"""The participant's registration routes (plan section 9; FR-API-19a, 20, 20a, 20c, 30). Thin: parse, call a
service, shape the response. The capability is checked before any lookup (N-6), so a staff caller gets 403 on
a foreign ref, never a 404."""

from __future__ import annotations

import re

from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.access.capabilities import Capability
from apps.access.permissions import requires
from apps.audit import service as audit
from apps.core.db.snapshot import read_snapshot
from apps.core.errors import ApiError, ErrorCode
from apps.core.pagination import EnvelopePageNumberPagination

from . import (
    cancellation,
    checkout,
    features,
    intervention,
    invitations,
    lookup,
    roster,
    selectors,
    serializers,
    staff,
)
from . import selection as payload
from .models import Team

CanRegister = requires(Capability.REGISTER_FOR_EVENTS, "Only a participant may register for events.")
CanViewStaff = requires(Capability.VIEW_EVENTS, "Only an Admin or an Event Coordinator may do this.")
CanViewRosters = requires(Capability.VIEW_TEAM_ROSTERS, "Only an Admin or an Event Coordinator may do this.")
CanCancel = requires(Capability.CANCEL_REGISTRATIONS, "Only an Admin may cancel a registration.")
CanManageRosters = requires(Capability.MANAGE_TEAM_ROSTERS, "Only an Admin may manage team rosters.")
CanViewOwn = requires(Capability.VIEW_OWN_REGISTRATIONS, "Only a participant has registrations.")
KEY_PATTERN = re.compile(r"^[A-Za-z0-9_-]{8,64}$", re.ASCII)
KEY_MESSAGE = "An Idempotency-Key of 8 to 64 letters, digits, - or _ is required."
NOT_FOUND = "There is no such record."


def _not_found() -> ApiError:
    return ApiError(ErrorCode.NOT_FOUND, NOT_FOUND, status=404)


class ValidateView(APIView):
    """`POST /api/registrations/validate`: the dry run (CK-10). Writes nothing, takes no lock."""

    permission_classes = [IsAuthenticated, CanRegister]

    def post(self, request):
        entries = payload.parse(request.data, require_total=False)
        result = checkout.validate(payer_id=request.user.pk, entries=entries)
        return Response(serializers.dry_run_json(result))


class RegistrationsView(APIView):
    permission_classes = [IsAuthenticated, CanRegister]

    def get(self, request):
        paginator = EnvelopePageNumberPagination()
        with read_snapshot():
            page = paginator.paginate_queryset(
                selectors.registrations_of(request.user.pk), request, view=self
            )
            rows = [serializers.registration_json(r) for r in page]
        return paginator.get_paginated_response(rows)

    def post(self, request):
        """`POST /api/registrations`: submit a checkout (CK-11: the `Idempotency-Key` header is required)."""
        key = request.META.get("HTTP_IDEMPOTENCY_KEY")
        problems: dict[str, str] = {}
        if not isinstance(key, str) or not KEY_PATTERN.fullmatch(key):
            problems["idempotency_key"] = KEY_MESSAGE
        try:
            entries = payload.parse(request.data, require_total=True)
        except ApiError as refused:
            problems.update(refused.errors)
            entries = None
        if problems:
            raise payload.invalid(problems)
        outcome = checkout.submit(
            payer_id=request.user.pk,
            entries=entries,
            request_key=key,
            correlation_id=audit.new_correlation_id(),
            source_address=audit.client_address(request),
        )
        with read_snapshot():
            items = selectors.line_items_of([outcome.order.pk])[outcome.order.pk]
            body = serializers.order_json(outcome.order, items)
        return Response({"ok": True, "replayed": outcome.replayed, "order": body}, status=201)


class RegistrationView(APIView):
    """`GET /api/registrations/<RG-ref>`: one of the caller's own registrations."""

    permission_classes = [IsAuthenticated, CanViewOwn]

    def get(self, request, ref: str):
        registration = selectors.registration_of(request.user.pk, ref)
        if registration is None:
            raise _not_found()
        return Response({"ok": True, "registration": serializers.registration_json(registration)})


class OrdersView(APIView):
    permission_classes = [IsAuthenticated, CanViewOwn]

    def get(self, request):
        paginator = EnvelopePageNumberPagination()
        with read_snapshot():
            page = list(paginator.paginate_queryset(selectors.orders_of(request.user.pk), request, view=self))
            items = selectors.line_items_of([order.pk for order in page])
            rows = [serializers.order_json(order, items[order.pk]) for order in page]
        return paginator.get_paginated_response(rows)


class OrderView(APIView):
    """`GET /api/orders/<OR-ref>`: the order as it is now, with its history (FR-API-20c)."""

    permission_classes = [IsAuthenticated, CanViewOwn]

    def get(self, request, ref: str):
        with read_snapshot():
            order = selectors.order_of(request.user.pk, ref)
            if order is None:
                raise _not_found()
            items = selectors.line_items_of([order.pk])[order.pk]
            body = serializers.order_json(order, items, history=selectors.history_of(order.pk))
        return Response({"ok": True, "order": body})


# --- Teams and invitations (slice 4.6c1; plan section 8) ---------------------------------------------------

INVITATION_STATES = ("INVITED", "ACCEPTED", "DECLINED", "REMOVED", "EXPIRED")


def _teams_enabled() -> None:
    """Review L5: until 4.6d adds the roster-lock job the team routes that start or change a roster answer as
    if they did not exist (fail closed), like the TEAM line of the checkout
    (`features.TEAM_CHECKOUT_ENABLED`).
    The reads stay open: they only show what exists."""
    if not features.TEAM_CHECKOUT_ENABLED:
        raise _not_found()


def _no_store(response: Response) -> Response:
    """The roster and the lookup carry other people's names: never cached (review L-4)."""
    response["Cache-Control"] = "private, no-store"
    return response


def _only(body, allowed: frozenset[str]) -> None:
    if not isinstance(body, dict):
        raise payload.invalid({"": "Send a JSON object."}, "Send a JSON object.")
    extra = {key: payload.NOT_ACCEPTED for key in sorted(set(body) - allowed)}
    if extra:
        raise payload.invalid(extra)


def _team_body(team, viewer_id: int) -> dict:
    from . import clock

    team = selectors.team_for_viewer(viewer_id, team.ref) or team
    return serializers.team_json(team, viewer_id, now=clock.checkout_instant())


class TeamLookupView(APIView):
    """`GET /api/teams/lookup?key=`: name and account state, nothing else (FR-API-22, review H-2). No other
    query parameter is accepted: the lookup never takes an event or a team context."""

    permission_classes = [IsAuthenticated, CanRegister]

    def get(self, request):
        _teams_enabled()
        extra = {name: payload.NOT_ACCEPTED for name in sorted(set(request.query_params) - {"key"})}
        if extra:
            raise payload.invalid(extra)
        found = lookup.lookup(account_id=request.user.pk, raw_key=request.query_params.get("key"))
        return _no_store(Response({"ok": True, "lookup": found.as_json()}))


class TeamView(APIView):
    """`GET /api/teams/<TM-ref>`: a team the caller leads, belongs to or is invited to; else 404."""

    permission_classes = [IsAuthenticated, CanViewOwn]

    def get(self, request, ref: str):
        with read_snapshot():
            team = selectors.team_for_viewer(request.user.pk, ref)
            if team is None:
                raise _not_found()
            body = _team_body(team, request.user.pk)
        return _no_store(Response({"ok": True, "team": body}))


class TeamMembersView(APIView):
    """`POST /api/teams/<TM-ref>/members` `{"key": ...}`: invite a member (201; 200 when the key is already
    live on the team)."""

    permission_classes = [IsAuthenticated, CanRegister]

    def post(self, request, ref: str):
        _teams_enabled()
        _only(request.data, frozenset({"key"}))
        outcome = roster.invite(
            leader_id=request.user.pk,
            team_ref=ref,
            raw_key=request.data.get("key"),
            correlation_id=audit.new_correlation_id(),
            source_address=audit.client_address(request),
        )
        with read_snapshot():
            body = {
                "ok": True,
                "replayed": outcome.replayed,
                "member": serializers.invite_json(outcome),
                "team": _team_body(outcome.team, request.user.pk),
            }
        return _no_store(Response(body, status=200 if outcome.replayed else 201))


class TeamMemberView(APIView):
    """`DELETE /api/teams/<TM-ref>/members/<IV-ref>`: remove a slot (leader only, never the leader's own)."""

    permission_classes = [IsAuthenticated, CanRegister]

    def delete(self, request, ref: str, member: str):
        _teams_enabled()
        outcome = roster.remove(
            leader_id=request.user.pk,
            team_ref=ref,
            member_ref=member,
            correlation_id=audit.new_correlation_id(),
            source_address=audit.client_address(request),
        )
        with read_snapshot():
            body = {
                "ok": True,
                "replayed": outcome.replayed,
                "member": serializers.member_json(selectors.slots_of_one(outcome.slot.pk)),
                "team": _team_body(outcome.team, request.user.pk),
            }
        return _no_store(Response(body))


class InvitationsView(APIView):
    """`GET /api/invitations?state=&page=&page_size=`: the caller's own invitations, every state."""

    permission_classes = [IsAuthenticated, CanViewOwn]

    def get(self, request):
        from . import clock, evaluate

        state = request.query_params.get("state")
        if state is not None and state not in INVITATION_STATES:
            raise payload.invalid({"state": "Must be one of " + ", ".join(INVITATION_STATES) + "."})
        paginator = EnvelopePageNumberPagination()
        with read_snapshot():
            page = list(
                paginator.paginate_queryset(
                    selectors.invitations_of(request.user.pk, state), request, view=self
                )
            )
            now = clock.checkout_instant()
            rows = [
                serializers.invitation_json(
                    slot,
                    now=now,
                    committed=slot.state == "INVITED"
                    and evaluate.has_active_registration(request.user.pk, slot.event_id),
                )
                for slot in page
            ]
        return _no_store(paginator.get_paginated_response(rows))


class _RespondView(APIView):
    permission_classes = [IsAuthenticated, CanRegister]
    service = None

    def post(self, request, ref: str):
        _teams_enabled()
        outcome = self.service(
            account_id=request.user.pk,
            ref=ref,
            correlation_id=audit.new_correlation_id(),
            source_address=audit.client_address(request),
        )
        from . import clock, evaluate

        with read_snapshot():
            slot = selectors.slot_for_invitation(outcome.slot.pk)
            body = {
                "ok": True,
                "replayed": outcome.replayed,
                "invitation": serializers.invitation_json(
                    slot, now=clock.checkout_instant(), committed=False
                ),
            }
            if outcome.registration is not None:
                row = selectors.registration_of(request.user.pk, outcome.registration.ref)
                body["registration"] = serializers.registration_json(row)
            del evaluate
        return _no_store(Response(body))


class InvitationAcceptView(_RespondView):
    service = staticmethod(invitations.accept)


class InvitationDeclineView(_RespondView):
    service = staticmethod(invitations.decline)


class StaffRegistrationCancelView(APIView):
    """`POST /api/admin/registrations/<RG-ref>/cancel` (4.6d1 RL-9; FR-REG-35; Admin only). The capability is
    checked before any lookup, so a foreign reference is 403 for every other role."""

    permission_classes = [IsAuthenticated, CanCancel]

    def post(self, request, ref: str):
        outcome = cancellation.cancel_registration(
            ref,
            request.data,
            actor=request.user,
            correlation_id=audit.new_correlation_id(),
            source_address=audit.client_address(request),
        )
        reversal = outcome.reversal
        with read_snapshot():
            registration = staff.registration_for(request.user, ref)
            item = selectors.line_item_of_registration(registration.pk)
            history = selectors.history_of(registration.order_id)
            body = serializers.staff_detail_json(registration, item, history, viewer=request.user)
        return Response(
            {
                "ok": True,
                "replayed": outcome.replayed,
                "registration": body,
                "reversal": None
                if reversal is None
                else {
                    "reversal_id": reversal.reversal_id,
                    "amount": reversal.amount,
                    "recovered": reversal.recovered,
                    "shortfall": reversal.shortfall,
                },
                "place_returned": outcome.place_returned,
            }
        )


class StaffEventRegistrationsView(APIView):
    """`GET /api/admin/events/<id>/registrations?state=&q=&page=`: an event's registrations for staff (plan
    22). Capability first, then the event (404), then scope (403 for a Coordinator's foreign event)."""

    permission_classes = [IsAuthenticated, CanViewStaff]

    def get(self, request, pk: int):
        state = staff.parse_state(request.query_params.get("state"))
        term = staff.parse_search(request.query_params.get("q"))
        paginator = EnvelopePageNumberPagination()
        with read_snapshot():
            event = staff.event_for(request.user, pk)
            page = paginator.paginate_queryset(
                staff.registrations_of_event(event, state=state, term=term), request, view=self
            )
            rows = [serializers.staff_row_json(r) for r in page]
            summary = serializers.staff_event_json(event)
        response = paginator.get_paginated_response(rows)
        response.data["event"] = summary
        return response


class StaffRegistrationView(APIView):
    """`GET /api/admin/registrations/<RG-ref>`: one registration for staff, in one snapshot."""

    permission_classes = [IsAuthenticated, CanViewStaff]

    def get(self, request, ref: str):
        with read_snapshot():
            registration = staff.registration_for(request.user, ref)
            item = selectors.line_item_of_registration(registration.pk)
            history = selectors.history_of(registration.order_id)
            body = serializers.staff_detail_json(registration, item, history, viewer=request.user)
        return Response({"ok": True, "registration": body})


class StaffTeamCancelView(APIView):
    """`POST /api/admin/teams/<TM-ref>/cancel` (4.6d2 RL-12; FR-REG-36 (7); CANCEL_REGISTRATIONS)."""

    permission_classes = [IsAuthenticated, CanCancel]

    def post(self, request, ref: str):
        outcome = intervention.cancel_team(
            ref,
            request.data,
            actor=request.user,
            correlation_id=audit.new_correlation_id(),
            source_address=audit.client_address(request),
        )
        reversal = outcome.reversal
        with read_snapshot():
            team = Team.objects.select_related("event", "order").get(pk=outcome.team.pk)
            body = serializers.staff_team_json(team)
        return Response(
            {
                "ok": True,
                "replayed": outcome.replayed,
                "team": body,
                "reversal": None
                if reversal is None
                else {
                    "reversal_id": reversal.reversal_id,
                    "amount": reversal.amount,
                    "recovered": reversal.recovered,
                    "shortfall": reversal.shortfall,
                },
                "place_returned": outcome.place_returned,
            }
        )


class StaffTeamMemberRemoveView(APIView):
    """`POST /api/admin/teams/<TM-ref>/members/<IV-ref>/remove` (4.6d2 RL-13; MANAGE_TEAM_ROSTERS)."""

    permission_classes = [IsAuthenticated, CanManageRosters]

    def post(self, request, ref: str, member: str):
        outcome = intervention.remove_member(
            ref,
            member,
            request.data,
            actor=request.user,
            correlation_id=audit.new_correlation_id(),
            source_address=audit.client_address(request),
        )
        with read_snapshot():
            team = Team.objects.select_related("event", "order").get(pk=outcome.team.pk)
            body = serializers.staff_team_json(team)
        return Response({"ok": True, "replayed": outcome.replayed, "team": body})


class StaffTeamLeaderView(APIView):
    """`POST /api/admin/teams/<TM-ref>/leader` (4.6d2 RL-14; MANAGE_TEAM_ROSTERS, Admin only)."""

    permission_classes = [IsAuthenticated, CanManageRosters]

    def post(self, request, ref: str):
        outcome = intervention.transfer_leader(
            ref,
            request.data,
            actor=request.user,
            correlation_id=audit.new_correlation_id(),
            source_address=audit.client_address(request),
        )
        with read_snapshot():
            team = Team.objects.select_related("event", "order").get(pk=outcome.team.pk)
            body = serializers.staff_team_json(team)
        return Response({"ok": True, "replayed": outcome.replayed, "team": body})


class StaffEventTeamsView(APIView):
    """`GET /api/admin/events/<id>/teams?state=&held_reason=&page=` (4.6c2 plan §21; ED-08, FR-TEAM-52)."""

    permission_classes = [IsAuthenticated, CanViewRosters]

    def get(self, request, pk: int):
        state = staff.parse_team_state(request.query_params.get("state"))
        held_reason = staff.parse_held_reason(request.query_params.get("held_reason"))
        paginator = EnvelopePageNumberPagination()
        with read_snapshot():
            event = staff.event_for(request.user, pk)
            page = paginator.paginate_queryset(
                staff.teams_of_event(event, state=state, held_reason=held_reason), request, view=self
            )
            rows = serializers.staff_teams_json(page)
            summary = serializers.staff_event_json(event)
        response = paginator.get_paginated_response(rows)
        response.data["event"] = summary
        return response


class StaffTeamView(APIView):
    """`GET /api/admin/teams/<TM-ref>` (4.6c2 plan §21; ED-08, FR-TEAM-52)."""

    permission_classes = [IsAuthenticated, CanViewRosters]

    def get(self, request, ref: str):
        with read_snapshot():
            team = staff.team_for(request.user, ref)
            body = serializers.staff_team_json(team)
        return Response({"ok": True, "team": body})


class StaffEventTeamsAtRiskView(APIView):
    """`GET /api/admin/events/<id>/teams/at-risk` (4.6c2 plan §21; FR-TEAM-45, AT-TEAM-19)."""

    permission_classes = [IsAuthenticated, CanViewRosters]

    def get(self, request, pk: int):
        from django.utils import timezone as dj_tz

        from . import teams as reg_teams

        with read_snapshot():
            event = staff.event_for(request.user, pk)
            now = dj_tz.now()
            rows = staff.at_risk_of_event(event, now=now)
            summary = serializers.staff_event_json(event)
            lock_at = serializers.local_iso(event.roster_lock_at)
            locked = reg_teams.roster_locked(event, now)
        return Response(
            {
                "ok": True,
                "event": summary,
                "roster_lock_at": lock_at,
                "roster_locked": locked,
                "count": len(rows),
                "results": rows,
            }
        )


class StaffReviewFlagsView(APIView):
    """`GET /api/admin/registrations/review-flags?state=&page=` (4.6c2 FR-TEAM-51; Admin only)."""

    permission_classes = [IsAuthenticated, CanManageRosters]

    def get(self, request):
        from . import review_flags

        state = review_flags.parse_flag_state(request.query_params.get("state"))
        paginator = EnvelopePageNumberPagination()
        with read_snapshot():
            page = paginator.paginate_queryset(review_flags.list_flags(state=state), request, view=self)
            rows = [serializers.review_flag_json(f) for f in page]
        return paginator.get_paginated_response(rows)


class StaffReviewFlagResolveView(APIView):
    """`POST /api/admin/registrations/review-flags/<RF-ref>/resolve` (4.6c2 FR-TEAM-51; Admin only)."""

    permission_classes = [IsAuthenticated, CanManageRosters]

    def post(self, request, ref: str):
        from . import review_flags

        outcome = review_flags.resolve_flag(
            ref,
            request.data,
            actor=request.user,
            correlation_id=audit.new_correlation_id(),
            source_address=audit.client_address(request),
        )
        return Response(
            {
                "ok": True,
                "replayed": outcome.replayed,
                "flag": serializers.review_flag_json(outcome.flag),
            }
        )
