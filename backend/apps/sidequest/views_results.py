"""Result import routes (slice 4.8b; plan B.3; CONVENTIONS 9x). Thin: the capability first (a role gate that
runs before any body is read), then a cheap scope pre-check, then the capped upload handler, then one service.
"""

from __future__ import annotations

from django.db import transaction
from django.http import HttpResponse
from rest_framework import status as http
from rest_framework.parsers import MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from apps.access.capabilities import Capability
from apps.access.permissions import requires
from apps.accounts.models import Role
from apps.accounts.services.actors import current_actor
from apps.accounts.throttles import RESULT_UPLOADS, AttemptLimiter
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.audit.service import client_address
from apps.core.responses import ok
from apps.events.scope import lock_actor
from apps.files import service as files

from . import binding, clock, errors, importing, results, scope
from . import validation as v
from .models import ResultFile, ResultRow, RowOutcome, SideQuestSettings
from .sources import ExcelSource
from .uploads import ENVELOPE_ALLOWANCE, CappedUploadHandler, HeaderCsrfAuthentication

CanUpload = requires(Capability.UPLOAD_RESULTS, "You may not upload results.")
CanBind = requires(Capability.BIND_RESULT_ROWS, "Only a SideQuest Manager or an Admin may bind a result row.")
CanView = requires(Capability.VIEW_RESULT_FILES, "You may not see result files.")
VIEW_ROLES = frozenset({Role.ADMIN, Role.SIDEQUEST_MANAGER, Role.EVENT_COORDINATOR})
BIND_ROLES = frozenset({Role.ADMIN, Role.SIDEQUEST_MANAGER})


def _cid():
    return audit.new_correlation_id()


class ImportView(APIView):
    """`POST /api/staff/sidequest/results/import`: multipart `session` and `file`. A participant is refused
    403
    here, in `initial`, before any parser or upload handler runs (AT-SQ-14)."""

    authentication_classes = [HeaderCsrfAuthentication]
    permission_classes = [IsAuthenticated, CanUpload]
    parser_classes = [MultiPartParser]
    handler: CappedUploadHandler | None = None

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)  # authentication, then the role capability
        if not scope.may_possibly_upload(request.user):
            raise errors.forbidden(scope.NOT_UPLOADER)
        # NFR-SEC-8 (ED-43): counted before the body is read; 429 past the limit, 503 without the store.
        AttemptLimiter(RESULT_UPLOADS).consume(request.user.pk).enforce()
        limit = SideQuestSettings.objects.values_list("result_file_max_bytes", flat=True).get(pk=1)
        declared = request.META.get("CONTENT_LENGTH", "")
        if declared.isdigit() and int(declared) > limit + ENVELOPE_ALLOWANCE:
            raise errors.file_too_large(limit)  # refused before the body is read; the header is only a hint
        self.handler = CappedUploadHandler(request._request, limit)
        request._request.upload_handlers = [self.handler]

    def post(self, request):
        key = v.idempotency_key(request.headers.get("Idempotency-Key"))
        form = request.POST  # parses the body, through the capped handler only
        handler = self.handler
        if handler.exceeded:
            raise errors.file_too_large(handler.limit)
        files_part = request.FILES
        if (
            handler.bad_shape
            or set(form) != {"session"}
            or len(form.getlist("session")) != 1
            or set(files_part) != {"file"}
            or len(files_part.getlist("file")) != 1
        ):
            raise errors.upload_shape()
        session = v.session_ref(form["session"])
        upload = files_part["file"]
        try:
            report = importing.run(
                ExcelSource(upload.file),
                session_ref=session,
                actor_id=request.user.pk,
                idempotency_key=key,
                display_name=upload.name or "",
                correlation_id=_cid(),
                source_address=client_address(request),
            )
        finally:
            handler.close()
            upload.close()
        return ok(
            results.report_payload(report),
            status=http.HTTP_200_OK if report.replayed else http.HTTP_201_CREATED,
        )


class _Viewer(APIView):
    permission_classes = [IsAuthenticated, CanView]

    def _actor(self, request):
        return current_actor(request.user.pk, roles=VIEW_ROLES)


class ResultsView(_Viewer):
    def get(self, request):
        me = self._actor(request)
        return ok(
            {
                "results": [
                    results.file_payload(rf, counts=results.counts_for(rf.pk))
                    for rf in results.visible_files(me)
                ],
                "limitation_notice": results.LIMITATION_NOTICE,
            }
        )


