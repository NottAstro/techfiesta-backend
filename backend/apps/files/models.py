"""`StoredFile` (TB-11; slice 4.8b plan B.2, SB-1): the record of one file kept in private storage.

Append-only except `deleted_at`, which a purge (4.15b) sets once; a trigger in `migrations/0001_initial.py`
refuses every other change and every delete or truncate, for every role. The bytes live outside any web root
under a system-generated name (`<purpose>/<uuid4 hex>.<ext>`); the client's file name is never stored here.
`(id, sha256)` is unique so that a result file can carry a composite foreign key proving its copy of the hash
is the real one.
"""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.db.models.functions import Now

ACCOUNT = settings.AUTH_USER_MODEL


class FilePurpose(models.TextChoices):
    """Extended by later slices (IC-10): `MYSTERY_PHOTO` (4.8e), `CHALLENGE_EVIDENCE` (4.9)."""

    SQ_RESULT = "SQ_RESULT", "SideQuest result file"
    SQ_EVIDENCE = "SQ_EVIDENCE", "SideQuest evidence"
    MYSTERY_PHOTO = "MYSTERY_PHOTO", "Mystery Quest photo"
    CHALLENGE_EVIDENCE = "CHALLENGE_EVIDENCE", "Challenge evidence"


class StoredFile(models.Model):
    ref = models.CharField(max_length=11)  # SF-XXXXXXXX
    purpose = models.CharField(max_length=24, choices=FilePurpose.choices)
    storage_name = models.CharField(max_length=120)
    detected_type = models.CharField(max_length=16)  # decided by the file's own signature
    size_bytes = models.BigIntegerField()
    sha256 = models.CharField(max_length=64)
    owner_account = models.ForeignKey(ACCOUNT, on_delete=models.PROTECT, related_name="+", db_index=False)
    created_at = models.DateTimeField(db_default=Now())
    deleted_at = models.DateTimeField(null=True, blank=True)  # a purge only (4.15b); set once

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["ref"], name="files_storedfile_ref_key"),
            models.UniqueConstraint(fields=["storage_name"], name="files_storedfile_name_key"),
            models.UniqueConstraint(fields=["id", "sha256"], name="files_storedfile_id_sha_key"),
            models.CheckConstraint(condition=Q(size_bytes__gt=0), name="files_storedfile_size"),
            models.CheckConstraint(condition=Q(sha256__regex=r"^[0-9a-f]{64}$"), name="files_storedfile_sha"),
            models.CheckConstraint(
                condition=Q(purpose__in=FilePurpose.values), name="files_storedfile_purpose"
            ),
        ]
        indexes = [models.Index(fields=["owner_account"], name="files_storedfile_owner_idx")]

    def __str__(self) -> str:
        return self.ref
