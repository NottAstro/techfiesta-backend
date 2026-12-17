"""Hostel accommodation routes.

Participant (own request only):
    GET    /api/accommodation/request   the request, or null
    PUT    /api/accommodation/request   create or replace it; any edit sends it back to review (PENDING)
    DELETE /api/accommodation/request   withdraw it

Admin (MANAGE_ACCOMMODATION):
    GET    /api/admin/accommodation/requests        list, filters: status, gender, room_type, q; newest last
    GET    /api/admin/accommodation/summary         counts by status, and by gender and room type
    PATCH  /api/admin/accommodation/requests/<id>   {"status": APPROVED|WAITLISTED|REJECTED|PENDING, "note"}
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date, timedelta

from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from apps.access.capabilities import Capability
from apps.access.permissions import requires
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.errors import ApiError, ErrorCode
from apps.core.pagination import EnvelopePageNumberPagination
from apps.core.responses import ok

from .models import Arrival, Food, Gender, HostelRequest, RequestStatus, RoomType, Settings, Travel

CanRequest = requires(Capability.REQUEST_ACCOMMODATION, "Only a participant can request a hostel room.")
CanManage = requires(Capability.MANAGE_ACCOMMODATION, "Only an Admin manages hostel requests.")

MAX_NIGHTS = 7
PHONE = re.compile(r"^[6-9]\d{9}$")
TEXT_LIMITS = {
    "travelling_from": 100,
    "emergency_name": 120,
    "emergency_relation": 60,
    "medical": 1000,
    "accessibility": 1000,
    "roommates": 300,
}
REQUIRED_TEXT = ("travelling_from", "emergency_name", "emergency_relation")
CHOICES = {
    "gender": Gender,
    "room_type": RoomType,
    "arrival": Arrival,
    "travel_mode": Travel,
    "food": Food,
}


# --- Fixes to Jay Naik's PR #4 code, made on the integration branch (docs/phase-4/ACCOMMODATION-INTEGRATION-
# PR4.md section 2.6; no other behaviour changes): (1) NUL-safe text and search inputs (TD-42), (2) the dates
# stay inside the festival period when one is set, (3) an Admin decision states its reason (SD-93 pattern),
# and
# the intake-mode switch (ED-34): this flow answers only while `intake_mode` is REQUESTS.


def _has_control(value: str) -> bool:
    return any(unicodedata.category(ch).startswith("C") and ch not in "\n\t" for ch in value)


def require_requests_mode() -> None:
    if Settings.objects.values_list("intake_mode", flat=True).get(pk=1) != "REQUESTS":
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            "Hostel requests are not open.",
            status=409,
            errors={"accommodation": "Hostel requests are not open.", "closed_reason": "NOT_OPEN"},
        )


def _within_festival(check_in: date, check_out: date, errors: dict[str, str]) -> None:
    """The stay lies inside the festival period, with a day either side for travel, once it is set."""
    from apps.festival.models import PlatformSettings

    festival = PlatformSettings.objects.only("festival_start_date", "festival_end_date").get()
    start, end = festival.festival_start_date, festival.festival_end_date
    if start and check_in < start - timedelta(days=1):
        errors["check_in"] = "Check-in cannot be earlier than the day before the festival starts."
    if end and check_out > end + timedelta(days=1):
        errors["check_out"] = "Check-out cannot be later than the day after the festival ends."


def _invalid(errors: dict[str, str]) -> ApiError:
    return ApiError(ErrorCode.VALIDATION_FAILED, "Some details need attention.", status=400, errors=errors)


def _date(raw, field: str, errors: dict[str, str]) -> date | None:
    try:
        return date.fromisoformat(str(raw))
    except (TypeError, ValueError):
        errors[field] = "Enter a date as YYYY-MM-DD."
        return None


def clean(data, account) -> dict:
    """Validate a participant's request body; raise VALIDATION_FAILED with per-field messages."""
    if not isinstance(data, dict):
        raise _invalid({"": "Send the request as a JSON object."})
    errors: dict[str, str] = {}
    out: dict = {}
    for field, choices in CHOICES.items():
        value = data.get(field)
        if value not in choices.values:
            errors[field] = f"Choose one of: {', '.join(choices.values)}."
        else:
            out[field] = value
    for field, limit in TEXT_LIMITS.items():
        value = data.get(field, "")
        if not isinstance(value, str):
            errors[field] = "Must be text."
            continue
        value = value.strip()
        if _has_control(value):
            errors[field] = "Must not contain control characters."
            continue
        if field in REQUIRED_TEXT and not value:
            errors[field] = "This is required."
        elif len(value) > limit:
            errors[field] = f"At most {limit} characters."
        out[field] = value
    phone = re.sub(r"\D", "", str(data.get("emergency_phone", "")))[-10:]
    if not PHONE.match(phone):
        errors["emergency_phone"] = "A 10-digit Indian mobile number."
    elif account.mobile and phone == re.sub(r"\D", "", account.mobile)[-10:]:
        errors["emergency_phone"] = "Give someone else's number, not your own."
    out["emergency_phone"] = phone
    check_in = _date(data.get("check_in"), "check_in", errors)
    check_out = _date(data.get("check_out"), "check_out", errors)
    if check_in and check_in < timezone.localdate():
        errors["check_in"] = "Check-in cannot be in the past."  # security review L-1
    if check_in and check_out:
        nights = (check_out - check_in).days
        if nights < 1:
            errors["check_out"] = "Check-out has to be after check-in."
        elif nights > MAX_NIGHTS:
            errors["check_out"] = f"At most {MAX_NIGHTS} nights."
        else:
            _within_festival(check_in, check_out, errors)
    out["check_in"], out["check_out"] = check_in, check_out
    if errors:
        raise _invalid(errors)
    return out


