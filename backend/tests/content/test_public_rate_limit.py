# ruff: noqa: S101  (test assertions)
"""The anonymous public-content read limit (NFR-SEC-8; plan §12, CS-9, SD-112, review H-2 and M-4).

Two per-address scopes (JSON reads and images) sized by Admin-editable settings; IPv6 callers are counted by
their /64; the check is fail-open behind a per-process circuit breaker, and every other limit stays
fail-closed (SD-40)."""

from __future__ import annotations

import logging
import time

import pytest
from django.core.cache.backends.base import BaseCache
from django.test import Client

from apps.accounts import throttles
from apps.core import public_content
from apps.core.cache import UnavailableCache
from apps.festival.models import PlatformSettings
from tests.accounts.auth_api import Api
from tests.content.content_helpers import SPONSORS, admin_client, new_sponsor, patch, upload
from tests.festival.fest_helpers import CONFIG, send

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

FEST = "/api/fest"
LOGGER = "apps.core.public_content"


@pytest.fixture(autouse=True)
def _fresh_breaker():
    public_content.breaker.reset()
    yield
    public_content.breaker.reset()
    public_content.breaker.clock = time.monotonic


def limits(**values) -> None:
    PlatformSettings.objects.filter(pk=1).update(**values)


def image_path() -> str:
    client = admin_client()
    sponsor = new_sponsor(client)
    sponsor = upload(client, f"{SPONSORS}/{sponsor['id']}/logo", sponsor).json()["sponsor"]
    patch(client, f"{SPONSORS}/{sponsor['id']}", sponsor, is_active=True)
    return f"/api/content/images/{sponsor['logo']['name']}"


@pytest.mark.srs("NFR-SEC-8", scope="infrastructure")
def test_over_the_limit_is_a_429_with_retry_after_and_the_envelope():
    """CS-9, SD-39. Mutation caught: no limit on the JSON scope (the third read would be a 200)."""
    limits(public_reads_per_ip=2)
    client = Client()
    assert [client.get(FEST).status_code for _ in range(2)] == [200, 200]
    limited = client.get(FEST)
    body = limited.json()
    assert limited.status_code == 429 and body["ok"] is False and body["code"] == "RATE_LIMITED"
    assert limited["Retry-After"].isdigit() and 1 <= int(limited["Retry-After"]) <= 60
    assert Client().get("/api/faq").status_code == 429  # the scope is per address, not per route


@pytest.mark.srs("NFR-SEC-8", scope="infrastructure")
def test_the_image_scope_has_its_own_limit_and_is_independent_of_the_json_scope():
    """M-4: two scopes. Mutation caught: one shared counter (images would drain the JSON allowance, or the
    reverse)."""
    path = image_path()
    limits(public_reads_per_ip=1, public_image_reads_per_ip=2)
    client = Client()
    assert client.get(FEST).status_code == 200 and client.get(FEST).status_code == 429
    assert [client.get(path).status_code for _ in range(2)] == [200, 200]  # JSON is spent; images are not
    assert client.get(path).status_code == 429
    limits(public_reads_per_ip=100, public_image_reads_per_ip=1)
    assert Client().get(FEST).status_code == 200  # still within the raised JSON limit
    assert Client().get(path).status_code == 429  # the image count (3) is over the lowered limit (1)


@pytest.mark.srs("NFR-SEC-8", scope="infrastructure")
def test_an_admin_raising_the_setting_admits_the_next_request():
    """TB-54: limits are read from the settings on every check, so a change applies to the next request.

    Mutation caught: a limit cached across requests."""
    limits(public_reads_per_ip=1)
    client = Client()
    assert client.get(FEST).status_code == 200 and client.get(FEST).status_code == 429
    admin = admin_client()
    version = admin.get(CONFIG).json()["version"]
    changed = send(
        admin, "PATCH", CONFIG, {"version": version, "reason": "Campus NAT", "public_reads_per_ip": 50}
    )
    assert changed.status_code == 200, changed.content
    assert changed.json()["config"]["public_reads_per_ip"] == 50
    assert client.get(FEST).status_code == 200


