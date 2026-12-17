"""The owner's "held at Partial" list in scripts/srs_trace.py (Task 9 review, 2026-12-08).

A requirement whose own text reaches beyond its SRS acceptance tests can be held at Partial by an explicit,
reasoned entry; it is never reported Tested while held, and an entry naming an unknown ID fails `check`.
"""

from __future__ import annotations


def test_a_held_requirement_is_never_reported_tested(srs_trace):
    cit = srs_trace.Citations(full={"AT-1": ["f"], "R": ["f"]}, infra={}, unknown=[], bad_scopes=[])
    status = srs_trace.requirement_status
    assert status("R", ["AT-1"], cit, held={}) == "Tested"
    assert status("R", ["AT-1"], cit, held={"R": "reason"}) == "Partial"
    assert status("R", [], cit, held={"R": "reason"}) == "Partial"
    assert status("Q", [], cit, held={"R": "reason"}) == "Pending"  # holding never adds evidence


def test_the_default_table_is_the_one_in_force_when_an_entry_is_added(srs_trace, monkeypatch):
    """Whatever the table holds today, an entry added by an owner decision must hold the requirement."""
    cit = srs_trace.Citations(full={"AT-1": ["f"], "R": ["f"]}, infra={}, unknown=[], bad_scopes=[])
    assert srs_trace.requirement_status("R", ["AT-1"], cit) == "Tested"
    monkeypatch.setattr(srs_trace, "HELD_PARTIAL", {"R": "Owner decision: reason"})
    assert srs_trace.requirement_status("R", ["AT-1"], cit) == "Partial"


