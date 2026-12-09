"""The caller's address behind trusted proxies (AUD-02; FR-RBAC-15, FR-TEAM-15l, NFR-SEC-8, FR-AUD-2).

No database: requests are built with RequestFactory and the proxy count is set with the `settings` fixture.
"""

import logging
import os
import subprocess
import sys

import pytest
from django.conf import settings as django_settings
from django.core.exceptions import ImproperlyConfigured
from django.test import RequestFactory

from apps.audit.service import client_address
from config.settings.base import parse_trusted_proxy_count

PROXY = "10.0.0.5"  # REMOTE_ADDR: the nearest proxy, as the application sees it


def _request(forwarded_for: str | None = None, remote_addr: str | None = PROXY):
    extra = {} if forwarded_for is None else {"HTTP_X_FORWARDED_FOR": forwarded_for}
    request = RequestFactory().get("/", **extra)
    if remote_addr is None:
        request.META.pop("REMOTE_ADDR", None)
    else:
        request.META["REMOTE_ADDR"] = remote_addr
    return request


def test_with_no_proxy_the_forwarding_header_is_ignored(settings):
    settings.TRUSTED_PROXY_COUNT = 0
    assert client_address(_request("203.0.113.9")) == PROXY
    assert client_address(_request("203.0.113.9, 198.51.100.1")) == PROXY


def test_one_trusted_proxy_takes_the_last_entry(settings):
    settings.TRUSTED_PROXY_COUNT = 1
    assert client_address(_request("203.0.113.9")) == "203.0.113.9"
    assert client_address(_request("198.51.100.1, 203.0.113.9")) == "203.0.113.9"


def test_two_trusted_proxies_take_the_second_from_the_right(settings):
    settings.TRUSTED_PROXY_COUNT = 2
    assert client_address(_request("198.51.100.1, 203.0.113.9, 192.0.2.7")) == "203.0.113.9"
    assert client_address(_request("203.0.113.9, 192.0.2.7")) == "203.0.113.9"


def test_extra_leftmost_entries_supplied_by_the_client_are_ignored(settings):
    settings.TRUSTED_PROXY_COUNT = 1
    spoofed = "6.6.6.6, 7.7.7.7, 203.0.113.9"
    assert client_address(_request(spoofed)) == "203.0.113.9"
    settings.TRUSTED_PROXY_COUNT = 2
    assert client_address(_request("6.6.6.6, 203.0.113.9, 192.0.2.7")) == "203.0.113.9"


def test_a_missing_or_short_header_falls_back_to_the_remote_address(settings):
    settings.TRUSTED_PROXY_COUNT = 1
    assert client_address(_request(None)) == PROXY
    assert client_address(_request("")) == PROXY
    settings.TRUSTED_PROXY_COUNT = 3
    assert client_address(_request("203.0.113.9, 198.51.100.1")) == PROXY


@pytest.mark.parametrize(
    "entry",
    ["unknown", "", "999.1.1.1", "203.0.113.9:abc", "203.0.113.9:", "[2001:db8::1", "[2001:db8::1]x", "a, b"],
)
def test_an_entry_that_is_not_an_ip_address_falls_back_to_the_remote_address(settings, entry):
    settings.TRUSTED_PROXY_COUNT = 1
    assert client_address(_request(f"203.0.113.9, {entry}")) == PROXY


def test_a_blank_entry_still_counts_as_a_position(settings):
    settings.TRUSTED_PROXY_COUNT = 2
    # Dropping the blank would shift 6.6.6.6 into the trusted position; it must be refused instead.
    assert client_address(_request("6.6.6.6, , 192.0.2.7")) == PROXY


def test_ipv6_entries_are_accepted_and_normalised(settings):
    settings.TRUSTED_PROXY_COUNT = 1
    assert client_address(_request("2001:db8::1")) == "2001:db8::1"
    assert client_address(_request("2001:0db8:0:0:0:0:0:2")) == "2001:db8::2"
    assert client_address(_request("[2001:db8::3]:443")) == "2001:db8::3"
    assert client_address(_request("[2001:db8::4]")) == "2001:db8::4"


