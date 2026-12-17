"""Constants of the personal-data export and purge (4.15b).

The five "purge begun" state literals are a DATABASE CONTRACT: `reconciliation_purge_begun()`
(reconciliation.0001) reads `privacy_purgerun.state` by these
names. `CANCELLED` and `EXPORTED` stay outside it.
"""

from __future__ import annotations

from django.db import models


class RunState(models.TextChoices):
    EXPORTED = "EXPORTED"
    COOLING_OFF = "COOLING_OFF"
    PURGING = "PURGING"
    HALTED = "HALTED"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"
    CLOSED_INCOMPLETE = "CLOSED_INCOMPLETE"


ACTIVE_STATES = (RunState.EXPORTED, RunState.COOLING_OFF, RunState.PURGING, RunState.HALTED)


class Phase(models.TextChoices):
    ACCOUNTS = "ACCOUNTS"
    FINALISE = "FINALISE"


class HaltCause(models.TextChoices):
    ADMIN = "ADMIN"
    GATE = "GATE"
    BLOCKERS = "BLOCKERS"
    RETENTION_CHANGED = "RETENTION_CHANGED"
    STARTER_INACTIVE = "STARTER_INACTIVE"
    INCOMPLETE_SCOPE = "INCOMPLETE_SCOPE"
    NO_EXPORT = "NO_EXPORT"  # the export is deleted, expired or altered
    BATCH_ERRORS = "BATCH_ERRORS"  # MAX_BATCH_ERRORS batches failed in a row


class AttestationKind(models.TextChoices):
    SD92_NO_INSTITUTIONAL_HOLD = "SD92_NO_INSTITUTIONAL_HOLD"  # G-8 (PG-27)
    INSTITUTIONAL_PURGE_APPROVAL = "INSTITUTIONAL_PURGE_APPROVAL"  # G-11 (C-12)
    REVOCATION = "REVOCATION"  # withdraws the kind named in `revokes`


STATEMENT_KINDS = (
    AttestationKind.SD92_NO_INSTITUTIONAL_HOLD,
    AttestationKind.INSTITUTIONAL_PURGE_APPROVAL,
)


COOLING_OFF_HOURS = 24  # ED-C21 default, a code constant (PG-23)
EXPORT_LIFETIME_DAYS = 30  # ED-C1, a code constant (PG-9)
ORPHAN_MIN_AGE_HOURS = 24  # PG-7
BATCH_SIZE = 50  # PG-13
MAX_PASSES = 5  # PG-13
STALL_MINUTES = 10  # PG-15
MAX_BATCH_ERRORS = 5  # consecutive failed batches before the run halts
IDEMPOTENCY_EXPIRY_HOURS = 24  # FINALISE removes non-participant replay rows older than this
RUN_REF_PATTERN = r"^PG-[0-9A-HJKMNP-TV-Z]{8}$"
EXPORT_DIR = "privacy-exports"