def own_payload(row: HostelRequest | None) -> dict | None:
    if row is None:
        return None
    return {
        "id": row.pk,
        "gender": row.gender,
        "room_type": row.room_type,
        "check_in": row.check_in.isoformat(),
        "check_out": row.check_out.isoformat(),
        "nights": (row.check_out - row.check_in).days,
        "arrival": row.arrival,
        "travel_mode": row.travel_mode,
        "travelling_from": row.travelling_from,
        "emergency_name": row.emergency_name,
        "emergency_relation": row.emergency_relation,
        "emergency_phone": row.emergency_phone,
        "food": row.food,
        "medical": row.medical,
        "accessibility": row.accessibility,
        "roommates": row.roommates,
        "status": row.status,
        "decision_note": row.decision_note,
        "created_at": row.created_at.isoformat(),
        "updated_at": row.updated_at.isoformat(),
    }


# Hardening of Jay Naik's PR #4 hostel list (owner audit requirement, CADO-05): the Admin list and a decision
# answer carry none of the sensitive fields; only the per-record, audited `StaffWelfareView` serves them.
# The travel city is served and purged with them (security review I-1).
SENSITIVE = (
    "gender",
    "medical",
    "accessibility",
    "emergency_name",
    "emergency_relation",
    "emergency_phone",
    "travelling_from",
)


def sensitive_payload(row: HostelRequest) -> dict:
    return {name: getattr(row, name) for name in SENSITIVE}


def staff_payload(row: HostelRequest) -> dict:
    a = row.account
    body = own_payload(row)
    for name in SENSITIVE:
        body.pop(name)
    body["participant"] = {
        "id": a.pk,
        "unique_user_id": a.unique_user_id,
        "name": a.full_name,
        "email": a.email,
        "mobile": a.mobile,
        "sap_id": a.sap_id,
        "participant_type": a.participant_type,
        "campus": a.campus.name if a.campus_id else "",
        "institution": a.institution_name,
        "city": a.city,
        "programme": a.programme,
        "year_of_study": a.year_of_study,
    }
    body["decided_at"] = row.decided_at.isoformat() if row.decided_at else None
    body["decided_by"] = row.decided_by.full_name if row.decided_by_id else None
    return body


class MyRequestView(APIView):
    permission_classes = [IsAuthenticated, CanRequest]

    def get(self, request):
        require_requests_mode()
        row = HostelRequest.objects.filter(account=request.user).first()
        return ok({"request": own_payload(row)})

    def put(self, request):
        require_requests_mode()
        fields = clean(request.data, request.user)
        with transaction.atomic():
            row = HostelRequest.objects.select_for_update().filter(account=request.user).first()
            created = row is None
            previous = "" if created else row.status
            if created:
                row = HostelRequest(account=request.user)
            for key, value in fields.items():
                setattr(row, key, value)
            row.status = RequestStatus.PENDING  # an edit goes back to review
            row.decision_note, row.decided_by, row.decided_at = "", None, None
            row.save()
            audit.record(
                AuditAction.ACCOMMODATION_REQUESTED if created else AuditAction.ACCOMMODATION_UPDATED,
                actor=request.user,
                participant=request.user,
                target=("hostel_request", str(row.pk)),
                previous_status=previous,
                new_status=row.status,
                correlation_id=audit.new_correlation_id(),
                source_address=audit.client_address(request),
                metadata={"room_type": row.room_type, "nights": (row.check_out - row.check_in).days},
            )
        return ok({"request": own_payload(row)}, status=201 if created else 200)

    def delete(self, request):
        require_requests_mode()
        with transaction.atomic():
            row = HostelRequest.objects.select_for_update().filter(account=request.user).first()
            if row is None:
                raise ApiError(ErrorCode.NOT_FOUND, "You have no hostel request.", status=404)
            audit.record(
                AuditAction.ACCOMMODATION_WITHDRAWN,
                actor=request.user,
                participant=request.user,
                target=("hostel_request", str(row.pk)),
                previous_status=row.status,
                correlation_id=audit.new_correlation_id(),
                source_address=audit.client_address(request),
            )
            row.delete()
        return ok({"request": None})


