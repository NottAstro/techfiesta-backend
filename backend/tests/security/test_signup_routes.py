"""FR-TEAM-2: signup begins by asking whether the applicant is an NMIMS student (infrastructure scope).
The question itself is the client's (Team A's form); the server's part is that the two applicant kinds
have two separate public routes with different field sets, so the answer selects the route. The registry
is read from the resolver, so a third or merged signup route fails here until it is added deliberately.
"""

from __future__ import annotations

import pytest
from django.urls import resolve

from apps.accounts import views
from apps.accounts.serializers import ExternalSignupSerializer, NmimsSignupSerializer
from tests.security.routes import walk

URLCONF = "config.urls"


def _signup_routes() -> dict[str, object]:
    found = {}
    for route in walk(URLCONF):
        name = resolve(route.url, urlconf=URLCONF).view_name
        if "signup" in route.url:
            found[name] = route
    return found


@pytest.mark.srs("FR-TEAM-2", scope="infrastructure")
def test_the_registry_has_exactly_two_signup_routes_one_per_applicant_kind():
    routes = _signup_routes()
    assert set(routes) == {"auth-signup-nmims", "auth-signup-external"}
    assert routes["auth-signup-nmims"].url == "/api/auth/signup/nmims"
    assert routes["auth-signup-external"].url == "/api/auth/signup/external"
    assert routes["auth-signup-nmims"].drf_view is views.SignupNmimsView
    assert routes["auth-signup-external"].drf_view is views.SignupExternalView
    assert routes["auth-signup-nmims"].drf_view is not routes["auth-signup-external"].drf_view
    for route in routes.values():  # each accepts POST only
        assert [m for m in ("get", "post", "put", "patch", "delete") if hasattr(route.drf_view, m)] == [
            "post"
        ]


@pytest.mark.srs("FR-TEAM-2", scope="infrastructure")
def test_the_two_signup_routes_carry_distinct_field_sets():
    nmims = set(NmimsSignupSerializer().fields)
    external = set(ExternalSignupSerializer().fields)
    assert {"sap", "campus"} <= nmims and not {"sap", "campus"} & external  # NMIMS-only identity fields
    assert {"institution", "city", "id_document"} <= external and not {
        "institution",
        "city",
        "id_document",
    } & nmims
    assert nmims != external
    assert {"name", "email", "phone", "year", "program", "password"} <= nmims & external  # the shared core


@pytest.mark.srs("FR-TEAM-2", scope="infrastructure")
def test_the_external_route_takes_an_upload_and_the_nmims_route_does_not():
    assert [p.__name__ for p in views.SignupExternalView.parser_classes] == ["MultiPartParser"]
    assert "MultiPartParser" not in [
        p.__name__ for p in views.SignupNmimsView.parser_classes if hasattr(p, "__name__")
    ]
