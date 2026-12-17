"""The participant routes of the paid booking (4.13a plan section 8; ED-27, ED-33, ED-34). Thin: each view
admits
its capability BEFORE any lookup, parses the body into named keyword arguments (never `**`, TD-49 (a)), calls
one
service and wraps the result.

Payment itself is 4.5's `POST /api/payments/initiate` with `target_type` ACCOMMODATION_APPLICATION; no route
here moves money, cancels or refunds (FR-ACM-18, FR-ACM-19a). A client "success" changes nothing: only a
verified webhook confirms (FR-ACM-15).

Intake mode (ED-34): the WRITES answer only while `intake_mode` is BOOKING. Reads of the caller's own data
always answer, so a confirmed booking and its receipt stay visible after the intake closes.
"""

from __future__ import annotations

from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from apps.access.capabilities import Capability
from apps.access.permissions import requires
from apps.audit import service as audit
from apps.core.db.snapshot import read_snapshot
from apps.core.errors import ApiError, ErrorCode
from apps.core.responses import ok
from apps.idempotency import records

from . import clock, configuration, preference, selectors, serializers, submission, validation, welfare
from .errors import conflict, invalid, not_found
from .models import Settings
from .texts import (
    FLAT_CHARGE_NOTICE,
    NON_REFUNDABLE_NOTICE,
    NOTICE_VERSION,
    PRIVACY_NOTICE,
    WELFARE_ATTESTATION,
    WELFARE_PURPOSE_NOTICE,
)
from .types import MAX_OTHERS, MAX_PEOPLE, Preference

CanApply = requires(Capability.APPLY_ACCOMMODATION, "Only a participant may apply for accommodation.")
IDEMPOTENCY_HEADER = "Idempotency-Key"
SUBMIT_KEYS = frozenset(
    {
        "others",
        "applicant",
        "gender",
        "arrival_date",
        "arrival_time",
        "departure_date",
        "departure_time",
        "days",
        "expected_total_paise",
        "consent",
        "terms_accepted",
        "notice_version",
        "welfare_attestation",
    }
)


def _closed(row: Settings) -> ApiError:
    return ApiError(
        ErrorCode.VALIDATION_FAILED,
        "Accommodation booking is not open.",
        status=409,
        errors={"accommodation": "Accommodation booking is not open.", "closed_reason": "NOT_OPEN"},
    )


def require_booking_mode() -> Settings:
    row = Settings.objects.get(pk=1)
    if row.intake_mode != "BOOKING":
        raise _closed(row)
    return row


class ConfigView(APIView):
    """`GET /api/accommodation/config`: everything the form needs, and why it may be closed. The intake mode
    is
    always answered, so the site knows which flow (if any) to show."""

    permission_classes = [IsAuthenticated, CanApply]

    def get(self, request):
        with read_snapshot():
            row = Settings.objects.get(pk=1)
            options = configuration.active_options()
            now = clock.instant()
            held = configuration.held_places()
            reason = configuration.closed_reason(row, now=now, active_option_count=len(options), held=held)
            cov = (
                {
                    "first_night": row.first_night.isoformat(),
                    "last_night": row.last_night.isoformat(),
                    "nights": (row.last_night - row.first_night).days + 1,
                }
                if row.first_night
                else None
            )
            from datetime import timedelta

            body = {
                "intake_mode": row.intake_mode,
                "open": reason is None,
                "closed_reason": reason,
                "eligible": configuration.is_eligible(request.user, row),
                "eligibility": {"external": True, "nmims": row.nmims_eligible},
                "charge_per_person_paise": row.charge_per_person_paise,
                "currency": "INR",
                "covered": cov,
                "arrival": {
                    "earliest": row.first_night.isoformat() if row.first_night else None,
                    "latest": row.last_night.isoformat() if row.last_night else None,
                },
                "departure": {
                    "earliest": row.first_night.isoformat() if row.first_night else None,
                    "latest": (row.last_night + timedelta(days=1)).isoformat() if row.last_night else None,
                },
                "opens_at": row.opens_at.isoformat() if row.opens_at else None,
                "closes_at": row.closes_at.isoformat() if row.closes_at else None,
                "places_left": None if row.capacity is None else max(row.capacity - held, 0),
                "max_people": MAX_PEOPLE,
                "hold_minutes": configuration.hold_minutes(),
                "flat_charge_notice": FLAT_CHARGE_NOTICE,
                "non_refundable_notice": NON_REFUNDABLE_NOTICE,
                "instructions": row.instructions,
                "gender_options": [{"code": o.code, "label": o.label} for o in options],
                "privacy_notice": {"version": NOTICE_VERSION, "text": PRIVACY_NOTICE},
                "welfare_notice": {
                    "version": NOTICE_VERSION,
                    "text": WELFARE_PURPOSE_NOTICE,
                    "attestation": WELFARE_ATTESTATION,
                },
                "welfare_retention_days": row.welfare_retention_days,
            }
        return ok({"accommodation": body})


