"""X-Forwarded-Proto is trusted only behind a stated proxy (SD-96; NFR-SEC-5, AT-SEC-01).

No database: the subprocess imports the production settings; the request tests are refused or answered by the
rejection middleware before any database-backed middleware runs.
"""

import json
import os
import subprocess
import sys

import pytest
from django.conf import settings as django_settings
from django.test import Client, RequestFactory, override_settings

from apps.core.middleware import RejectInsecureRequestMiddleware
from config.settings.base import secure_proxy_ssl_header

HEADER = ("HTTP_X_FORWARDED_PROTO", "https")


def test_the_proxy_header_is_trusted_only_for_a_positive_proxy_count():
    assert secure_proxy_ssl_header(0) is None
    assert secure_proxy_ssl_header(1) == HEADER
    assert secure_proxy_ssl_header(2) == HEADER


def _prod_header(count: str) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["DJANGO_SETTINGS_MODULE"] = "config.settings.prod"
    env["TF_TRUSTED_PROXY_COUNT"] = count
    code = (
        "import django; django.setup(); from django.conf import settings; "
        "from django.test import RequestFactory; "
        "print('HEADER=' + repr(settings.SECURE_PROXY_SSL_HEADER)); "
        "print('SECURE=' + str(RequestFactory().get('/', HTTP_X_FORWARDED_PROTO='https').is_secure()))"
    )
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
    ("count", "header", "secure"),
    [("0", "None", "False"), ("1", repr(HEADER), "True"), ("2", repr(HEADER), "True")],
)
def test_production_settings_honour_forwarded_proto_only_with_a_proxy(count, header, secure):
    result = _prod_header(count)
    assert result.returncode == 0, result.stderr
    assert f"HEADER={header}" in result.stdout
    assert f"SECURE={secure}" in result.stdout


@pytest.mark.srs("NFR-SEC-5", "AT-SEC-01", scope="infrastructure")
def test_spoofed_forwarded_proto_over_plain_http_is_rejected_without_a_proxy():
    middleware = ["apps.core.middleware.RejectInsecureRequestMiddleware", *django_settings.MIDDLEWARE]
    with override_settings(MIDDLEWARE=middleware, SECURE_PROXY_SSL_HEADER=secure_proxy_ssl_header(0)):
        response = Client().post("/api/anything", {"password": "x"}, headers={"X-Forwarded-Proto": "https"})
    assert response.status_code == 403
    body = json.loads(response.content)
    assert body["ok"] is False
    assert body["code"] == "FORBIDDEN"
    assert "Location" not in response


def test_forwarded_proto_is_honoured_with_one_trusted_proxy():
    sentinel = object()
    middleware = RejectInsecureRequestMiddleware(lambda request: sentinel)
    request = RequestFactory().get("/api/health", HTTP_X_FORWARDED_PROTO="https")
    with override_settings(SECURE_PROXY_SSL_HEADER=secure_proxy_ssl_header(1)):
        assert middleware(request) is sentinel
    with override_settings(SECURE_PROXY_SSL_HEADER=secure_proxy_ssl_header(0)):
        assert middleware(request).status_code == 403
