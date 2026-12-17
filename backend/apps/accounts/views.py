"""Authentication endpoints (SRS §15.2; Phase 2 Task 7). Thin: the services hold the rules.

Every unsafe request needs the CSRF token, anonymous ones included (NFR-SEC-7, I-3); `GET /api/auth/me` issues
the cookie, even when it answers 401 to an anonymous caller. Errors on `/api/auth/*` carry Team A's `error`
and `field` besides the standard envelope (FR-API-11, TB-38).
"""

from __future__ import annotations

import logging
import time

from django.contrib.auth.models import AnonymousUser
from django.http import FileResponse
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import ensure_csrf_cookie
from rest_framework import status
from rest_framework.exceptions import NotAuthenticated, NotFound
from rest_framework.parsers import MultiPartParser
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.views import APIView

from apps.access.capabilities import Capability
from apps.access.permissions import IsAdmin, requires
from apps.audit.service import client_address
from apps.core.errors import ApiError, ErrorCode
from apps.core.pagination import EnvelopePageNumberPagination
from apps.core.responses import ok

from . import selectors, storage, throttles
from .middleware import ACCOUNT_STATE_REFUSALS
from .models import Account, AccountState, OtpPurpose, ParticipantType, Role
from .serializers import (
    AccountListFilterSerializer,
    AccountLookupSerializer,
    AccountRecoverySerializer,
    CredentialSetupSerializer,
    DecisionSerializer,
    ExternalSignupSerializer,
    ForceResetSerializer,
    LoginSerializer,
    NmimsSignupSerializer,
    OtpResendSerializer,
    OtpVerifySerializer,
    PasswordChangeSerializer,
    PasswordSetupSerializer,
    ProfileOtpVerifySerializer,
    ProfileUpdateSerializer,
    ReasonSerializer,
    ResetCompleteSerializer,
    ResetRequestSerializer,
    ResetVerifySerializer,
    RoleChangeSerializer,
    StaffAccountCreateSerializer,
    account_payload,
    account_summary,
    external_request_payload,
    lookup_result,
)
from .services import approval as approval_service
from .services import login as login_service
from .services import password as password_service
from .services import profile as profile_service
from .services import recovery as recovery_service
from .services import signup as signup_service
from .services import staff_accounts, staff_credentials

# Capability swaps (Task 11, C-8): the same roles are admitted and the same refusal text is kept.
_ADMIN_ONLY = "Only an Admin may do this."
CanApproveExternal = requires(Capability.APPROVE_EXTERNAL, _ADMIN_ONLY)
CanRecoverAccounts = requires(Capability.RECOVER_PARTICIPANT_ACCOUNT, _ADMIN_ONLY)  # ED-C4
CanManageVolunteers = requires(Capability.MANAGE_VOLUNTEERS, _ADMIN_ONLY)  # ED-C16 (SD-122)
CanIssueCredentials = requires(Capability.ISSUE_CREDENTIALS, _ADMIN_ONLY)  # ED-C16 (SD-122)
CanGrantProctor = requires(Capability.GRANT_PROCTOR, "You may not grant this permission.")
CanLookUpStaff = requires(
    Capability.GRANT_PROCTOR,
    "Only an Admin can look up staff accounts.",  # ED-C17 (SD-123)
)

logger = logging.getLogger(__name__)

PROFILE_PURPOSES = (OtpPurpose.EMAIL_CHANGE, OtpPurpose.SAP_CHANGE)
RESEND_MESSAGE = "If this email is awaiting verification, a new code has been sent."


def _valid(serializer_class, request) -> dict:
    serializer = serializer_class(data=request.data, context={"request": request})
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


def _state_refusal(account) -> ApiError:
    """The account's own gate refusal (SD-26 text and code), as the gate middleware would answer it."""
    code, message = ACCOUNT_STATE_REFUSALS[account.state]
    return ApiError(code, message, status=403)


