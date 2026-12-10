# ruff: noqa: S101  (test assertions)
"""4.1 social links share `clean_https_url` with 4.2a's sponsor websites (review M-3): the scheme and host are
stored lower-cased. A pre-existing defect, recorded in the 4.2a slice record: 4.1 stored them as typed (no
database CHECK on a JSON value, so no 500 there, only an inconsistent stored form)."""

from __future__ import annotations

import pytest

from apps.festival.models import PlatformSettings
from tests.festival.fest_helpers import admin_client, configured

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


@pytest.mark.srs("FR-CFG-12", scope="infrastructure")
def test_a_social_link_is_stored_with_a_lower_case_scheme_and_host_and_keeps_its_path_case():
    """Mutation caught: store the URL as typed (the public `socials` list would carry
    `HTTPS://EXAMPLE.TEST`)."""
    client = admin_client()
    body = configured(
        client,
        {"social_links": [{"label": "Instagram", "url": "HTTPS://Example.TEST/TechFiesta?Ref=1#Top"}]},
    )
    assert body["config"]["social_links"] == [
        {"label": "Instagram", "url": "https://example.test/TechFiesta?Ref=1#Top"}
    ]
    assert (
        PlatformSettings.objects.get().social_links[0]["url"] == "https://example.test/TechFiesta?Ref=1#Top"
    )
