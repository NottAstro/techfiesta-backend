"""Mystery Quest HTTP views (slice 4.8e; SRS §7.10, §15.4a, CONVENTIONS)."""

from __future__ import annotations

from rest_framework import status as http
from rest_framework.parsers import MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from apps.access.capabilities import Capability
from apps.access.permissions import requires
from apps.audit import service as audit
from apps.audit.service import client_address
from apps.core.responses import ok

from . import errors, mystery, mystery_verification, scope
from . import validation as v
from .models import MysteryConfigState, SideQuestSettings
from .sources import ExcelSource
from .uploads import ENVELOPE_ALLOWANCE, CappedUploadHandler, HeaderCsrfAuthentication

CanAuthorMystery = requires(
    Capability.AUTHOR_MYSTERY_QUEST,
    "Only Admin, SideQuest Manager or Coin Manager may author Mystery Quests.",
)
CanApproveMystery = requires(
    Capability.APPROVE_MYSTERY_QUEST, "Only an Admin may approve or reject Mystery Quest configurations."
)
CanActivateMystery = requires(
    Capability.ACTIVATE_MYSTERY_QUEST, "Only an Admin or SideQuest Manager may manage live Mystery Quests."
)
CanVerifyMystery = requires(
    Capability.VERIFY_MYSTERY_COMPLETION, "Only authorised staff may verify Mystery Quest completions."
)
CanPlayMystery = requires(
    Capability.PLAY_MYSTERY_QUEST, "Only participants may access or play the Mystery Quest."
)
CanUpload = requires(Capability.UPLOAD_RESULTS, "You may not upload results.")

LEVEL_CREATE_FIELDS = frozenset({"event_id", "code", "label", "sort", "reward_coins", "daily_limit"})
LEVEL_PATCH_FIELDS = frozenset({"label", "sort", "reward_coins", "daily_limit", "active", "version"})
CONFIG_CREATE_FIELDS = frozenset(
    {
        "festival_day",
        "title",
        "description",
        "level_id",
        "opens_local",
        "closes_local",
        "attempt_limit",
        "eligibility_rules",
        "completion_rules",
        "evidence_required",
        "evidence_constraints",
        "activity_kind",
        "expected_answer",
        "target_event_id",
        "coin_reward",
    }
)
CONFIG_PATCH_FIELDS = CONFIG_CREATE_FIELDS | frozenset({"version", "reason"}) - frozenset({"activity_kind"})
ACTION_VERSION_FIELDS = frozenset({"version"})
APPROVE_FIELDS = frozenset({"version", "activate"})
REJECT_FIELDS = frozenset({"version", "reason"})
ANSWER_FIELDS = frozenset({"answer"})
VERIFY_FIELDS = frozenset({"identifier_type", "identifier", "reason", "approve"})  # ED-42: no quest ref


def _cid():
    return audit.new_correlation_id()


def _optional_version(request, data: dict) -> int | None:
    if_match = request.headers.get("If-Match")
    if if_match is not None and if_match.strip():
        raw = if_match.strip().strip('"')
        if not (raw.isascii() and raw.isdigit()):
            raise errors.invalid("version", "If-Match version must be a positive integer.")
        return v.whole("version", int(raw), low=1, high=100_000)
    if "version" in data and data["version"] is not None:
        return v.whole("version", data["version"], low=1, high=100_000)
    return None


def _required_version(request, data: dict) -> int:
    ver = _optional_version(request, data)
    if ver is None:
        raise errors.invalid("version", "Send version or an If-Match header.")
    return ver


class MysteryLevelsView(APIView):
    permission_classes = [IsAuthenticated, CanActivateMystery]

    def get(self, request):
        return ok({"levels": mystery.list_levels()})

    def post(self, request):
        data = v.body_of(request, LEVEL_CREATE_FIELDS)
        event_id = None
        if "event_id" in data and data["event_id"] is not None:
            event_id = v.whole("event_id", data["event_id"], low=1, high=2**63 - 1)
        tier = mystery.create_level(
            actor=request.user,
            event_id=event_id,
            code=data.get("code"),
            label=data.get("label"),
            sort=data.get("sort", 0),
            reward_coins=data.get("reward_coins", 0),
            daily_limit=data.get("daily_limit"),
            correlation_id=_cid(),
            source_address=client_address(request),
        )
        return ok({"level": mystery.level_payload(tier)}, status=http.HTTP_201_CREATED)


