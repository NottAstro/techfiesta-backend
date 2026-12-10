"""Account enumeration through the two public "send me a code" endpoints (Task 14).

`POST /api/auth/otp/resend` (FR-TEAM-6) and `POST /api/auth/password/reset/request` (FR-TEAM-15i) must answer
alike for every kind of identifier, so a caller cannot learn which addresses are registered, in which
state, or whether a code was really queued. For each account state this proves, through the real
endpoints with CSRF enforced:

- the same status and the same body as an unknown address, attempt by attempt;
- the rate limit (429, with its Retry-After) arrives on the same attempt number;
- an email is queued only where it should be (read from the `EmailLog` outbox): the resend only for a
  `PENDING_OTP` account, the reset only for an `ACTIVE` account (FR-TEAM-15n, IMP-20), and always to the
  registered address.

Not covered, on purpose: response timing of the resend. The resend has no time floor, so its unknown-address
path returns faster than the known one (committee ruling C-19: a recorded gap, not a requirement of the SRS).
The reset's timing floor (TB-46) is covered by AT-ACC-22 in tests/accounts/test_password_reset.py.

Both FR-TEAM-6 and FR-TEAM-15i already have full-scope evidence elsewhere (tests/accounts/test_signup_nmims.py
and test_password_reset.py), so these tests cite them at infrastructure scope and claim nothing more.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import pytest
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile

from apps.accounts.models import Account, AccountState, Role, SecurityState
from apps.accounts.services import password as password_service
from apps.festival.models import PlatformSettings
from apps.notifications.models import EmailLog
from tests.accounts.auth_api import PASSWORD, Api, account, campus, nmims_body

pytestmark = pytest.mark.django_db
RESEND, RESET = "/api/auth/otp/resend", "/api/auth/password/reset/request"
UNKNOWN = "nobody.registered@example.com"
ATTEMPTS = 6  # more than every limit in play (3 per account in the window)


@dataclass(frozen=True)
class State:
    make: Callable[[], Account | None]  # None: no account at all
    resend_queues: bool
    reset_queues: bool


STATES = {
    "unknown": State(lambda: None, False, False),
    "PENDING_OTP": State(lambda: account(state=AccountState.PENDING_OTP), True, False),
    "ACTIVE": State(lambda: account(), False, True),
    "PENDING_APPROVAL": State(lambda: account(state=AccountState.PENDING_APPROVAL), False, False),
    "REJECTED": State(lambda: account(state=AccountState.REJECTED), False, False),
    "SUSPENDED": State(lambda: account(state=AccountState.SUSPENDED), False, False),
    "staff PENDING_PASSWORD_SETUP": State(
        lambda: account(role=Role.VOLUNTEER, security=SecurityState.PENDING_PASSWORD_SETUP), False, False
    ),
    "staff ACTIVE": State(lambda: account(role=Role.VOLUNTEER), False, True),
}


@pytest.fixture(autouse=True)
def _no_reset_floor(monkeypatch):
    monkeypatch.setattr(password_service, "RESET_REQUEST_MIN_SECONDS", 0)  # the 500 ms floor (TB-46)


def _emails(address: str) -> int:
    return EmailLog.objects.filter(recipient__iexact=address).count()


def _run(url: str, address: str) -> tuple[list[tuple], list[int]]:
    """`ATTEMPTS` requests from one fresh browser: (status, body, Retry-After) of each, and the number of
    emails queued for the address after each."""
    api = Api()
    answers, queued = [], []
    for _ in range(ATTEMPTS):
        response = api.post(url, {"email": address} if url == RESEND else {"id": address})
        answers.append((response.status_code, response.json(), response.get("Retry-After")))
        queued.append(_emails(address))
    return answers, queued


def _compare_with_unknown(url: str, state_name: str, should_queue: bool) -> None:
    person = STATES[state_name].make()
    address = person.email if person is not None else UNKNOWN

    reference, reference_queued = _run(url, UNKNOWN if person is not None else "other.nobody@example.com")
    assert reference_queued == [0] * ATTEMPTS  # an unknown address never gets an email
    cache.clear()  # the same starting point for the address under test (counters, locks)
    observed, queued = _run(url, address)

    assert observed == reference, f"{state_name}: the answers differ from an unknown address's"
    statuses = [status for status, _, _ in observed]
    row = PlatformSettings.objects.get()
    limit = row.otp_requests_per_window if url == RESEND else row.reset_requests_per_account
    assert statuses[:limit] == [200] * limit  # the answers up to the limit are the same 200 ...
    assert statuses[limit] == 429 and set(statuses[limit:]) == {429}  # ... and 429 starts on the same attempt
    assert observed[limit][2] is not None  # with a Retry-After

    if should_queue:
        assert queued[0] == 1  # the first request queued exactly one email
        assert queued[-1] == queued[limit - 1] <= limit  # nothing more once limited; never beyond the limit
        sent_to = set(EmailLog.objects.filter(recipient__iexact=address).values_list("recipient", flat=True))
        assert sent_to == {person.email}  # the registered address only
        assert EmailLog.objects.filter(account=person).count() == queued[-1]
    else:
        assert queued == [0] * ATTEMPTS  # no email for this state, however often it is asked
    assert EmailLog.objects.exclude(recipient__iexact=address).exclude(recipient__iexact=UNKNOWN).count() == 0


@pytest.mark.srs("FR-TEAM-6", scope="infrastructure")
@pytest.mark.parametrize("state_name", STATES)
def test_the_resend_answers_every_account_state_like_an_unknown_address(state_name):
    _compare_with_unknown(RESEND, state_name, STATES[state_name].resend_queues)


@pytest.mark.srs("FR-TEAM-15i", scope="infrastructure")
@pytest.mark.parametrize("state_name", STATES)
def test_the_reset_request_answers_every_account_state_like_an_unknown_address(state_name):
    _compare_with_unknown(RESET, state_name, STATES[state_name].reset_queues)


@pytest.mark.srs("FR-TEAM-6", "FR-TEAM-15i", scope="infrastructure")
@pytest.mark.parametrize("url", [RESEND, RESET])
def test_every_state_gets_one_identical_first_answer_in_the_same_run(url):
    """All eight kinds of address side by side, one request each (the single body a caller could compare)."""
    seen = set()
    for state in STATES.values():
        person = state.make()
        address = person.email if person is not None else UNKNOWN
        api = Api()
        response = api.post(url, {"email": address} if url == RESEND else {"id": address})
        seen.add((response.status_code, str(response.json())))
        cache.clear()
    assert len(seen) == 1, seen
    assert next(iter(seen))[0] == 200


# --- A PENDING_OTP account created by the REAL signup (its own OTP issue is counted) -------------------
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


def _signup_nmims() -> str:
    body = nmims_body()
    assert Api().post("/api/auth/signup/nmims", body).status_code == 201
    return body["email"]


def _signup_external() -> str:
    api = Api()
    email = "ravi.external@college.test"
    form = {
        "name": "Ravi Kumar", "email": email, "phone": "9123456780", "institution": "City College",
        "city": "Pune", "year": "3", "program": "", "password": PASSWORD, "consent": "true",
        "id_document": SimpleUploadedFile("card.png", PNG, content_type="image/png"),
    }  # fmt: skip
    assert api.client.post("/api/auth/signup/external", form, HTTP_X_CSRFTOKEN=api.token).status_code == 201
    return email


@pytest.mark.srs("FR-TEAM-6", scope="infrastructure")
@pytest.mark.parametrize("signup", [_signup_nmims, _signup_external], ids=["nmims", "external"])
def test_a_resend_after_a_real_signup_is_limited_on_the_same_attempt_as_an_unknown_address(
    signup, settings, tmp_path
):
    """The signup's own OTP issue uses the per-account OTP budget; the visible 429 must not move earlier."""
    settings.PRIVATE_MEDIA_ROOT = str(tmp_path / "private")
    campus()
    reference, _ = _run(RESEND, UNKNOWN)
    cache.clear()
    address = signup()
    person = Account.objects.get(email__iexact=address)
    assert person.state == AccountState.PENDING_OTP
    observed, queued = _run(RESEND, address)

    assert observed == reference  # status, body and Retry-After alike, attempt by attempt
    limit = PlatformSettings.objects.get().otp_requests_per_window
    statuses = [status for status, _, _ in observed]
    assert statuses[:limit] == [200] * limit and set(statuses[limit:]) == {429}
    assert observed[limit][2] is not None
    # the signup's email plus the resends stay within the per-account budget; the rest is silent
    assert queued[-1] == limit == EmailLog.objects.filter(account=person).count()
    assert queued[limit - 1] == queued[-1]