def _bind_to_own_email(request, email: object) -> None:
    """OD-37 (ED-01): a signed-in `PENDING_OTP` or `REJECTED` caller may use verify, resend and external
    signup only for their own email. A mismatch counts nothing, audits nothing, stores nothing, and the
    403 is the state's own gate refusal, so the answer never depends on whether the other email exists.
    Callers run it before any limiter, service or file storage (after the serializer where that only
    checks shape)."""
    if not str(email or "").strip():
        return  # nothing to compare: the serializer refuses a missing or blank email (400) before any lookup
    account = request.user
    if (
        account.is_authenticated
        and account.state in (AccountState.PENDING_OTP, AccountState.REJECTED)
        # Normalised as storage and lookup are (`.strip().lower()`, `email__iexact`), not casefolded: casefold
        # would equate "a@straße.de" with "a@strasse.de", which the lookup does not.
        and str(email).strip().lower() != account.email.strip().lower()
    ):
        raise _state_refusal(account)


def _end_calling_session(request) -> None:
    """Ends the calling session as the gate's `_end_session` does (flush, anonymous), not `logout()`."""
    request._request.session.flush()
    request._request.user = AnonymousUser()
    request.user = AnonymousUser()


@method_decorator(ensure_csrf_cookie, name="dispatch")
class MeView(APIView):
    """`GET /api/auth/me` (FR-API-12): 401 with a fresh CSRF cookie when anonymous (I-3)."""

    permission_classes = [AllowAny]

    def get(self, request):
        if not request.user.is_authenticated:
            raise NotAuthenticated()
        return ok({"account": account_payload(request.user)})


class SignupNmimsView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        address = client_address(request) or "unknown"
        throttles.AttemptLimiter(throttles.SIGNUPS_PER_ADDRESS).consume(address).enforce()  # TB-54
        data = _valid(NmimsSignupSerializer, request)
        account = signup_service.signup_nmims(data, source_address=client_address(request))
        return ok(
            {"account": {"state": account.state, "email": account.email}}, status=status.HTTP_201_CREATED
        )


class OtpVerifyView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        purpose = request.data.get("purpose") if hasattr(request.data, "get") else None
        if purpose in PROFILE_PURPOSES:  # OD-28: confirms a profile change, for the signed-in account
            if not request.user.is_authenticated:
                raise NotAuthenticated()
            if request.user.state in ACCOUNT_STATE_REFUSALS:
                # OD-37: a pending account reaches this route only to finish its signup. Refused before
                # `check_otp`, so a profile purpose cannot burn the signup code (TD-07 cross-purpose).
                raise _state_refusal(request.user)
            data = _valid(ProfileOtpVerifySerializer, request)
            account = profile_service.confirm_change(
                request.user, data["purpose"], data["otp"], source_address=client_address(request)
            )
            return ok(
                {"account": account_payload(account), "pending": profile_service.pending_changes(account)}
            )
        data = _valid(OtpVerifySerializer, request)
        _bind_to_own_email(request, data["email"])
        account = signup_service.verify_signup_otp(
            data["email"], data["otp"], source_address=client_address(request)
        )
        if request.user.is_authenticated and request.user.pk == account.pk:  # only the caller's own account
            _end_calling_session(request)  # OD-37: the client signs in again (I-11), NMIMS and external alike
        return ok({"account": {"state": account.state, "unique_user_id": account.unique_user_id}})


class OtpResendView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        data = _valid(OtpResendSerializer, request)
        _bind_to_own_email(request, data["email"])
        signup_service.resend_signup_otp(data["email"], source_address=client_address(request))
        return ok({"message": RESEND_MESSAGE})


class LoginView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        data = _valid(LoginSerializer, request)
        account = login_service.sign_in(request._request, data["id"], data["password"])
        return ok({"account": account_payload(account)})


