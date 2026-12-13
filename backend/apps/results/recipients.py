"""Who a finalisation pays and how much (plan 4.6f RF-7; FR-REG-40, 41; C-1).

`REWARDED_POSITIONS = (1,)` is the narrowest reading of the SRS's single "Winner coin reward" integer (owner
question C-1, the interim): only first place is paid. Changing it (or giving each position its own amount) is
the owner's decision; one constant and, for a table of amounts, an events migration. The recipients of a SOLO
placement are its registrant, amount `R`. (A TEAM event pays each live member `ceil(R / n)`; that is CP-5,
after
4.6c1, and a TEAM event's results are refused until then.)
"""

from __future__ import annotations

from dataclasses import dataclass

from .models import ResultPlacement

REWARDED_POSITIONS: tuple[int, ...] = (1,)  # C-1 (interim): the owner decides which placements are paid


@dataclass(frozen=True)
class Recipient:
    position: int
    registration_id: int
    participant_id: int
    share: int  # coins; 0 posts nothing
    team_size: int


def for_result(result_id: int, reward: int) -> list[Recipient]:
    """The recipients of the revision `result_id` at winner reward `reward`, ascending by participant."""
    rows = ResultPlacement.objects.filter(result_id=result_id, position__in=REWARDED_POSITIONS).values_list(
        "position", "registration_id", "participant_id"
    )
    found = [
        Recipient(position, registration, participant, reward, 1)
        for position, registration, participant in rows
    ]
    return sorted(found, key=lambda r: (r.participant_id, r.position))


def rewarded_positions_text() -> str:
    return ",".join(str(p) for p in REWARDED_POSITIONS)
