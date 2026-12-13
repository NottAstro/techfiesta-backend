"""Private file storage for stored files: under `PRIVATE_MEDIA_ROOT`, outside any web root, no URL, owner-only
permissions (`0600` files, `0700` directories). Reuses the accounts `PrivateStorage` pattern (FR-SEC-1)."""

from __future__ import annotations

from django.conf import settings

from apps.accounts.storage import PrivateStorage


def private_storage() -> PrivateStorage:
    return PrivateStorage(
        location=settings.PRIVATE_MEDIA_ROOT, file_permissions_mode=0o600, directory_permissions_mode=0o700
    )