class ProfileView(APIView):
    """`PATCH /api/auth/profile` (FR-TEAM-50, FR-TEAM-52; OD-28). Participants only (P-1); other methods
    get 405. The URL name is in the account-state allowlist (SD-26): pending accounts edit direct fields."""

    permission_classes = [IsAuthenticated]

    def patch(self, request):
        if request.user.role != Role.PARTICIPANT:
            raise ApiError(ErrorCode.FORBIDDEN, "Only a participant can edit this profile.", status=403)
        data = _valid(ProfileUpdateSerializer, request)
        account = profile_service.update_profile(request.user, data, source_address=client_address(request))
        return ok({"account": account_payload(account), "pending": profile_service.pending_changes(account)})


class LogoutView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        login_service.sign_out(request._request)
        return ok()


# --- External participants and the Admin approval queue (Phase 2 Task 8) ----------------------------------


class SignupExternalView(APIView):
    """`POST /api/auth/signup/external` (multipart; FR-TEAM-8–10; I-1: creates `PENDING_OTP`)."""

    permission_classes = [AllowAny]
    parser_classes = [MultiPartParser]

    def post(self, request):
        # OD-37 (ED-01): bound on the raw email BEFORE the limiter and the serializer. Unlike the verify and
        # resend serializers, this one looks the email up and checks the reapplication password (counting and
        # auditing a wrong one on that account), so binding after it would let a mismatch touch that account.
        _bind_to_own_email(request, request.data.get("email") if hasattr(request.data, "get") else None)
        address = client_address(request) or "unknown"
        throttles.AttemptLimiter(throttles.SIGNUPS_PER_ADDRESS).consume(address).enforce()  # TB-54
        data = _valid(ExternalSignupSerializer, request)
        account = approval_service.signup_external(data, source_address=client_address(request))
        return ok(
            {"account": {"state": account.state, "email": account.email}}, status=status.HTTP_201_CREATED
        )


class ExternalQueueView(APIView):
    """`GET /api/admin/accounts/external`: email-verified applications only (FR-TEAM-8b, FR-TEAM-11)."""

    permission_classes = [IsAuthenticated, CanApproveExternal]

    def get(self, request):
        queue = Account.objects.filter(
            participant_type=ParticipantType.EXTERNAL, state=AccountState.PENDING_APPROVAL
        ).order_by("created_at", "pk")
        paginator = EnvelopePageNumberPagination()
        page = paginator.paginate_queryset(queue, request, view=self)
        return paginator.get_paginated_response([external_request_payload(account) for account in page])


class IdDocumentView(APIView):
    """`GET /api/admin/accounts/:id/id-document`: Admin only, as a non-executable attachment (FR-SEC-1)."""

    permission_classes = [IsAuthenticated, CanApproveExternal]

    def get(self, request, account_id: int):
        account = Account.objects.filter(pk=account_id, participant_type=ParticipantType.EXTERNAL).first()
        if account is None or not account.id_document_ref:
            raise NotFound("There is no ID document for this account.")
        name = account.id_document_ref
        try:
            document = storage.open_id_document(name)
        except FileNotFoundError:  # AUD-17: a stored reference whose file is gone is a 404, not a 500
            logger.warning("ID document file is missing for account %s", account.pk)  # never name or content
            raise NotFound("There is no ID document for this account.") from None
        try:  # audit finding 8: the view is recorded in this request, before the file is returned
            approval_service.record_id_document_view(
                account, admin=request.user, source_address=client_address(request)
            )
        except Exception:
            document.close()
            raise
        response = FileResponse(
            document,
            as_attachment=True,
            filename=f"id-document-{account.pk}.{name.rsplit('.', 1)[-1]}",
            content_type=storage.content_type_of(name),
        )
        response["X-Content-Type-Options"] = "nosniff"
        response["Cache-Control"] = "no-store"
        response["Content-Security-Policy"] = "default-src 'none'; sandbox"
        return response


class ExternalDecisionView(APIView):
    """`POST /api/admin/accounts/external/:id/decision` (FR-TEAM-11–14; I-12)."""

    permission_classes = [IsAuthenticated, CanApproveExternal]

    def post(self, request, account_id: int):
        data = _valid(DecisionSerializer, request)
        account = approval_service.decide(
            account_id,
            approve=data["decision"] == "APPROVE",
            reason=data["reason"],
            admin=request.user,
            source_address=client_address(request),
        )
        return ok(
            {"account": {"id": account.pk, "state": account.state, "unique_user_id": account.unique_user_id}}
        )