def _filtered(params):
    rows = HostelRequest.objects.select_related("account", "account__campus", "decided_by")
    problems: dict[str, str] = {}
    # Security review M-2: there is no `gender` filter (a filtered list would reveal each row's gender).
    for field, choices in (("status", RequestStatus), ("room_type", RoomType)):
        value = params.get(field, "")
        if value:
            if value not in choices.values:
                problems[field] = f"Choose one of: {', '.join(choices.values)}."
            else:
                rows = rows.filter(**{field: value})
    if problems:
        raise ApiError(ErrorCode.VALIDATION_FAILED, "The filter is invalid.", status=400, errors=problems)
    q = params.get("q", "").strip()[:100]
    if _has_control(q):
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            "The filter is invalid.",
            status=400,
            errors={"q": "Must not contain control characters."},
        )
    if q:
        rows = rows.filter(
            Q(account__full_name__icontains=q)
            | Q(account__email__icontains=q)
            | Q(account__sap_id__icontains=q)
            | Q(account__unique_user_id__icontains=q)
        )
    return rows.order_by("created_at", "id")


class StaffListView(APIView):
    permission_classes = [IsAuthenticated, CanManage]

    def get(self, request):
        paginator = EnvelopePageNumberPagination()
        page = paginator.paginate_queryset(_filtered(request.query_params), request, view=self)
        return paginator.get_paginated_response([staff_payload(r) for r in page])


class StaffWelfareView(APIView):
    """`POST /api/admin/accommodation/requests/<id>/welfare {purpose, note}`: one request's gender, medical,
    accessibility, emergency-contact and travel-city text. A POST so the reason stays out of access logs;
    the purpose is
    required; `Cache-Control: no-store`; audited with ids, the purpose and the note, never a value."""

    permission_classes = [IsAuthenticated, CanManage]

    def post(self, request, pk: int):
        from . import validation, welfare
        from .limits import LookupLimiter

        data = validation.body_of(request, frozenset({"purpose", "note"}))
        purpose = validation.purpose(data.get("purpose"))
        note = validation.note(data.get("note"))
        LookupLimiter().reserve(
            request.user.pk
        )  # review H-2: the same per-Admin bucket as every welfare read
        with transaction.atomic():
            row = HostelRequest.objects.select_related("account").filter(pk=pk).first()
            if row is None:
                raise ApiError(ErrorCode.NOT_FOUND, "That hostel request no longer exists.", status=404)
            entry = audit.record(
                AuditAction.ACCOMMODATION_WELFARE_VIEWED,
                actor=request.user,
                participant=row.account,
                target=("hostel_request", str(row.pk)),
                correlation_id=audit.new_correlation_id(),
                source_address=audit.client_address(request),
                metadata={"accounts": [row.account_id], "purpose": purpose},  # the note is kept apart (M-4)
            )
            welfare.keep_note(entry, note)
            response = ok({"request": {"id": row.pk, **sensitive_payload(row)}})
        response["Cache-Control"] = "no-store"
        return response


class StaffSummaryView(APIView):
    permission_classes = [IsAuthenticated, CanManage]

    def get(self, request):
        rows = HostelRequest.objects.all()
        by_status = dict(rows.values_list("status").annotate(n=Count("id")))
        active = rows.exclude(status=RequestStatus.REJECTED)
        return ok(
            {
                "total": rows.count(),
                "by_status": {s: by_status.get(s, 0) for s in RequestStatus.values},
                "by_gender": {g: active.filter(gender=g).count() for g in Gender.values},
                "by_room_type": {t: active.filter(room_type=t).count() for t in RoomType.values},
            }
        )


class StaffDecisionView(APIView):
    permission_classes = [IsAuthenticated, CanManage]

    def patch(self, request, pk: int):
        data = request.data if isinstance(request.data, dict) else {}
        new = data.get("status")
        note = data.get("note", "")
        errors = {}
        if new not in RequestStatus.values:
            errors["status"] = f"Choose one of: {', '.join(RequestStatus.values)}."
        if not isinstance(note, str) or len(note.strip()) > 500 or _has_control(note):
            errors["note"] = "At most 500 characters of text, no control characters."
        elif not note.strip():
            errors["note"] = "A reason is required for a decision."
        if errors:
            raise _invalid(errors)
        with transaction.atomic():
            row = (
                HostelRequest.objects.select_for_update(of=("self",))
                .select_related("account", "account__campus", "decided_by")
                .filter(pk=pk)
                .first()
            )
            if row is None:
                raise ApiError(ErrorCode.NOT_FOUND, "That hostel request no longer exists.", status=404)
            previous = row.status
            row.status = new
            row.decision_note = note.strip()
            row.decided_by = request.user if new != RequestStatus.PENDING else None
            row.decided_at = timezone.now() if new != RequestStatus.PENDING else None
            row.save()
            audit.record(
                AuditAction.ACCOMMODATION_DECIDED,
                actor=request.user,
                participant=row.account,
                target=("hostel_request", str(row.pk)),
                previous_status=previous,
                new_status=new,
                reason=row.decision_note,
                correlation_id=audit.new_correlation_id(),
                source_address=audit.client_address(request),
            )
        return ok({"request": staff_payload(row)})
