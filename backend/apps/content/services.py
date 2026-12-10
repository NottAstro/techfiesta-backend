"""Create, update and delete for sponsor tiers, sponsors, speakers and FAQ entries, and the image operations
(plan §9, §10, §11; CS-10 to CS-21, CS-25).

One `transaction.atomic()` per business operation, with the audit record in it (CS-20). The lock order is the
plan's §10 table: G1 first (the actor, `FOR SHARE`, re-read as stored now: a demoted or suspended Admin's
queued edit is refused, CS-18), then plain reads, then G6a (the tier, then the owner row, then its image).
Every lock is one explicit statement followed by an ordinary read in a new statement
(`events.locks.lock_rows`).

Interpretations worth knowing:
- One generic `create`, `update` and `delete` serve the four resources; each `Resource` carries what differs
  (its parser, the values it audits, its parent lock and its state check).
- Every refusal is an `ApiError` (`VALIDATION_FAILED`, `NOT_FOUND`, `FORBIDDEN`) with per-path `errors`.
- A reason is optional on every operation except a delete, where it is required (CS-25, SD-106 (6)'s
  principle).
- The speaker's audit record carries field names only, never a value (SD-88, CS-20); the others carry before
  and after values. Field names are metadata *values*, never keys (SD-36)."""

from __future__ import annotations

import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from django.db import transaction
from django.db.models import Model
from django.db.models.functions import Lower
from django.utils import timezone

from apps.accounts.models import Account, Role
from apps.accounts.services.actors import current_actor
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.errors import ApiError
from apps.events import validation as v
from apps.events.models import RegisterableEvent

from . import images, integrity, locks, validation
from .models import ContentImage, FaqEntry, Speaker, Sponsor, SponsorTier

NO_CHANGE = v.NO_CHANGE_MESSAGE


@dataclass(frozen=True)
class Resource:
    key: str  # "tier", "sponsor", "speaker" or "faq"
    label: str  # for messages
    model: type[Model]
    action: AuditAction
    target: str  # the audit target type
    parse: Callable[..., dict[str, Any]]
    snapshot: Callable[[Any], dict[str, Any]]  # the values that are diffed and audited
    cap: int  # a soft cap on the number of rows (CS-21), checked before insert
    names_only: bool = False  # the audit records field names only (speakers, SD-88)
    flag: tuple[str, str, str] | None = None  # (column, on-status, off-status) for previous/new status
    image: tuple[str, str] | None = None  # (owner column on ContentImage, payload name): "sponsor"/"logo"
    unique_name: str | None = None  # the message when a name is already taken (tiers and sponsors)


def _iso(moment) -> str | None:
    return None if moment is None else moment.isoformat()


def _tier_snapshot(row: SponsorTier) -> dict[str, Any]:
    return {"name": row.name, "description": row.description, "display_order": row.display_order}


def _sponsor_snapshot(row: Sponsor) -> dict[str, Any]:
    return {
        "name": row.name,
        "tier_id": row.tier_id,
        "website_url": row.website_url,
        "display_order": row.display_order,
        "is_active": row.is_active,
    }


def _speaker_snapshot(row: Speaker) -> dict[str, Any]:
    return {
        "kind": row.kind,
        "name": row.name,
        "title": row.title,
        "organisation": row.organisation,
        "biography": row.biography,
        "event_id": row.event_id,
        "session_title": row.session_title,
        "session_time": _iso(row.session_time),
        "display_order": row.display_order,
        "is_active": row.is_active,
    }


def _faq_snapshot(row: FaqEntry) -> dict[str, Any]:
    return {
        "question": row.question,
        "answer": row.answer,
        "keywords": list(row.keywords),
        "category": row.category,
        "display_order": row.display_order,
        "is_published": row.is_published,
    }


TIER = Resource(
    "tier", "sponsor tier", SponsorTier, AuditAction.SPONSOR_TIER_CHANGED, "sponsor_tier",
    validation.parse_tier, _tier_snapshot, 30,
    unique_name="A sponsor tier with this name already exists.",
)  # fmt: skip
SPONSOR = Resource(
    "sponsor", "sponsor", Sponsor, AuditAction.SPONSOR_CHANGED, "sponsor",
    validation.parse_sponsor, _sponsor_snapshot, 300,
    flag=("is_active", "active", "inactive"), image=("sponsor", "logo"),
    unique_name="A sponsor with this name already exists.",
)  # fmt: skip
SPEAKER = Resource(
    "speaker", "speaker", Speaker, AuditAction.SPEAKER_CHANGED, "speaker",
    validation.parse_speaker, _speaker_snapshot, 500,
    names_only=True, flag=("is_active", "active", "inactive"), image=("speaker", "photo"),
)  # fmt: skip
FAQ = Resource(
    "faq", "FAQ entry", FaqEntry, AuditAction.FAQ_CHANGED, "faq_entry",
    validation.parse_faq, _faq_snapshot, 500,
    flag=("is_published", "published", "draft"),
)  # fmt: skip


