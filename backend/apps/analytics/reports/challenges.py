"""The Challenges dashboard group (FR-ANL-2; slice 4.14c, after 4.9). Aggregates only, two statements (AN-3).

"Accepted" counts every assignment ever accepted, whatever happened next; "completed" is COMPLETED or
REWARDED; the completion rate is completed against accepted. The fee figure is what the ledger collected."""

from __future__ import annotations

from apps.ledger.types import EntryType

from . import common
from .common import UNIT_COINS, UNIT_PERCENT, Snapshot, drill, figure, percent

LIST_ROUTE = "/sidequest/challenge-assignments"


def challenges(snap: Snapshot):
    from .dashboard import Group

    ((assigned, accepted, rejected, expired, completed, failed),) = common.fetch(
        """
        SELECT count(*), count(accepted_at),
               count(*) FILTER (WHERE state = 'REJECTED'), count(*) FILTER (WHERE state = 'EXPIRED'),
               count(*) FILTER (WHERE state IN ('COMPLETED', 'REWARDED')),
               count(*) FILTER (WHERE state = 'FAILED')
        FROM challenges_challengeassignment
        """
    )
    ((fees,),) = common.fetch(
        "SELECT COALESCE(sum(amount), 0) FROM ledger_ledgerentry WHERE type = %s",
        [EntryType.CHALLENGE_ACCEPT_FEE.value],
    )
    listed = drill(LIST_ROUTE)

    def in_state(state: str):
        return drill(LIST_ROUTE, state=state)

    return Group(
        [
            figure("challenges.assigned", "Challenges assigned", assigned, drill=listed),
            figure("challenges.accepted", "Accepted", accepted, drill=listed),
            figure("challenges.rejected", "Rejected", rejected, drill=in_state("REJECTED")),
            figure("challenges.expired", "Expired", expired, drill=in_state("EXPIRED")),
            figure("challenges.completed", "Completed", completed, drill=listed),
            figure("challenges.failed", "Failed", failed, drill=in_state("FAILED")),
            figure(
                "challenges.completion_rate",
                "Completion rate (completed against accepted)",
                percent(completed, accepted),
                unit=UNIT_PERCENT,
            ),
            figure(
                "challenges.fee_coins",
                "Acceptance-fee coins collected",
                int(fees),
                unit=UNIT_COINS,
                drill=drill("/reports/circulation"),
            ),
        ]
    )


GROUPS = {"challenges": challenges}
