"""The Admin routes of the paid booking (4.13a plan section 8; capability `MANAGE_ACCOMMODATION`, Admin only,
ED-C13). Thin: capability first, then parse, then one service. Envelopes follow the portal contract:
`{ok, settings}`, `{ok, results}`, `{ok, option}`, `{ok, application}`, a page plus `capacity`.

Gender appears only here (FR-ACM-9); welfare appears only on `WelfareView`, which is audited on every read and
never cached (ED-33)."""

from __future__ import annotations

from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from apps.access.capabilities import Capability
from apps.access.permissions import requires
from apps.audit import service as audit
from apps.core.db.snapshot import read_snapshot
from apps.core.errors import ApiError
from apps.core.pagination import EnvelopePageNumberPagination
from apps.core.responses import ok

from . import configuration, genders, review, selectors, serializers, validation, welfare
from .errors import invalid, invalid_many, not_found
from .limits import LookupLimiter
from .models import Application, Settings
from .types import ApplicationState

CanManage = requires(Capability.MANAGE_ACCOMMODATION, "Only an Admin manages accommodation.")
SETTINGS_KEYS = frozenset({"version", "reason", *configuration.EDITABLE})
PAYMENT_FILTERS = ("NONE", *selectors.PAYMENT_STATES)
STATE_FILTERS = tuple(s.value for s in ApplicationState)
MAX_PAGE_SIZE = 100


class SettingsView(APIView):
    permission_classes = [IsAuthenticated, CanManage]

    def get(self, request):
        with read_snapshot():
            return ok({"settings": configuration.settings_payload(Settings.objects.get(pk=1))})

    def patch(self, request):
        data = validation.body_of(request, SETTINGS_KEYS)
        version = validation.whole("version", data.get("version"), low=1, high=2_147_483_647)
        reason = validation.reason_text(data.get("reason"), required=True)
        changes = {k: v for k, v in data.items() if k not in ("version", "reason")}
        row = configuration.update_settings(
            actor=request.user,
            changes=changes,
            version=version,
            reason=reason,
            correlation_id=audit.new_correlation_id(),
        )
        return ok({"settings": configuration.settings_payload(row)})


class OptionsView(APIView):
    permission_classes = [IsAuthenticated, CanManage]

    def get(self, request):
        return ok({"results": [genders.option_payload(o) for o in genders.options()]})

    def post(self, request):
        data = validation.body_of(request, frozenset({"code", "label", "display_order", "capacity"}))
        errors: dict[str, str] = {}
        code = label = order = None
        try:
            code = validation.code("code", data.get("code"))
        except ApiError as exc:
            errors.update(getattr(exc, "errors", {"code": "Invalid."}))
        try:
            label = genders.parse_label(data.get("label"))
        except ApiError as exc:
            errors.update(getattr(exc, "errors", {"label": "Invalid."}))
        try:
            order = genders.parse_order(data.get("display_order", 0))
        except ApiError as exc:
            errors.update(getattr(exc, "errors", {"display_order": "Invalid."}))
        capacity = None
        try:
            capacity = genders.parse_capacity(data.get("capacity"))
        except ApiError as exc:
            errors.update(getattr(exc, "errors", {"capacity": "Invalid."}))
        if errors:
            raise invalid_many(errors)
        option = genders.create_option(
            actor=request.user,
            code=code,
            label=label,
            display_order=order,
            capacity=capacity,
            correlation_id=audit.new_correlation_id(),
        )
        return ok({"option": genders.option_payload(option)}, status=201)


class OptionView(APIView):
    permission_classes = [IsAuthenticated, CanManage]

    def patch(self, request, code: str):
        validation.code_or_404(code)
        data = validation.body_of(
            request, frozenset({"version", "label", "display_order", "active", "capacity", "reason"})
        )
        version = validation.whole("version", data.get("version"), low=1, high=2_147_483_647)
        changes: dict = {}
        if "label" in data:
            changes["label"] = genders.parse_label(data["label"])
        if "display_order" in data:
            changes["display_order"] = genders.parse_order(data["display_order"])
        if "active" in data:
            if not isinstance(data["active"], bool):
                raise invalid("active", "Must be true or false.")
            changes["active"] = data["active"]
        if "capacity" in data:
            changes["capacity"] = genders.parse_capacity(data["capacity"])
        option = genders.change_option(
            actor=request.user,
            code=code,
            changes=changes,
            version=version,
            reason=validation.reason_text(data.get("reason"), required=False),
            correlation_id=audit.new_correlation_id(),
        )
        return ok({"option": genders.option_payload(option)})


class ApplicationsListView(APIView):
    """`GET /api/admin/accommodation/applications?q&state&payment_state&page&page_size`. No gender filter."""

    permission_classes = [IsAuthenticated, CanManage]

    def get(self, request):
        params = request.query_params
        state = params.get("state", "")
        if state and state not in STATE_FILTERS:
            raise invalid("state", "Choose an application state.")
        payment_state = params.get("payment_state", "")
        if payment_state and payment_state not in PAYMENT_FILTERS:
            raise invalid("payment_state", "Choose NONE or a payment state.")
        q = validation.search_term(params.get("q"))
        validation.page_number("page", params.get("page"))
        validation.page_number("page_size", params.get("page_size"))
        paginator = EnvelopePageNumberPagination()
        paginator.max_page_size = MAX_PAGE_SIZE
        with read_snapshot():
            page = paginator.paginate_queryset(
                selectors.admin_applications(state=state, payment_state=payment_state, q=q),
                request,
                view=self,
            )
            rows = []
            for application in page:
                payments = selectors.payments_of(application)
                rows.append(
                    serializers.admin_row(
                        application, payment_state=payments[0].state if payments else "NONE"
                    )
                )
            capacity = configuration.capacity_summary(configuration.active_options())
        response = paginator.get_paginated_response(rows)
        response.data["capacity"] = capacity
        return response