def _require_version(raw: Any) -> int:
    if isinstance(raw, bool) or not isinstance(raw, int) or raw < 1:
        raise v.field_error("version", "Must be a whole number of 1 or more.")
    return raw


def _stale(row) -> ApiError:
    return v.field_error("version", f"The current version is {row.version}.", status=409)


def _not_found(res: Resource):
    return v.not_found(f"There is no such {res.label}.")


# --- state checks that need the database (plain reads, R5) ----------------------------------------


def _name_taken(res: Resource, name: str, *, exclude_pk: int | None) -> bool:
    rows = res.model.objects.annotate(folded=Lower("name")).filter(folded=name.lower())
    if exclude_pk is not None:
        rows = rows.exclude(pk=exclude_pk)
    return rows.exists()


def _lock_parents(res: Resource, values: Mapping[str, Any], existing) -> None:
    """G6a, before the owner row: a sponsor's target tier `FOR SHARE`, re-read (a deleted tier is refused)."""
    if res is not SPONSOR:
        return
    tier_id = values.get("tier_id")
    if tier_id is not None and (existing is None or tier_id != existing.tier_id):
        if locks.lock_tier(tier_id, locks.SHARE) is None:
            raise v.field_error("tier_id", "There is no such tier.")


def _check_state(
    res: Resource, effective: Mapping[str, Any], values: Mapping[str, Any], previous_event_id: int | None
) -> None:
    """Rules on the values the row will hold: `effective` is every value after the change, `values` only what
    the request sent. A newly chosen event must exist and not be archived (one archived later is kept)."""
    if res is SPEAKER and values.get("event_id") not in (None, previous_event_id):
        event = RegisterableEvent.objects.filter(pk=values["event_id"]).first()
        if event is None:
            raise v.field_error("event_id", "There is no such event.")
        if event.archived_at is not None:
            raise v.field_error("event_id", "This event is archived. Choose another.")
    if res is FAQ and effective.get("is_published") and not effective.get("keywords"):
        raise v.field_error("is_published", "Add at least one keyword before publishing.")


def _event_ref(event_id: int | None) -> str:
    if event_id is None:
        return ""
    return RegisterableEvent.objects.filter(pk=event_id).values_list("ref", flat=True).first() or ""


# --- audit ----------------------------------------------------------------------------------------


def _status(res: Resource, row, *, deleted: bool = False) -> str:
    if res.flag is None:
        return ""
    if deleted:
        return "deleted"
    return res.flag[1] if getattr(row, res.flag[0]) else res.flag[2]


def _record(
    res: Resource,
    target_id: int,
    operation: str,
    changes: list[dict[str, Any]],
    *,
    actor,
    reason: str,
    correlation_id,
    source_address,
    previous_status: str = "",
    new_status: str = "",
    image: dict[str, Any] | None = None,
    event_ref: str = "",
) -> None:
    metadata: dict[str, Any] = {"operation": operation}
    if res.names_only:
        metadata["fields"] = [change["field"] for change in changes]  # names only, never values (SD-88)
        if image is not None:
            metadata["image"] = image
    else:
        metadata["changes"] = changes
    audit.record(
        res.action,
        actor=actor,
        correlation_id=correlation_id,
        target=(res.target, str(target_id)),
        reason=reason,
        previous_status=previous_status,
        new_status=new_status,
        source_address=source_address,
        event_ref=event_ref,
        metadata=metadata,
    )


