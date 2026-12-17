"""The official college email domain (owner decision of 17 December 2026; addendum 4.13c D1, D2)."""

from __future__ import annotations

from django.conf import settings


def is_college_email(email: str) -> bool:
    """Exact domain, case-insensitive: subdomains and look-alikes are not the college's."""
    local, _, domain = str(email).rpartition("@")
    return bool(local) and "@" not in local and domain.lower() == settings.NMIMS_EMAIL_DOMAIN.lower()


def college_email_required() -> str:
    return f"Use a college email address ending in @{settings.NMIMS_EMAIL_DOMAIN}."
