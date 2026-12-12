"""Request values of the check-in API (plan 4.6e sections 5, 6; CI-13). Pure checks, no lock and no read: a
bad shape is 400 before anything about a participant is read. A QR payload that is only *wrong* (too long, a
NUL, non-ASCII, a bad signature) is not a request fault: it is a scan outcome (`QR_INVALID`), never a 500."""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from django.utils.dateparse import parse_datetime

from apps.accounts.models import UNIQUE_USER_ID_PATTERN
from apps.events import validation as events_validation
from apps.registrations import refs as registration_refs

from .types import KeyReason

invalid = events_validation.invalid
field_error = events_validation.field_error
not_found = events_validation.not_found
forbidden = events_validation.forbidden

MAX_PAYLOAD_INPUT = 1024  # a transport bound: anything longer is a malformed request, not a scan
MAX_DEVICE_LABEL = 40
MAX_REASON = 500
SAP_PATTERN = re.compile(r"^[0-9]{8,12}\Z", re.ASCII)
UID_PATTERN = re.compile(UNIQUE_USER_ID_PATTERN.replace("$", r"\Z"), re.ASCII)
LABEL_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._#-]{0,39}\Z", re.ASCII)  # review L3
KEY_MESSAGE = "Enter a SAP ID (8 to 12 digits) or a Unique User ID."


def _only(data: Any, allowed: set[str]) -> Mapping[str, Any]:
    if not isinstance(data, Mapping):
        raise invalid({"body": "Send a JSON object."})
    events_validation.reject_unknown(data, allowed)
    return data


def event_id(data: Mapping[str, Any]):
    value = data.get("event_id")
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 2_147_483_647:
        raise field_error("event_id", "A valid event is required.")
    return value


def device_label(data: Mapping[str, Any]) -> str | None:
    value = data.get("device_label")
    if value is None or value == "":
        return None
    if (
        not isinstance(value, str)
        or len(value.strip()) == 0
        or len(value) > MAX_DEVICE_LABEL
        or not LABEL_PATTERN.fullmatch(value.strip())
    ):
        raise field_error("device_label", f"At most {MAX_DEVICE_LABEL} letters, digits, spaces, . _ # or -.")
    return value.strip()


def registration_ref(value: Any, path: str = "registration") -> str:
    if not isinstance(value, str) or not registration_refs.REGISTRATION_PATTERN.fullmatch(value):
        raise field_error(path, "A valid registration reference is required.")
    return value


def scan_body(data: Any) -> dict:
    """Either `payload` (QR), or `registration` and `key_reason` (KEY); never both, never neither."""
    body = _only(data, {"event_id", "payload", "registration", "key_reason", "device_label"})
    parsed: dict = {"event_id": event_id(body), "device_label": device_label(body)}
    has_payload, has_ref = "payload" in body, "registration" in body
    if has_payload == has_ref:
        raise invalid({"payload": "Send a payload, or a registration with a key_reason."})
    if has_payload:
        payload = body["payload"]
        if not isinstance(payload, str) or len(payload) > MAX_PAYLOAD_INPUT:
            raise field_error("payload", "The payload must be text of at most 1,024 characters.")
        if "key_reason" in body:
            raise field_error("key_reason", "A key reason belongs to a key check-in only.")
        parsed["payload"] = payload
    else:
        parsed["registration"] = registration_ref(body["registration"])
        reason = body.get("key_reason")
        if reason not in {r.value for r in KeyReason}:
            raise field_error("key_reason", "Choose why the QR code could not be scanned.")
        parsed["key_reason"] = reason
    return parsed


def lookup_body(data: Any) -> dict:
    body = _only(data, {"event_id", "key"})
    key = body.get("key")
    if not isinstance(key, str) or not (
        SAP_PATTERN.fullmatch(key.strip()) or UID_PATTERN.fullmatch(key.strip().upper())
    ):
        raise field_error("key", KEY_MESSAGE)
    return {"event_id": event_id(body), "key": key.strip()}


def manual_body(data: Any) -> dict:
    body = _only(data, {"event_id", "registration", "reason", "attended_at", "device_label"})
    reason = events_validation.reason(body.get("reason"), required=True, message="A reason is required.")
    if len(reason) > MAX_REASON:
        raise field_error("reason", f"At most {MAX_REASON} characters.")
    attended_at = None
    raw = body.get("attended_at")
    if raw is not None:
        attended_at = _aware_datetime(raw)
    return {
        "event_id": event_id(body),
        "registration": registration_ref(body.get("registration")),
        "reason": reason,
        "attended_at": attended_at,
        "device_label": device_label(body),
    }


def _aware_datetime(raw: Any) -> datetime:
    parsed = None
    if isinstance(raw, str) and len(raw) <= 40:
        try:
            parsed = parse_datetime(raw)
        except ValueError:
            parsed = None
    if parsed is None or parsed.tzinfo is None:
        raise field_error("attended_at", "Must be a date and time with a time zone.")
    return parsed