def _diff(before: Mapping[str, Any], after: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [
        {"field": f, "before": before.get(f), "after": after[f]} for f in after if before.get(f) != after[f]
    ]


# --- create ---------------------------------------------------------------------------------------


def create(
    res: Resource,
    data: Mapping[str, Any],
    *,
    actor: Account,
    reason: str = "",
    correlation_id: uuid.UUID,
    source_address: str | None = None,
):
    values = res.parse(data, creating=True)
    reason_text = v.reason(reason, required=False)
    with transaction.atomic():
        stored = current_actor(actor.pk, roles={Role.ADMIN}, lock="share")  # G1
        if res.model.objects.count() >= res.cap:
            plural = f"{res.label[:-1]}ies" if res.label.endswith("y") else f"{res.label}s"
            raise v.invalid({}, f"At most {res.cap} {plural} can be kept. Delete one first.")
        if res.unique_name and _name_taken(res, values["name"], exclude_pk=None):
            raise v.field_error("name", res.unique_name)
        _lock_parents(res, values, None)  # G6a
        _check_state(res, values, values, None)
        row = integrity.guarded(lambda: res.model.objects.create(**values))
        snapshot = res.snapshot(row)
        _record(
            res, row.pk, "create", _diff({}, snapshot),
            actor=stored, reason=reason_text, correlation_id=correlation_id, source_address=source_address,
            new_status=_status(res, row),
            event_ref=_event_ref(row.event_id) if res is SPEAKER else "",
        )  # fmt: skip
    return row


# --- update ---------------------------------------------------------------------------------------


def update(
    res: Resource,
    pk: int,
    data: Mapping[str, Any],
    *,
    version: int,
    actor: Account,
    reason: str = "",
    correlation_id: uuid.UUID,
    source_address: str | None = None,
):
    values = res.parse(data, creating=False)
    reason_text = v.reason(reason, required=False)
    version = _require_version(version)
    existing = res.model.objects.filter(pk=pk).first()  # a plain read: does the row move to another tier?
    if existing is None:
        raise _not_found(res)
    with transaction.atomic():
        stored = current_actor(actor.pk, roles={Role.ADMIN}, lock="share")  # G1
        _lock_parents(res, values, existing)  # G6a: the target tier, if the sponsor moves
        row = locks.lock_owner(res.model, pk, locks.NO_KEY_UPDATE)
        if row is None:
            raise _not_found(res)
        if row.version != version:
            raise _stale(row)
        before = res.snapshot(row)
        previous_event_id = getattr(row, "event_id", None)
        for name, value in values.items():
            setattr(row, name, value)
        after = res.snapshot(row)
        changes = _diff(before, after)
        if not changes:
            raise v.invalid({}, NO_CHANGE)
        if res.unique_name and "name" in values and _name_taken(res, values["name"], exclude_pk=row.pk):
            raise v.field_error("name", res.unique_name)
        _check_state(res, after, values, previous_event_id)
        row.version += 1
        row.updated_at = timezone.now()
        integrity.guarded(lambda: row.save())
        flipped = res.flag is not None and res.flag[0] in {c["field"] for c in changes}
        _record(
            res, row.pk, "update", changes,
            actor=stored, reason=reason_text, correlation_id=correlation_id, source_address=source_address,
            previous_status=(res.flag[1] if before[res.flag[0]] else res.flag[2]) if flipped else "",
            new_status=_status(res, row) if flipped else "",
            event_ref=_event_ref(row.event_id) if res is SPEAKER else "",
        )  # fmt: skip
    return row


# --- delete ---------------------------------------------------------------------------------------


def delete(
    res: Resource,
    pk: int,
    *,
    version: int,
    actor: Account,
    reason: str,
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> None:
    """Hard delete, with the owner's image (CS-16). The reason is required (CS-25)."""
    reason_text = v.reason(reason, required=True, message=f"A reason is required to delete a {res.label}.")
    version = _require_version(version)
    if not res.model.objects.filter(pk=pk).exists():
        raise _not_found(res)
    with transaction.atomic():
        stored = current_actor(actor.pk, roles={Role.ADMIN}, lock="share")  # G1
        if res is TIER:
            row = locks.lock_tier(pk, locks.UPDATE)  # G6a, and the hook the race tests pause in
        else:
            row = locks.lock_owner(res.model, pk, locks.UPDATE)
        if row is None:
            raise _not_found(res)
        if row.version != version:
            raise _stale(row)
        if res is TIER:
            in_use = Sponsor.objects.filter(tier_id=pk).count()  # a new statement, after the lock
            if in_use:
                noun = "sponsor" if in_use == 1 else "sponsors"
                raise v.field_error("tier", f"Move or delete its {in_use} {noun} first.")
        snapshot = res.snapshot(row)
        removed_image = None
        if res.image is not None:
            column = res.image[0]
            removed_image = (
                ContentImage.objects.filter(**{f"{column}_id": pk}).values_list("name", flat=True).first()
            )
            ContentImage.objects.filter(**{f"{column}_id": pk}).delete()
        status_before = _status(res, row)
        event_ref = _event_ref(row.event_id) if res is SPEAKER else ""
        row.delete()
        changes = _diff(snapshot, {name: None for name in snapshot})
        if removed_image is not None and not res.names_only:
            changes.append({"field": res.image[1], "before": removed_image, "after": None})
        _record(
            res, pk, "delete", changes,
            actor=stored, reason=reason_text, correlation_id=correlation_id, source_address=source_address,
            previous_status=status_before, new_status=_status(res, row, deleted=True), event_ref=event_ref,
            image={"before": removed_image, "after": None} if res.names_only and removed_image else None,
        )  # fmt: skip


# --- images ---------------------------------------------------------------------------------------


def _image_refusal(res: Resource, refused: images.ImageRefused) -> ApiError:
    assert res.image is not None  # noqa: S101  (a programming error, not a request error)
    return v.field_error(res.image[1], refused.message)


def set_image(
    res: Resource,
    pk: int,
    data: bytes,
    *,
    version: int,
    actor: Account,
    reason: str = "",
    correlation_id: uuid.UUID,
    source_address: str | None = None,
):
    """Replace or set the owner's logo or photo. The walk (no lock, no database) runs first; the old image is
    deleted, the new one inserted and the owner's version bumped in one transaction (CS-5, §10)."""
    assert res.image is not None  # noqa: S101
    column, field_name = res.image
    reason_text = v.reason(reason, required=False)
    version = _require_version(version)
    try:
        checked = images.inspect(data)
    except images.ImageRefused as refused:
        raise _image_refusal(res, refused) from refused
    if not res.model.objects.filter(pk=pk).exists():
        raise _not_found(res)
    with transaction.atomic():
        stored = current_actor(actor.pk, roles={Role.ADMIN}, lock="share")  # G1
        row = locks.lock_owner(res.model, pk, locks.NO_KEY_UPDATE)  # G6a
        if row is None:
            raise _not_found(res)
        if row.version != version:
            raise _stale(row)
        old = ContentImage.objects.filter(**{f"{column}_id": pk}).values_list("name", flat=True).first()
        ContentImage.objects.filter(**{f"{column}_id": pk}).delete()
        new = images.store(column, row, checked)
        row.version += 1
        row.updated_at = timezone.now()
        row.save(update_fields=["version", "updated_at"])
        _record(
            res, row.pk, "image_set", [{"field": field_name, "before": old, "after": new.name}],
            actor=stored, reason=reason_text, correlation_id=correlation_id, source_address=source_address,
            image={"before": old, "after": new.name},
            event_ref=_event_ref(row.event_id) if res is SPEAKER else "",
        )  # fmt: skip
    return row


def remove_image(
    res: Resource,
    pk: int,
    *,
    version: int,
    actor: Account,
    reason: str = "",
    correlation_id: uuid.UUID,
    source_address: str | None = None,
):
    assert res.image is not None  # noqa: S101
    column, field_name = res.image
    reason_text = v.reason(reason, required=False)
    version = _require_version(version)
    if not res.model.objects.filter(pk=pk).exists():
        raise _not_found(res)
    with transaction.atomic():
        stored = current_actor(actor.pk, roles={Role.ADMIN}, lock="share")  # G1
        row = locks.lock_owner(res.model, pk, locks.NO_KEY_UPDATE)  # G6a
        if row is None:
            raise _not_found(res)
        if row.version != version:
            raise _stale(row)
        old = ContentImage.objects.filter(**{f"{column}_id": pk}).values_list("name", flat=True).first()
        if old is None:
            raise v.field_error(field_name, f"There is no {field_name} to remove.")
        ContentImage.objects.filter(**{f"{column}_id": pk}).delete()
        row.version += 1
        row.updated_at = timezone.now()
        row.save(update_fields=["version", "updated_at"])
        _record(
            res, row.pk, "image_removed", [{"field": field_name, "before": old, "after": None}],
            actor=stored, reason=reason_text, correlation_id=correlation_id, source_address=source_address,
            image={"before": old, "after": None},
            event_ref=_event_ref(row.event_id) if res is SPEAKER else "",
        )  # fmt: skip
    return row
