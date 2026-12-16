"""SideQuest 4.8c routes: flags, notes, evidence, review queue/decisions, force-settle and reversals due."""

from __future__ import annotations

from django.http import HttpResponse
from rest_framework import status as http
from rest_framework.parsers import JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from apps.access.capabilities import Capability
from apps.access.permissions import requires
from apps.audit import service as audit
from apps.audit.service import client_address
from apps.core.responses import ok

from . import errors, evidence, flags, reversal_due, review, scope
from . import validation as v
from .models import AttemptState, NoteKind, SideQuestSettings
from .uploads import ENVELOPE_ALLOWANCE, HeaderCsrfAuthentication, MultiFileCappedUploadHandler

CanFlag = requires(Capability.FLAG_ATTEMPT, "You may not flag attempts.")
CanReview = requires(Capability.REVIEW_ATTEMPTS, "You may not review SideQuest attempts.")
CanViewAttempts = requires(Capability.VIEW_ATTEMPTS, "You may not view SideQuest attempts.")
CanForceSettle = requires(
    Capability.FORCE_SETTLE_FLAGS, "Only an Admin may force-settle flags or waive reversals."
)
CanViewEvidence = requires(Capability.VIEW_EVIDENCE, "You may not view SideQuest evidence.")
CanFileReversal = requires(Capability.ADJUST_COINS, "You may not file coin reversals.")

FLAG_FIELDS = frozenset({"observation", "reason", "recommended_outcome"})
NOTE_FIELDS = frozenset({"kind", "text"})


def _cid():
    return audit.new_correlation_id()


def _parse_flag_or_note_request(
    request, allowed_fields: frozenset[str], handler: MultiFileCappedUploadHandler | None
):
    if handler is not None:
        data = request.POST
        if handler.exceeded:
            raise errors.evidence_too_large(handler.limit)
        if handler.too_many_files:
            raise errors.evidence_limit()
        unknown = sorted(str(k) for k in data if k not in allowed_fields)
        if handler.bad_shape or unknown or any(k != "evidence" for k in request.FILES):
            if unknown:
                raise errors.invalid_many({name: v.NOT_A_FIELD for name in unknown})
            raise errors.evidence_shape()
        fields = {k: data.get(k) for k in data}
        uploaded = request.FILES.getlist("evidence")
        return fields, uploaded
    return v.body_of(request, allowed_fields), []


class _EvidenceUploadMixin(APIView):
    authentication_classes = [HeaderCsrfAuthentication]
    parser_classes = [JSONParser, MultiPartParser]
    handler: MultiFileCappedUploadHandler | None = None

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        self.handler = None
        if (request.content_type or "").lower().startswith("multipart/form-data"):
            if not scope.may_possibly_flag(request.user):
                raise errors.forbidden(scope.NOT_FLAGGER)
            limit = SideQuestSettings.objects.values_list("evidence_max_bytes", flat=True).get(pk=1)
            declared = request.META.get("CONTENT_LENGTH", "")
            if (
                declared.isdigit()
                and int(declared) > limit * evidence.MAX_EVIDENCE_FILES + ENVELOPE_ALLOWANCE
            ):
                raise errors.evidence_too_large(limit)
            self.handler = MultiFileCappedUploadHandler(request._request, limit)
            request._request.upload_handlers = [self.handler]


class AttemptFlagView(_EvidenceUploadMixin):
    permission_classes = [IsAuthenticated, CanFlag]

    def post(self, request, ref: str):
        uploaded = []
        try:
            data, uploaded = _parse_flag_or_note_request(request, FLAG_FIELDS, self.handler)
            res = flags.flag_attempt(
                actor_id=request.user.pk,
                attempt_ref=ref,
                observation=data.get("observation"),
                reason=data.get("reason"),
                recommended_outcome=data.get("recommended_outcome") or "",
                uploaded_files=uploaded,
                correlation_id=_cid(),
                source_address=client_address(request),
            )
        finally:
            if self.handler is not None:
                self.handler.close()
            for f in uploaded:
                f.close()
        return ok(
            {
                "flag": flags.flag_payload(
                    res.flag, evidence_refs=[n.stored_file.ref for n in res.notes if n.stored_file_id]
                ),
                "attempt": {
                    "ref": res.attempt.ref,
                    "state": res.attempt.state,
                    "version": res.attempt.version,
                },
                "evidence_count": len(res.notes),
            },
            status=http.HTTP_201_CREATED,
        )