class ResultView(_Viewer):
    def get(self, request, ref: str):
        v.result_file_ref_or_404(ref)
        me = self._actor(request)
        rf = ResultFile.objects.select_related("session__activity__event").filter(ref=ref).first()
        if rf is None:
            raise errors.not_found("There is no such result file.")
        if not scope.may_view_results(me, rf.session.activity.event, now=clock.instant()):
            raise errors.forbidden(scope.NOT_VIEWER)
        report = importing.build_report(rf, replayed=False)
        body = results.report_payload(report)
        body["rows"] = [
            results.row_payload(r, with_handle=r.outcome == RowOutcome.UNMATCHED and r.bound_at is None)
            for r in report.rows
        ]
        return ok(body)


class UnmatchedView(_Viewer):
    def get(self, request):
        me = self._actor(request)
        now = clock.instant()
        rows = (
            ResultRow.objects.filter(outcome=RowOutcome.UNMATCHED, bound_at__isnull=True)
            .select_related("result_file__session__activity__event")
            .order_by("-id")[: results.MAX_UNMATCHED]
        )
        shown, sessions = [], {}
        for row in rows:
            session = row.result_file.session
            if not scope.may_view_results(me, session.activity.event, now=now):
                continue
            body = results.row_payload(row, with_handle=True)
            body["session_ref"] = session.ref
            body["result_file_ref"] = row.result_file.ref
            shown.append(body)
            sessions[session.pk] = session
        can_bind = me.role in BIND_ROLES
        return ok(
            {
                "results": shown,
                "open_attempts": {s.ref: results.open_attempts(s) for s in sessions.values()}
                if can_bind
                else {},
            }
        )


class DownloadView(_Viewer):
    """The raw file, exactly as uploaded, as an attachment (FR-SQ-33). Audited in this request."""

    def get(self, request, ref: str):
        v.result_file_ref_or_404(ref)
        rf = (
            ResultFile.objects.select_related("session__activity__event", "stored_file")
            .filter(ref=ref)
            .first()
        )
        if rf is None:
            raise errors.not_found("There is no such result file.")
        with transaction.atomic():
            me = lock_actor(request.user.pk, roles=VIEW_ROLES)
            now = clock.instant()
            if not scope.may_view_results(me, rf.session.activity.event, now=now):
                raise errors.forbidden(scope.NOT_VIEWER)
            if rf.stored_file.deleted_at is not None:  # 4.15b D-8: purged, never read
                raise errors.file_purged()
            try:
                data = files.read_verified(rf.stored_file)
            except (files.FileIntegrityError, OSError):
                raise errors.InvariantBreach("A stored result file does not match its record.") from None
            audit.record(
                AuditAction.SIDEQUEST_RESULTS_DOWNLOADED,
                actor=me,
                correlation_id=_cid(),
                source_address=client_address(request),
                event_ref=rf.session.activity.event.ref,
                target=("result_file", rf.ref),
                metadata={"result_file_ref": rf.ref, "session_ref": rf.session.ref, "sha256": rf.sha256},
            )
        extension = rf.stored_file.detected_type
        response = HttpResponse(data, content_type="application/octet-stream")
        response["Content-Disposition"] = f'attachment; filename="result-{rf.ref}.{extension}"'
        response["X-Content-Type-Options"] = "nosniff"
        response["Content-Security-Policy"] = "default-src 'none'; sandbox"
        response["Cache-Control"] = "private, no-store"
        return response


class BindView(APIView):
    permission_classes = [IsAuthenticated, CanBind]

    def post(self, request, pk: int):
        data = v.body_of(request, frozenset({"attempt", "reason"}))
        attempt = data.get("attempt")
        if not isinstance(attempt, str):
            raise errors.invalid("attempt", "Send an attempt reference, for example AT-ABCD1234.")
        done = binding.bind_row(
            actor_id=request.user.pk,
            row_id=v.pk_or_404(pk),
            attempt_ref=attempt,
            reason=v.reason_text(data.get("reason")),
            correlation_id=_cid(),
            source_address=client_address(request),
        )
        return ok(
            {
                "row": results.row_payload(done.row),
                "attempt": {"ref": done.attempt.ref, "state": done.attempt.state},
            }
        )
