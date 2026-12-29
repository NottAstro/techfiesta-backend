"""Writes from a site on another host need its origin listed (NFR-SEC-7, OD-04).

No database: the subprocess imports the production settings, and the request tests use a stub view.
"""

import os
import subprocess
import sys

import pytest
from django.conf import settings as django_settings
from django.core.exceptions import ImproperlyConfigured
from django.http import HttpResponse
from django.middleware.csrf import CsrfViewMiddleware
from django.test import RequestFactory, override_settings

from config.settings.base import parse_csrf_trusted_origins

SITE = "https://www.site.example"
TOKEN = "a" * 32


def _prod_origins(value: str | None) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["DJANGO_SETTINGS_MODULE"] = "config.settings.prod"
    env["TF_TRUSTED_PROXY_COUNT"] = "1"
    env.pop("TF_CSRF_TRUSTED_ORIGINS", None)
    if value is not None:
        env["TF_CSRF_TRUSTED_ORIGINS"] = value
    code = "from django.conf import settings; print('ORIGINS=' + repr(settings.CSRF_TRUSTED_ORIGINS))"
    return subprocess.run(
        [sys.executable, "-c", code],
        cwd=django_settings.BASE_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, []),
        ("", []),
        (f"{SITE}, https://preview.site.example:8443", [SITE, "https://preview.site.example:8443"]),
    ],
)
def test_production_reads_the_trusted_origins(value, expected):
    result = _prod_origins(value)
    assert result.returncode == 0, result.stderr
    assert f"ORIGINS={expected!r}" in result.stdout


def test_production_refuses_to_start_with_a_wildcard():
    result = _prod_origins("https://*.vercel.app")
    assert result.returncode != 0
    assert "TF_CSRF_TRUSTED_ORIGINS" in result.stderr


@pytest.mark.parametrize(
    "origin",
    [
        "www.site.example",
        "http://www.site.example",
        "https://",
        "https://*.site.example",
        "https://www.site.example/",
        "https://www.site.example/path",
        "https://www.site.example?x=1",
        "https://user@www.site.example",
        "https://www.site.example:port",
    ],
)
def test_anything_but_an_exact_https_origin_is_refused(origin):
    with pytest.raises(ImproperlyConfigured):
        parse_csrf_trusted_origins([origin])


def _write_from(origin: str, trusted: list[str]):
    request = RequestFactory().post(
        "/api/auth/login",
        secure=True,
        headers={"Origin": origin, "X-CSRFToken": TOKEN},
    )
    request.COOKIES[django_settings.CSRF_COOKIE_NAME] = TOKEN
    with override_settings(CSRF_TRUSTED_ORIGINS=trusted):
        middleware = CsrfViewMiddleware(lambda _request: HttpResponse())
        middleware.process_request(request)
        return middleware.process_view(request, lambda _request: HttpResponse(), (), {})


def test_only_a_listed_site_origin_may_send_writes():
    assert _write_from(SITE, []).status_code == 403
    assert _write_from(SITE, [SITE]) is None
    assert _write_from("https://evil.example", [SITE]).status_code == 403