class MysteryLevelDetailView(APIView):
    permission_classes = [IsAuthenticated, CanActivateMystery]

    def patch(self, request, pk: int):
        data = v.body_of(request, LEVEL_PATCH_FIELDS)
        ver = _required_version(request, data)
        changes = {k: val for k, val in data.items() if k != "version"}
        tier = mystery.update_level(
            actor=request.user,
            level_id=pk,
            changes=changes,
            version=ver,
            correlation_id=_cid(),
            source_address=client_address(request),
        )
        return ok({"level": mystery.level_payload(tier)})


class MysteryConfigListView(APIView):
    permission_classes = [IsAuthenticated, CanAuthorMystery]

    def get(self, request):
        day_raw = request.query_params.get("day")
        day = None
        if day_raw is not None:
            if not (day_raw.isascii() and day_raw.isdigit()):
                raise errors.invalid("day", "day must be a positive integer.")
            day = v.whole("day", int(day_raw), low=1, high=1000)
        state = request.query_params.get("state")
        if state is not None:
            state = v.choice("state", state, tuple(MysteryConfigState.values))
        return ok({"configs": mystery.list_configs(actor=request.user, day=day, state=state)})

    def post(self, request):
        data = v.body_of(request, CONFIG_CREATE_FIELDS)
        cfg = mystery.create_config(
            actor=request.user,
            festival_day=data.get("festival_day"),
            title=data.get("title"),
            description=data.get("description"),
            level_id=v.whole("level_id", data.get("level_id"), low=1, high=2**63 - 1),
            opens_local=data.get("opens_local"),
            closes_local=data.get("closes_local"),
            activity_kind=data.get("activity_kind"),
            coin_reward=data.get("coin_reward"),
            attempt_limit=data.get("attempt_limit"),
            eligibility_rules=data.get("eligibility_rules"),
            completion_rules=data.get("completion_rules"),
            evidence_required=data.get("evidence_required", False),
            evidence_constraints=data.get("evidence_constraints"),
            expected_answer=data.get("expected_answer"),
            target_event_id=data.get("target_event_id"),
            correlation_id=_cid(),
            source_address=client_address(request),
        )
        resp = ok({"config": mystery.config_payload(cfg)}, status=http.HTTP_201_CREATED)
        resp["ETag"] = f'"{cfg.version}"'
        return resp


class MysteryConfigDetailView(APIView):
    permission_classes = [IsAuthenticated, CanAuthorMystery]

    def get(self, request, ref: str):
        payload = mystery.get_config(actor=request.user, quest_ref=ref)
        resp = ok({"config": payload})
        resp["ETag"] = f'"{payload["version"]}"'
        return resp

    def patch(self, request, ref: str):
        data = v.body_of(request, CONFIG_PATCH_FIELDS)
        ver = _required_version(request, data)
        reason = data.get("reason", "")
        changes = {k: val for k, val in data.items() if k not in ("version", "reason")}
        cfg = mystery.update_config(
            actor=request.user,
            quest_ref=ref,
            changes=changes,
            version=ver,
            reason=reason,
            correlation_id=_cid(),
            source_address=client_address(request),
        )
        resp = ok({"config": mystery.config_payload(cfg)})
        resp["ETag"] = f'"{cfg.version}"'
        return resp


class MysteryConfigSubmitView(APIView):
    permission_classes = [IsAuthenticated, CanAuthorMystery]

    def post(self, request, ref: str):
        data = v.body_of(request, ACTION_VERSION_FIELDS)
        cfg = mystery.submit_config(
            actor=request.user,
            quest_ref=ref,
            version=_optional_version(request, data),
            correlation_id=_cid(),
            source_address=client_address(request),
        )
        return ok({"config": mystery.config_payload(cfg)})