def test_the_window_setting_sizes_both_scopes_and_retry_after():
    limits(public_reads_per_ip=1, public_read_window_minutes=5)
    client = Client()
    client.get(FEST)
    limited = client.get(FEST)
    assert limited.status_code == 429 and 1 <= int(limited["Retry-After"]) <= 300


@pytest.mark.parametrize(
    ("address", "key"),
    [
        ("203.0.113.9", "203.0.113.9"),
        ("2001:db8:1:2:aaaa:bbbb:cccc:dddd", "2001:db8:1:2::/64"),
        ("2001:db8:1:2::1", "2001:db8:1:2::/64"),
        ("2001:db8:1:3::1", "2001:db8:1:3::/64"),
        ("::ffff:198.51.100.7", "198.51.100.7"),
        (None, "unknown"),
        ("", "unknown"),
        ("not-an-address", "not-an-address"),
    ],
)
def test_an_ipv6_address_is_counted_by_its_slash_64(address, key):
    """M-4. Mutation caught: key by the full address (rotating inside one /64 would mint a new counter per
    read)."""
    assert public_content.address_key(address) == key


@pytest.mark.srs("NFR-SEC-8", scope="infrastructure")
def test_callers_inside_one_slash_64_share_a_counter_and_another_slash_64_does_not():
    limits(public_reads_per_ip=2)
    one = ["2001:db8:5:6::1", "2001:db8:5:6:ffff::2", "2001:db8:5:6:1234:5678:9abc:def0"]
    statuses = [Client().get(FEST, REMOTE_ADDR=address).status_code for address in one]
    assert statuses == [200, 200, 429]
    assert Client().get(FEST, REMOTE_ADDR="2001:db8:5:7::1").status_code == 200


# --- fail-open behind the circuit breaker (H-2), and SD-40 unchanged ------------------------------


class StallingCache(BaseCache):
    """A store whose every call stalls and then fails, counting the calls it receives."""

    def __init__(self, stall: float) -> None:
        super().__init__({})
        self.stall = stall
        self.calls = 0

    def _stall(self, *args, **kwargs):
        self.calls += 1
        time.sleep(self.stall)
        raise TimeoutError("the store did not answer")

    add = get = set = touch = delete = incr = decr = has_key = get_many = set_many = _stall


@pytest.mark.srs("NFR-SEC-8", scope="infrastructure")
def test_with_the_store_down_a_public_read_is_served_and_login_still_answers_503(monkeypatch, caplog):
    """CS-9: public reads fail open, and ONLY they do (SD-40 stays fail-closed for every other scope).

    Mutation caught: a public read that answers 503 with the store down, or a login that is let through."""
    monkeypatch.setattr(throttles, "default_cache", UnavailableCache("", {}))
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        for path in ("/api/fest", "/api/sponsors", "/api/speakers", "/api/faq"):
            assert Client().get(path).status_code == 200, path
    assert len([r for r in caplog.records if r.name == LOGGER and r.levelno == logging.WARNING]) == 1
    api = Api()
    refusal = api.login("someone@example.com")
    assert refusal.status_code == 503 and refusal.json()["code"] == "SERVER_ERROR"


@pytest.mark.srs("NFR-SEC-8", scope="infrastructure")
def test_h_2_a_stalled_store_costs_the_first_request_only_and_logs_one_warning(monkeypatch, caplog):
    """H-2. The first request waits out the stall and opens the breaker; the next ones neither call the store
    nor wait; one WARNING (and no ERROR) is logged.

    Mutation caught: no breaker (every request would wait the stall and call the store again), or a warning
    per request, or an ERROR line from the limiter for each."""
    stall = 1.0
    cache = StallingCache(stall)
    monkeypatch.setattr(throttles, "default_cache", cache)
    with caplog.at_level(logging.DEBUG):
        started = time.perf_counter()
        assert Client().get(FEST).status_code == 200
        first = time.perf_counter() - started
        calls_after_first = cache.calls
        started = time.perf_counter()
        assert [Client().get(FEST).status_code for _ in range(5)] == [200] * 5
        rest = time.perf_counter() - started
    assert first >= stall and calls_after_first == 1
    assert cache.calls == 1  # the breaker kept the other five requests away from the store
    assert rest < stall  # five requests together cost less than one stall
    warnings = [r for r in caplog.records if r.name == LOGGER and r.levelno == logging.WARNING]
    assert len(warnings) == 1 and "unavailable" in warnings[0].getMessage()
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR and "Rate-limit" in r.getMessage()]


