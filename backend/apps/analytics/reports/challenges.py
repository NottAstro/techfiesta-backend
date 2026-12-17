"""The Challenges dashboard group (FR-ANL-2; slice 4.14c, after 4.9). Aggregates only, two statements (AN-3).

"Accepted" counts every assignment ever accepted, whatever happened next; "completed" is COMPLETED or
REWARDED; the completion rate is completed against accepted. The fee figure is what the ledger collected.
Each figure drills to the list of the records it counts or sums (FR-ANL-3, `datasets.py`)."""

from __future__ import annotations

from apps.ledger.types import EntryType

from . import common
from .common import UNIT_COINS, UNIT_PERCENT, Snapshot, drill, figure, percent

RECORDS = "/reports/records/"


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

    def listed(**filters):
        return drill(RECORDS + "challenge-assignments", **filters)

    return Group(
        [
            figure("challenges.assigned", "Challenges assigned", assigned, drill=listed()),
            figure("challenges.accepted", "Accepted", accepted, drill=listed(set="accepted")),
            figure("challenges.rejected", "Rejected", rejected, drill=listed(state="REJECTED")),
            figure("challenges.expired", "Expired", expired, drill=listed(state="EXPIRED")),
            figure("challenges.completed", "Completed", completed, drill=listed(set="completed")),
            figure("challenges.failed", "Failed", failed, drill=listed(state="FAILED")),
            figure(
                "challenges.completion_rate",
                "Completion rate (completed against accepted)",
                percent(completed, accepted),
                unit=UNIT_PERCENT,
                drill=listed(set="accepted"),
            ),
            figure(
                "challenges.fee_coins",
                "Acceptance-fee coins collected",
                int(fees),
                unit=UNIT_COINS,
                drill=drill(RECORDS + "ledger", line="challenge_fee"),
            ),
        ]
    )


GROUPS = {"challenges": challenges}