class PreferenceView(APIView):
    """`GET`/`PUT /api/accommodation/preference` (ED-27): YES or NO. Never creates an application."""

    permission_classes = [IsAuthenticated, CanApply]

    def get(self, request):
        return ok({"preference": preference.get(request.user.pk)})

    def put(self, request):
        data = validation.body_of(request, frozenset({"preference"}))
        answer = data.get("preference")
        if answer not in (Preference.YES, Preference.NO):
            raise invalid("preference", "Choose YES or NO.")
        return ok({"preference": preference.set_preference(account=request.user, answer=answer)})


class QuoteView(APIView):
    """`GET /api/accommodation/quote?people=N`: the price the server will charge (FR-ACM-12). Informational:
    the amount is always recomputed at submission."""

    permission_classes = [IsAuthenticated, CanApply]

    def get(self, request):
        raw = request.query_params.get("people", "1")
        if not raw.isascii() or not raw.isdigit() or not 1 <= int(raw) <= MAX_PEOPLE:
            raise invalid("people", f"Choose 1 to {MAX_PEOPLE} people.")
        people = int(raw)
        row = Settings.objects.get(pk=1)
        if row.charge_per_person_paise is None:
            raise conflict("accommodation", "The charge has not been set yet.")
        return ok(
            {
                "quote": {
                    "people": people,
                    "charge_per_person_paise": row.charge_per_person_paise,
                    "total_paise": row.charge_per_person_paise * people,
                    "currency": "INR",
                }
            }
        )


def _welfare_list(data: dict) -> list:
    """Declarations in person order: the applicant's, then each other's."""
    others = data.get("others", [])
    applicant = data.get("applicant")
    if not isinstance(applicant, dict) or "welfare" not in applicant:
        raise invalid("applicant", "Send applicant.welfare.")
    declarations = [applicant["welfare"]]
    for item in others:
        declarations.append(item.get("welfare") if isinstance(item, dict) else None)
    return declarations


class ApplicationsView(APIView):
    """`GET` (the caller's own, as applicant or occupant, newest first) and `POST
    /api/accommodation/applications`
    (`Idempotency-Key` required; reuse it to retry the same body)."""

    permission_classes = [IsAuthenticated, CanApply]

    def get(self, request):
        with read_snapshot():
            now = clock.instant()
            rows = [
                serializers.participant_application(a, viewer_id=request.user.pk, now=now)
                for a in selectors.applications_of(request.user.pk)
            ]
        return ok({"results": rows})

    def post(self, request):
        key = validation.idempotency_key(request.headers.get(IDEMPOTENCY_HEADER))
        data = validation.body_of(request, SUBMIT_KEYS)
        errors = {}
        for flag in ("consent", "terms_accepted", "welfare_attestation"):
            if data.get(flag) is not True:
                errors[flag] = "This must be accepted."
        if errors:
            from .errors import invalid_many

            raise invalid_many(errors)
        others_raw = data.get("others", [])
        if not isinstance(others_raw, list):
            raise invalid("others", "Send a list.")
        if len(others_raw) > MAX_OTHERS:
            raise invalid("others", f"At most {MAX_OTHERS} other people.")
        others = []
        for item in others_raw:
            if not isinstance(item, dict) or set(item) - {"identity", "welfare"} or "identity" not in item:
                raise invalid("others", "Each person is {identity, welfare}: a SAP ID or Unique User ID.")
            others.append(validation.identity(item["identity"]))
        gender = data.get("gender")
        if gender is not None:
            gender = validation.code("gender", gender)
        arrival = validation.day("arrival_date", data.get("arrival_date"))
        departure = validation.day("departure_date", data.get("departure_date"))
        arrival_time = validation.clock_time("arrival_time", data.get("arrival_time"))
        departure_time = validation.clock_time("departure_time", data.get("departure_time"))
        # 4.13c A2: the server counts the days. A client value is only ever compared, never used.
        if "days" in data:
            days = serializers.stay_days(arrival, departure)
            if type(data["days"]) is not int or data["days"] != days:
                raise invalid("days", "Does not match the dates. Leave it out, or send the calendar days.")
        expected = validation.whole(
            "expected_total_paise", data.get("expected_total_paise"), low=100, high=10**9
        )
        notice = validation.whole("notice_version", data.get("notice_version"), low=1, high=32767)
        declarations = _welfare_list(data)
        hash_body = {k: v for k, v in data.items()}
        outcome = submission.submit(
            applicant=request.user,
            others=others,
            gender=gender,
            arrival=arrival,
            departure=departure,
            arrival_time=arrival_time,
            departure_time=departure_time,
            expected_total_paise=expected,
            notice_version=notice,
            welfare_raw=declarations,
            welfare_attested=True,
            key=key,
            body_hash=records.request_hash(hash_body),
            correlation_id=audit.new_correlation_id(),
        )
        with read_snapshot():
            application = selectors.applications_of(request.user.pk)
            mine = next(a for a in application if a.ref == outcome.ref)
            body = serializers.participant_application(mine, viewer_id=request.user.pk, now=clock.instant())
        return ok(
            {"application": body, "replayed": outcome.replayed}, status=200 if outcome.replayed else 201
        )


