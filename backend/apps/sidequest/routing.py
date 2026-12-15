"""Where a matched result row sends its attempt (slice 4.8b; plan B.3 table; ED-15, ED-16; FR-SQ-36 to 38,
51c; SQB-7). One pure function, `decide`, so a reversal of ED-15 to ED-17 is a contained change.

Nothing here is ever `APPROVED`: an import yields `SUBMITTED` (clean, awaiting a reviewer), `UNDER_REVIEW`
with the failed checks as reasons (FR-SQ-37: the first is the headline), or `REJECTED` for a clean row below a
configured tier threshold (FR-SQ-51c, which still counts against the daily limit). A terminal mismatch never
auto-rejects or auto-approves (FR-SQ-38). A `FLAGGED` attempt keeps its state: the flag governs.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal

from .models import Attempt, AttemptState, DifficultyTier, LabSession, RowOutcome
from .parsing import ParsedRow

# The review reasons, in FR-SQ-36 order.
IDENTITY_MISMATCH = "IDENTITY_MISMATCH"
SESSION_MISMATCH = "SESSION_MISMATCH"
DATE_MISMATCH = "DATE_MISMATCH"
ATTEMPT_NUMBER_MISMATCH = "ATTEMPT_NUMBER_MISMATCH"
TIER_MISMATCH = "TIER_MISMATCH"
LIMIT_EXCEEDED = "LIMIT_EXCEEDED"
TERMINAL_MISMATCH = "TERMINAL_MISMATCH"
LATE_UPLOAD = "LATE_UPLOAD"
RETROSPECTIVE = "RETROSPECTIVE"
MANUAL_BIND = "MANUAL_BIND"
THRESHOLD_NOT_MET = "THRESHOLD_NOT_MET"
THRESHOLD_UNCHECKABLE = "THRESHOLD_UNCHECKABLE"
FLAGGED_ATTEMPT = "FLAGGED_ATTEMPT"

MESSAGES = {
    IDENTITY_MISMATCH: "The identifiers in the file do not name the participant of this attempt.",
    SESSION_MISMATCH: "The event in the file is not the event of this session.",
    DATE_MISMATCH: "The festival day in the file is not the day of this session.",
    ATTEMPT_NUMBER_MISMATCH: "The attempt number in the file is not the attempt's number.",
    TIER_MISMATCH: "The difficulty level in the file is not the attempt's recorded tier.",
    LIMIT_EXCEEDED: "The participant is over an attempt limit.",
    TERMINAL_MISMATCH: "The terminal in the file is not the terminal assigned to the attempt.",
    LATE_UPLOAD: "The result arrived after the upload window.",
    RETROSPECTIVE: "A retrospective attempt always needs a review.",
    MANUAL_BIND: "A manager bound this row by hand.",
    THRESHOLD_NOT_MET: "The result is below the tier threshold.",
    THRESHOLD_UNCHECKABLE: "A tier threshold is set but the file does not carry that value.",
    FLAGGED_ATTEMPT: "The attempt is flagged; the flag governs and the result is stored.",
}


@dataclass(frozen=True)
class Decision:
    outcome: str  # a RowOutcome
    new_state: str | None  # None: the attempt keeps its state (FLAGGED)
    reasons: list[str] = field(default_factory=list)  # headline first
    check_failed: str = ""
    message: str = ""

    @property
    def review_reason(self) -> str:
        return self.reasons[0] if self.reasons else ""


def _message(code: str) -> str:
    return MESSAGES.get(code.split(":", 1)[0], "")


def effective_completed_at(attempt: Attempt, time_taken_ms: int, *, started_at: datetime) -> datetime:
    """IC-2, SB-10: the staff-recorded finish; for an attempt imported straight from `STARTED`, the start plus
    the time taken (derived, never the upload time)."""
    return attempt.completed_at or started_at + timedelta(milliseconds=time_taken_ms)


def evaluate_thresholds(
    tier: DifficultyTier,
    *,
    accuracy: Decimal | None,
    score: Decimal | None,
    speed: Decimal | None,
) -> tuple[str | None, list[str]]:
    """Evaluate tier thresholds (`accuracy`, `score`, `speed`) once (4.8b import & 4.8c approval). Returns
    `(first_unmet_field, uncheckable_fields)`."""
    unmet: str | None = None
    uncheckable: list[str] = []
    for name, minimum, value in (
        ("accuracy", tier.min_accuracy, accuracy),
        ("score", tier.min_score, score),
        ("speed", tier.min_speed, speed),
    ):
        if minimum is None:
            continue
        if value is None:
            uncheckable.append(name)
        elif Decimal(value) < Decimal(minimum) and unmet is None:
            unmet = name
    return unmet, uncheckable


def decide(
    *,
    attempt: Attempt,
    tier: DifficultyTier,
    session: LabSession,
    event_refs: frozenset[str],
    parsed: ParsedRow,
    terminal_code: str,
    identity_ok: bool,
    limit_exceeded: bool,
    now: datetime,
    window_minutes: int,
    completed_at: datetime,
) -> Decision:
    reasons: list[str] = []
    if not identity_ok:
        reasons.append(IDENTITY_MISMATCH)
    if parsed.event_ref.upper() not in event_refs:
        reasons.append(SESSION_MISMATCH)
    if parsed.day != session.day_id or parsed.day != attempt.festival_day:
        reasons.append(DATE_MISMATCH)
    if parsed.attempt_number is not None and parsed.attempt_number != attempt.attempt_number_for_day:
        reasons.append(ATTEMPT_NUMBER_MISMATCH)
    if parsed.tier_code not in {tier.code.upper(), tier.label.upper().replace(" ", "_").replace("-", "_")}:
        reasons.append(TIER_MISMATCH)
    if limit_exceeded:
        reasons.append(LIMIT_EXCEEDED)
    if parsed.terminal_code and parsed.terminal_code.upper() != terminal_code.upper():
        reasons.append(TERMINAL_MISMATCH)
    if attempt.is_retrospective:
        reasons.append(RETROSPECTIVE)  # its finish time is paper-recorded: lateness is not judged
    elif now > completed_at + timedelta(minutes=window_minutes):
        reasons.append(LATE_UPLOAD)

    unmet, missing_thresholds = evaluate_thresholds(
        tier, accuracy=parsed.accuracy, score=parsed.score, speed=parsed.speed
    )
    for name in missing_thresholds:  # a threshold that cannot be judged is never a rejection
        reasons.append(f"{THRESHOLD_UNCHECKABLE}:{name}")

    if attempt.state == AttemptState.FLAGGED:
        return Decision(RowOutcome.REVIEW_REQUIRED, None, reasons, FLAGGED_ATTEMPT, MESSAGES[FLAGGED_ATTEMPT])
    if reasons:
        return Decision(
            RowOutcome.REVIEW_REQUIRED, AttemptState.UNDER_REVIEW, reasons, reasons[0], _message(reasons[0])
        )
    if unmet is not None:
        code = f"{THRESHOLD_NOT_MET}:{unmet}"
        return Decision(RowOutcome.APPLIED, AttemptState.REJECTED, [code], code, MESSAGES[THRESHOLD_NOT_MET])
    return Decision(RowOutcome.APPLIED, AttemptState.SUBMITTED, [], "", "")