class AttemptNotesView(_EvidenceUploadMixin):
    permission_classes = [IsAuthenticated, CanFlag]

    def post(self, request, ref: str):
        uploaded = []
        try:
            data, uploaded = _parse_flag_or_note_request(request, NOTE_FIELDS, self.handler)
            notes = flags.add_note(
                actor_id=request.user.pk,
                attempt_ref=ref,
                kind=data.get("kind") or (NoteKind.EVIDENCE if uploaded else NoteKind.NOTE),
                text=data.get("text") or "",
                uploaded_files=uploaded,
                correlation_id=_cid(),
                source_address=client_address(request),
            )
        finally:
            if self.handler is not None:
                self.handler.close()
            for f in uploaded:
                f.close()
        return ok(
            {
                "notes": [
                    {
                        "id": n.pk,
                        "kind": n.kind,
                        "text": n.text,
                        "evidence_ref": n.stored_file.ref if n.stored_file_id else None,
                        "created_at": n.created_at.isoformat() if n.created_at else None,
                    }
                    for n in notes
                ]
            },
            status=http.HTTP_201_CREATED,
        )


class AttemptDetailView(APIView):
    permission_classes = [IsAuthenticated, CanViewAttempts]

    def get(self, request, ref: str):
        detail = review.attempt_detail(actor_id=request.user.pk, attempt_ref=ref)
        resp = ok({"attempt": detail})
        resp["ETag"] = f'"{detail["version"]}"'
        return resp


class AttemptReviewView(APIView):
    permission_classes = [IsAuthenticated, CanReview]

    def post(self, request, ref: str):
        data = v.body_of(request, frozenset({"decision", "reason_code", "notes", "version"}))
        expected_version = v.attempt_version(data, request.headers.get("If-Match"), required=True)
        res = review.review_attempt(
            actor_id=request.user.pk,
            attempt_ref=ref,
            decision=data.get("decision"),
            reason_code=data.get("reason_code") or "",
            notes=data.get("notes") or "",
            expected_version=expected_version,
            correlation_id=_cid(),
            source_address=client_address(request),
        )
        return ok(
            {
                "attempt": {
                    "ref": res.attempt.ref,
                    "state": res.attempt.state,
                    "version": res.attempt.version,
                    "is_first_completion": res.attempt.is_first_completion,
                    "reward_entry_ref": res.reward_entry_ref,
                    "first_completion_entry_ref": res.first_completion_entry_ref,
                },
                "decision": {
                    "decision": res.decision.decision,
                    "threshold_unmet": res.decision.threshold_unmet or None,
                    "flags_resolved": res.flags_resolved,
                    "decided_at": res.decision.decided_at.isoformat(),
                },
            }
        )


class BulkApproveView(APIView):
    permission_classes = [IsAuthenticated, CanReview]

    def post(self, request):
        data = v.body_of(request, frozenset({"attempts", "notes"}))
        outcomes = review.bulk_approve(
            actor_id=request.user.pk,
            attempt_refs=data.get("attempts"),
            notes=data.get("notes") or "",
            correlation_id=_cid(),
            source_address=client_address(request),
        )
        return ok({"results": outcomes})


class AttemptForceSettleView(APIView):
    permission_classes = [IsAuthenticated, CanForceSettle]

    def post(self, request, ref: str):
        data = v.body_of(request, frozenset({"outcome", "reason"}))
        res = review.force_settle(
            actor_id=request.user.pk,
            attempt_ref=ref,
            outcome=data.get("outcome"),
            reason=data.get("reason"),
            correlation_id=_cid(),
            source_address=client_address(request),
        )
        return ok(
            {
                "attempt": {
                    "ref": res.attempt.ref,
                    "state": res.attempt.state,
                    "version": res.attempt.version,
                    "is_first_completion": res.attempt.is_first_completion,
                    "reward_entry_ref": res.reward_entry_ref,
                    "first_completion_entry_ref": res.first_completion_entry_ref,
                },
                "decision": {
                    "decision": res.decision.decision,
                    "forced": True,
                    "threshold_unmet": res.decision.threshold_unmet or None,
                    "flags_resolved": res.flags_resolved,
                    "decided_at": res.decision.decided_at.isoformat(),
                },
            }
        )