def test_the_held_table_is_the_task_14_list_and_names_only_defined_requirements(srs_trace, srs_doc):
    """FR-RBAC-14m's hold ended with T10-E (SD-69); NFR-SEC-2's ended with the Task 14 trigger walk (C-18);
    FR-RBAC-3d (the scope columns, Phase 4.3 / 4.8) is held; FR-TEAM-50's ended with SD-101 (OD-38 decided);
    NFR-SEC-8's ended when the last Phase 4 rate limit (result upload, ED-43) was built."""
    assert set(srs_trace.HELD_PARTIAL) == {
        "FR-RBAC-3d",
        "FR-TEAM-3",
        "FR-TEAM-9",  # conditional gender field (TD-24), with FR-TEAM-3
        "FR-TEAM-18",
        "NFR-SEC-5",  # held until the Phase 7 deployment check (SD-96 / R-1)
        # 4.3 (deliberate addition, plan §1 and H M-4): proven for the 4.3 routes and the Admin schedule API
        # only; later slices re-prove them.
        "FR-RBAC-6",
        # 4.2b (deliberate change, plan §10.1, EF-16): FR-API-14 left this set. Its own hold condition was
        # met: the public schedule re-proves AT-CFG-08 (tests/events/test_public_schedule.py).
        # 4.15a (deliberate addition, plan RT-13): the retention jobs are built, but export, purge and the
        # Admin-configurable period are 4.15b (SD-94).
        "NFR-PRIV-3",
        # 4.7a (deliberate addition, plan ET-19): five of FR-CNT-13's 18 trigger rows have templates; the rest
        # arrive with their slices (`FR_CNT_13_TRIGGERS`).
        "FR-CNT-13",
        # 4.7b1 -> 4.7b2: FR-CNT-8 left this set when 4.7b2 completed event-scoped email (FR-CNT-9).
        # 4.2a (deliberate addition, plan §1, CS-22), reworded by 4.2b (EF-16): the sponsors, speakers, FAQ,
        # festival information, event feed and schedule are served, but announcements (4.7b) are not yet;
        # FR-API-10 needs announcements and load evidence (AT-SYS-04, Phase 6).
        # 4.7b1 (deliberate change, plan section 1): FR-CNT-1 and FR-CNT-2 are released (announcements joined
        # the boundary and caching tests); FR-API-10 stays for the load evidence (AT-SYS-04, Phase 6).
        "FR-API-10",
        # 4.4a (deliberate addition, plan §12.2, LG-23 and review M-7): FR-LDG-8 and FR-TOP-17 (each consumer
        # slice must re-prove "one transaction" and the sweep's timestamp), and FR-TOP-19b (its portal clause
        # is proven by Vitest, which srs_trace does not read). 12 -> 15 holds.
        "FR-LDG-8",
        # 4.11b (deliberate change, plan section 1): FR-TOP-17 and FR-TOP-19 left this set; their hold
        # condition (the sweep uses the cut-off's timestamp and comparison, never the festival end date) is
        # met by tests/ledger/test_coin_expiry.py.
        "FR-TOP-19b",
        # 4.12a (deliberate addition, plan section 1 and 13.2, TD-24): FR-LDG-9 (a redemption concurrent with
        # a prediction stake needs 4.10), FR-TOP-19 (4.11b's sweep must not use the end date) and NFR-PRIV-1
        # (every later slice that returns personal data re-proves AT-RBAC-13). 19 -> 22 holds.
        "NFR-PRIV-1",
        # Deliberate addition (4.4b plan section 1 and review M-3): FR-LDG-18 and FR-RBAC-4 (their text
        # reaches past what 4.4b builds), and FR-RBAC-5 and FR-LDG-17 (slices 4.8 and 4.11a add reversal
        # paths). 15 -> 19 holds.
        "FR-RBAC-4",
        "FR-RBAC-5",
        "FR-LDG-17",
        # Deliberate addition (4.6a1 plan §1, §14.3): AT-REG-02 passes, but per-record team association, Base
        # Coins and the QR come with 4.6b and 4.6c. 19 -> 20 holds (relative to the integration base).
        # Deliberate addition (4.5 PY-21): 19 -> 21. Webhook idempotency and the expiry job are built;
        # their consumer effects (confirmations, coins, registrations) are re-proved by 4.6b and 4.11a.
        # Deliberate addition (4.10 plan section 1, review M-7, adoption 11 December): FR-PRD-1 (the Event
        # Coin
        # SRS v1.1 was never supplied), FR-PRD-2 and FR-PRD-21 (the eligibility hook that 4.6a and 4.6b fill),
        # FR-PRD-5 (the RESULTS_PENDING half is a hook until 4.6f calls it), FR-PRD-14 (the registration
        # checker is 4.6a and 4.6b's), FR-PRD-19 ("report" is FR-ANL-14, 4.14a) and FR-LDG-19 ("stock to
        # inventory" is FR-RDM-14, 4.12). 19 -> 26 holds.
        "FR-PRD-1",
        "FR-PRD-2",
        "FR-PRD-5",
        "FR-PRD-14",
        "FR-PRD-21",
        # Deliberate addition (4.13a plan section 1): FR-ACM-12 and 12c (the form is Team A's) and FR-ACM-14
        # (the per-flow report is 4.14b). 4.13b releases FR-ACM-9: its warden-export half is built and tested.
        "FR-ACM-12",
        "FR-ACM-12c",
        # Deliberate change (4.14b1 B.1): FR-ACM-14 and FR-LDG-18 are released (the per-flow report and the
        # shortfall report are built); FR-ANL-16a, 17, 20, 21 and 23 are held with reasons.
        # Deliberate change (4.14b2): FR-ANL-16a, 17 and 20 are released; 21 (challenges) and 23 (C-2) stay.
        "FR-ANL-21",
        "FR-ANL-23",
        # Deliberate addition (4.11a plan section 1, adoption M-5): FR-TOP-5 (the live-gateway clause is
        # FR-PAY-4's, OD-01) and FR-TOP-22 ("the top-up screen must state" is Team A's). The FR-PAY-7 and
        # FR-PAY-11 reasons are reworded, FR-CNT-13's now names six built rows. 26 -> 28 holds.
        "FR-TOP-5",
        "FR-TOP-22",
        # Deliberate addition (4.6b plan section 1, TD-24): FR-REG-6b (team branch of step 4 is 4.6c).
        # Deliberate addition (4.6e plan section 1, TD-24): the halves of these that belong to later slices
        # (FR-ANL-23 is held under 4.14b1 above).
        "FR-REG-31",
        "FR-API-31a",
        "FR-API-31b",
        # Deliberate change (4.14a1 plan A.1): FR-PRD-19 is released (the active-holds report is built);
        # 4.14a2 releases FR-ANL-5, 6 and FR-SEC-2; FR-ANL-1 (owner's C-1) and 2 (Challenges, 4.9) stay.
        "FR-ANL-1",
        "FR-ANL-2",
        "FR-ANL-12",
        # Deliberate change (4.6f + 4.8c, TD-24): FR-REG-43 (4.6d1), FR-REG-38 (4.6f CP-5), and
        # FR-REG-42 & FR-CFG-17 (4.8c `sidequest.unresolved_flags` provider) are all released.
        # Deliberate change (Phase 4 traceability audit, 2026-12-16): FR-LDG-19 (4.12a returns stock on
        # expiry), FR-PAY-7 and FR-PAY-11 (registration, top-up and accommodation callbacks are tested),
        # FR-REG-4 and FR-REG-6b (4.6c1 team branch is tested), FR-ANL-16a and FR-ANL-17 (order checks 2 and 5
        # and the registration apply are tested) are released.
        # Deliberate change (Phase 4 gap closure, 2026-12-16): NFR-SEC-8 (result upload limited, ED-43),
        # FR-LDG-9 (the redemption-against-stake race) and FR-REG-29 (team on the check-in card) are
        # released.
    }
    assert all(srs_trace.HELD_PARTIAL.values())  # every hold carries its reason
    assert set(srs_trace.HELD_PARTIAL) <= set(srs_doc.reqs)