class MysteryConfigApproveView(APIView):
    permission_classes = [IsAuthenticated, CanApproveMystery]

    def post(self, request, ref: str):
        data = v.body_of(request, APPROVE_FIELDS)
        activate = data.get("activate", False)
        if not isinstance(activate, bool):
            raise errors.invalid("activate", "activate must be a boolean.")
        cfg = mystery.approve_config(
            actor=request.user,
            quest_ref=ref,
            version=_optional_version(request, data),
            activate=activate,
            correlation_id=_cid(),
            source_address=client_address(request),
        )
        return ok({"config": mystery.config_payload(cfg)})


class MysteryConfigRejectView(APIView):
    permission_classes = [IsAuthenticated, CanApproveMystery]

    def post(self, request, ref: str):
        data = v.body_of(request, REJECT_FIELDS)
        cfg = mystery.reject_config(
            actor=request.user,
            quest_ref=ref,
            reason=data.get("reason"),
            version=_optional_version(request, data),
            correlation_id=_cid(),
            source_address=client_address(request),
        )
        return ok({"config": mystery.config_payload(cfg)})


class MysteryConfigActivateView(APIView):
    permission_classes = [IsAuthenticated, CanActivateMystery]

    def post(self, request, ref: str):
        data = v.body_of(request, ACTION_VERSION_FIELDS)
        cfg = mystery.activate_config(
            actor=request.user,
            quest_ref=ref,
            version=_optional_version(request, data),
            correlation_id=_cid(),
            source_address=client_address(request),
        )
        return ok({"config": mystery.config_payload(cfg)})


class MysteryConfigRetireView(APIView):
    permission_classes = [IsAuthenticated, CanActivateMystery]

    def post(self, request, ref: str):
        data = v.body_of(request, ACTION_VERSION_FIELDS)
        cfg = mystery.retire_config(
            actor=request.user,
            quest_ref=ref,
            version=_optional_version(request, data),
            correlation_id=_cid(),
            source_address=client_address(request),
        )
        return ok({"config": mystery.config_payload(cfg)})


# --- staff completion & FILE_RESULT import ----------------------------------------------------------------


class MysteryVerifyView(APIView):
    permission_classes = [IsAuthenticated, CanVerifyMystery]

    def post(self, request):
        data = v.body_of(request, VERIFY_FIELDS)
        res = mystery_verification.verify_completion(
            actor_id=request.user.pk,
            identifier_type=data.get("identifier_type"),
            identifier=data.get("identifier"),
            reason=data.get("reason"),
            approve=data.get("approve", False),
            correlation_id=_cid(),
            source_address=client_address(request),
        )
        return ok(
            {
                "attempt": {
                    "ref": res.attempt.ref,
                    "state": res.attempt.state,
                    "version": res.attempt.version,
                    "activity_kind": res.attempt.activity_kind,
                    "reward_entry_ref": res.reward_entry_ref,
                    "first_completion_entry_ref": res.first_completion_entry_ref,
                },
                "approved": res.approved,
            },
            status=http.HTTP_201_CREATED,
        )