def test_an_ipv4_port_is_removed_only_when_unambiguous(settings):
    settings.TRUSTED_PROXY_COUNT = 1
    assert client_address(_request("203.0.113.9:52044")) == "203.0.113.9"


def test_no_address_at_all_is_none(settings):
    settings.TRUSTED_PROXY_COUNT = 0
    assert client_address(_request(remote_addr=None)) is None
    settings.TRUSTED_PROXY_COUNT = 1
    assert client_address(_request(remote_addr=None)) is None
    assert client_address(_request("not-an-ip", remote_addr=None)) is None


# --- The setting -------------------------------------------------------------------------------------------


@pytest.mark.parametrize("raw", ["-1", "1.5", "abc", "", "  ", "1e2", "+1", "１", "²"])
def test_a_proxy_count_that_is_not_a_non_negative_integer_is_refused(raw):
    with pytest.raises(ImproperlyConfigured, match="TF_TRUSTED_PROXY_COUNT"):
        parse_trusted_proxy_count(raw)


def test_a_valid_proxy_count_is_parsed():
    assert parse_trusted_proxy_count("0") == 0
    assert parse_trusted_proxy_count(" 2 ") == 2


def _prod_import(env_changes: dict[str, str | None]) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["DJANGO_SETTINGS_MODULE"] = "config.settings.prod"
    for name, value in env_changes.items():
        if value is None:
            env.pop(name, None)
        else:
            env[name] = value
    return subprocess.run(
        [
            sys.executable,
            "-c",
            "import django; django.setup(); from django.conf import settings; "
            "print('COUNT=' + str(settings.TRUSTED_PROXY_COUNT))",
        ],
        cwd=django_settings.BASE_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def test_production_settings_refuse_to_start_without_a_stated_proxy_count():
    result = _prod_import({"TF_TRUSTED_PROXY_COUNT": None})
    assert result.returncode != 0
    assert "TF_TRUSTED_PROXY_COUNT" in result.stderr


def test_production_settings_refuse_an_invalid_proxy_count():
    result = _prod_import({"TF_TRUSTED_PROXY_COUNT": "-1"})
    assert result.returncode != 0
    assert "TF_TRUSTED_PROXY_COUNT" in result.stderr


def test_production_settings_accept_zero_as_no_proxy_and_a_positive_count():
    zero = _prod_import({"TF_TRUSTED_PROXY_COUNT": "0"})
    assert zero.returncode == 0, zero.stderr
    assert "COUNT=0" in zero.stdout
    two = _prod_import({"TF_TRUSTED_PROXY_COUNT": "2"})
    assert two.returncode == 0, two.stderr
    assert "COUNT=2" in two.stdout


# --- Hardening (SR-7): zone ids, IPv4-mapped IPv6, warnings that never quote the header ---


@pytest.mark.parametrize("entry", ["fe80::1%eth0", "[fe80::1%eth0]:443", "[fe80::1%25eth0]", "fe80::1%1"])
def test_an_ipv6_zone_id_is_refused_and_falls_back_to_the_remote_address(settings, entry):
    settings.TRUSTED_PROXY_COUNT = 1
    assert client_address(_request(entry)) == PROXY


def test_a_zone_id_on_the_remote_address_is_dropped(settings):
    settings.TRUSTED_PROXY_COUNT = 0
    assert client_address(_request(remote_addr="fe80::1%eth0")) == "fe80::1"
    settings.TRUSTED_PROXY_COUNT = 1
    assert client_address(_request("not-an-ip", remote_addr="fe80::1%eth0")) == "fe80::1"


def test_an_ipv4_mapped_ipv6_entry_is_the_same_address_as_the_ipv4_one(settings):
    settings.TRUSTED_PROXY_COUNT = 1
    assert client_address(_request("::ffff:203.0.113.9")) == "203.0.113.9"
    assert client_address(_request("[::ffff:203.0.113.9]:8080")) == "203.0.113.9"
    assert client_address(_request("::ffff:cb00:7109")) == "203.0.113.9"
    assert client_address(_request("203.0.113.9")) == client_address(_request("::ffff:203.0.113.9"))


_MARKER = "evil-marker-9f3a"


@pytest.mark.parametrize(
    ("count", "header", "fragment"),
    [
        (1, None, "missing or empty"),
        (1, "", "missing or empty"),
        (3, f"{_MARKER}, 203.0.113.9", "fewer entries"),
        (2, f"{_MARKER}, , 192.0.2.7", "blank entry"),
        (1, f"203.0.113.9, {_MARKER}", "unparsable"),
        (1, f"203.0.113.9, fe80::1%{_MARKER}", "unparsable"),
    ],
)
def test_a_fallback_logs_one_warning_that_never_quotes_the_header(settings, caplog, count, header, fragment):
    settings.TRUSTED_PROXY_COUNT = count
    with caplog.at_level(logging.WARNING, logger="apps.audit.service"):
        assert client_address(_request(header)) == PROXY
    records = [r for r in caplog.records if r.name == "apps.audit.service"]
    assert len(records) == 1
    assert records[0].levelno == logging.WARNING
    message = records[0].getMessage()
    assert fragment in message
    assert f"TRUSTED_PROXY_COUNT={count}" in message
    assert _MARKER not in message
    assert _MARKER not in caplog.text
    assert "203.0.113.9" not in caplog.text  # no part of the header, valid entries included


def test_no_warning_when_the_address_is_taken_or_no_proxy_is_configured(settings, caplog):
    with caplog.at_level(logging.WARNING, logger="apps.audit.service"):
        settings.TRUSTED_PROXY_COUNT = 0
        client_address(_request(_MARKER))
        settings.TRUSTED_PROXY_COUNT = 1
        assert client_address(_request("203.0.113.9")) == "203.0.113.9"
    assert not [r for r in caplog.records if r.name == "apps.audit.service"]


# --- The limiter and the audit use the same address (TQ-5) ---


@pytest.mark.django_db
def test_the_login_limiter_and_the_audit_use_the_right_most_forwarded_address(settings, monkeypatch):
    from django.core.cache import cache

    from apps.accounts import throttles
    from apps.audit.actions import AuditAction
    from apps.audit.models import AuditLog
    from tests.accounts.auth_api import Api, account, refused

    settings.TRUSTED_PROXY_COUNT = 1
    monkeypatch.setattr(throttles, "_now", lambda: 1_700_000_000.0)  # one fixed limiter window
    real, spoofed_a, spoofed_b = "203.0.113.77", "6.6.6.6", "7.7.7.7"

    def address_count(address: str):
        limiter = throttles.AttemptLimiter(throttles.LOGIN_FAILURES_PER_ADDRESS)
        return cache.get(limiter._window(address)[0], 0)

    person = account()
    api = Api()
    refused(
        api.login(person.email, "wrong password", HTTP_X_FORWARDED_FOR=f"{spoofed_a}, {real}"),
        401,
        "INVALID_CREDENTIALS",
    )
    refused(
        api.login(person.email, "wrong password", HTTP_X_FORWARDED_FOR=f"{spoofed_b}, {real}"),
        401,
        "INVALID_CREDENTIALS",
    )

    assert address_count(real) == 2  # both failures counted against the right-most address
    assert address_count(spoofed_a) == 0
    assert address_count(spoofed_b) == 0
    sources = set(
        AuditLog.objects.filter(action=AuditAction.LOGIN_FAILED, target_id=str(person.pk)).values_list(
            "source_address", flat=True
        )
    )
    assert sources == {real}