def test_the_held_acceptance_test_table_is_the_aud_08_list_and_names_only_defined_tests(srs_trace, srs_doc):
    """AUD-08: AT-RBAC-20 needs scope (Phase 4.3 / 4.8); AT-SEC-07 is not held. AT-SEC-01 is held until the
    Phase 7 deployment check (SD-96 / R-1)."""
    # Deliberate change (4.4a plan §12.2, review M-7): AT-PAY-09 (no business event exists until 4.6b) and
    # AT-TOP-11b (the portal warning is proven by Vitest, which srs_trace does not read) join the hold.
    assert set(srs_trace.HELD_PARTIAL_ATS) == {
        "AT-RBAC-20",
        "AT-SEC-01",
        # Deliberate change (4.6b1a): AT-PAY-09 leaves the hold (a real business event now re-proves it).
        "AT-TOP-11b",
        # Deliberate change (4.12a plan section 13.2): + AT-RDM-15, 16, 19, 20. 4 -> 8 held acceptance tests.
        # Deliberate change (4.14a1 plan A.1): + AT-PRD-17 (4.14b). 4.14a2: 01 released, 03 stays (ED-C26).
        "AT-ANL-03",
        # Deliberate addition (evidence audit): the test asserts ED-C26's split, v1.4 says 13 each.
        "AT-REG-06",
        # Deliberate change (4.14b2): AT-PRD-17 (both reports) and AT-ANL-09 (all 17 checks) are released.
        # 4.12b2: AT-RDM-19 released from HELD_PARTIAL_ATS.
        "AT-RDM-15",
        "AT-RDM-16",
        "AT-RDM-20",
        # Deliberate change (4.13a plan section 1): + AT-ACM-06 (the screen is Team A's) and AT-ACM-08 (the
        # report is 4.14b's).
        "AT-ACM-06",
        # Deliberate change (4.14b1): AT-ACM-08 is released; AT-ANL-07 is held.
        "AT-ANL-07",
        # Deliberate change (4.11a plan section 13.3): + AT-TOP-12 (the screen half is Team A's). 8 -> 9.
        "AT-TOP-12",
    }
    assert all(srs_trace.HELD_PARTIAL_ATS.values())
    assert set(srs_trace.HELD_PARTIAL_ATS) <= set(srs_doc.ats)


def test_a_held_acceptance_test_is_capped_at_partial_and_holds_its_requirement_back(srs_trace):
    cit = srs_trace.Citations(full={"AT-1": ["f"], "AT-2": ["f"]}, infra={}, unknown=[], bad_scopes=[])
    held_ats = {"AT-1": "reason"}
    assert srs_trace.at_status("AT-1", cit, held_ats={}) == "Tested"
    assert srs_trace.at_status("AT-1", cit, held_ats=held_ats) == "Partial"  # a full-scope test cites it
    assert srs_trace.at_status("AT-2", cit, held_ats=held_ats) == "Tested"  # others are unaffected
    assert srs_trace.at_status("AT-3", cit, held_ats=held_ats) == "Pending"  # holding adds no evidence
    status = srs_trace.requirement_status
    assert status("R", ["AT-1"], cit, held={}, held_ats={}) == "Tested"
    assert status("R", ["AT-1"], cit, held={}, held_ats=held_ats) == "Partial"
    assert status("R", ["AT-1", "AT-2"], cit, held={}, held_ats=held_ats) == "Partial"
    assert status("R", ["AT-2"], cit, held={}, held_ats=held_ats) == "Tested"


def test_the_default_acceptance_test_hold_applies_when_an_entry_is_added(srs_trace, monkeypatch):
    cit = srs_trace.Citations(full={"AT-1": ["f"]}, infra={}, unknown=[], bad_scopes=[])
    assert srs_trace.at_status("AT-1", cit) == "Tested"
    monkeypatch.setattr(srs_trace, "HELD_PARTIAL_ATS", {"AT-1": "reason"})
    assert srs_trace.at_status("AT-1", cit) == "Partial"
    assert srs_trace.requirement_status("R", ["AT-1"], cit, held={}) == "Partial"
