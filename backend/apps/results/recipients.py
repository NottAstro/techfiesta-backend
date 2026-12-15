"""Who a finalisation pays and how much (plan 4.6f RF-7; FR-REG-40, 41; C-1; ED-C26).

`REWARDED_POSITIONS = (1,)` is the narrowest reading of the SRS's single "Winner coin reward" integer (owner
question C-1, the interim): only first place is paid. Changing it (or giving each position its own amount) is
the owner's decision; one constant and, for a table of amounts, an events migration.

* SOLO placements pay the registrant amount `R`.
* TEAM placements (`4.6f CP-5 / H-4`, `FR-REG-41`) pay every live member row (`CONFIRMED` or `CHECKED_IN`)
  ordered by ascending `registration.id` using `confirmation.split_pool(R, n)` (`floor(R / n)` plus one
  remainder coin each to the first `R mod n` members, total capped at `R` per owner decision ED-C26,
  retiring `ceil(R / n)`).
"""

from __future__ import annotations

from dataclasses import dataclass

from apps.registrations import confirmation
from apps.registrations.models import Registration
from apps.registrations.types import RegistrationState

from .models import ResultPlacement

REWARDED_POSITIONS: tuple[int, ...] = (1,)  # C-1 (interim): the owner decides which placements are paid
LIVE_STATES = (RegistrationState.CONFIRMED.value, RegistrationState.CHECKED_IN.value)


@dataclass(frozen=True)
class Recipient:
    position: int
    registration_id: int
    participant_id: int
    share: int  # coins; 0 posts nothing
    team_size: int


def for_result(result_id: int, reward: int) -> list[Recipient]:
    """The recipients of the revision `result_id` at winner reward `reward`, ascending by participant."""
    rows = list(
        ResultPlacement.objects.filter(result_id=result_id, position__in=REWARDED_POSITIONS).values_list(
            "position", "registration_id", "participant_id", "team_id"
        )
    )
    team_ids = sorted({team_id for _, _, _, team_id in rows if team_id is not None})
    members_by_team: dict[int, list[tuple[int, int]]] = {tid: [] for tid in team_ids}
    if team_ids:
        for tid, reg_id, pid in (
            Registration.objects.filter(team_id__in=team_ids, state__in=LIVE_STATES)
            .order_by("id")
            .values_list("team_id", "id", "participant_id")
        ):
            members_by_team[tid].append((reg_id, pid))

    found: list[Recipient] = []
    for position, registration, participant, team_id in rows:
        if registration is not None and participant is not None:
            found.append(Recipient(position, registration, participant, reward, 1))
        elif team_id is not None:
            members = members_by_team.get(team_id, [])
            size = len(members)
            if size == 0:
                continue
            shares = confirmation.split_pool(reward, size)
            for (reg_id, pid), share in zip(members, shares, strict=True):
                found.append(Recipient(position, reg_id, pid, share, size))
    return sorted(found, key=lambda r: (r.participant_id, r.position))


def rewarded_positions_text() -> str:
    return ",".join(str(p) for p in REWARDED_POSITIONS)