class ApplicationDetailView(APIView):
    permission_classes = [IsAuthenticated, CanManage]

    def get(self, request, ref: str):
        validation.ref_or_404(ref)
        with read_snapshot():
            application = (
                Application.objects.select_related("applicant", "gender", "rejected_by", "confirmed_by")
                .filter(ref=ref)
                .first()
            )
            if application is None:
                raise not_found()
            review_required = Settings.objects.values_list("review_required", flat=True).get(pk=1)
            return ok({"application": serializers.admin_detail(application, review_required=review_required)})


class ConfirmView(APIView):
    permission_classes = [IsAuthenticated, CanManage]

    def post(self, request, ref: str):
        validation.ref_or_404(ref)
        validation.body_of(request, frozenset())
        outcome = review.confirm(actor=request.user, ref=ref, correlation_id=audit.new_correlation_id())
        return ok({"replayed": outcome.replayed} if outcome.replayed else {})


class RejectView(APIView):
    permission_classes = [IsAuthenticated, CanManage]

    def post(self, request, ref: str):
        validation.ref_or_404(ref)
        data = validation.body_of(request, frozenset({"reason"}))
        reason = validation.reason_text(data.get("reason"), required=True)
        outcome = review.reject(
            actor=request.user, ref=ref, reason=reason, correlation_id=audit.new_correlation_id()
        )
        return ok({"replayed": outcome.replayed} if outcome.replayed else {})


class WelfareView(APIView):
    """`POST /api/admin/accommodation/applications/<ref>/welfare {purpose, note}`: an Admin read of one
    application's welfare data. A POST so the reason never travels in a URL (access logs). Every
    call is audited and the answer is never cached (ED-33)."""

    permission_classes = [IsAuthenticated, CanManage]

    def post(self, request, ref: str):
        validation.ref_or_404(ref)
        data = validation.body_of(request, frozenset({"purpose", "note"}))
        purpose = validation.purpose(data.get("purpose"))
        note = validation.note(data.get("note"))
        LookupLimiter().reserve(request.user.pk)  # review H-2: one shared per-Admin bucket, fails closed
        rows = welfare.read_for_admin(
            actor=request.user, ref=ref, purpose=purpose, note=note, correlation_id=audit.new_correlation_id()
        )
        response = ok({"welfare": rows})
        response["Cache-Control"] = "no-store"
        return response


class WelfareLookupView(APIView):
    """`POST /api/admin/accommodation/welfare/lookup {uid, purpose, note}`: emergency retrieval of ONE
    person's declaration. Limited per Admin (30 in 15 minutes, fails closed); `purpose` is required; there is
    no list and no export."""

    permission_classes = [IsAuthenticated, CanManage]

    def post(self, request):
        data = validation.body_of(request, frozenset({"uid", "purpose", "note"}))
        uid = validation.unique_user_id(data.get("uid"))
        purpose = validation.purpose(data.get("purpose"))
        note = validation.note(data.get("note"))
        LookupLimiter().reserve(request.user.pk)
        rows = welfare.lookup_one_person(
            actor=request.user, uid=uid, purpose=purpose, note=note, correlation_id=audit.new_correlation_id()
        )
        response = ok({"welfare": rows})
        response["Cache-Control"] = "no-store"
        return response


class WelfareDisclosureView(APIView):
    """`POST /api/admin/accommodation/welfare/disclosures {subject_uid, purpose, disclosed_to, note}`: an
    audit-only record that information was shared outside the system. Stores nothing sensitive."""

    permission_classes = [IsAuthenticated, CanManage]

    def post(self, request):
        data = validation.body_of(request, frozenset({"subject_uid", "purpose", "disclosed_to", "note"}))
        uid = validation.unique_user_id(data.get("subject_uid"), "subject_uid")
        purpose = validation.purpose(data.get("purpose"))
        disclosed_to = validation.note(
            data.get("disclosed_to"), field="disclosed_to", required=True, high=200
        )
        note = validation.note(data.get("note"))
        welfare.record_disclosure(
            actor=request.user,
            uid=uid,
            purpose=purpose,
            disclosed_to=disclosed_to,
            note=note,
            correlation_id=audit.new_correlation_id(),
        )
        response = ok({}, status=201)
        response["Cache-Control"] = "no-store"
        return response


class GenderCorrectionView(APIView):
    """`POST /api/admin/accommodation/participants/<account_id>/gender {gender, reason}` (ED-32): correct a
    person's recorded gender; audited without the value; refused while they are on an active application."""

    permission_classes = [IsAuthenticated, CanManage]

    def post(self, request, account_id: int):
        data = validation.body_of(request, frozenset({"gender", "reason"}))
        gender = validation.code("gender", data.get("gender"))
        reason = validation.reason_text(data.get("reason"), required=True)
        genders.correct_gender(
            actor=request.user,
            account_id=account_id,
            gender=gender,
            reason=reason,
            correlation_id=audit.new_correlation_id(),
        )
        return ok({})
