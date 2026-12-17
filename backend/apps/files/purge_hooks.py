"""Strict deletion of stored files for the purge (plan refresh D-6, D-7). Unlike `service.discard`, which
swallows every `OSError`, this reports "already absent" and raises on any other error, so a row never says
"deleted" while its bytes remain without the caller knowing.

Order (4.15a RT-8): `mark_deleted` (database), then `SET CONSTRAINTS ALL IMMEDIATE`, then `delete_bytes`, then
commit."""

from __future__ import annotations

import os
from datetime import datetime

from django.db import connection

from .models import FilePurpose, StoredFile
from .service import is_generated_name
from .storage import private_storage


class FileStorageMissing(OSError):
    """The private directory is not visible here: a missing directory is never read as "already deleted"."""


def _require_root(purpose: str) -> None:
    if not os.path.isdir(private_storage().path(purpose)):
        raise FileStorageMissing("A private file directory is not visible to this process.")


def mark_deleted(files: list[StoredFile], *, now: datetime) -> None:
    """Set `deleted_at` once on rows the caller has locked. Refuses, before any write, a name the system did
    not generate."""
    if not connection.in_atomic_block:
        raise RuntimeError("Stored files are deleted inside the caller's transaction.")
    if any(not is_generated_name(sf.storage_name) for sf in files):
        raise ValueError("A stored file name is not a generated name.")
    StoredFile.objects.filter(pk__in=[sf.pk for sf in files], deleted_at__isnull=True).update(deleted_at=now)


def delete_bytes(storage_name: str) -> bool:
    """False only when the file is already missing; every other storage error is raised."""
    if not is_generated_name(storage_name):
        raise ValueError("Not a generated stored-file name.")
    _require_root(storage_name.split("/", 1)[0])
    try:
        os.remove(private_storage().path(storage_name))
    except FileNotFoundError:
        return False
    return True


def bytes_exist(storage_name: str) -> bool:
    return is_generated_name(storage_name) and os.path.isfile(private_storage().path(storage_name))


def deleted_but_present() -> list[str]:
    """D-7 sweep: names of rows marked deleted whose bytes remain."""
    names = StoredFile.objects.filter(deleted_at__isnull=False).values_list("storage_name", flat=True)
    return [name for name in names.iterator() if bytes_exist(name)]


def orphan_names(*, older_than: datetime) -> list[str]:
    """Generated files with no `StoredFile` row at all (a crashed upload), older than `older_than`."""
    found: list[str] = []
    for purpose in FilePurpose.values:
        root = private_storage().path(purpose)
        if not os.path.isdir(root):
            continue
        with os.scandir(root) as entries:
            for entry in entries:
                name = f"{purpose}/{entry.name}"
                if (
                    entry.is_file(follow_symlinks=False)
                    and is_generated_name(name)
                    and entry.stat().st_mtime < older_than.timestamp()
                ):
                    found.append(name)
    known = set(StoredFile.objects.filter(storage_name__in=found).values_list("storage_name", flat=True))
    return sorted(set(found) - known)