# --- Passwords and staff credentials (Phase 2 Task 9) -------------------------------------------------------


class PasswordChangeView(APIView):
    """`POST /api/auth/password/change` (allowlisted for restricted sessions, FR-RBAC-14p; OD-30 b)."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        data = _valid(PasswordChangeSerializer, request)
        password_service.change_password(
            request.user, data["current"], data["next"], source_address=client_address(request)
        )
        return ok({"message": "Password changed. Sign in again with the new password."})


class ResetRequestView(APIView):
    """`POST /api/auth/password/reset/request`: the same answer for every identifier, never under 500 ms."""

    permission_classes = [AllowAny]

    def post(self, request):
        started = time.perf_counter()
        try:
            data = _valid(ResetRequestSerializer, request)
            password_service.request_reset(data["id"], source_address=client_address(request))
            return ok({"message": password_service.RESET_REQUEST_MESSAGE})
        finally:  # TB-46: every outcome, refusals included, takes at least the floor
            remaining = password_service.RESET_REQUEST_MIN_SECONDS - (time.perf_counter() - started)
            if remaining > 0:
                time.sleep(remaining)


class ResetVerifyView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        data = _valid(ResetVerifySerializer, request)
        token, expires_at = password_service.verify_reset(
            data["id"], data["otp"], source_address=client_address(request)
        )
        response = ok({"reset_token": token, "expires_at": expires_at.isoformat()})
        response["Cache-Control"] = "no-store"
        return response


class ResetCompleteView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        data = _valid(ResetCompleteSerializer, request)
        password_service.complete_reset(
            data["reset_token"],
            data["new_password"],
            data["new_password_confirm"],
            source_address=client_address(request),
        )
        return ok({"message": "Password changed. Sign in with the new password."})  # no sign-in (15g)


class PasswordSetupView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        data = _valid(PasswordSetupSerializer, request)
        password_service.complete_setup(
            data["setup_token"],
            data["new_password"],
            data["new_password_confirm"],
            source_address=client_address(request),
        )
        return ok({"message": "Password set. Sign in with the new password."})  # no sign-in (I-11)


class CredentialSetupView(APIView):
    """`POST /api/admin/accounts/:id/credential-setup` (Admin; staff targets, I-6). An Event Coordinator may
    issue `SETUP_LINK` to Volunteers only (Task 10 D-10, enforced in the service).

    Response contract (accepted at the Task 9 review; clients must handle a nullable `expires_at`):
    - `SETUP_LINK` → `{"ok": true, "mechanism": "SETUP_LINK", "expires_at": null, "validity_hours": <int>}`.
      The email worker mints the link when it sends it (TB-47), so its expiry starts then and is not known
      here: `validity_hours` is the window from sending. No expiry timestamp is guessed.
    - `TEMPORARY_PASSWORD` → `{"ok": true, "mechanism": "TEMPORARY_PASSWORD", "expires_at": "<ISO 8601>",
      "temporary_password": "<value>"}`: the value is shown in this response only (FR-RBAC-14h).
    """

    permission_classes = [IsAuthenticated, CanIssueCredentials]

    def post(self, request, account_id: int):
        data = _valid(CredentialSetupSerializer, request)
        issued = staff_credentials.issue_credentials(
            account_id, data["mechanism"], actor=request.user, source_address=client_address(request)
        )
        response = ok(issued)
        response["Cache-Control"] = "no-store"  # FR-RBAC-14h: the temporary password is shown once
        response["Pragma"] = "no-cache"
        return response


class ForcePasswordResetView(APIView):
    """`POST /api/admin/accounts/:id/force-password-reset` (Admin; FR-RBAC-14l)."""

    permission_classes = [IsAuthenticated, IsAdmin]

    def post(self, request, account_id: int):
        data = _valid(ForceResetSerializer, request)
        account = staff_credentials.force_reset(
            account_id, reason=data["reason"], admin=request.user, source_address=client_address(request)
        )
        return ok({"account": {"id": account.pk, "security_state": account.security_state}})


# --- Staff accounts (Phase 2 Task 10, T10-A) ----------------------------------------------------------------


class AccountsView(APIView):
    """`GET` / `POST /api/admin/accounts` (TB-32). Admin only (ED-C16, SD-122; OD-11 superseded).
    Responses use the D-5 summary allowlist."""

    permission_classes = [IsAuthenticated, CanManageVolunteers]

    def get(self, request):
        filters = AccountListFilterSerializer(data=request.query_params)
        filters.is_valid(raise_exception=True)
        accounts = staff_accounts.list_accounts(filters.validated_data, actor=request.user)
        paginator = EnvelopePageNumberPagination()
        page = paginator.paginate_queryset(accounts, request, view=self)
        return paginator.get_paginated_response(
            [account_summary(account, viewer=request.user) for account in page]
        )

    def post(self, request):
        data = _valid(StaffAccountCreateSerializer, request)
        account = staff_accounts.create_staff_account(
            data, actor=request.user, source_address=client_address(request)
        )
        return ok({"account": account_summary(account)}, status=status.HTTP_201_CREATED)


class AccountLookupView(APIView):
    """`GET /api/admin/accounts/lookup?q=` (N-8, TD-25): the staff the caller may grant PROCTOR to. Read-only,
    not audited, like the other admin list views."""

    permission_classes = [IsAuthenticated, CanLookUpStaff]

    def get(self, request):
        data = AccountLookupSerializer(data=request.query_params)
        data.is_valid(raise_exception=True)
        rows, truncated = selectors.lookup_proctor_candidates(request.user, data.validated_data["q"])
        return ok({"results": [lookup_result(row) for row in rows], "truncated": truncated})


class AccountSuspendView(APIView):
    """`POST /api/admin/accounts/:id/suspend` (D-3, D-11; TB-69). Admin only (ED-C16)."""

    permission_classes = [IsAuthenticated, CanManageVolunteers]

    def post(self, request, account_id: int):
        data = _valid(ReasonSerializer, request)
        account = staff_accounts.suspend(
            account_id, reason=data["reason"], actor=request.user, source_address=client_address(request)
        )
        return ok({"account": account_summary(account, viewer=request.user)})


class AccountReinstateView(APIView):
    """`POST /api/admin/accounts/:id/reinstate` (OD-29, D-3). Admin only (ED-C16)."""

    permission_classes = [IsAuthenticated, CanManageVolunteers]

    def post(self, request, account_id: int):
        data = _valid(ReasonSerializer, request)
        account = staff_accounts.reinstate(
            account_id, reason=data["reason"], actor=request.user, source_address=client_address(request)
        )
        return ok({"account": account_summary(account, viewer=request.user)})


class AccountRoleView(APIView):
    """`POST /api/admin/accounts/:id/role` (TB-32, D-8; TB-69). Admin only."""

    permission_classes = [IsAuthenticated, IsAdmin]

    def post(self, request, account_id: int):
        data = _valid(RoleChangeSerializer, request)
        account = staff_accounts.change_role(
            account_id,
            role=data["role"],
            reason=data["reason"],
            actor=request.user,
            source_address=client_address(request),
        )
        return ok({"account": account_summary(account, viewer=request.user)})


class AccountRecoverView(APIView):
    """`POST /api/admin/accounts/:id/recover` (ED-C4; Admin only; participants only)."""

    permission_classes = [IsAuthenticated, CanRecoverAccounts]

    def post(self, request, account_id: int):
        recovery_service.consume_allowance(request.user)
        data = _valid(AccountRecoverySerializer, request)
        account = recovery_service.restore(
            account_id,
            email=data["email"],
            identity_document=data["identity_document"],
            reason=data["reason"],
            actor=request.user,
            source_address=client_address(request),
        )
        return ok({"account": account_summary(account, viewer=request.user)})
