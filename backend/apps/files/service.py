"""The one upload path for stored files (IC-10, TB-11). `store` writes the bytes to private storage under a
system-generated name while hashing them, then inserts the `StoredFile` row in the caller's transaction. The
caller removes the bytes with `discard` if its transaction does not commit."""

from __future__ import annotations

import hashlib
import os
import re
import secrets
import uuid
from typing import IO

from django.db import IntegrityError, transaction

from apps.accounts.integrity import constraint_name
from apps.accounts.models import Account

from .models import FilePurpose, StoredFile
from .storage import private_storage

ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
REF_PREFIX = "SF-"
REF_PATTERN = re.compile(r"^SF-[0-9A-HJKMNP-TV-Z]{8}\Z")
EXTENSIONS = {"xlsx": "xlsx", "json": "json", "jpg": "jpg", "png": "png", "pdf": "pdf"}
GENERATED_NAME = re.compile(
    r"(SQ_RESULT|SQ_EVIDENCE|MYSTERY_PHOTO|CHALLENGE_EVIDENCE)/[0-9a-f]{32}\.(xlsx|json|jpg|png|pdf)\Z"
)
CHUNK = 64 * 1024
MAX_REF_DRAWS = 3


class FileIntegrityError(Exception):
    """The stored bytes no longer match their recorded hash or size (never raised for a missing row)."""


def _new_ref() -> str:
    bits = secrets.randbits(40)
    return REF_PREFIX + "".join(ALPHABET[(bits >> (5 * i)) & 31] for i in range(8))


def is_generated_name(name: object) -> bool:
    return isinstance(name, str) and GENERATED_NAME.fullmatch(name) is not None


def store(purpose: str, stream: IO[bytes], *, detected_type: str, owner: Account) -> StoredFile:
    """Write `stream` (from its start) to private storage and insert the row. Needs an open transaction. The
    type was decided by the caller from the file's own signature (never from a name or a content type)."""
    if purpose not in FilePurpose.values:
        raise ValueError("Unknown file purpose.")
    extension = EXTENSIONS[detected_type]
    storage = private_storage()
    name = f"{purpose}/{uuid.uuid4().hex}.{extension}"
    digest = hashlib.sha256()
    size = 0
    stream.seek(0)
    path = storage.path(name)
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as out:
            while chunk := stream.read(CHUNK):
                digest.update(chunk)
                size += len(chunk)
                out.write(chunk)
        for _ in range(MAX_REF_DRAWS):
            try:
                with transaction.atomic():
                    return StoredFile.objects.create(
                        ref=_new_ref(),
                        purpose=purpose,
                        storage_name=name,
                        detected_type=detected_type,
                        size_bytes=size,
                        sha256=digest.hexdigest(),
                        owner_account=owner,
                    )
            except IntegrityError as exc:
                if constraint_name(exc) != "files_storedfile_ref_key":
                    raise
        raise RuntimeError("A file reference could not be drawn.")  # pragma: no cover
    except BaseException:
        discard(name)
        raise


def discard(storage_name: str) -> None:
    """Remove bytes that no row will own (a rolled-back or replayed upload). Only a generated name."""
    if not is_generated_name(storage_name):
        return
    try:
        os.remove(private_storage().path(storage_name))
    except OSError:
        pass


def read_verified(stored: StoredFile) -> bytes:
    """The bytes, after checking size and SHA-256 against the record (never served on a mismatch)."""
    if not is_generated_name(stored.storage_name):
        raise FileIntegrityError("not a generated name")
    with private_storage().open(stored.storage_name, "rb") as handle:
        data = handle.read(stored.size_bytes + 1)
    if len(data) != stored.size_bytes or hashlib.sha256(data).hexdigest() != stored.sha256:
        raise FileIntegrityError("the stored bytes do not match the record")
    return data


def hash_stored(stored: StoredFile) -> tuple[int, str]:
    """(size, sha256) of the stored bytes, streamed (for `sidequest_verify`)."""
    digest = hashlib.sha256()
    size = 0
    with private_storage().open(stored.storage_name, "rb") as handle:
        while chunk := handle.read(CHUNK):
            digest.update(chunk)
            size += len(chunk)
    return size, digest.hexdigest()
