"""The results routes (plan 4.6f section 6; SRS 15.4a). Thin: the capability is checked before the body is
read,
the body is validated by `validation`, the work is `service`'s. Every response is `Cache-Control: private,
no-store`. A Coordinator may submit and read for the events they are assigned to; finalise, unfinalise, settle
and unsettle are Admin only (`FINALISE_EVENTS`, §2.2.4 "cannot finalise winners")."""

from __future__ import annotations

from rest_framework.response import Response
from rest_framework.views import APIView

from apps.access.capabilities import Capability
from apps.access.permissions import requires
from apps.audit import service as audit
from apps.core.db.snapshot import read_snapshot
from apps.core.pagination import EnvelopePageNumberPagination
from apps.events import scope
from apps.events.models import RegisterableEvent
from apps.events.views import CapabilityByMethod

from . import selectors, service, validation

CanView = requires(Capability.VIEW_EVENTS, "Only an Admin or an Event Coordinator may see results.")
CanSubmit = requires(
    Capability.SUBMIT_EVENT_RESULTS, "Only an Admin or an Event Coordinator may submit results."
)
CanFinalise = requires(Capability.FINALISE_EVENTS, "Only an Admin may finalise, unfinalise or settle.")


def _no_store(response: Response) -> Response:
    response["Cache-Control"] = "private, no-store"
    return response


def _ctx(request) -> service.Context:
    return service.Context(
        correlation_id=audit.new_correlation_id(), source_address=audit.client_address(request)
    )


def _event_in_scope(request, event_id: int) -> RegisterableEvent:
    event = RegisterableEvent.objects.filter(pk=event_id).first()
    if event is None:
        raise validation.not_found("There is no such event.")
    scope.require_view(request.user, event)  # an Admin, or the Coordinator assigned to this event
    return event


def _event_body(event: RegisterableEvent) -> dict:
    return {"id": event.pk, "ref": event.ref, "state": event.state, "version": event.version}


def _finalisation_body(row) -> dict:
    return {
        "ref": row.ref,
        "reward": row.reward,
        "config_version": row.event_config_version,
        "reversed": row.reversed_at is not None,
    }


class ResultsView(CapabilityByMethod, APIView):
    """`GET` the Results page data; `POST` a submission (FR-REG-38, 39)."""

    capabilities = {"GET": CanView, "POST": CanSubmit}

    def get(self, request, event_id: int):
        event = _event_in_scope(request, event_id)
        with read_snapshot():
            body = selectors.results_view(event)
        return _no_store(Response({"ok": True, **body}))

    def post(self, request, event_id: int):
        body = validation.submit_body(request.data)
        done = service.submit(actor_id=request.user.pk, event_id=event_id, body=body, ctx=_ctx(request))
        result = done["result"]
        return _no_store(
            Response(
                {
                    "ok": True,
                    "result": {"ref": result.ref, "revision": result.revision},
                    "event": _event_body(done["event"]),
                },
                status=201,
            )
        )


class CandidatesView(CapabilityByMethod, APIView):
    """`GET /api/admin/events/<id>/results/candidates?q=` (RF-16): the placement picker."""

    capabilities = {"GET": CanSubmit}

    def get(self, request, event_id: int):
        event = _event_in_scope(request, event_id)
        term = validation.search(request.query_params.get("q"))
        paginator = EnvelopePageNumberPagination()
        paginator.page_size = selectors.CANDIDATE_PAGE
        with read_snapshot():
            page = list(
                paginator.paginate_queryset(selectors.candidates(event, term=term), request, view=self)
            )
            rows = selectors.candidate_rows(page, event=event)
        return _no_store(paginator.get_paginated_response(rows))


class FinaliseView(CapabilityByMethod, APIView):
    capabilities = {"POST": CanFinalise}

    def post(self, request, event_id: int):
        body = validation.finalise_body(request.data)
        done = service.finalise(actor_id=request.user.pk, event_id=event_id, body=body, ctx=_ctx(request))
        return _no_store(
            Response(
                {
                    "ok": True,
                    "replayed": done["replayed"],
                    "finalisation": _finalisation_body(done["finalisation"]),
                    "total_issued": done["issued"],
                    "event": _event_body(done["event"]),
                }
            )
        )


class UnfinaliseView(CapabilityByMethod, APIView):
    capabilities = {"POST": CanFinalise}

    def post(self, request, event_id: int):
        body = validation.reason_only_body(request.data)
        done = service.unfinalise(actor_id=request.user.pk, event_id=event_id, body=body, ctx=_ctx(request))
        return _no_store(
            Response(
                {
                    "ok": True,
                    "finalisation": _finalisation_body(done["finalisation"]),
                    "reversals": done["reversals"],
                    "shortfall_total": done["shortfall_total"],
                    "settled_markets": done["settled_markets"],
                    "event": _event_body(done["event"]),
                }
            )
        )


class SettleView(CapabilityByMethod, APIView):
    capabilities = {"POST": CanFinalise}

    def post(self, request, event_id: int):
        body = validation.reason_only_body(request.data)
        done = service.settle(actor_id=request.user.pk, event_id=event_id, body=body, ctx=_ctx(request))
        return _no_store(Response({"ok": True, "event": _event_body(done["event"])}))


class UnsettleView(CapabilityByMethod, APIView):
    capabilities = {"POST": CanFinalise}

    def post(self, request, event_id: int):
        body = validation.reason_only_body(request.data)
        done = service.unsettle(actor_id=request.user.pk, event_id=event_id, body=body, ctx=_ctx(request))
        return _no_store(Response({"ok": True, "event": _event_body(done["event"])}))
