"""Fixed values and input patterns of the redemption slice (4.12a plan sections 5, 11; RD-3, RD-7, RD-16)."""

from __future__ import annotations

import re

# ED-06 (adoption section 1; RD-16): at most this many PENDING redemptions per participant, so a copied QR and
# a rich balance cannot reserve a stall's stock. Refused with 409 `errors.item`. Change it here only.
MAX_PENDING_PER_PARTICIPANT = 5

CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
MAX_ATTEMPTS = 3  # reference redraws on a collision (adoption M-1)
MAX_CODE_DRAWS = 8

TOKEN_PATTERN = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}:[A-Za-z0-9_-]{20,64}$", re.ASCII)
QR_TOKEN_PATTERN = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$", re.ASCII)
MAX_TOKEN_LENGTH = 120
CODE_PATTERN = re.compile(r"^[0-9A-HJKMNP-TV-Z]{6}$", re.ASCII)
KEY_PATTERN = re.compile(r"^[A-Za-z0-9_-]{8,64}$", re.ASCII)
REF_PATTERNS = {
    "redemption": re.compile(r"^RD-[0-9A-HJKMNP-TV-Z]{8}$", re.ASCII),
    "item": re.compile(r"^IT-[0-9A-HJKMNP-TV-Z]{8}$", re.ASCII),
    "vendor": re.compile(r"^VN-[0-9A-HJKMNP-TV-Z]{8}$", re.ASCII),
    "operator": re.compile(r"^SO-[0-9A-HJKMNP-TV-Z]{8}$", re.ASCII),
}
PREFIX = {"redemption": "RD-", "item": "IT-", "vendor": "VN-", "movement": "MV-", "operator": "SO-"}

CATEGORIES = ("MERCHANDISE", "SWAG", "FOOD_COUPON", "OTHER")
SCOPES = ("PLATFORM", "PER_VENDOR")

SOURCE_TYPE = "redemption"