class ApplicationDetailView(APIView):
    """`GET /api/accommodation/applications/<ref>`: one of the caller's applications, with the printable
    receipt once confirmed (ED-30)."""

    permission_classes = [IsAuthenticated, CanApply]

    def get(self, request, ref: str):
        validation.ref_or_404(ref)
        with read_snapshot():
            mine = next((a for a in selectors.applications_of(request.user.pk) if a.ref == ref), None)
            if mine is None:
                raise not_found()
            body = serializers.participant_application(mine, viewer_id=request.user.pk, now=clock.instant())
            body["receipt"] = serializers.receipt(mine, viewer_id=request.user.pk)
        return ok({"application": body})


class MyAccommodationView(APIView):
    """`GET /api/accommodation/me`: the "My Accommodation" state of the profile section (design section 1)."""

    permission_classes = [IsAuthenticated, CanApply]

    def get(self, request):
        from .types import MyState

        with read_snapshot():
            row = Settings.objects.get(pk=1)
            now = clock.instant()
            options = configuration.active_options()
            answer = preference.get(request.user.pk)
            current = selectors.current_application(request.user.pk)
            reason = configuration.closed_reason(row, now=now, active_option_count=len(options))
            eligible = configuration.is_eligible(request.user, row)
            if current is not None:
                application = serializers.participant_application(current, viewer_id=request.user.pk, now=now)
                state = application["my_state"]
            else:
                application = None
                state = {None: MyState.NOT_REQUESTED, "NO": MyState.NOT_NEEDED, "YES": MyState.INTERESTED}[
                    answer
                ]
            from .models import ParticipantGender

            body = {
                "state": state,
                "preference": answer,
                "eligible": eligible,
                "intake_mode": row.intake_mode,
                "closed_reason": reason,
                "can_choose_yes": eligible,
                "gender_on_file": ParticipantGender.objects.filter(pk=request.user.pk).exists(),
                "application": application,
            }
        return ok({"accommodation": body})


class MyWelfareView(APIView):
    """`GET`/`PUT /api/accommodation/applications/<ref>/welfare/mine`: the caller's OWN declaration (ED-33).
    A correction is audited; nobody else's declaration is ever returned here."""

    permission_classes = [IsAuthenticated, CanApply]

    def get(self, request, ref: str):
        validation.ref_or_404(ref)
        declaration = welfare.own_declaration(account=request.user, ref=ref)
        if declaration is None:
            raise not_found("There is no declaration of yours on this application.")
        response = ok({"welfare": declaration})
        response["Cache-Control"] = "no-store"
        return response

    def put(self, request, ref: str):
        validation.ref_or_404(ref)
        require_booking_mode()
        if not isinstance(request.data, dict):
            raise invalid("body", "Send a JSON object.")
        declaration = welfare.correct_own(
            account=request.user, ref=ref, raw=request.data, correlation_id=audit.new_correlation_id()
        )
        response = ok({"welfare": declaration})
        response["Cache-Control"] = "no-store"
        return response