class ReviewQueueView(APIView):
    permission_classes = [IsAuthenticated, CanReview]

    def get(self, request):
        state = request.query_params.get("state")
        if state is not None:
            state = v.choice("state", state, tuple(AttemptState.values))
        reason = request.query_params.get("review_reason")
        if reason is not None:
            reason = v.text("review_reason", reason, high=64, required=False)
        day_raw = request.query_params.get("day")
        day = None
        if day_raw is not None:
            if not day_raw.isdigit():
                raise errors.invalid("day", "Send a positive day number.")
            day = v.whole("day", int(day_raw), low=1, high=999)
        session = request.query_params.get("session")
        if session is not None:
            session = v.session_ref(session)
        flagged_raw = request.query_params.get("flagged")
        flagged: bool | None = None
        if flagged_raw is not None:
            if flagged_raw not in ("true", "false"):
                raise errors.invalid("flagged", "flagged must be true or false.")
            flagged = flagged_raw == "true"
        quest_type = request.query_params.get("quest_type")
        if quest_type is not None:
            from .models import QuestType

            quest_type = v.choice("quest_type", quest_type, tuple(QuestType.values))

        return ok(
            {
                "results": review.review_queue(
                    request.user,
                    state=state,
                    review_reason=reason,
                    day=day,
                    session_ref=session,
                    flagged=flagged,
                    quest_type=quest_type,
                )
            }
        )


class UnresolvedFlagsView(APIView):
    permission_classes = [IsAuthenticated, CanReview]

    def get(self, request):
        day_raw = request.query_params.get("day")
        day = None
        if day_raw is not None:
            if not day_raw.isdigit():
                raise errors.invalid("day", "Send a positive day number.")
            day = v.whole("day", int(day_raw), low=1, high=999)
        return ok({"results": flags.unresolved_for_day(actor=request.user, day=day)})


class DecidedFlagsView(APIView):
    permission_classes = [IsAuthenticated, CanReview]

    def get(self, request):
        return ok({"results": flags.decided_flags(actor=request.user)})


class FlagResolveView(APIView):
    permission_classes = [IsAuthenticated, CanReview]

    def post(self, request, ref: str):
        data = v.body_of(request, frozenset({"resolution", "reason"}))
        res = flags.resolve_flag(
            actor_id=request.user.pk,
            flag_ref=ref,
            resolution=data.get("resolution"),
            reason=data.get("reason"),
            correlation_id=_cid(),
            source_address=client_address(request),
        )
        return ok(
            {
                "resolution": {
                    "flag_ref": res.resolution.flag.ref,
                    "kind": res.resolution.kind,
                    "decision": res.resolution.decision,
                    "resolved_at": res.resolution.resolved_at.isoformat(),
                    "reason": res.resolution.reason,
                },
                "attempt": {
                    "ref": res.attempt.ref,
                    "state": res.attempt.state,
                    "version": res.attempt.version,
                },
                "reversals_due": [reversal_due.reversal_due_payload(d) for d in res.reversals_due],
            }
        )


class ReversalsDueView(APIView):
    permission_classes = [IsAuthenticated, CanFileReversal]

    def get(self, request):
        include_closed = request.query_params.get("all") == "true"
        return ok({"results": reversal_due.list_due(include_closed=include_closed)})


class ReversalDueFileView(APIView):
    permission_classes = [IsAuthenticated, CanFileReversal]

    def post(self, request, ref: str):
        data = v.body_of(request, frozenset({"reason"}))
        filed = reversal_due.file_reversal(
            actor_id=request.user.pk,
            due_ref=ref,
            reason=data.get("reason"),
            request_key=request.headers.get("Idempotency-Key"),
            correlation_id=_cid(),
            source_address=client_address(request),
        )
        return ok(
            {
                "reversal_due": reversal_due.reversal_due_payload(filed.reversal_due),
                "reversal_request_ref": filed.request_ref,
                "applied": filed.already_applied,
            },
            status=filed.status,
        )


class ReversalDueWaiveView(APIView):
    permission_classes = [IsAuthenticated, CanForceSettle]

    def post(self, request, ref: str):
        data = v.body_of(request, frozenset({"reason"}))
        due = reversal_due.waive_reversal(
            actor_id=request.user.pk,
            due_ref=ref,
            reason=data.get("reason"),
            correlation_id=_cid(),
            source_address=client_address(request),
        )
        return ok({"reversal_due": reversal_due.reversal_due_payload(due)})


class EvidenceDownloadView(APIView):
    permission_classes = [IsAuthenticated, CanViewEvidence]

    def get(self, request, ref: str):
        sf, data = evidence.serve_evidence(
            actor_id=request.user.pk,
            stored_ref=ref,
            correlation_id=_cid(),
            source_address=client_address(request),
        )
        resp = HttpResponse(data, content_type="application/octet-stream")
        resp["Content-Disposition"] = f'attachment; filename="evidence-{sf.ref}.{sf.detected_type}"'
        resp["X-Content-Type-Options"] = "nosniff"
        resp["Content-Security-Policy"] = "default-src 'none'; sandbox"
        resp["Cache-Control"] = "private, no-store"
        return resp