class MysteryImportView(APIView):
    """`POST /api/staff/sidequest/mystery/<ref>/import`: multipart `file` for FILE_RESULT Mystery Quest."""

    authentication_classes = [HeaderCsrfAuthentication]
    permission_classes = [IsAuthenticated, CanUpload]
    parser_classes = [MultiPartParser]
    handler: CappedUploadHandler | None = None

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if not scope.may_possibly_upload(request.user):
            raise errors.forbidden(scope.NOT_UPLOADER)
        limit = SideQuestSettings.objects.values_list("result_file_max_bytes", flat=True).get(pk=1)
        declared = request.META.get("CONTENT_LENGTH", "")
        if declared.isdigit() and int(declared) > limit + ENVELOPE_ALLOWANCE:
            raise errors.file_too_large(limit)
        self.handler = CappedUploadHandler(request._request, limit, field_name="file")
        request._request.upload_handlers = [self.handler]

    def post(self, request, ref: str):
        key = v.idempotency_key(request.headers.get("Idempotency-Key"))
        form = request.POST  # parses the body, through the capped handler only
        handler = self.handler
        if handler.exceeded:
            raise errors.file_too_large(handler.limit)
        files_part = request.FILES
        if handler.bad_shape or form or set(files_part) != {"file"} or len(files_part.getlist("file")) != 1:
            handler.close()
            raise errors.upload_shape()
        uploaded = files_part["file"]
        try:
            report = mystery_verification.import_mystery_results(
                ExcelSource(uploaded.file),
                quest_ref=ref,
                actor_id=request.user.pk,
                idempotency_key=key,
                display_name=uploaded.name or "",
                correlation_id=_cid(),
                source_address=client_address(request),
            )
        finally:
            handler.close()
            uploaded.close()
        return ok(
            {
                "result_file_ref": report.result_file.ref,
                "session_ref": report.session_ref,
                "replayed": report.replayed,
                "counts": report.counts,
                "row_count": len(report.rows),
            },
            status=http.HTTP_200_OK if report.replayed else http.HTTP_201_CREATED,
        )


# --- participant routes -----------------------------------------------------------------------------------


class MysteryTodayView(APIView):
    permission_classes = [IsAuthenticated, CanPlayMystery]

    def get(self, request):
        return ok(mystery.today_for_participant(participant=request.user))


class MysteryAnswerView(APIView):
    permission_classes = [IsAuthenticated, CanPlayMystery]

    def post(self, request):
        data = v.body_of(request, ANSWER_FIELDS)
        res = mystery_verification.submit_clue_answer(
            participant_id=request.user.pk,
            answer=data.get("answer"),
            correlation_id=_cid(),
            source_address=client_address(request),
        )
        return ok(
            {
                "attempt_ref": res.attempt.ref,
                "state": res.attempt.state,
                "matched": res.matched,
                "rewarded": res.rewarded,
                "reward_coins": res.reward_coins,
                "reward_entry_ref": res.reward_entry_ref,
                "first_completion_entry_ref": res.first_completion_entry_ref,
            },
            status=http.HTTP_201_CREATED,
        )


class MysteryPhotoView(APIView):
    """`POST /api/sidequest/mystery/photo`: participant multipart `photo` upload (capped, EXIF stripped)."""

    authentication_classes = [HeaderCsrfAuthentication]
    permission_classes = [IsAuthenticated, CanPlayMystery]
    parser_classes = [MultiPartParser]
    handler: CappedUploadHandler | None = None

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        limit = mystery_verification.upload_cap_bytes()
        declared = request.META.get("CONTENT_LENGTH", "")
        if declared.isdigit() and int(declared) > limit + ENVELOPE_ALLOWANCE:
            raise errors.mystery_photo_too_large(limit)
        self.handler = CappedUploadHandler(request._request, limit, field_name="photo")
        request._request.upload_handlers = [self.handler]

    def post(self, request):
        form = request.POST
        handler = self.handler
        if handler.exceeded:
            raise errors.mystery_photo_too_large(handler.limit)
        files_part = request.FILES
        if handler.bad_shape or form or set(files_part) != {"photo"} or len(files_part.getlist("photo")) != 1:
            handler.close()
            raise errors.invalid("photo", "Send exactly one image file part named `photo`.")
        uploaded = files_part["photo"]
        try:
            attempt = mystery_verification.submit_photo(
                participant_id=request.user.pk,
                uploaded_file=uploaded,
                correlation_id=_cid(),
                source_address=client_address(request),
            )
        finally:
            uploaded.close()
            handler.close()
        return ok(
            {
                "attempt_ref": attempt.ref,
                "state": attempt.state,
                "photo_ref": attempt.mystery_photo.ref if attempt.mystery_photo_id else None,
            },
            status=http.HTTP_201_CREATED,
        )
