"""Checks on challenge evidence before anything is stored (slice 4.9c, plan section 5.4; CL-16). JPEG or PNG
only, re-serialised without metadata (the 4.8e Mystery photo path, not the 4.8c one, which keeps the original
bytes and takes PDF). Nothing here writes the database or a file."""

from __future__ import annotations

from collections.abc import Sequence

from apps.content import images as content_images
from apps.core.errors import ApiError, ErrorCode
from apps.sidequest import errors, ratelimit
from apps.sidequest.models import SideQuestSettings
from apps.sidequest.mystery import MAX_EVIDENCE_CAP_BYTES
from apps.sidequest.uploads import MAX_EVIDENCE_PARTS

MAX_TOTAL_BYTES = 10 * 1024 * 1024  # all re-serialised parts of one submission
TYPE_MESSAGE = "Upload a JPEG or PNG image."


def upload_cap_bytes() -> int:
    """The largest single part: the configured evidence limit, never above 5 MiB."""
    configured = SideQuestSettings.objects.values_list("evidence_max_bytes", flat=True).get(pk=1)
    return min(configured, MAX_EVIDENCE_CAP_BYTES)


def _total_too_large() -> ApiError:
    return ApiError(
        ErrorCode.VALIDATION_FAILED,
        "These evidence files are too large together.",
        status=413,
        errors={"evidence": f"The files may be at most {MAX_TOTAL_BYTES} bytes together."},
        extra={"reason": "FILE_TOO_LARGE", "details": {"limit_bytes": MAX_TOTAL_BYTES}},
    )


def validate_parts(parts: Sequence[bytes], *, cap: int) -> tuple[content_images.Checked, ...]:
    """1 to 3 images, each at most `cap` bytes, at most 10 MB together after re-serialising. All or nothing;
    the result holds the bytes to store."""
    if not parts:
        raise errors.evidence_refused("Attach at least one evidence image.")
    if len(parts) > MAX_EVIDENCE_PARTS:
        raise errors.evidence_limit()
    checked = []
    for raw in parts:
        if not raw:
            raise errors.evidence_refused("The evidence file is empty.")
        if len(raw) > cap:
            raise errors.evidence_too_large(cap)
        try:
            checked.append(content_images.inspect(raw, max_bytes=cap))
        except content_images.ImageRefused as refused:
            message = TYPE_MESSAGE if refused.message == content_images.TYPE_MESSAGE else refused.message
            raise errors.evidence_refused(message) from None
    if sum(len(item.data) for item in checked) > MAX_TOTAL_BYTES:
        raise _total_too_large()
    return tuple(checked)


def prepare_upload(participant_id: int, uploads: Sequence) -> tuple[content_images.Checked, ...]:
    """What runs before the transaction: one rate-limit count per request (shared with Mystery photos, fail
    closed), then each part read no further than one byte past the cap, then `validate_parts`."""
    ratelimit.enforce_participant_upload(participant_id)
    if len(uploads) > MAX_EVIDENCE_PARTS:
        raise errors.evidence_limit()
    cap = upload_cap_bytes()
    parts = []
    for upload in uploads:
        upload.seek(0)
        parts.append(upload.read(cap + 1))
    return validate_parts(parts, cap=cap)
