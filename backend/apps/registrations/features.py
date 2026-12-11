"""Code-level switches of the registrations app (not Admin settings, not environment variables).

`TEAM_CHECKOUT_ENABLED` (4.6c1 review M-3): the TEAM line of the checkout. While it is False an entry that
carries a `team` stays CK-2's interim refusal and a TEAM event stays unavailable to checkout, because the
roster-lock job (FR-TEAM-43, 44; slice 4.6d) does not exist yet: an unready team would wait in
PENDING_TEAM_CONFIRMATION forever with its place held and its held keys never purged. 4.6d flips it in the
commit that adds the lock job. The 4.6c1 tests enable it with a fixture. STOP CONDITION: this flag True on a
branch without the roster-lock job.
"""

TEAM_CHECKOUT_ENABLED = False
