"""The transaction types of SRS section 3.3.2 and the one table that drives the engine (LG-11; 4.4a plan 3.2).

`TYPE_TABLE` gives, for each type, how it moves coins (`Mode`), who may post it (`Group`), whether a reason
or a
link is required, and which hold kind it belongs to. The engine reads it, and so does `effects_check_sql()`,
which builds the text of the database CHECK `ledger_entry_effects` (a test compares it with the deployed
constraint and with the migration). OD-05 (a), SD-114 (1): a hold moves no coins (`balance_effect` 0,
`held_effect`
plus the amount); the coins leave when the hold settles; a release is the zero-effect `*_RETURN`.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class EntryType(StrEnum):
    REGISTRATION_REWARD = "REGISTRATION_REWARD"
    REFERRAL_REWARD = "REFERRAL_REWARD"
    QUEST_REWARD = "QUEST_REWARD"
    CHALLENGE_REWARD = "CHALLENGE_REWARD"
    WINNER_REWARD = "WINNER_REWARD"
    LEADERBOARD_REWARD = "LEADERBOARD_REWARD"
    PREDICTION_BONUS = "PREDICTION_BONUS"
    TOPUP_CREDIT = "TOPUP_CREDIT"
    MANUAL_CREDIT = "MANUAL_CREDIT"
    CHALLENGE_ACCEPT_FEE = "CHALLENGE_ACCEPT_FEE"
    PREDICTION_HOLD = "PREDICTION_HOLD"
    REDEMPTION_HOLD = "REDEMPTION_HOLD"
    PREDICTION_LOSS = "PREDICTION_LOSS"
    REDEMPTION_DEBIT = "REDEMPTION_DEBIT"
    PREDICTION_RETURN = "PREDICTION_RETURN"
    REDEMPTION_RETURN = "REDEMPTION_RETURN"  # SD-114 (1): the 3.3.7 diagram's name, not REDEMPTION_RELEASE
    MANUAL_DEBIT = "MANUAL_DEBIT"
    EXPIRY = "EXPIRY"
    TOPUP_REVERSAL = "TOPUP_REVERSAL"
    REVERSAL = "REVERSAL"
    ADJUSTMENT = "ADJUSTMENT"
    TOPUP_PENDING = "TOPUP_PENDING"
    VENDOR_SETTLEMENT = "VENDOR_SETTLEMENT"


class HoldKind(StrEnum):
    PREDICTION = "PREDICTION"
    REDEMPTION = "REDEMPTION"


class HoldState(StrEnum):
    ACTIVE = "ACTIVE"
    SETTLED = "SETTLED"
    RELEASED = "RELEASED"


class Direction(StrEnum):
    CREDIT = "CREDIT"
    DEBIT = "DEBIT"


class RequestState(StrEnum):
    """4.4b AJ-3: the states of a manual adjustment or reversal request (FR-LDG-16)."""

    PENDING_APPROVAL = "PENDING_APPROVAL"
    APPLIED = "APPLIED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"


class AdjustmentKind(StrEnum):
    """4.4b AJ-2: the kinds an `AdjustmentRequest` can carry (a reversal has its own table)."""

    MANUAL_CREDIT = "MANUAL_CREDIT"
    MANUAL_DEBIT = "MANUAL_DEBIT"
    ADJUSTMENT = "ADJUSTMENT"


class GatewayReason(StrEnum):
    """4.11a2 (FR-TOP-15): gateway-side reasons required on a top-up reversal request."""

    DUPLICATE_CHARGE = "DUPLICATE_CHARGE"
    CHARGEBACK = "CHARGEBACK"
    GATEWAY_REVERSAL = "GATEWAY_REVERSAL"


class Mode(StrEnum):
    CREDIT = "CREDIT"
    DEBIT = "DEBIT"
    CLAMPED = "CLAMPED"  # TOPUP_REVERSAL: a debit recovering at most the available balance (LG-14)
    HOLD = "HOLD"
    SETTLE = "SETTLE"
    RELEASE = "RELEASE"
    EITHER = "EITHER"  # REVERSAL, ADJUSTMENT (TB-55): `direction` says which
    ZERO = "ZERO"


class Group(StrEnum):
    # SD-115 (refining SD-114 (4)): the rule follows the entry type, not who posts it.
    OWN_EARN = "OWN_EARN"  # needs an ACTIVE participant whoever posts it (participant, staff or SYSTEM)
    PAYOUT = "PAYOUT"  # credited in any account state: winner, leaderboard and prediction payouts
    SPEND = "SPEND"  # every spend needs ACTIVE and the cut-off
    CORRECTION = "CORRECTION"  # staff or system only; no state or cut-off rule (OQ-3)
    OTHER = "OTHER"  # top-ups, settlements, releases, notes


@dataclass(frozen=True)
class TypeSpec:
    mode: Mode
    group: Group
    reason_required: bool = False
    link_required: bool = False
    hold_kind: HoldKind | None = None


T = EntryType
_OWN_EARN = (T.REGISTRATION_REWARD, T.REFERRAL_REWARD, T.QUEST_REWARD, T.CHALLENGE_REWARD)
_PAYOUT = (T.WINNER_REWARD, T.LEADERBOARD_REWARD)

TYPE_TABLE: dict[EntryType, TypeSpec] = {
    **{t: TypeSpec(Mode.CREDIT, Group.OWN_EARN) for t in _OWN_EARN},
    **{t: TypeSpec(Mode.CREDIT, Group.PAYOUT) for t in _PAYOUT},
    # 4.10 PR-14, FR-PRD-16: a bonus is linked to the PREDICTION_HOLD it follows and is posted only through
    # `Session.bonus()` (`credit()` refuses a link-required type). ledger.0005 widens the linked-shape CHECK.
    T.PREDICTION_BONUS: TypeSpec(Mode.CREDIT, Group.PAYOUT, link_required=True),
    T.TOPUP_CREDIT: TypeSpec(Mode.CREDIT, Group.OTHER),
    T.MANUAL_CREDIT: TypeSpec(Mode.CREDIT, Group.CORRECTION, reason_required=True),
    T.CHALLENGE_ACCEPT_FEE: TypeSpec(Mode.DEBIT, Group.SPEND),
    T.PREDICTION_HOLD: TypeSpec(Mode.HOLD, Group.SPEND, hold_kind=HoldKind.PREDICTION),
    T.REDEMPTION_HOLD: TypeSpec(Mode.HOLD, Group.SPEND, hold_kind=HoldKind.REDEMPTION),
    T.PREDICTION_LOSS: TypeSpec(Mode.SETTLE, Group.OTHER, link_required=True, hold_kind=HoldKind.PREDICTION),
    T.REDEMPTION_DEBIT: TypeSpec(Mode.SETTLE, Group.OTHER, link_required=True, hold_kind=HoldKind.REDEMPTION),
    T.PREDICTION_RETURN: TypeSpec(
        Mode.RELEASE, Group.OTHER, link_required=True, hold_kind=HoldKind.PREDICTION
    ),
    T.REDEMPTION_RETURN: TypeSpec(
        Mode.RELEASE, Group.OTHER, link_required=True, hold_kind=HoldKind.REDEMPTION
    ),
    T.MANUAL_DEBIT: TypeSpec(Mode.DEBIT, Group.CORRECTION, reason_required=True),
    T.EXPIRY: TypeSpec(Mode.DEBIT, Group.CORRECTION),
    T.TOPUP_REVERSAL: TypeSpec(Mode.CLAMPED, Group.CORRECTION, reason_required=True, link_required=True),
    T.REVERSAL: TypeSpec(Mode.EITHER, Group.CORRECTION, reason_required=True, link_required=True),
    T.ADJUSTMENT: TypeSpec(Mode.EITHER, Group.CORRECTION, reason_required=True, link_required=True),
    T.TOPUP_PENDING: TypeSpec(Mode.ZERO, Group.OTHER),
    T.VENDOR_SETTLEMENT: TypeSpec(Mode.ZERO, Group.OTHER),
}
assert set(TYPE_TABLE) == set(EntryType)  # noqa: S101  (a gap is a programming error, caught at import)

HOLD_TYPE = {
    HoldKind.PREDICTION: T.PREDICTION_HOLD,
    HoldKind.REDEMPTION: T.REDEMPTION_HOLD,
}
SETTLE_TYPE = {HoldKind.PREDICTION: T.PREDICTION_LOSS, HoldKind.REDEMPTION: T.REDEMPTION_DEBIT}
RELEASE_TYPE = {HoldKind.PREDICTION: T.PREDICTION_RETURN, HoldKind.REDEMPTION: T.REDEMPTION_RETURN}
REVERSAL_TYPES = (
    T.REVERSAL,
    T.TOPUP_REVERSAL,
)  # the types whose amount equals the linked entry's magnitude (M-5)


def types_with(mode: Mode) -> list[EntryType]:
    return [t for t, spec in TYPE_TABLE.items() if spec.mode == mode]


def sql_list(types) -> str:
    return ", ".join(f"'{t.value if isinstance(t, EntryType) else t}'" for t in types)


# 4.11b (ED-12): an EXPIRY is linked only when it follows a release, stock return or bonus of a hold that was
# active at a sweep (source type `after`); the sweep's own EXPIRY has no link.
LINK_OPTIONAL_TYPES = (T.EXPIRY,)


def linked_types() -> list[EntryType]:
    return [t for t, spec in TYPE_TABLE.items() if spec.link_required]


def reason_types() -> list[EntryType]:
    return [t for t, spec in TYPE_TABLE.items() if spec.reason_required]


def effects_check_sql() -> str:
    """The text of the CHECK `ledger_entry_effects`, generated from `TYPE_TABLE` (LG-11). Every branch tests
    the nullable `direction` with IS [NOT] NULL, so no branch can evaluate to NULL and let a row through."""
    credit, debit = types_with(Mode.CREDIT), types_with(Mode.DEBIT)
    hold, settle = types_with(Mode.HOLD), types_with(Mode.SETTLE)
    release, zero = types_with(Mode.RELEASE), types_with(Mode.ZERO)
    plain = "direction IS NULL AND shortfall = 0 AND"
    return (
        "CASE "
        f"WHEN type IN ({sql_list(credit)}) THEN {plain} balance_effect = amount AND held_effect = 0 "
        f"WHEN type IN ({sql_list(debit)}) THEN {plain} balance_effect = -amount AND held_effect = 0 "
        "WHEN type = 'TOPUP_REVERSAL' THEN direction IS NULL AND balance_effect = shortfall - amount "
        "AND held_effect = 0 "
        f"WHEN type IN ({sql_list(hold)}) THEN {plain} balance_effect = 0 AND held_effect = amount "
        f"WHEN type IN ({sql_list(settle)}) THEN {plain} balance_effect = -amount AND held_effect = -amount "
        f"WHEN type IN ({sql_list(release)}) THEN {plain} balance_effect = 0 AND held_effect = -amount "
        f"WHEN type IN ({sql_list(zero)}) THEN {plain} balance_effect = 0 AND held_effect = 0 "
        "WHEN type = 'REVERSAL' THEN direction IS NOT NULL AND held_effect = 0 AND "
        "((direction = 'CREDIT' AND shortfall = 0 AND balance_effect = amount) "
        "OR (direction = 'DEBIT' AND balance_effect = shortfall - amount)) "
        "WHEN type = 'ADJUSTMENT' THEN direction IS NOT NULL AND held_effect = 0 AND shortfall = 0 AND "
        "((direction = 'CREDIT' AND balance_effect = amount) "
        "OR (direction = 'DEBIT' AND balance_effect = -amount)) "
        "ELSE false END"
    )


def type_valid_check_sql() -> str:
    return f"type IN ({sql_list(EntryType)})"


def linked_shape_check_sql() -> str:
    return (
        f"(type IN ({sql_list(LINK_OPTIONAL_TYPES)}) "
        "AND ((linked_entry_id IS NULL) = (source_type <> 'after')) "
        f"OR type NOT IN ({sql_list(LINK_OPTIONAL_TYPES)}) "
        f"AND (type IN ({sql_list(linked_types())})) = (linked_entry_id IS NOT NULL)) "
        "AND (linked_entry_id IS NULL OR linked_entry_id <> id)"
    )


def reason_shape_check_sql() -> str:
    return (
        f"char_length(reason) <= 2000 AND (btrim(reason) <> '' OR type NOT IN ({sql_list(reason_types())}))"
    )


# What a participant sees as the kind of effect (plan section 7).
EFFECT_BY_MODE = {
    Mode.CREDIT: "CREDIT",
    Mode.DEBIT: "DEBIT",
    Mode.HOLD: "HOLD",
    Mode.SETTLE: "SETTLE",
    Mode.RELEASE: "RELEASE",
    Mode.ZERO: "NONE",
}


def participant_effect(entry_type: str, direction: str | None, balance_effect: int) -> str:
    """`CREDIT`, `DEBIT`, `HOLD`, `SETTLE`, `RELEASE` or `NONE` for one history row."""
    mode = TYPE_TABLE[EntryType(entry_type)].mode
    if mode in (Mode.EITHER, Mode.CLAMPED):
        if balance_effect > 0:
            return "CREDIT"
        return "DEBIT" if balance_effect < 0 else "NONE"
    return EFFECT_BY_MODE[mode]
