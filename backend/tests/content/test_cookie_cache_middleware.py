# ruff: noqa: S101  (test assertions)
"""`PrivateCookieResponseMiddleware` (4.2a review M-2, K-8): a response that sets a cookie is never publicly
cacheable. Unit tests with synthetic responses; the end-to-end cases (a malformed `csrftoken`, an idle-session
flush) are in `test_public_content_caching.py`."""

from __future__ import annotations

import pytest
from django.conf import settings
from django.http import HttpResponse
from django.test import RequestFactory

from apps.core.middleware import PrivateCookieResponseMiddleware


def run(*, cache_control: str | None, cookie: bool, delete: bool = False) -> HttpResponse:
    def view(request):
        response = HttpResponse("x")
        if cache_control is not None:
            response["Cache-Control"] = cache_control
        if cookie:
            response.set_cookie("probe", "value")
        if delete:
            response.delete_cookie("old")
        return response

    return PrivateCookieResponseMiddleware(view)(RequestFactory().get("/"))


@pytest.mark.srs("FR-API-10", scope="infrastructure")
@pytest.mark.parametrize(
    "policy", [None, "no-cache", "public, max-age=3600", "max-age=60", "public", "s-maxage=10, public"]
)
@pytest.mark.parametrize("how", ["set", "delete"])
def test_a_cookie_on_a_response_that_is_not_private_or_no_store_makes_it_private_no_store(policy, how):
    """Mutation caught: leave the policy alone (a shared cache could store the `Set-Cookie`), or ignore a
    cookie deletion (an idle-session flush)."""
    response = run(cache_control=policy, cookie=how == "set", delete=how == "delete")
    assert response["Cache-Control"] == "private, no-store"


@pytest.mark.parametrize(
    "policy", ["private", "no-store", "private, no-cache", "no-store, max-age=0", "PRIVATE, max-age=5"]
)
def test_a_response_that_is_already_private_or_no_store_is_left_alone(policy):
    assert run(cache_control=policy, cookie=True)["Cache-Control"] == policy


@pytest.mark.parametrize("policy", [None, "no-cache", "public, max-age=3600"])
def test_a_response_without_a_cookie_is_never_touched(policy):
    """Mutation caught: rewriting every response (public images would no longer be cacheable)."""
    response = run(cache_control=policy, cookie=False)
    assert response.get("Cache-Control") == policy


def test_it_sits_above_the_session_middleware_so_it_sees_the_final_response():
    order = settings.MIDDLEWARE
    ours = order.index("apps.core.middleware.PrivateCookieResponseMiddleware")
    assert ours < order.index("django.contrib.sessions.middleware.SessionMiddleware")
    assert ours < order.index("django.middleware.csrf.CsrfViewMiddleware")