@pytest.mark.srs("NFR-SEC-8", scope="infrastructure")
def test_the_breaker_closes_after_30_seconds_and_opens_again_with_one_more_warning(monkeypatch, caplog):
    """One warning per OPENING. Mutation caught: a breaker that never closes, or one that stays closed."""
    cache = StallingCache(0)
    monkeypatch.setattr(throttles, "default_cache", cache)
    now = [1000.0]
    monkeypatch.setattr(public_content.breaker, "clock", lambda: now[0])
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        assert Client().get(FEST).status_code == 200 and cache.calls == 1
        now[0] += 29.0
        assert Client().get(FEST).status_code == 200 and cache.calls == 1  # still open
        now[0] += 2.0
        assert Client().get(FEST).status_code == 200 and cache.calls == 2  # closed: it tried the store again
        assert Client().get(FEST).status_code == 200 and cache.calls == 2  # and opened again
    assert len([r for r in caplog.records if r.name == LOGGER]) == 2


@pytest.mark.srs("NFR-SEC-8", scope="infrastructure")
def test_a_working_store_never_opens_the_breaker():
    limits(public_reads_per_ip=1000)
    for _ in range(5):
        assert Client().get(FEST).status_code == 200
    assert public_content.breaker.is_open() is False


def test_the_image_route_is_fail_open_too(monkeypatch):
    path = image_path()
    monkeypatch.setattr(throttles, "default_cache", UnavailableCache("", {}))
    assert Client().get(path).status_code == 200


@pytest.mark.srs("NFR-SEC-8", scope="infrastructure")
def test_a_429_and_a_404_from_a_public_route_are_never_cacheable():
    """Review B (informational): an error must not be kept by a shared cache for a URL that later works.

    Mutation caught: leave the error responses without `Cache-Control: no-store`."""
    # Every test client shares one address, so the 404 and the 400 come before the JSON-read limit (3) is
    # spent; the last of four further reads is then a 429 whether or not a refused request counts.
    limits(public_reads_per_ip=3)
    bad_page = Client().get("/api/faq?page=9")
    assert bad_page.status_code == 404 and bad_page["Cache-Control"] == "no-store"
    bad_filter = Client().get("/api/faq?category=%00")
    assert bad_filter.status_code == 400 and bad_filter["Cache-Control"] == "no-store"
    missing = Client().get("/api/content/images/" + "0" * 32 + ".png")  # the image scope is separate
    assert missing.status_code == 404 and missing["Cache-Control"] == "no-store"
    assert missing.json()["code"] == "NOT_FOUND"
    limited = [Client().get(FEST) for _ in range(4)][-1]
    assert limited.status_code == 429 and limited["Cache-Control"] == "no-store" and limited["Retry-After"]


@pytest.mark.srs("NFR-SEC-8", scope="infrastructure")
def test_a_store_that_recovers_closes_the_breaker_and_the_limit_applies_again(monkeypatch):
    """H L5 end to end: the probe reaches a store that works again, so the limit is enforced from then on.

    Mutation caught: a breaker that never closes after a successful probe (the limit would stay off)."""
    limits(public_reads_per_ip=1)
    working = throttles.default_cache
    monkeypatch.setattr(throttles, "default_cache", StallingCache(0))
    now = [1000.0]
    monkeypatch.setattr(public_content.breaker, "clock", lambda: now[0])
    assert Client().get(FEST).status_code == 200 and public_content.breaker.is_open()
    monkeypatch.setattr(throttles, "default_cache", working)  # the real (locmem) store is back
    now[0] += 31
    assert Client().get(FEST).status_code == 200  # the probe: counted 1 of 1
    assert Client().get(FEST).status_code == 429  # closed again: the limit applies
