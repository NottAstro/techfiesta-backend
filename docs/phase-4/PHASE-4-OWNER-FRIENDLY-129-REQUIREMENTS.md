# Phase 4: the 129 open requirements, reviewed one by one

Written for: the festival owner (President) making accept-or-fix decisions, with enough detail for engineers and QA to check each line. Reviewed against commit `afe5529`. Documentation only: no code, test, SRS v1.4, schema or migration was changed, and SRS v1.5 has not been issued.

## 1. How this was reviewed, and its limits

- **Requirement list:** the 129 matrix rows marked Partial (93) or Pending (36) in `docs/REQUIREMENT_TRACEABILITY.md`; the matrix totals 652 (523 tested, 93 partial, 36 pending).
- **SRS wording:** quoted from `docs/TECHFIESTA26-ADMIN-PORTAL-SRS.md` (v1.4, unchanged since its original commit), with the line number. Long clauses are cut at about 800 characters.
- **Test evidence:** every test in `backend/tests` and `backend/tests_committed` carrying an `@pytest.mark.srs("ID")` marker was found by scanning the source at `afe5529`. A test that exists but is not marked with the ID is called out as unmapped, not counted as evidence. Portal tests are not marker-mapped.
- **Depth of review:** I read the matrix row, the linked acceptance tests and their status, and the **names** of every marked test for each requirement, and for the 5 items classed fully tested I read the complete list of test names. I did **not** read every test body. Where a class depends on test bodies I say so. A reader should treat "partially tested" as the safe default.
- **Fully tested** means: the marked tests, by name, cover every clause of the requirement, and every linked acceptance test is Tested. Existence of code never counts.
- **Deliberate holds:** 28 of the 129 are in the project's own `HELD_PARTIAL` list in `scripts/srs_trace.py`, each with a recorded reason. A held item is never classed fully tested here, even if its tests look complete by name. This review first classed four held items (FR-TEAM-9, FR-RBAC-5, FR-RBAC-6, FR-LDG-17) as fully tested and corrected that. `FR-REG-16` and `AT-REG-06` still describe round-up and conflict with the owner-approved cap.

## 1a. Five different things this document keeps apart

1. **Engineering implementation:** does the code do it? ("Implementation status".)
2. **Test verification:** does acceptance evidence prove the whole requirement? ("Do the tests verify...".) Code existing never counts.
3. **Owner or business approval:** a decision by the owner as head of the institution, recorded in the decision register. It is not technical sign-off, a security certification, or authority to deploy.
4. **Institutional, finance or legal approval:** for example the privacy approval reference, merchant agreement, refund agreement, purge approval. Where none is recorded the document says so; none is assumed.
5. **Production readiness:** proof in a real environment (HTTPS, load, backups, rollback). No production environment exists yet, so this is unverified for every requirement.

## 2. Executive summary

- **Counts:** 129 requirements (93 Partial, 36 Pending in the matrix). The earlier provisional figures (11 fully tested, 118 incompletely tested, 5 external, 86 accept, 38 need work) are **superseded**; they were built from text mentions, not acceptance markers.
- **Classification now:** Implemented and fully tested: 5; Implemented but partially tested: 77; Implemented but without mapped acceptance-test evidence: 32; Partially implemented: 1; External responsibility: 5; Cannot be verified yet because an external dependency is unavailable: 9.
- **Recommendation now:** accept for Phase 4: 84; needs work before go-live: 40; external responsibility: 5; defer: 0.
- **Risk:** Critical 0, High 37, Medium 54, Low 38. Of the 37 High-risk items, 36 still need work or evidence; 1 are accepted because fully tested or external.
- **Honest reading:** the code exists for almost everything. What is missing is proof: mapped acceptance tests, load tests, gateway tests, phone tests, and production-environment checks. Nothing is classed as not implemented.
- **Owner action:** see sections 6 to 8; no approval is implied by this document.

## 3. Category summary (totals reconcile to 129)

| Category | Total | Partial | Pending | Fully tested | Partly tested | No mapped evidence | Partly implemented | Not implemented | External | Cannot verify yet | Needs work | High-risk open |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| SideQuest (typing and Mystery Quest) | 17 | 3 | 14 | 0 | 3 | 13 | 0 | 0 | 1 | 0 | 0 | 0 |
| Challenges | 13 | 8 | 5 | 0 | 5 | 6 | 0 | 0 | 0 | 2 | 5 | 5 |
| Identity and signup | 8 | 8 | 0 | 0 | 8 | 0 | 0 | 0 | 0 | 0 | 1 | 1 |
| Teams and team payment | 4 | 1 | 3 | 0 | 1 | 1 | 0 | 0 | 1 | 1 | 1 | 1 |
| API contract and staff mobile use | 12 | 11 | 1 | 2 | 9 | 0 | 0 | 0 | 1 | 0 | 5 | 5 |
| Data integrity rules | 10 | 8 | 2 | 1 | 6 | 3 | 0 | 0 | 0 | 0 | 1 | 1 |
| Platform, deployment and scale | 15 | 6 | 9 | 0 | 3 | 6 | 1 | 0 | 2 | 3 | 8 | 4 |
| Redemption and vendors | 7 | 6 | 1 | 0 | 6 | 1 | 0 | 0 | 0 | 0 | 1 | 1 |
| Registration and check-in | 5 | 5 | 0 | 0 | 5 | 0 | 0 | 0 | 0 | 0 | 1 | 1 |
| Predictions | 5 | 4 | 1 | 0 | 4 | 1 | 0 | 0 | 0 | 0 | 0 | 0 |
| Accommodation | 5 | 5 | 0 | 0 | 4 | 1 | 0 | 0 | 0 | 0 | 0 | 0 |
| Access control | 4 | 4 | 0 | 0 | 4 | 0 | 0 | 0 | 0 | 0 | 3 | 3 |
| Security and privacy | 6 | 6 | 0 | 0 | 5 | 0 | 0 | 0 | 0 | 1 | 6 | 6 |
| Analytics and reports | 4 | 4 | 0 | 0 | 4 | 0 | 0 | 0 | 0 | 0 | 2 | 2 |
| Coin ledger | 3 | 3 | 0 | 1 | 2 | 0 | 0 | 0 | 0 | 0 | 2 | 2 |
| Configuration | 3 | 3 | 0 | 0 | 3 | 0 | 0 | 0 | 0 | 0 | 1 | 1 |
| Top-ups and payments | 5 | 5 | 0 | 0 | 3 | 0 | 0 | 0 | 0 | 2 | 2 | 2 |
| Audit | 2 | 2 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 1 | 1 |
| Content and notifications | 1 | 1 | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| **Total** | **129** | **93** | **36** | **5** | **77** | **32** | **1** | **0** | **5** | **9** | **40** | **36** |

## 4. Requirement-by-requirement review

### SideQuest (typing and Mystery Quest) (17)

#### FR-SQ-3

- **Matrix status:** Pending
- **SRS v1.4 wording (line 1656):** **FR-SQ-3.** The external typing platform is responsible for calculating the result. This system is responsible for receiving, validating, reviewing, storing and rewarding it.
- **In plain words:** The typing platform works out the score; our system only receives, checks, reviews, stores and pays for it.
- **NMIMS TechFiesta example:** Staff upload the typing results file after the Easy-tier session; the portal validates and queues it, and never recalculates WPM.
- **If it fails:** Without this split, our system could disagree with the platform's official scores and cause disputes.
- **Implementation status:** Implemented but without mapped acceptance-test evidence
- **Source location:** No source comment cites this ID. Matrix-listed endpoint: POST /api/staff/sidequest/results/import (SideQuest). Who: Staff (location not independently traced)
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** No acceptance-marked test cites this ID.
- **Do the tests verify the whole requirement?** A test that drives the whole import (receive, validate, review, store, reward) and is mapped to this ID.
- **Risk:** Low
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but without mapped acceptance-test evidence. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Import, validation, review and reward behaviour is built and tested under other names; only the ID mapping is missing.

#### FR-SQ-3c

- **Matrix status:** Pending
- **SRS v1.4 wording (line 1662):** **FR-SQ-3c.** The import pipeline **must** be built so that its **input source is replaceable** — a future platform API pull substituting for file upload **must not** require redesigning attempts, validation, review, leaderboards or rewards (FR-SQ-35).
- **In plain words:** The way results arrive (Excel today) must be swappable for a direct feed later without rebuilding.
- **NMIMS TechFiesta example:** Next year NMIMS gets an API from the typing platform; only the input reader changes.
- **If it fails:** A rebuild would be needed for every platform change.
- **Implementation status:** Implemented but without mapped acceptance-test evidence
- **Source location:** apps/sidequest/importing.py, apps/sidequest/sources.py
- **Acceptance tests (matrix):** AT-SQ-48 (Pending)
- **Test evidence found:** No acceptance-marked test cites this ID.
- **Do the tests verify the whole requirement?** AT-SQ-48 (swap the input source) is Pending in the matrix and no marked test exists.
- **Risk:** Low
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but without mapped acceptance-test evidence. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** The source-reader split is in sidequest/sources.py; a stub-source test exists but is not mapped to this ID.

#### FR-SQ-16

- **Matrix status:** Partial
- **SRS v1.4 wording (line 1722):** **FR-SQ-16.** Where the participant has no `CONFIRMED` SideQuest registration, or is ineligible, or is `SUSPENDED`, check-in **must** be refused with the reason.
- **In plain words:** A student who is not registered, ineligible or suspended cannot be checked in to the typing lab, and is told why.
- **NMIMS TechFiesta example:** A student who never registered for Typing Quest arrives at the lab desk and the proctor sees a clear refusal reason.
- **If it fails:** Unregistered or suspended students could take seats and attempts.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/sidequest/lab.py
- **Acceptance tests (matrix):** AT-SQ-04 (Tested), AT-SQ-05 (Pending)
- **Test evidence found:** 1 marked test(s) in 1 file(s): `tests/sidequest/test_lab_desk.py` (1)
- **Do the tests verify the whole requirement?** AT-SQ-05 (suspended and ineligible refusal) is Pending; only the unregistered refusal (AT-SQ-04) is mapped.
- **Risk:** Medium
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** The refusal path is built and one refusal is mapped; the other two refusal reasons lack a mapped test.

#### FR-SQ-27

- **Matrix status:** Pending
- **SRS v1.4 wording (line 1760):** **FR-SQ-27.** Tiers are played on the external platform. The system does not present typing content.
- **In plain words:** Typing tiers are played on the external platform; our system shows no typing content.
- **NMIMS TechFiesta example:** Students type on the vendor's site; the portal never shows a typing test.
- **If it fails:** None for us; it is a scope boundary.
- **Implementation status:** External responsibility
- **Source location:** No source comment cites this ID. Matrix-listed endpoint: PROPOSED: SideQuest configuration endpoints (TB-36) (SideQuest). Who: Admin, SQ Mgr (§2.4  (location not independently traced)
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** No acceptance-marked test cites this ID.
- **Do the tests verify the whole requirement?** Nothing to test here.
- **Risk:** Low
- **External dependency:** External typing platform
- **Approval and readiness layers:** Engineering: External responsibility. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not applicable (external or documentary).
- **Recommended action:** EXTERNAL RESPONSIBILITY
- **Reason:** The typing content lives on the external platform by design.

#### FR-SQ-28a

- **Matrix status:** Pending
- **SRS v1.4 wording (line 1772):** **FR-SQ-28a.** For v1 the result pipeline **must** be exactly this, and **must not** assume any automated feed: ``` 1. Participant completes the typing activity on the external platform 2. Staff manually prepare or update an Excel file from its results 3. Staff upload the Excel file to the portal 4. The system validates and stores the result 5. The system generates leaderboard rankings 6. After review approval, the participant receives coins ```
- **In plain words:** The six-step v1 flow: play, staff prepare Excel, upload, system validates, rankings, rewards after review.
- **NMIMS TechFiesta example:** After Day 1 Easy tier, staff upload one Excel; rankings appear, coins only after review approval.
- **If it fails:** A break in any step stops results or rewards reaching students.
- **Implementation status:** Implemented but without mapped acceptance-test evidence
- **Source location:** No source comment cites this ID. Matrix-listed endpoint: POST /api/staff/sidequest/results/import (SideQuest). Who: SQ Mgr, Event Coord (S), PROCTO (location not independently traced)
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** No acceptance-marked test cites this ID.
- **Do the tests verify the whole requirement?** No single end-to-end test of the six-step flow with a hand-edited file.
- **Risk:** Medium
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but without mapped acceptance-test evidence. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Each step is built; run one rehearsal with synthetic data before the festival.

#### FR-SQ-28b

- **Matrix status:** Pending
- **SRS v1.4 wording (line 1783):** **FR-SQ-28b.** Step 2 is **manual by design** in v1. The system **must** tolerate a file assembled or edited by hand: it **must not** require a byte-exact vendor export format, and **must** report per-row problems rather than rejecting a whole file for one bad row (FR-SQ-32).
- **In plain words:** A hand-made Excel is acceptable; one bad row is reported but does not reject the whole file.
- **NMIMS TechFiesta example:** A volunteer typo in row 14 is flagged while the other 79 rows import.
- **If it fails:** One typo would block all results.
- **Implementation status:** Implemented but without mapped acceptance-test evidence
- **Source location:** apps/sidequest/columns.py, apps/sidequest/parsing.py
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** No acceptance-marked test cites this ID.
- **Do the tests verify the whole requirement?** Tolerance of a hand-edited file and one bad row is tested under other names, not mapped.
- **Risk:** Low
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but without mapped acceptance-test evidence. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Reader and per-row reporting are built; mapping missing.

#### FR-SQ-28c

- **Matrix status:** Pending
- **SRS v1.4 wording (line 1785):** **FR-SQ-28c.** Step 5 **must** occur on import, from the stored result, so rankings are available before review completes. Step 6 is gated on review approval (FR-CHL-11b) — **rankings are visible before coins are paid.**
- **In plain words:** Rankings are calculated on import so students see them before coins are paid; coins wait for review approval.
- **NMIMS TechFiesta example:** Leaderboard shows rank 1 right after upload; coin payment follows the manager's approval.
- **If it fails:** Students might see coins before review, or no ranks until review ends.
- **Implementation status:** Implemented but without mapped acceptance-test evidence
- **Source location:** No source comment cites this ID. Matrix-listed endpoint: POST /api/staff/sidequest/results/import; GET /api/sidequest/leaderboard?day= (SideQuest). (location not independently traced)
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** No acceptance-marked test cites this ID.
- **Do the tests verify the whole requirement?** No test asserts that ranks are visible before review while coins wait for review.
- **Risk:** Medium
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but without mapped acceptance-test evidence. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Leaderboard and review gating are separate and built; the ordering is by design.

#### FR-SQ-30b

- **Matrix status:** Pending
- **SRS v1.4 wording (line 1804):** **FR-SQ-30b.** A file missing any **minimum required** field **must** be rejected with that field named. A file missing only optional fields **must** import.
- **In plain words:** A file missing a required column is rejected naming the column; missing optional columns still import.
- **NMIMS TechFiesta example:** File without an accuracy column is refused and says accuracy is missing.
- **If it fails:** A bad file could import silently with wrong rankings.
- **Implementation status:** Implemented but without mapped acceptance-test evidence
- **Source location:** apps/sidequest/columns.py, apps/sidequest/errors.py, apps/sidequest/sources.py
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** No acceptance-marked test cites this ID.
- **Do the tests verify the whole requirement?** Missing-column naming is tested under another name; optional-only import not mapped.
- **Risk:** Medium
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but without mapped acceptance-test evidence. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Required-column check is in sidequest/columns.py.

#### FR-SQ-35

- **Matrix status:** Pending
- **SRS v1.4 wording (line 1852):** **FR-SQ-35.** Where the external platform exposes a result API, the system **should** be able to replace file import with a direct API pull without redesigning the attempt, review or reward pipeline. The import pipeline **must** therefore be structured so that its input source is replaceable. > **Note.** Some platforms expose a REST API returning test results directly, which would close the tamper gap entirely — the score would come from the platform's servers rather than a file. HackerRank for Work is one such, requiring a paid account with API access. This is recorded as a future enhancement for whichever platform is chosen, not a requirement, and **not a commitment to any particular vendor** (FR-SQ-3a, Appendix C).
- **In plain words:** Same as FR-SQ-3c: platform API can replace the file upload later.
- **NMIMS TechFiesta example:** A future API pull replaces Excel upload.
- **If it fails:** Rebuild needed later.
- **Implementation status:** Implemented but without mapped acceptance-test evidence
- **Source location:** apps/sidequest/sources.py
- **Acceptance tests (matrix):** AT-SQ-48 (Pending)
- **Test evidence found:** No acceptance-marked test cites this ID.
- **Do the tests verify the whole requirement?** Same as FR-SQ-3c (AT-SQ-48 Pending).
- **Risk:** Low
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but without mapped acceptance-test evidence. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Replaceable source is built; mapping missing.

#### FR-SQ-37

- **Matrix status:** Pending
- **SRS v1.4 wording (line 1874):** **FR-SQ-37.** A failed validation **must** place the submission in `REJECTED` or `REVIEW_REQUIRED` according to the failure, and **must** record which check failed.
- **In plain words:** A failed check puts the result in REJECTED or REVIEW and records which check failed.
- **NMIMS TechFiesta example:** Time looks impossibly fast so it goes to REVIEW with the reason noted.
- **If it fails:** Cheats or errors could be paid automatically.
- **Implementation status:** Implemented but without mapped acceptance-test evidence
- **Source location:** apps/sidequest/routing.py
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** No acceptance-marked test cites this ID.
- **Do the tests verify the whole requirement?** Routing to REJECTED or REVIEW_REQUIRED with the failed check is tested under other names; not mapped.
- **Risk:** Medium
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but without mapped acceptance-test evidence. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Built in sidequest/routing.py.

#### FR-SQ-51b

- **Matrix status:** Pending
- **SRS v1.4 wording (line 1989):** **FR-SQ-51b.** Admin and SideQuest Manager **must** be able to configure an **optional performance threshold per quest and tier** — minimum score, minimum speed, minimum accuracy, or any combination. Where no threshold is configured, approval alone constitutes a pass.
- **In plain words:** Admin/SideQuest Manager may set minimum score, speed or accuracy per tier; no threshold means approval alone passes.
- **NMIMS TechFiesta example:** Easy tier requires at least 90 percent accuracy to pass.
- **If it fails:** Wrong students could pass or fail.
- **Implementation status:** Implemented but without mapped acceptance-test evidence
- **Source location:** apps/sidequest/models/config.py
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** No acceptance-marked test cites this ID.
- **Do the tests verify the whole requirement?** Threshold configuration tests exist but are not mapped to this ID.
- **Risk:** Low
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but without mapped acceptance-test evidence. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Threshold fields are in sidequest/models/config.py.

#### FR-SQ-54

- **Matrix status:** Pending
- **SRS v1.4 wording (line 2001):** **FR-SQ-54.** The Mystery Quest is **part of SideQuest and is in scope for v1.** It is not optional, deferred or a future enhancement. What is configurable is its *content*, not its existence.
- **In plain words:** The Mystery Quest is part of v1; only its content is configurable.
- **NMIMS TechFiesta example:** A sponsor-booth treasure hunt runs alongside typing.
- **If it fails:** Missing feature at launch.
- **Implementation status:** Implemented but without mapped acceptance-test evidence
- **Source location:** apps/access/capabilities.py, apps/sidequest/models/mystery.py, apps/sidequest/mystery.py, apps/sidequest/migrations/0005_mystery.py
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** No acceptance-marked test cites this ID.
- **Do the tests verify the whole requirement?** Mystery configuration tests exist; none is mapped to this ID.
- **Risk:** Low
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but without mapped acceptance-test evidence. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Mystery Quest is built (models, API, review path).

#### FR-SQ-54a

- **Matrix status:** Partial
- **SRS v1.4 wording (line 2003):** **FR-SQ-54a.** The Mystery Quest **must** support its own **difficulty level**, independent of the Typing Quest's tiers — for example Easy, Medium, or Level 2. The level list **must** be Admin-configurable, and each level **must** carry its own coin reward and **may** carry its own attempt limit (FR-SQ-8).
- **In plain words:** Mystery Quest has its own Admin-configured difficulty levels, coin reward and optional attempt limit.
- **NMIMS TechFiesta example:** Level 2 pays 30 coins with two attempts.
- **If it fails:** Wrong rewards or unlimited attempts.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/sidequest/selectors.py, apps/sidequest/views.py
- **Acceptance tests (matrix):** AT-SQ-35a (Pending)
- **Test evidence found:** 1 marked test(s) in 1 file(s): `tests/sidequest/mystery/test_mystery_config_and_api.py` (1)
- **Do the tests verify the whole requirement?** AT-SQ-35a (levels) is Pending; one marked config test.
- **Risk:** Low
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Levels, rewards and attempt limits are built.

#### FR-SQ-55a

- **Matrix status:** Partial
- **SRS v1.4 wording (line 2021):** **FR-SQ-55a.** The system **must** support each of the following Mystery Quest activity kinds, because the verification path differs for each: | Activity kind | How completion is established | |---|---| | **Sponsor booth visit** | Staff or vendor confirmation at the booth | | **Clue-solving task** | Answer submitted in-system and checked against the configured answer | | **Photo submission** | Participant uploads an image; staff review it | | **Session attendance** | QR check-in at the session's event registration (§5.7) | | **Physical activity** | Staff confirmation on the spot | | **Manual staff verification** | A SideQuest Manager, Event Coordinator or Proctor marks it complete, with a reason | | **Excel or file-based result submission** | Staff import a result file, as for the Typing [...]
- **In plain words:** Seven kinds of Mystery activity are supported (booth visit, clue, and so on).
- **NMIMS TechFiesta example:** Visit a sponsor booth and a staff member confirms.
- **If it fails:** Some activity kinds could not run.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/sidequest/mystery_verification.py
- **Acceptance tests (matrix):** AT-SQ-35e (Pending)
- **Test evidence found:** 4 marked test(s) in 1 file(s): `tests/sidequest/mystery/test_mystery_config_and_api.py` (4)
- **Do the tests verify the whole requirement?** Four marked tests cover manual, photo, session-attendance and booth verification; the full seven-kind table is not shown to be exercised kind by kind.
- **Risk:** Low
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Activity kinds are built in sidequest/mystery_verification.py.

#### FR-SQ-55b

- **Matrix status:** Pending
- **SRS v1.4 wording (line 2035):** **FR-SQ-55b.** Each Mystery Quest configuration **must** declare its verification method: `IN_SYSTEM` (automatic, such as a checked answer), `STAFF_VERIFIED`, or `FILE_IMPORT`.
- **In plain words:** Each Mystery configuration declares how completion is verified: automatic, staff, or file import.
- **NMIMS TechFiesta example:** Booth visit uses STAFF_VERIFIED; riddle uses IN_SYSTEM.
- **If it fails:** Wrong verification path.
- **Implementation status:** Implemented but without mapped acceptance-test evidence
- **Source location:** No source comment cites this ID. Matrix-listed endpoint: GET/POST /api/admin/sidequest/mystery/levels; GET/POST /api/admin/sidequest/mystery; GET/P (location not independently traced)
- **Acceptance tests (matrix):** AT-SQ-35e (Pending)
- **Test evidence found:** No acceptance-marked test cites this ID.
- **Do the tests verify the whole requirement?** AT-SQ-35e (verification method) is Pending; no marked test.
- **Risk:** Low
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but without mapped acceptance-test evidence. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** The three verification methods exist in the model.

#### FR-SQ-59a

- **Matrix status:** Pending
- **SRS v1.4 wording (line 2075):** **FR-SQ-59a.** Leaderboard results **must** be calculable **per festival day**, **per SideQuest activity**, and **per difficulty tier**, in that nesting: ``` Festival Day 1 └── Typing Quest — Easy Tier ├── Rank 1 → configured reward ├── Rank 2 → configured reward └── Rank 3 → configured reward ```
- **In plain words:** Rankings are separate per festival day, activity and difficulty tier.
- **NMIMS TechFiesta example:** Day 1 Typing Easy is ranked independently from Day 2.
- **If it fails:** Students could be ranked against the wrong group and paid wrongly.
- **Implementation status:** Implemented but without mapped acceptance-test evidence
- **Source location:** No source comment cites this ID. Matrix-listed endpoint: GET /api/sidequest/leaderboard?day=; POST /api/staff/sidequest/days/:day/settle (SideQuest (location not independently traced)
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** No acceptance-marked test cites this ID.
- **Do the tests verify the whole requirement?** Day, activity and tier separation is tested under other names (isolation and settlement); not mapped.
- **Risk:** Medium
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but without mapped acceptance-test evidence. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** A mistake would mis-rank, so the settlement tests should be mapped before go-live review, but the behaviour exists.

#### FR-SQ-62c

- **Matrix status:** Pending
- **SRS v1.4 wording (line 2071):** **FR-SQ-62c.** Because accuracy and time taken are the ranking basis, both are **minimum required** import fields (FR-SQ-30). A board **must not** be rankable from a file that omits either.
- **In plain words:** Accuracy and time are required import fields; a board cannot be ranked without them.
- **NMIMS TechFiesta example:** File without time taken cannot produce a leaderboard.
- **If it fails:** Rankings built on missing data.
- **Implementation status:** Implemented but without mapped acceptance-test evidence
- **Source location:** apps/sidequest/models/attempts.py
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** No acceptance-marked test cites this ID.
- **Do the tests verify the whole requirement?** Required columns accuracy and time are enforced; no marked test.
- **Risk:** Low
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but without mapped acceptance-test evidence. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Built; mapping missing.

### Challenges (13)

#### FR-CHL-1

- **Matrix status:** Pending
- **SRS v1.4 wording (line 2125):** **FR-CHL-1.** Challenges **must** be organised into **daily pools**. A pool is the set of challenges eligible for assignment on a given day.
- **In plain words:** Challenges are grouped into daily pools.
- **NMIMS TechFiesta example:** The Day 1 pool holds "attend the hackathon", "visit a sponsor booth" and "submit the feedback form"; students are assigned from that day's pool only.
- **If it fails:** Students could be given challenges that are not valid that day.
- **Implementation status:** Implemented but without mapped acceptance-test evidence
- **Source location:** apps/challenges/models.py, apps/challenges/service.py
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** No acceptance-marked test cites this ID.
- **Do the tests verify the whole requirement?** Pool tests exist; none is mapped.
- **Risk:** Low
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but without mapped acceptance-test evidence. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Pools are built in challenges/models.py and service.py.

#### FR-CHL-2

- **Matrix status:** Pending
- **SRS v1.4 wording (line 2127):** **FR-CHL-2.** **Coin Manager and SideQuest Manager may create and maintain** challenge pools and propose rewards and deadlines.
- **In plain words:** Coin Manager and SideQuest Manager can create and maintain pools; proposed rewards and deadlines.
- **NMIMS TechFiesta example:** Coin Manager drafts Day 2 pool; Admin approves.
- **If it fails:** Wrong roles could edit pools.
- **Implementation status:** Implemented but without mapped acceptance-test evidence
- **Source location:** No source comment cites this ID. Matrix-listed endpoint: POST /api/admin/sidequest/pools/:id/submit · /approve; PROPOSED: pool CRUD (TB-36) (Challe (location not independently traced)
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** No acceptance-marked test cites this ID.
- **Do the tests verify the whole requirement?** The role matrix test checks capabilities cell by cell; no test is mapped to pool authoring by these two roles.
- **Risk:** Low
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but without mapped acceptance-test evidence. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Pool routes are role-checked; mapping missing.

#### FR-CHL-5

- **Matrix status:** Pending
- **SRS v1.4 wording (line 2133):** **FR-CHL-5.** Example pool contents, for illustration only — the actual pool is Admin's to define: - Register for a workshop - Attend a scheduled event - Complete a paid activity - Submit a required form - Visit a sponsor booth
- **In plain words:** The list of sample challenges is illustrative; Admin defines the real ones.
- **NMIMS TechFiesta example:** The SRS lists sample challenges: register for a workshop, attend an event, visit a sponsor booth.
- **If it fails:** None; examples only.
- **Implementation status:** Implemented but without mapped acceptance-test evidence
- **Source location:** No source comment cites this ID. Matrix-listed endpoint: POST /api/admin/sidequest/pools/:id/submit · /approve; PROPOSED: pool CRUD (TB-36) (Challe (location not independently traced)
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** No acceptance-marked test cites this ID.
- **Do the tests verify the whole requirement?** Nothing to test: the examples are illustrative.
- **Risk:** Low
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but without mapped acceptance-test evidence. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Illustrative text in the SRS.

#### FR-CHL-6

- **Matrix status:** Pending
- **SRS v1.4 wording (line 2143):** **FR-CHL-6.** Each challenge **must** define: | Field | Notes | |---|---| | Challenge name | | | Description | Shown to the participant | | Eligibility | Who may receive it | | Assignment period | Which day(s) it may be assigned on | | **Acceptance deadline** | By when it must be accepted | | **Completion deadline** | By when it must be completed | | Required event or activity | Reference, where applicable | | **Payment requirement** | Whether completion requires a confirmed payment | | **Registration requirement** | Whether completion requires a confirmed registration | | **Evidence requirement** | Whether completion requires uploaded proof | | **`is_free`** | Whether this challenge is explicitly free (FR-CHL-7e) | | **Acceptance fee** | Whole coins debited on acceptance. 0 only where [...]
- **In plain words:** Each challenge defines name, description, eligibility, period, acceptance deadline, completion deadline and more.
- **NMIMS TechFiesta example:** Challenge with an acceptance cut-off at 6pm.
- **If it fails:** Missing definition fields break assignments.
- **Implementation status:** Implemented but without mapped acceptance-test evidence
- **Source location:** No source comment cites this ID. Matrix-listed endpoint: Field | Notes | |---|---| | Challenge name | | | Description | Shown to the participant | | Eligibility | Who  (location not independently traced)
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** No acceptance-marked test cites this ID.
- **Do the tests verify the whole requirement?** Challenge field tests exist; none is mapped, and the full field list is not asserted in one place.
- **Risk:** Medium
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but without mapped acceptance-test evidence. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Fields are in the challenge definition model.

#### FR-CHL-10a

- **Matrix status:** Pending
- **SRS v1.4 wording (line 2206):** **FR-CHL-10a.** The participant receives the final challenge reward **only after every configured requirement is verified** (FR-CHL-24). Accepting and paying the fee buys the attempt, not the reward. > **Recorded change and rationale.** SQCE v1.1 fixed this at 5 coins debited on acceptance against a 50-coin completion reward — net +45 on success, −5 on failure. That fee existed to make acceptance carry a cost, so participants did not accept everything and abandon it. Making it configurable preserves the option: the festival can open with the fee at 0 and raise it if accept-and-abandon becomes a problem. Admin and SideQuest Manager decide.
- **In plain words:** The reward is paid only after every requirement is verified; accepting and paying a fee only buys the attempt.
- **NMIMS TechFiesta example:** Student accepts with 5-coin fee but never submits evidence: fee kept, no reward.
- **If it fails:** Rewards paid for unfinished work.
- **Implementation status:** Implemented but without mapped acceptance-test evidence
- **Source location:** No source comment cites this ID. Matrix-listed endpoint: POST /api/challenges/:id/accept; POST /api/admin/sidequest/pools/:id/approve (Challenges). (location not independently traced)
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** No acceptance-marked test cites this ID.
- **Do the tests verify the whole requirement?** The reward-only-after-verification rule is tested under FR-CHL-24; this ID has no own test.
- **Risk:** Medium
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but without mapped acceptance-test evidence. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Covered by the FR-CHL-24 tests.

#### FR-CHL-19

- **Matrix status:** Partial
- **SRS v1.4 wording (line 2280):** **FR-CHL-19.** Where the challenge requires registration or payment, the participant **must** complete those requirements **before the completion deadline**.
- **In plain words:** Registration or payment prerequisites must be completed before the challenge deadline.
- **NMIMS TechFiesta example:** Challenge requires paying for the workshop before 5pm.
- **If it fails:** Students might get a reward for a requirement met late.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/audit/actions.py, apps/challenges/judge.py
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** 28 marked test(s) in 3 file(s): `tests/challenges/test_conditions.py` (16); `tests/challenges/test_followups.py` (11); `tests/challenges/test_participation.py` (1)
- **Do the tests verify the whole requirement?** Registration and payment prerequisites are tested with the fake gateway only; no linked AT.
- **Risk:** High
- **External dependency:** Payment gateway (deferred)
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: Provider not chosen (OD-01). Institutional or legal approval: Merchant agreement not recorded. Production readiness: Not verified: no production environment exists.
- **Recommended action:** NEEDS WORK BEFORE GO-LIVE
- **Reason:** Real-gateway behaviour cannot be proven until a provider is chosen, and this is High risk. (High-risk rule: not accepted without complete evidence.)

#### FR-CHL-20

- **Matrix status:** Partial
- **SRS v1.4 wording (line 2282):** **FR-CHL-20.** **Payment satisfying a challenge must be webhook-confirmed before the deadline** (FR-PAY-5). A client-side payment success page **must not** satisfy it. Late, failed, cancelled, expired or unverified payment means the challenge **fails** and **no reward is issued**. > **Worked example.** A challenge requires registering and paying for an event by 09:00. > - Acceptance must occur before 09:00 > - Registration must be completed before 09:00 > - Payment must be **gateway-confirmed** before 09:00 > - A browser showing "payment successful" at 08:59 with the webhook arriving at 09:02 is a **failure** > - No challenge reward is issued
- **In plain words:** Payment for a challenge counts only if the gateway confirms it before the deadline; the browser success page is not enough.
- **NMIMS TechFiesta example:** Student sees the success page but the webhook arrives after deadline: no reward.
- **If it fails:** Rewards for unconfirmed payments.
- **Implementation status:** Cannot be verified yet because an external dependency is unavailable
- **Source location:** No source comment cites this ID. Matrix-listed endpoint: POST /api/webhooks/payment (Challenges). Who: Gateway → System (location not independently traced)
- **Acceptance tests (matrix):** AT-CHL-12 (Partial), AT-CHL-13 (Partial)
- **Test evidence found:** 30 marked test(s) in 3 file(s): `tests/challenges/test_conditions.py` (16); `tests/challenges/test_review_fixes.py` (10); `tests/challenges/test_reward_recheck.py` (4)
- **Do the tests verify the whole requirement?** Webhook-confirmed payment is tested with the fake adapter; AT-CHL-12 and AT-CHL-13 are Partial.
- **Risk:** High
- **External dependency:** Payment gateway (deferred)
- **Approval and readiness layers:** Engineering: Cannot be verified yet because an external dependency is unavailable. Test verification: incomplete (see above). Owner approval: Provider not chosen (OD-01). Institutional or legal approval: Merchant agreement not recorded. Production readiness: Not verified: no production environment exists.
- **Recommended action:** NEEDS WORK BEFORE GO-LIVE
- **Reason:** Cannot be verified against a real gateway; High risk. (High-risk rule: not accepted without complete evidence.)

#### FR-CHL-21

- **Matrix status:** Partial
- **SRS v1.4 wording (line 2291):** **FR-CHL-21.** A successful payment satisfying a challenge **must** be linked to both the participant and the challenge assignment. **Duplicate payment callbacks must not create duplicate rewards** (FR-PAY-7).
- **In plain words:** A successful payment is linked to the participant and the assignment; duplicate callbacks make no duplicate reward.
- **NMIMS TechFiesta example:** A student pays a challenge fee and the gateway sends the payment confirmation twice; the system pays one reward and links the payment to that student and that challenge.
- **If it fails:** A repeated callback could pay a reward twice or credit the wrong student.
- **Implementation status:** Cannot be verified yet because an external dependency is unavailable
- **Source location:** No source comment cites this ID. Matrix-listed endpoint: POST /api/webhooks/payment (Challenges). Who: System (location not independently traced)
- **Acceptance tests (matrix):** AT-CHL-14 (Partial)
- **Test evidence found:** 16 marked test(s) in 1 file(s): `tests/challenges/test_conditions.py` (16)
- **Do the tests verify the whole requirement?** Duplicate-callback handling is tested with the fake adapter; AT-CHL-14 is Partial.
- **Risk:** High
- **External dependency:** Payment gateway (deferred)
- **Approval and readiness layers:** Engineering: Cannot be verified yet because an external dependency is unavailable. Test verification: incomplete (see above). Owner approval: Provider not chosen (OD-01). Institutional or legal approval: Merchant agreement not recorded. Production readiness: Not verified: no production environment exists.
- **Recommended action:** NEEDS WORK BEFORE GO-LIVE
- **Reason:** Cannot be verified against a real gateway; High risk. (High-risk rule: not accepted without complete evidence.)

#### FR-CHL-22

- **Matrix status:** Partial
- **SRS v1.4 wording (line 2293):** **FR-CHL-22.** Where the challenge requires evidence, the participant **must** upload it before the completion deadline, and it **must** be reviewed by a SideQuest Manager or Event Coordinator before the reward issues.
- **In plain words:** Evidence must be uploaded before the deadline and reviewed by a manager before reward.
- **NMIMS TechFiesta example:** Student uploads a booth photo; manager approves it.
- **If it fails:** Rewards without checked proof.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/challenges/participant_views.py, apps/challenges/submissions.py, apps/challenges/verification.py, apps/challenges/migrations/0007_evidence_and_reward_guards.py
- **Acceptance tests (matrix):** AT-CHL-18 (Partial)
- **Test evidence found:** 8 marked test(s) in 1 file(s): `tests/challenges/test_evidence_routes.py` (8)
- **Do the tests verify the whole requirement?** AT-CHL-18 is Partial; eight marked evidence tests exist.
- **Risk:** Medium
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Evidence upload and review are built; remaining AT gap is mapping.

#### FR-CHL-24

- **Matrix status:** Partial
- **SRS v1.4 wording (line 2299):** **FR-CHL-24.** A challenge reward **must** issue **only when every configured condition is verified**.
- **In plain words:** A reward issues only when every configured condition is verified.
- **NMIMS TechFiesta example:** A challenge needs a booth photo and a paid workshop; the reward waits until both are verified.
- **If it fails:** Coins could be paid for half-finished challenges.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/challenges/rewards.py
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** 30 marked test(s) in 3 file(s): `tests/challenges/test_conditions.py` (16); `tests/challenges/test_review_fixes.py` (10); `tests/challenges/test_reward_recheck.py` (4)
- **Do the tests verify the whole requirement?** 30 marked tests cover deadline, payment, evidence and review conditions; no AT is linked.
- **Risk:** Medium
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Behaviour looks well covered; not confirmed against every clause.

#### FR-CHL-25

- **Matrix status:** Partial
- **SRS v1.4 wording (line 2301):** **FR-CHL-25.** The reward transaction **must** include: | Field | |---| | Participant ID | | Challenge ID | | **Challenge configuration version** | | Assignment ID | | Completion evidence reference | | Verification actor (staff ID, or `SYSTEM` for automatic verification) | | Timestamp | | Unique Transaction ID | | **Idempotency key** |
- **In plain words:** The reward record carries participant, challenge, config version, assignment, evidence, verifier, time, and ID.
- **NMIMS TechFiesta example:** Months later an auditor opens a reward and sees the student, the challenge, which version of its rules applied, who approved the photo and when.
- **If it fails:** A disputed reward could not be explained or defended.
- **Implementation status:** Implemented but without mapped acceptance-test evidence
- **Source location:** apps/challenges/migrations/0007_evidence_and_reward_guards.py
- **Acceptance tests (matrix):** AT-CHL-15 (Partial)
- **Test evidence found:** No acceptance-marked test cites this ID.
- **Do the tests verify the whole requirement?** No marked test asserts every field of the reward record.
- **Risk:** Medium
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but without mapped acceptance-test evidence. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Reward fields and guards are in migration 0007 and challenges/rewards.py.

#### FR-CHL-26

- **Matrix status:** Partial
- **SRS v1.4 wording (line 2315):** **FR-CHL-26.** A completed challenge **must** be rewarded **exactly once**. Enforced by idempotency key, constructed on the assignment — `CHALLENGE_REWARD:assignment:<assignment-id>`.
- **In plain words:** A completed challenge is rewarded exactly once, enforced by an idempotency key.
- **NMIMS TechFiesta example:** Two managers click Approve at once: one reward.
- **If it fails:** Double coin payout.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/challenges/apps.py, apps/challenges/models.py, apps/challenges/rewards.py
- **Acceptance tests (matrix):** AT-CHL-15 (Partial)
- **Test evidence found:** 29 marked test(s) in 3 file(s): `tests/challenges/test_conditions.py` (16); `tests_committed/test_sidequest_challenge_cancellation_races.py` (4); `tests_committed/test_sidequest_challenge_condition_races.py` (9)
- **Do the tests verify the whole requirement?** AT-CHL-15 is Partial; the exactly-once rule has marked and race tests but the AT is not closed.
- **Risk:** High
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** NEEDS WORK BEFORE GO-LIVE
- **Reason:** High risk (double payout); close the AT mapping before go-live. (High-risk rule: not accepted without complete evidence.)

#### FR-CHL-27

- **Matrix status:** Partial
- **SRS v1.4 wording (line 2317):** **FR-CHL-27.** A `REJECTED`, `EXPIRED` or `FAILED` challenge **must never** later be rewarded, whatever subsequent state changes occur.
- **In plain words:** A rejected, expired or failed challenge can never be rewarded later.
- **NMIMS TechFiesta example:** Expired challenge cannot be revived by a late approval.
- **If it fails:** Coins for failed challenges.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/challenges/migrations/0004_assignment_guards.py
- **Acceptance tests (matrix):** AT-CHL-10 (Partial)
- **Test evidence found:** 2 marked test(s) in 2 file(s): `tests/challenges/test_late_approval.py` (1); `tests/challenges/test_participation.py` (1)
- **Do the tests verify the whole requirement?** AT-CHL-10 is Partial; only two marked tests.
- **Risk:** High
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** NEEDS WORK BEFORE GO-LIVE
- **Reason:** High risk (reward after failure); add the late-satisfaction scenario test. (High-risk rule: not accepted without complete evidence.)

### Identity and signup (8)

#### FR-TEAM-2

- **Matrix status:** Partial
- **SRS v1.4 wording (line 1393):** **FR-TEAM-2.** Signup **must** begin by asking whether the applicant is an NMIMS student.
- **In plain words:** Signup first asks whether the applicant is an NMIMS student.
- **NMIMS TechFiesta example:** New user picks NMIMS or external.
- **If it fails:** Wrong signup form.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/accounts/services/signup.py
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** 3 marked test(s) in 1 file(s): `tests/security/test_signup_routes.py` (3)
- **Do the tests verify the whole requirement?** Only the route-split tests are mapped.
- **Risk:** Low
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Signup routes are separated.

#### FR-TEAM-3

- **Matrix status:** Partial
- **SRS v1.4 wording (line 1395):** **FR-TEAM-3.** For an NMIMS applicant, the system **must** collect: | Field | Required | Validation | |---|---|---| | Full name | yes | Minimum 2 characters | | College email | yes | Valid email format | | **SAP ID** | yes | 8 to 12 digits, numeric, **unique across the platform** | | Mobile number | yes | 10-digit Indian mobile, first digit 6–9 | | Campus | yes | From the Admin-maintained campus list | | Programme | no | Free text | | Year of study | yes | 1st–5th year or Postgraduate | | Password | yes | Minimum 8 characters | | Gender | conditional | Required only for accommodation (§12.3) |
- **In plain words:** NMIMS applicants give name, college email, SAP ID, mobile; SAP ID unique.
- **NMIMS TechFiesta example:** SAP ID 12345678901 registers once only.
- **If it fails:** Duplicate or invalid accounts.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/accounts/models.py, apps/accounts/passwords.py, apps/accounts/serializers.py, apps/festival/models.py
- **Acceptance tests (matrix):** AT-ACC-08 (Tested)
- **Test evidence found:** 16 marked test(s) in 6 file(s): `tests/accounts/test_account_model.py` (2); `tests/accounts/test_campus_other.py` (5); `tests/accounts/test_identity_schema.py` (1); `tests/accounts/test_profile.py` (3); and 2 more file(s)
- **Project's own recorded reason for holding this Partial** (`scripts/srs_trace.py`, HELD_PARTIAL): AUD-08: its only acceptance test (AT-ACC-08) proves the SAP ID digit count. The campus must come 'from the Admin-maintained campus list', and no Admin campus management exists until Phase 4.1 (OD-14); the conditional gender field is untested.
- **Do the tests verify the whole requirement?** SAP ID rules are tested; field-by-field validation is not shown in one test.
- **Risk:** Medium
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Built in accounts/models.py and serializers.

#### FR-TEAM-4

- **Matrix status:** Partial
- **SRS v1.4 wording (line 1409):** **FR-TEAM-4.** On submission, the account is created in `PENDING_OTP` and an **OTP is sent to the college email address**. The account becomes `ACTIVE` only on successful OTP verification.
- **In plain words:** Account starts PENDING_OTP; becomes ACTIVE only after the college-email OTP.
- **NMIMS TechFiesta example:** Student enters the emailed code.
- **If it fails:** Unverified accounts active.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/accounts/services/signup.py, apps/notifications/templates.py
- **Acceptance tests (matrix):** AT-ACC-01 (Partial), AT-ACC-02 (Tested)
- **Test evidence found:** 11 marked test(s) in 6 file(s): `tests/accounts/test_campus_other.py` (1); `tests/accounts/test_integrity_mapping.py` (5); `tests/accounts/test_pending_state_routes.py` (1); `tests/accounts/test_profile_reverification.py` (1); and 2 more file(s)
- **Do the tests verify the whole requirement?** AT-ACC-01 is Partial, AT-ACC-02 Tested.
- **Risk:** Medium
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** OTP flow built and tested broadly.

#### FR-TEAM-8

- **Matrix status:** Partial
- **SRS v1.4 wording (line 1419):** **FR-TEAM-8.** An applicant who is **not** an NMIMS student **must** be presented a separate form. Their submission **must** create an account in `PENDING_OTP`, and **must** be queued as an **approval request only once the email address has been verified by OTP**.
- **In plain words:** External applicants use a separate form and join the approval queue only after email verification.
- **NMIMS TechFiesta example:** Visitor from another college verifies OTP, then waits for approval.
- **If it fails:** Unverified people in the queue.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/accounts/serializers.py, apps/accounts/services/approval.py, apps/accounts/views.py
- **Acceptance tests (matrix):** AT-ACC-10 (Partial)
- **Test evidence found:** 7 marked test(s) in 3 file(s): `tests/accounts/test_pending_state_routes.py` (1); `tests/accounts/test_profile.py` (1); `tests/accounts/test_signup_external.py` (5)
- **Do the tests verify the whole requirement?** AT-ACC-10 is Partial.
- **Risk:** Medium
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** External flow built; approval queue entry after OTP tested.

#### FR-TEAM-9

- **Matrix status:** Partial
- **SRS v1.4 wording (line 1427):** **FR-TEAM-9.** The external form **must** collect: | Field | Required | |---|---| | Full name | yes | | Email | yes | | Mobile number | yes | | College / institution name | yes | | City | yes | | Year of study | yes | | Programme | no | | **College ID card upload** | yes | | Password | yes | | Gender | conditional — required only for accommodation (§12.3) |
- **In plain words:** External form collects name, email, mobile, college, city, year and a college ID card upload.
- **NMIMS TechFiesta example:** Visitor uploads their ID card image.
- **If it fails:** Admin cannot verify identity.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/accounts/models.py, apps/accounts/serializers.py, apps/accounts/storage.py
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** 3 marked test(s) in 1 file(s): `tests/accounts/test_signup_external.py` (3)
- **Project's own recorded reason for holding this Partial** (`scripts/srs_trace.py`, HELD_PARTIAL): TD-24: the external signup tests prove the required fields, but the SRS makes the gender field conditional (required only for accommodation, SRS L1440), which is untested until Phase 4.13 (OD-15); held with FR-TEAM-3, which has the same clause.
- **Do the tests verify the whole requirement?** Required fields, optional programme and gender are tested, but the project holds this Partial because the gender field is conditional (required only for accommodation, SRS L1440) and untested for that case.
- **Risk:** High
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: Institutional privacy approval for ID documents not recorded. Production readiness: Not verified: no production environment exists.
- **Recommended action:** NEEDS WORK BEFORE GO-LIVE
- **Reason:** Held Partial by the project itself (srs_trace HELD_PARTIAL); risk is High because ID documents are personal data. (High-risk rule: not accepted without complete evidence.)

#### FR-TEAM-11

- **Matrix status:** Partial
- **SRS v1.4 wording (line 1444):** **FR-TEAM-11.** Admin **must** have a queue of pending external requests — those in `PENDING_APPROVAL`, so email-verified — showing all submitted details and the uploaded ID, with **Approve** and **Reject** actions and a reason field.
- **In plain words:** Admin sees pending external requests with details and ID, and can approve or reject with a reason.
- **NMIMS TechFiesta example:** Admin approves a visitor after viewing the ID.
- **If it fails:** Cannot admit externals.
- **Implementation status:** Implemented but partially tested
- **Source location:** admin-portal/src/api/approvals.ts, admin-portal/src/pages/approvals/ExternalApprovals.tsx, apps/accounts/models.py, apps/accounts/serializers.py
- **Acceptance tests (matrix):** AT-ACC-10 (Partial)
- **Test evidence found:** 5 marked test(s) in 2 file(s): `tests/accounts/test_owner_rulings_cpz.py` (2); `tests/accounts/test_signup_external.py` (3)
- **Do the tests verify the whole requirement?** AT-ACC-10 is Partial; queue and ID download tested.
- **Risk:** Medium
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: Institutional privacy approval for ID documents not recorded. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Approve and reject with reason tested via approval routes.

#### FR-TEAM-16

- **Matrix status:** Partial
- **SRS v1.4 wording (line 1454):** **FR-TEAM-16.** External participants have **no SAP ID**. Every identity check, team invitation and staff lookup that accepts a SAP ID **must** equally accept a **Unique User ID** (§6.3), so that external participants are first-class throughout.
- **In plain words:** External participants have no SAP ID; everywhere a SAP ID works, a Unique User ID must too.
- **NMIMS TechFiesta example:** Team leader invites an external teammate by Unique User ID.
- **If it fails:** Externals excluded from teams.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/accounts/identifiers.py, apps/accounts/models.py, apps/accounts/services/login.py
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** 2 marked test(s) in 2 file(s): `tests/accounts/test_identity_schema.py` (1); `tests/accounts/test_login.py` (1)
- **Do the tests verify the whole requirement?** Sign-in by email, SAP ID or Unique User ID tested; team invitation and staff lookup by Unique User ID are not mapped.
- **Risk:** Medium
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Lookup supports both identifiers.

#### FR-TEAM-18

- **Matrix status:** Partial
- **SRS v1.4 wording (line 1521):** **FR-TEAM-18.** The Unique User ID **must** be stable for the life of the account, **must** be displayed on the participant's dashboard, and **must** be safe to share with a team leader who needs to invite them.
- **In plain words:** The Unique User ID is stable, shown on the dashboard, and shareable.
- **NMIMS TechFiesta example:** Leader copies the ID from a teammate's dashboard.
- **If it fails:** Teams cannot be formed.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/accounts/identifiers.py, apps/accounts/services/profile.py
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** 2 marked test(s) in 2 file(s): `tests/accounts/test_profile.py` (1); `tests/accounts/test_profile_reverification.py` (1)
- **Project's own recorded reason for holding this Partial** (`scripts/srs_trace.py`, HELD_PARTIAL): AUD-08: the SRS gives it no acceptance test. The only full-scope evidence (the AT-ACC-15 test in test_profile_reverification.py, which also cites FR-TEAM-18) proves the Unique User ID stays the same through an email change. 'Displayed on the participant's dashboard' (Team A) and 'safe to share with a team leader' are not yet proven.
- **Do the tests verify the whole requirement?** Unique ID stability tested; dashboard display not asserted.
- **Risk:** Low
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Exposed in the me endpoint.

### Teams and team payment (4)

#### FR-TEAM-34

- **Matrix status:** Pending
- **SRS v1.4 wording (line 1592):** **FR-TEAM-34.** Consequently an all-external team is led by an external participant, and **external participants may be team leaders** and pay for their own team.
- **In plain words:** An all-external team is led by an external member who pays for the team.
- **NMIMS TechFiesta example:** Three external students form a team led by one of them.
- **If it fails:** Externals could not lead.
- **Implementation status:** Implemented but without mapped acceptance-test evidence
- **Source location:** No source comment cites this ID. Matrix-listed endpoint: POST /api/teams/:id/members; DELETE /api/teams/:id/members/:memberId (Teams). Who: Partici (location not independently traced)
- **Acceptance tests (matrix):** AT-TEAM-07 (Pending)
- **Test evidence found:** No acceptance-marked test cites this ID.
- **Do the tests verify the whole requirement?** AT-TEAM-07 is Pending; no marked test.
- **Risk:** Medium
- **External dependency:** Team checkout is off
- **Approval and readiness layers:** Engineering: Implemented but without mapped acceptance-test evidence. Test verification: incomplete (see above). Owner approval: Team checkout is off by owner instruction. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** External leaders are allowed in code; end-to-end payment cannot run while checkout is off.

#### FR-TEAM-40

- **Matrix status:** Partial
- **SRS v1.4 wording (line 1606):** **FR-TEAM-40.** Admin **must** set a **roster lock timestamp** per event (§4.3). It **may** differ from the registration-close timestamp.
- **In plain words:** Admin sets a roster lock time per event that may differ from registration close.
- **NMIMS TechFiesta example:** Roster locks at noon; registration closes at 6pm.
- **If it fails:** Roster edits after the lock.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/events/lifecycle.py
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** 1 marked test(s) in 1 file(s): `tests/events/test_team_live_rule.py` (1)
- **Do the tests verify the whole requirement?** One marked test covers the live-before-lock rule; roster-lock time independence is not asserted.
- **Risk:** Medium
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Lock time field is in the event model.

#### FR-TEAM-46

- **Matrix status:** Pending
- **SRS v1.4 wording (line 1622):** **FR-TEAM-46.** **The team leader pays the entire event fee for the team.** The system **must not** split a fee across members or collect from members individually.
- **In plain words:** The leader pays the whole team fee; the system never splits or collects from members.
- **NMIMS TechFiesta example:** Leader pays Rs 500 for a team of four.
- **If it fails:** Partial payments from members would break the model.
- **Implementation status:** Cannot be verified yet because an external dependency is unavailable
- **Source location:** apps/registrations/invitations.py
- **Acceptance tests (matrix):** AT-TEAM-20 (Pending)
- **Test evidence found:** No acceptance-marked test cites this ID.
- **Do the tests verify the whole requirement?** AT-TEAM-20 is Pending; team checkout is disabled by a code constant.
- **Risk:** High
- **External dependency:** Payment gateway and team checkout (off by owner instruction)
- **Approval and readiness layers:** Engineering: Cannot be verified yet because an external dependency is unavailable. Test verification: incomplete (see above). Owner approval: Team checkout is off by owner instruction; enabling needs a decision. Institutional or legal approval: Merchant agreement not recorded. Production readiness: Not verified: no production environment exists.
- **Recommended action:** NEEDS WORK BEFORE GO-LIVE
- **Reason:** Cannot be verified end to end until checkout is enabled with a gateway; High risk. (High-risk rule: not accepted without complete evidence.)

#### FR-TEAM-47

- **Matrix status:** Pending
- **SRS v1.4 wording (line 1624):** **FR-TEAM-47.** How members reimburse their leader is outside the system. The system records one payment, by the leader, for the team.
- **In plain words:** Members reimburse the leader outside the system.
- **NMIMS TechFiesta example:** Teammates pay the leader by UPI themselves.
- **If it fails:** None for the system.
- **Implementation status:** External responsibility
- **Source location:** No source comment cites this ID. Matrix-listed endpoint: POST /api/payments/initiate (Teams). Who: Participant (team leader) (location not independently traced)
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** No acceptance-marked test cites this ID.
- **Do the tests verify the whole requirement?** Nothing to test.
- **Risk:** Low
- **External dependency:** Outside the system
- **Approval and readiness layers:** Engineering: External responsibility. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not applicable (external or documentary).
- **Recommended action:** EXTERNAL RESPONSIBILITY
- **Reason:** Reimbursement is outside the system by SRS design.

### API contract and staff mobile use (12)

#### FR-API-2

- **Matrix status:** Partial
- **SRS v1.4 wording (line 3043):** **FR-API-2.** Endpoints **must** fall into three access classes: | Class | Authentication | Examples | |---|---|---| | **Public** | None | Festival info, events, schedule, sponsors, speakers, FAQ, announcements | | **Participant** | Participant session | Registration, teams, coins, challenges, predictions, top-up, redemption, accommodation | | **Staff** | Staff session, role-checked | Admin configuration, check-in, proctoring, result import, reports |
- **In plain words:** Endpoints fall into public, participant and staff classes.
- **NMIMS TechFiesta example:** Anyone may read the FAQ; only a signed-in student may register; only staff may open the check-in tools.
- **If it fails:** Private data could be reachable without signing in.
- **Implementation status:** Implemented but partially tested
- **Source location:** No source comment cites this ID. Matrix-listed endpoint: Class | Authentication | Examples | |---|---|---| | **Public** | None | Festival info, events, schedule, spons (location not independently traced)
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** 6 marked test(s) in 1 file(s): `tests/security/test_route_registry.py` (6)
- **Do the tests verify the whole requirement?** Route-registry tests prove the anonymous set exactly; the participant and staff classes are covered by other registry tests.
- **Risk:** Medium
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Built and registry-checked.

#### FR-API-3

- **Matrix status:** Partial
- **SRS v1.4 wording (line 3051):** **FR-API-3.** Every state-changing request **must** be authorised server-side against the caller's role and permissions (FR-RBAC-3). Endpoint path or UI visibility **must never** be the access control.
- **In plain words:** Every change is authorised on the server, regardless of what the screen shows.
- **NMIMS TechFiesta example:** A volunteer calling the admin API directly is refused.
- **If it fails:** Privilege escalation.
- **Implementation status:** Implemented but partially tested
- **Source location:** No source comment cites this ID. Matrix-listed endpoint: All endpoints (API (cross-cutting)). Who: Server-side role and permission check on every s (location not independently traced)
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** 1 marked test(s) in 1 file(s): `tests/core/test_settings.py` (1)
- **Do the tests verify the whole requirement?** One marked test (API closed by default); the admin role walk and route registries exist but are not mapped.
- **Risk:** High
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** NEEDS WORK BEFORE GO-LIVE
- **Reason:** High risk; map the existing role-walk and registry tests so this ID has direct evidence. (High-risk rule: not accepted without complete evidence.)

#### FR-API-9

- **Matrix status:** Partial
- **SRS v1.4 wording (line 3075):** **FR-API-9.** Monetary amounts **must** be integers in **paise**. Coin amounts **must** be integers.
- **In plain words:** Money is whole paise; coins are whole numbers.
- **NMIMS TechFiesta example:** A Rs 500 fee is stored as 50000 paise and 10 coins as 10, never 499.99 or 10.5.
- **If it fails:** Rounding errors would make totals and ledgers disagree.
- **Implementation status:** Implemented and fully tested
- **Source location:** apps/core/fields.py, apps/events/models.py
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** 1 marked test(s) in 1 file(s): `tests/core/test_api_contract.py` (1)
- **Do the tests verify the whole requirement?** Money and coin fields accept only non-negative integers.
- **Risk:** Medium
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented and fully tested. Test verification: complete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Built and tested at the API layer; storage is covered by FR-DATA-19.

#### FR-API-10

- **Matrix status:** Partial
- **SRS v1.4 wording (line 3077):** **FR-API-10.** Public content endpoints **must** be cacheable, with cache headers and ETags, because they are hit by every visitor on every page load. Event and festival data **must** survive a traffic spike without degrading registration (NFR-API-1).
- **In plain words:** Public content is cacheable with cache headers and ETags.
- **NMIMS TechFiesta example:** Thousands of visitors open the festival schedule on registration day; the pages come from cache with ETags instead of hitting the database each time.
- **If it fails:** The public site could slow down exactly when registration opens.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/core/public_content.py
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** 29 marked test(s) in 7 file(s): `tests/content/test_circuit_breaker.py` (4); `tests/content/test_content_images.py` (1); `tests/content/test_cookie_cache_middleware.py` (1); `tests/content/test_public_content_caching.py` (9); and 3 more file(s)
- **Project's own recorded reason for holding this Partial** (`scripts/srs_trace.py`, HELD_PARTIAL): 4.2a CS-22 (TD-24), reworded by 4.2b EF-16: every public route built so far, the event feed and the schedule included, is cacheable with strong ETags and 304s; announcements joined it in 4.7b1, and 'survive a traffic spike' needs load evidence (AT-SYS-04, Phase 6).
- **Do the tests verify the whole requirement?** Cache, ETag and 304 behaviour tested; the traffic-spike claim is unmeasured.
- **Risk:** Medium
- **External dependency:** Load-test environment
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Caching built; performance is covered by NFR-API-1.

#### FR-API-19a

- **Matrix status:** Partial
- **SRS v1.4 wording (line 3158):** **FR-API-19a.** The system **must** expose a **pre-checkout validation** endpoint, `POST /api/registrations/validate`, which runs every check in §5.2.1 and returns the computed total **without** creating an order or reserving capacity. The frontend uses it on the review step so the participant sees the total and any problem before committing.
- **In plain words:** A pre-checkout validation endpoint shows the total without reserving anything.
- **NMIMS TechFiesta example:** A student reviewing a three-event checkout sees the total before paying, and nothing is reserved until they confirm.
- **If it fails:** Students could pay a different amount from what they expected, or lose seats just by previewing.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/registrations/checkout.py, apps/registrations/views.py
- **Acceptance tests (matrix):** AT-REG-03i (Pending)
- **Test evidence found:** 1 marked test(s) in 1 file(s): `tests/registrations/test_team_checkout.py` (1)
- **Do the tests verify the whole requirement?** AT-REG-03i Pending; validate writes nothing is tested.
- **Risk:** Medium
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Endpoint built.

#### FR-API-20c

- **Matrix status:** Partial
- **SRS v1.4 wording (line 3195):** **FR-API-20c.** `GET /api/orders/:id` **must** return the order, its state, its line items and each child registration's current state, so the frontend can show that two events confirmed while one awaits teammates.
- **In plain words:** Order detail shows each child registration state.
- **NMIMS TechFiesta example:** Two events confirmed while one awaits teammates.
- **If it fails:** Confusing order status.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/registrations/serializers.py, apps/registrations/views.py
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** 2 marked test(s) in 2 file(s): `tests/registrations/test_order_reads.py` (1); `tests/registrations/test_permissions_inputs.py` (1)
- **Do the tests verify the whole requirement?** Order detail and own-order isolation tested.
- **Risk:** Low
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Built.

#### FR-API-27

- **Matrix status:** Partial
- **SRS v1.4 wording (line 3245):** **FR-API-27.** `POST /api/redemptions` **must** be refused where available balance is insufficient, stock is zero, the vendor is suspended, or the configured coin expiry has passed — each with a distinct error code (§15.5).
- **In plain words:** Redemption refused with distinct codes for low balance, no stock, vendor suspended, or coins expired.
- **NMIMS TechFiesta example:** Last T-shirt gone: refused with out-of-stock.
- **If it fails:** Wrong or confusing refusals.
- **Implementation status:** Implemented but partially tested
- **Source location:** No source comment cites this ID. Matrix-listed endpoint: POST /api/redemptions (Redemption). Who: Participant (own) (location not independently traced)
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** 5 marked test(s) in 2 file(s): `tests/redemption/test_redemption_flow.py` (2); `tests/redemption/test_redemption_hardening.py` (3)
- **Do the tests verify the whole requirement?** Suspended participant and suspended stall refusal tested; insufficient balance, zero stock and expired coins each with a distinct code are not mapped.
- **Risk:** High
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** NEEDS WORK BEFORE GO-LIVE
- **Reason:** High risk; add a test per code. (High-risk rule: not accepted without complete evidence.)

#### FR-API-28

- **Matrix status:** Partial
- **SRS v1.4 wording (line 3288):** **FR-API-28.** The system **must** distinguish at least these failure kinds by `code`: | Code | Meaning | |---|---| | `VALIDATION_FAILED` | Payload failed schema or field validation | | `ACCOUNT_NOT_ACTIVE` | Caller's account is not `ACTIVE` | | `OTP_INVALID` / `OTP_EXPIRED` | OTP verification failed | | `OTP_PURPOSE_MISMATCH` | A signup OTP was offered for a reset, or vice versa (FR-TEAM-15j) | | `PASSWORD_MISMATCH` | The two new-password entries differ (FR-TEAM-15d) | | `RESET_TOKEN_INVALID` / `RESET_TOKEN_EXPIRED` | The short-lived reset token is unusable | | `PASSWORD_CHANGE_REQUIRED` | The account is in a restricted security state and **must** set or change its password first. Returned by **every** protected endpoint (FR-RBAC-14o) | | `PASSWORD_SETUP_PENDING` | A setup link was [...]
- **In plain words:** Errors use distinct codes (validation, inactive account, OTP...).
- **NMIMS TechFiesta example:** Wrong OTP returns OTP_INVALID.
- **If it fails:** Front-end cannot react properly.
- **Implementation status:** Implemented and fully tested
- **Source location:** apps/core/errors.py
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** 1 marked test(s) in 1 file(s): `tests/core/test_api_contract.py` (1)
- **Do the tests verify the whole requirement?** The catalogue is asserted to equal SRS section 15.5 plus approved additions.
- **Risk:** Low
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented and fully tested. Test verification: complete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Built and tested.

#### FR-API-29

- **Matrix status:** Partial
- **SRS v1.4 wording (line 3338):** **FR-API-29.** Every rule Team A's form enforces **must** be independently enforced server-side. The frontend's validation is a convenience for the user, never a guarantee to the backend (NFR-SEC-6). Specifically, the server **must** re-check: | Rule | Frontend behaviour today | |---|---| | At least one event selected | Step 1 blocks Next | | Name minimum length | Step 2 | | Email format | Step 2 | | Indian mobile format | Step 2 | | Campus from the valid list | Step 2 | | Year of study present | Step 2 | | **Event-specific year eligibility** | Hardcoded for Aspire Quest; must come from configuration (§4.4) | | **Sub-game selection where an exhibit requires one** | Hardcoded for Tech Arena | | **Team size limits** | A frontend heuristic: largest team size among selected events, defaulting [...]
- **In plain words:** Every frontend rule is re-checked on the server.
- **NMIMS TechFiesta example:** Team size over the limit is refused even if the form allowed it.
- **If it fails:** Bypassing the form.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/accounts/serializers.py, apps/registrations/selection.py
- **Acceptance tests (matrix):** AT-SEC-02 (Pending)
- **Test evidence found:** 5 marked test(s) in 3 file(s): `tests/accounts/test_campus_other.py` (2); `tests/accounts/test_signup_nmims.py` (2); `tests/registrations/test_checkout.py` (1)
- **Do the tests verify the whole requirement?** Several server-side rules tested; the rule-by-rule table in the SRS is not fully mapped.
- **Risk:** High
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** NEEDS WORK BEFORE GO-LIVE
- **Reason:** High risk; map each rule or add the missing ones. (High-risk rule: not accepted without complete evidence.)

#### FR-API-31

- **Matrix status:** Pending
- **SRS v1.4 wording (line 3378):** **FR-API-31.** Until items 1, 2, 3 and 10 are implemented on the frontend, registration **cannot** function end to end. They are the critical path for launch. ---
- **In plain words:** Registration cannot work end to end until Team A finishes frontend items 1, 2, 3 and 10.
- **NMIMS TechFiesta example:** Frontend must call the checkout endpoints.
- **If it fails:** Participants cannot register at all.
- **Implementation status:** External responsibility
- **Source location:** No source comment cites this ID. Matrix-listed endpoint: §15.7 items 1, 2, 3 and 10 (Team A frontend) (API (cross-cutting)). Who: Team A (frontend  (location not independently traced)
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** No acceptance-marked test cites this ID.
- **Do the tests verify the whole requirement?** Nothing to test in this repository.
- **Risk:** Medium
- **External dependency:** Team A frontend
- **Approval and readiness layers:** Engineering: External responsibility. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not applicable (external or documentary).
- **Recommended action:** EXTERNAL RESPONSIBILITY
- **Reason:** Frontend is Team A's.

#### FR-API-31a

- **Matrix status:** Partial
- **SRS v1.4 wording (line 3280):** **FR-API-31a.** Staff endpoints used on the day — check-in scanning, lab check-in, attempt start, redemption confirmation — **must** be usable from a **mobile web browser** on a volunteer's own phone, including camera-based QR scanning with a manual-entry fallback for every scan.
- **In plain words:** Staff scan pages must work on a volunteer's phone browser with camera QR and manual fallback.
- **NMIMS TechFiesta example:** Volunteer scans a QR at the gate on their own phone.
- **If it fails:** Gate queues stall.
- **Implementation status:** Implemented but partially tested
- **Source location:** admin-portal/src/components/scanner/ScanOrEnter.tsx, admin-portal/src/pages/checkin/Checkin.tsx, apps/attendance/views.py
- **Acceptance tests (matrix):** AT-API-02 (Partial)
- **Test evidence found:** 1 marked test(s) in 1 file(s): `tests/sidequest/mystery/test_mystery_config_and_api.py` (1)
- **Project's own recorded reason for holding this Partial** (`scripts/srs_trace.py`, HELD_PARTIAL): 4.6e plan section 1 (TD-24): check-in is proven; lab check-in, attempt start and redemption are 4.8 and 4.12.
- **Do the tests verify the whole requirement?** AT-API-02 is Partial; no on-device camera test exists.
- **Risk:** High
- **External dependency:** Real phones and Team A scanner pages
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** NEEDS WORK BEFORE GO-LIVE
- **Reason:** High risk; test on real phones. (High-risk rule: not accepted without complete evidence.)

#### FR-API-31b

- **Matrix status:** Partial
- **SRS v1.4 wording (line 3282):** **FR-API-31b.** Every staff endpoint that scans or looks up a participant **must** degrade to manual key entry (SAP ID or Unique User ID), so a failed camera or an unreadable code never blocks a queue. > **Builder's call (B-28).** §15 listed only public and participant endpoints, while §5.7, §7.4 and §11.4 all describe staff actions. These are the minimum set those sections imply. The mobile-web requirement is called out because volunteers will not be issued devices, and a desktop-only Admin Portal would be unusable at a check-in desk.
- **In plain words:** Every scan flow falls back to typing a SAP ID or Unique User ID.
- **NMIMS TechFiesta example:** A volunteer's phone camera fails at the gate, so they type the student's SAP ID and check them in.
- **If it fails:** A broken camera would stop the queue.
- **Implementation status:** Implemented but partially tested
- **Source location:** admin-portal/src/pages/checkin/Checkin.tsx, admin-portal/src/pages/sidequest/LabDesk.tsx, apps/attendance/views.py
- **Acceptance tests (matrix):** AT-API-01 (Pending)
- **Test evidence found:** 4 marked test(s) in 4 file(s): `tests/attendance/test_manual_lookup_reads.py` (1); `tests/attendance/test_scan.py` (1); `tests/sidequest/mystery/test_mystery_config_and_api.py` (1); `tests/sidequest/test_lab_desk.py` (1)
- **Project's own recorded reason for holding this Partial** (`scripts/srs_trace.py`, HELD_PARTIAL): 4.6e plan section 1 (TD-24): the check-in degraded mode (key lookup and key check-in) is proven; the lab, attempt and redemption degraded modes are 4.8 and 4.12.
- **Do the tests verify the whole requirement?** AT-API-01 is Pending; lookup by SAP ID and Unique ID tested in check-in and lab.
- **Risk:** High
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** NEEDS WORK BEFORE GO-LIVE
- **Reason:** High risk; map a manual-fallback test for every scan flow. (High-risk rule: not accepted without complete evidence.)

### Data integrity rules (10)

#### FR-DATA-2d

- **Matrix status:** Pending
- **SRS v1.4 wording (line 3613):** **FR-DATA-2d.** A unique constraint **must** prevent two `ACTIVE` reservations for the same order and event.
- **In plain words:** The database blocks two ACTIVE reservations for the same order and event.
- **NMIMS TechFiesta example:** Double-click checkout reserves one seat.
- **If it fails:** Duplicate seat holds.
- **Implementation status:** Implemented but without mapped acceptance-test evidence
- **Source location:** apps/registrations/models.py
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** No acceptance-marked test cites this ID.
- **Do the tests verify the whole requirement?** The constraint registrations_reservation_one_active exists; no marked test.
- **Risk:** Medium
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but without mapped acceptance-test evidence. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Constraint present in registrations/models.py.

#### FR-DATA-11d

- **Matrix status:** Pending
- **SRS v1.4 wording (line 3727):** **FR-DATA-11d.** A constraint **must** enforce the `is_free` invariant: `is_free = true` requires `acceptance_fee = 0`; `is_free = false` requires `acceptance_fee > 0`. A definition satisfying neither **must not** be storable in an `APPROVED` pool (FR-CHL-7f). **ChallengeAssignment**: `id`, `participant_id`, `challenge_definition_id`, `pool_version`, `festival_day`, `state` (§8.6), `assigned_at`, `accepted_at`, `acceptance_fee_entry_id`, `payment_id`, `registration_id`, `evidence_ref`, `verified_by`, `verified_at`, `reward_entry_id`, `terms_snapshot`.
- **In plain words:** A challenge free flag must match its fee.
- **NMIMS TechFiesta example:** An Admin cannot save a challenge marked free that also has a 5-coin fee.
- **If it fails:** Contradictory challenges could be approved and charge the wrong participants.
- **Implementation status:** Implemented but without mapped acceptance-test evidence
- **Source location:** apps/challenges/models.py, apps/challenges/migrations/0002_guards.py
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** No acceptance-marked test cites this ID.
- **Do the tests verify the whole requirement?** The is_free check exists in challenges/migrations/0002_guards.py; no marked test.
- **Risk:** Medium
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but without mapped acceptance-test evidence. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Built; mapping missing.

#### FR-DATA-12

- **Matrix status:** Partial
- **SRS v1.4 wording (line 3733):** **FR-DATA-12.** A unique constraint **must** prevent two reward entries for one assignment (FR-CHL-26).
- **In plain words:** The database blocks two reward rows for one assignment.
- **NMIMS TechFiesta example:** Two managers approve the same evidence at the same moment; the database allows only one reward row for that assignment.
- **If it fails:** A student could be paid twice.
- **Implementation status:** Implemented but without mapped acceptance-test evidence
- **Source location:** apps/challenges/migrations/0007_evidence_and_reward_guards.py
- **Acceptance tests (matrix):** AT-CHL-15 (Partial)
- **Test evidence found:** No acceptance-marked test cites this ID.
- **Do the tests verify the whole requirement?** The unique constraint exists in migration 0007; AT-CHL-15 is Partial and no marked test names this ID.
- **Risk:** High
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but without mapped acceptance-test evidence. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** NEEDS WORK BEFORE GO-LIVE
- **Reason:** High risk; add a direct test of the database refusing a second reward row. (High-risk rule: not accepted without complete evidence.)

#### FR-DATA-13

- **Matrix status:** Partial
- **SRS v1.4 wording (line 3749):** **FR-DATA-13.** Stock decrement **must** occur under a row lock on `InventoryItem` inside the redemption transaction (FR-RDM-21).
- **In plain words:** Stock is decreased under a row lock inside the redemption transaction.
- **NMIMS TechFiesta example:** Two students redeem the last T-shirt in the same second; the stock row is locked so exactly one succeeds.
- **If it fails:** Stock could go negative and two students be promised one item.
- **Implementation status:** Implemented and fully tested
- **Source location:** apps/redemption/models.py, apps/redemption/services/inventory.py
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** 4 marked test(s) in 3 file(s): `tests/redemption/test_redemption_flow.py` (1); `tests/redemption/test_redemption_schema.py` (2); `tests_committed/test_redemption_races.py` (1)
- **Do the tests verify the whole requirement?** Last-unit race tests, row-lock tests and counter-schema tests.
- **Risk:** High
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented and fully tested. Test verification: complete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Built and tested; risk High because stock integrity.

#### FR-DATA-18

- **Matrix status:** Partial
- **SRS v1.4 wording (line 3779):** **FR-DATA-18.** Configuration **must** be versioned. Every settled record referencing configuration **must** store the version or the effective values that governed it (FR-CFG-15).
- **In plain words:** Configuration is versioned and settled records store the version.
- **NMIMS TechFiesta example:** Challenge reward stores the config version.
- **If it fails:** History unexplainable.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/festival/models.py, apps/festival/service.py, apps/festival/views.py, apps/notifications/models.py
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** 13 marked test(s) in 7 file(s): `tests/accounts/test_identity_privileges.py` (1); `tests/festival/test_config_api.py` (2); `tests/festival/test_config_service.py` (4); `tests/festival/test_festival_schema.py` (3); and 3 more file(s)
- **Do the tests verify the whole requirement?** Versioned config and stale-version refusal tested; the settled-record version links are tested in some modules only.
- **Risk:** Medium
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Built for settings and challenges.

#### FR-DATA-19

- **Matrix status:** Partial
- **SRS v1.4 wording (line 3783):** **FR-DATA-19.** Every monetary value **must** be stored as an integer in paise. Every coin value **must** be stored as an integer. Floating-point types **must not** be used for either.
- **In plain words:** No floats for money or coins.
- **NMIMS TechFiesta example:** Every fee and coin amount is stored as a whole number, never a decimal.
- **If it fails:** Totals could drift by fractions and fail reconciliation.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/core/fields.py
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** 1 marked test(s) in 1 file(s): `tests/core/test_api_contract.py` (1)
- **Do the tests verify the whole requirement?** Only the API-contract field test is mapped; no scan proves no floating-point column.
- **Risk:** Medium
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Integer fields used throughout.

#### FR-DATA-20

- **Matrix status:** Partial
- **SRS v1.4 wording (line 3785):** **FR-DATA-20.** Every timestamp **must** be stored with timezone information. Festival-day derivation **must** use Asia/Kolkata (FR-SQ-12).
- **In plain words:** Timestamps keep timezone; festival days use India time.
- **NMIMS TechFiesta example:** A reward at 00:05 on Day 2 India time counts as Day 2 even if the server runs in another timezone.
- **If it fails:** Leaderboards and daily limits could be applied to the wrong day.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/analytics/reports/common.py, apps/events/schedule.py, apps/events/serializers.py
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** 3 marked test(s) in 3 file(s): `tests/accounts/test_account_model.py` (1); `tests/core/test_settings.py` (1); `tests/events/test_public_schedule.py` (1)
- **Do the tests verify the whole requirement?** Timezone-aware storage is asserted only on the account model; the Asia/Kolkata setting and festival-day conversion are tested.
- **Risk:** Medium
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Built; not shown for every table.

#### FR-DATA-21

- **Matrix status:** Partial
- **SRS v1.4 wording (line 3787):** **FR-DATA-21.** Soft deletion **must** be used for configuration entities that settled records reference — events, challenge definitions, inventory items — so that history remains explicable. Hard deletion of such a record **must** be refused where it is referenced.
- **In plain words:** Events, challenges, items that history uses are soft-deleted.
- **NMIMS TechFiesta example:** An archived event stays on old registrations and redemptions so history still explains itself.
- **If it fails:** Deleting an event could make old coin movements unexplainable.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/events/service.py, apps/redemption/migrations/0001_initial.py
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** 6 marked test(s) in 4 file(s): `tests/events/test_event_crud_api.py` (2); `tests/events/test_exhibits_api.py` (2); `tests/redemption/test_redemption_admin.py` (1); `tests/redemption/test_redemption_guards.py` (1)
- **Do the tests verify the whole requirement?** Archive-not-delete tested for events, exhibits and items; challenge definitions are not shown.
- **Risk:** Low
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Built for the main entities.

#### FR-DATA-22

- **Matrix status:** Partial
- **SRS v1.4 wording (line 3789):** **FR-DATA-22.** Every table whose rows are created by a user action **must** carry `created_at` and, where mutable, `updated_at`.
- **In plain words:** Tables carry created and updated times.
- **NMIMS TechFiesta example:** Every registration and ledger row records when it was created, so staff can reconstruct a timeline.
- **If it fails:** Investigations would lack timestamps.
- **Implementation status:** Implemented but partially tested
- **Source location:** No source comment cites this ID. Matrix-listed endpoint: — (Data (cross-cutting)). Who: — (location not independently traced)
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** 1 marked test(s) in 1 file(s): `tests/accounts/test_account_model.py` (1)
- **Do the tests verify the whole requirement?** One account model test; other tables not asserted.
- **Risk:** Low
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Convention applied in models.

#### FR-DATA-24

- **Matrix status:** Partial
- **SRS v1.4 wording (line 3793):** **FR-DATA-24.** The database **must** enforce referential integrity with foreign keys. Application-level-only relationships **must not** be relied on for correctness. ---
- **In plain words:** Foreign keys are enforced.
- **NMIMS TechFiesta example:** A redemption cannot point to a stall that does not exist.
- **If it fails:** Orphan records could corrupt reports and balances.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/events/config_versions.py, apps/festival/models.py
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** 3 marked test(s) in 2 file(s): `tests/accounts/test_account_model.py` (1); `tests/audit/test_audit_references.py` (2)
- **Do the tests verify the whole requirement?** Account references and audit delete protection tested.
- **Risk:** Low
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Foreign keys are real constraints.

### Platform, deployment and scale (15)

#### FR-SYS-1

- **Matrix status:** Pending
- **SRS v1.4 wording (line 80):** **FR-SYS-1.** The system **must** expose all participant-facing functionality as a JSON API consumed by Team A's frontend. Team B builds no participant-facing UI.
- **In plain words:** All participant features are exposed as a JSON API.
- **NMIMS TechFiesta example:** Team A's website shows the schedule and registration by calling the JSON API.
- **If it fails:** There would be nothing for the public website to call.
- **Implementation status:** Implemented but without mapped acceptance-test evidence
- **Source location:** No source comment cites this ID. Matrix-listed endpoint: All participant-facing endpoints (§15.3–§15.4) (Platform (cross-cutting)). Who: — (location not independently traced)
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** No acceptance-marked test cites this ID.
- **Do the tests verify the whole requirement?** No test; the claim is structural.
- **Risk:** Low
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but without mapped acceptance-test evidence. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** All participant functions are JSON endpoints.

#### FR-SYS-2

- **Matrix status:** Pending
- **SRS v1.4 wording (line 82):** **FR-SYS-2.** The system **must** provide its own administrative user interface (the Admin Portal) for Admin, Coin Manager, SideQuest Manager, Event Coordinator, Volunteer and Vendor roles. This UI is Team B's responsibility and is not part of Team A's scope. The boundary in one line: **Team B owns the facts, Team A owns their presentation.**
- **In plain words:** Team B provides the Admin Portal.
- **NMIMS TechFiesta example:** Admin, Coin Manager and Volunteers use the Admin Portal built by Team B.
- **If it fails:** Staff would have no tool to run the festival.
- **Implementation status:** Implemented but without mapped acceptance-test evidence
- **Source location:** No source comment cites this ID. Matrix-listed endpoint: All participant-facing endpoints (§15.3–§15.4) (Platform (cross-cutting)). Who: — (location not independently traced)
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** No acceptance-marked test cites this ID.
- **Do the tests verify the whole requirement?** Portal tests exist but none is mapped.
- **Risk:** Low
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but without mapped acceptance-test evidence. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** The Admin Portal is built and has its own test suite.

#### FR-SYS-3

- **Matrix status:** Partial
- **SRS v1.4 wording (line 96):** **FR-SYS-3.** The system **must** be implemented as a single application with a single primary database. SideQuest, the coin ledger, registration, accommodation and content management share one transactional boundary. **Consequence.** Because the coin ledger is in-process, every coin movement triggered by SideQuest, registration, prediction settlement or redemption **must** occur inside a single database transaction with its originating business event (§3.3). There is no eventual consistency anywhere in the coin economy.
- **In plain words:** One application and one database.
- **NMIMS TechFiesta example:** A coin credit and the registration that earns it either both happen or neither does, because they share one database.
- **If it fails:** A crash could give coins without a registration or the reverse.
- **Implementation status:** Implemented but partially tested
- **Source location:** No source comment cites this ID. Matrix-listed endpoint: — (Platform (cross-cutting)). Who: — (location not independently traced)
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** 1 marked test(s) in 1 file(s): `tests/core/test_settings.py` (1)
- **Do the tests verify the whole requirement?** One test asserts one primary database.
- **Risk:** Low
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Single application and database.

#### FR-SYS-7

- **Matrix status:** Pending
- **SRS v1.4 wording (line 4432):** **FR-SYS-7.** Any deployment **must** be rollback-capable. Because the ledger and audit log are append-only, a rollback of application code **must not** require deleting ledger or audit rows.
- **In plain words:** Deployments must be rollback-capable; rollbacks must not delete ledger or audit rows.
- **NMIMS TechFiesta example:** Bad release is rolled back safely.
- **If it fails:** Data loss on rollback.
- **Implementation status:** Cannot be verified yet because an external dependency is unavailable
- **Source location:** No source comment cites this ID. Matrix-listed endpoint: — (Platform (deployment)). Who: — (location not independently traced)
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** No acceptance-marked test cites this ID.
- **Do the tests verify the whole requirement?** No rollback rehearsal.
- **Risk:** Medium
- **External dependency:** Production deployment process
- **Approval and readiness layers:** Engineering: Cannot be verified yet because an external dependency is unavailable. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** NEEDS WORK BEFORE GO-LIVE
- **Reason:** Cannot be verified until a deployment exists.

#### FR-SYS-8

- **Matrix status:** Pending
- **SRS v1.4 wording (line 4434):** **FR-SYS-8.** Database migrations **must** be forward-only in effect: a migration that cannot be reversed without data loss **must** be applied only outside registration and festival hours, with a verified backup taken immediately beforehand. ---
- **In plain words:** Irreversible migrations only outside festival hours with a verified backup.
- **NMIMS TechFiesta example:** A one-way database change is applied at night, after a verified backup, never during registration.
- **If it fails:** A failed change at peak time could lose data with no way back.
- **Implementation status:** Cannot be verified yet because an external dependency is unavailable
- **Source location:** No source comment cites this ID. Matrix-listed endpoint: — (Platform (deployment)). Who: — (location not independently traced)
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** No acceptance-marked test cites this ID.
- **Do the tests verify the whole requirement?** No backup-then-migrate rehearsal.
- **Risk:** Medium
- **External dependency:** Production deployment process
- **Approval and readiness layers:** Engineering: Cannot be verified yet because an external dependency is unavailable. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** NEEDS WORK BEFORE GO-LIVE
- **Reason:** Cannot be verified until a deployment exists.

#### FR-SYS-9

- **Matrix status:** Partial
- **SRS v1.4 wording (line 253):** **FR-SYS-9.** The system **must not** implement offline queueing. Every staff action requires connectivity at the moment it is taken. The fallbacks below exist for an individual device or connection failing, not for a venue without connectivity.
- **In plain words:** No offline queueing; staff need connectivity.
- **NMIMS TechFiesta example:** The gate scanner needs the internet; if the phone drops offline the volunteer uses another device instead of the system queueing scans.
- **If it fails:** Delayed queued scans could create duplicate check-ins.
- **Implementation status:** Implemented but partially tested
- **Source location:** admin-portal/src/pages/sidequest/Retrospective.tsx, apps/redemption/views.py, apps/sidequest/lab.py
- **Acceptance tests (matrix):** AT-RDM-20 (Pending), AT-SYS-01 (Tested)
- **Test evidence found:** 3 marked test(s) in 3 file(s): `tests/redemption/test_at_rdm_14_reconciliation.py` (1); `tests/redemption/test_redemption_flow.py` (1); `tests/sidequest/test_sidequest_schema.py` (1)
- **Do the tests verify the whole requirement?** No offline queue is asserted for staff routes; AT-RDM-20 Pending.
- **Risk:** Low
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** By design nothing is queued.

#### FR-SYS-10

- **Matrix status:** Partial
- **SRS v1.4 wording (line 255):** **FR-SYS-10.** Every staff action taken on the day **must** have a documented **manual fallback** for use when connectivity or a device fails: | Action | Fallback | |---|---| | Event check-in | Manual check-in with mandatory reason, entered later (FR-REG-32) | | QR scan (any) | Manual entry of SAP ID or Unique User ID (FR-API-31b) | | SideQuest attempt start | Paper record of participant, terminal and time, entered by a SideQuest Manager when connectivity returns, flagged as retrospectively entered and requiring review before reward | | Redemption | **None. Redemption stops.** A stall **must not** hand over goods against an unrecorded promise |
- **In plain words:** Every staff action has a documented manual fallback.
- **NMIMS TechFiesta example:** If the QR scanner breaks, the coordinator uses manual check-in with a written reason, entered when the system is back.
- **If it fails:** Staff would not know what to do when a device fails.
- **Implementation status:** Partially implemented
- **Source location:** admin-portal/src/pages/sidequest/Retrospective.tsx, apps/redemption/views.py
- **Acceptance tests (matrix):** AT-RDM-20 (Pending)
- **Test evidence found:** 2 marked test(s) in 2 file(s): `tests/redemption/test_redemption_flow.py` (1); `tests/sidequest/test_lab_desk.py` (1)
- **Do the tests verify the whole requirement?** A written fallback table for every staff action is not confirmed; manual check-in and retrospective entry exist.
- **Risk:** Medium
- **External dependency:** Operations documentation
- **Approval and readiness layers:** Engineering: Partially implemented. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** NEEDS WORK BEFORE GO-LIVE
- **Reason:** Needs the staff manual and a check of each action.

#### FR-SYS-12

- **Matrix status:** Pending
- **SRS v1.4 wording (line 104):** **FR-SYS-12.** No requirement in this document **must** depend on a particular language, framework, database product, ORM or hosting platform. Every requirement here is stack-agnostic, and the document remains valid whichever stack is chosen.
- **In plain words:** The SRS stays stack-agnostic.
- **NMIMS TechFiesta example:** The SRS is written so it still applies if the team had picked a different language or database.
- **If it fails:** None; this is a document property.
- **Implementation status:** External responsibility
- **Source location:** No source comment cites this ID. Matrix-listed endpoint: — (Platform (cross-cutting)). Who: — (location not independently traced)
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** No acceptance-marked test cites this ID.
- **Do the tests verify the whole requirement?** Nothing to test.
- **Risk:** Low
- **External dependency:** Document wording
- **Approval and readiness layers:** Engineering: External responsibility. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not applicable (external or documentary).
- **Recommended action:** EXTERNAL RESPONSIBILITY
- **Reason:** Documentary.

#### FR-SYS-13

- **Matrix status:** Pending
- **SRS v1.4 wording (line 106):** **FR-SYS-13.** *(Superseded — see Appendix A.)* The technology stack has since been accepted (Django 5.2 LTS, Python 3.12/3.13, managed PostgreSQL 17 or 18, Celery + Redis). The document's status line now reads *"Functionally baselined; payment gateway selection and merchant onboarding pending"*; this section will be rewritten with the accepted stack once the gateway is onboarded. The table below records **candidate options and the constraints that bear on them**, for use in the later discussion. It is **not** a recommendation, not a shortlist, and nothing in it is selected: | Layer | Recommendation | Rationale | |---|---|---| | Database | PostgreSQL | ACID transactions and `SELECT … FOR UPDATE` row locking for the ledger; unique constraints for idempotency keys; `JSONB` for Admin-defined [...]
- **In plain words:** Superseded clause on technology stack.
- **NMIMS TechFiesta example:** The SRS records that the stack was later chosen (Django, PostgreSQL, Celery with Redis).
- **If it fails:** None; the clause is superseded.
- **Implementation status:** External responsibility
- **Source location:** No source comment cites this ID. Matrix-listed endpoint: — (Platform (cross-cutting)). Who: — (location not independently traced)
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** No acceptance-marked test cites this ID.
- **Do the tests verify the whole requirement?** Nothing to test.
- **Risk:** Low
- **External dependency:** Document wording
- **Approval and readiness layers:** Engineering: External responsibility. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not applicable (external or documentary).
- **Recommended action:** EXTERNAL RESPONSIBILITY
- **Reason:** Superseded clause.

#### NFR-SYS-1

- **Matrix status:** Partial
- **SRS v1.4 wording (line 116):** **NFR-SYS-1.** Whatever stack is chosen **must** provide: multi-statement ACID transactions with row-level locking; a stable public HTTPS endpoint for webhook delivery; and scheduled/background job execution (for expiry sweeps, daily settlement and leaderboard rollover).
- **In plain words:** Needs ACID DB, stable HTTPS webhook endpoint, and scheduled jobs.
- **NMIMS TechFiesta example:** The hosting provides a database with locking, a public HTTPS address for the payment callback, and a scheduler for nightly jobs.
- **If it fails:** Coin expiry, daily settlement and payment confirmation could silently not run.
- **Implementation status:** Cannot be verified yet because an external dependency is unavailable
- **Source location:** No source comment cites this ID. Matrix-listed endpoint: — (Platform (cross-cutting)). Who: — (location not independently traced)
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** 2 marked test(s) in 2 file(s): `tests/core/test_celery.py` (1); `tests/core/test_platform_capabilities.py` (1)
- **Do the tests verify the whole requirement?** Local container tests show locking and Celery; the production hosting is not provisioned.
- **Risk:** Medium
- **External dependency:** Production hosting
- **Approval and readiness layers:** Engineering: Cannot be verified yet because an external dependency is unavailable. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** NEEDS WORK BEFORE GO-LIVE
- **Reason:** Cannot be verified until hosting exists.

#### NFR-SYS-2

- **Matrix status:** Partial
- **SRS v1.4 wording (line 220):** **NFR-SYS-2.** The system **must** support: | Figure | Value | Status | |---|---|---| | Total participant accounts | **2,000** | Confirmed | | Total event registrations | **5,000** | Confirmed | | Peak concurrent users | **300** | Confirmed | | Expected registrations | **at least 1,000** | Confirmed | | Peak request rate on public content endpoints | 100 requests/second | *Assumption, derived from 300 concurrent users* | | SideQuest attempts per day | 400 | *Assumption* | | Redemptions across the festival | 3,000 | *Assumption* | | Ledger entries across the festival | 50,000 | *Assumption, derived from the confirmed figures above* |
- **In plain words:** System must handle 2,000 accounts, 5,000 registrations, 300 concurrent users.
- **NMIMS TechFiesta example:** On registration day 300 students use the site at once, with 2,000 accounts and 5,000 registrations over the festival.
- **If it fails:** The site could slow down or fail under real load.
- **Implementation status:** Implemented but without mapped acceptance-test evidence
- **Source location:** No source comment cites this ID. Matrix-listed endpoint: Figure | Value | Status | |---|---|---| | Total participant accounts | **2,000** | Confirmed | | Total event r (location not independently traced)
- **Acceptance tests (matrix):** AT-SYS-02 (Pending)
- **Test evidence found:** 1 marked test(s) in 1 file(s): `tests_committed/test_registration_races.py` (1)
- **Do the tests verify the whole requirement?** One race test with production timeouts; no test at 300 concurrent users.
- **Risk:** High
- **External dependency:** Load-test environment
- **Approval and readiness layers:** Engineering: Implemented but without mapped acceptance-test evidence. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** NEEDS WORK BEFORE GO-LIVE
- **Reason:** High risk; run a load test. (High-risk rule: not accepted without complete evidence.)

#### NFR-SYS-2a

- **Matrix status:** Pending
- **SRS v1.4 wording (line 233):** **NFR-SYS-2a.** Traffic **must** be expected to spike at each of these points, and each **must** remain responsive under the figures above: | Spike | |---| | **Registration opening** | | **Payment** — combined checkouts and gateway callbacks | | **Event check-in** — QR scanning at venue entrances | | **SideQuest sessions** — lab check-in and attempt start during operating hours | | **QR redemption** — stall activity |
- **In plain words:** Each spike (registration open, payment, check-in, lab, redemption) must stay responsive.
- **NMIMS TechFiesta example:** Registration opens at 10:00 and hundreds click at once; later hundreds check in at the gate within minutes.
- **If it fails:** Spikes at the busiest moments could cause failures or queues.
- **Implementation status:** Implemented but without mapped acceptance-test evidence
- **Source location:** No source comment cites this ID. Matrix-listed endpoint: Spike | |---| | **Registration opening** | | **Payment** — combined checkouts and gateway callbacks | | **Even (location not independently traced)
- **Acceptance tests (matrix):** AT-SYS-03 (Pending)
- **Test evidence found:** No acceptance-marked test cites this ID.
- **Do the tests verify the whole requirement?** No spike test.
- **Risk:** High
- **External dependency:** Load-test environment
- **Approval and readiness layers:** Engineering: Implemented but without mapped acceptance-test evidence. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** NEEDS WORK BEFORE GO-LIVE
- **Reason:** High risk; run a spike test. (High-risk rule: not accepted without complete evidence.)

#### NFR-SYS-3

- **Matrix status:** Pending
- **SRS v1.4 wording (line 243):** **NFR-SYS-3.** At this scale, §14's reports **may** be computed synchronously. The asynchronous path NFR-ANL-1 permits **must** be built only if measurement shows a report exceeding an acceptable response time. Building a job queue for reports before that is premature.
- **In plain words:** Reports may be computed synchronously.
- **NMIMS TechFiesta example:** The coin circulation report loads directly from the database in well under a second.
- **If it fails:** Staff would wait for reports, or an unneeded job system would be built.
- **Implementation status:** Implemented but without mapped acceptance-test evidence
- **Source location:** No source comment cites this ID. Matrix-listed endpoint: Public content endpoints (§15.3); registration and payment endpoints; staff endpoints (§15 (location not independently traced)
- **Acceptance tests (matrix):** AT-SYS-06 (Pending)
- **Test evidence found:** No acceptance-marked test cites this ID.
- **Do the tests verify the whole requirement?** AT-SYS-06 Pending; the analytics scale report shows reports are fast.
- **Risk:** Low
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but without mapped acceptance-test evidence. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Reports are synchronous.

#### NFR-SYS-4

- **Matrix status:** Pending
- **SRS v1.4 wording (line 245):** **NFR-SYS-4.** Each spike above **must** be isolatable from the others. Public content endpoints **must** be cacheable independently of registration, so that browsing traffic cannot degrade the registration path; and the staff paths (check-in, lab, redemption) **must not** contend with participant browsing. > **Sizing note.** These figures are small enough that no distributed caching, read replica or sharding is justified. A single database with sensible indexes and HTTP caching on the public endpoints is sufficient. The rows marked *Assumption* are the author's, derived from the confirmed figures; they affect capacity planning only, not behaviour.
- **In plain words:** Spikes must be isolatable; public browsing must not hurt registration.
- **NMIMS TechFiesta example:** Heavy browsing during registration.
- **If it fails:** Registration slowed.
- **Implementation status:** Implemented but without mapped acceptance-test evidence
- **Source location:** apps/attendance/service.py
- **Acceptance tests (matrix):** AT-SYS-03 (Pending), AT-SYS-04 (Pending), AT-SYS-05 (Pending)
- **Test evidence found:** No acceptance-marked test cites this ID.
- **Do the tests verify the whole requirement?** AT-SYS-03/04/05 Pending.
- **Risk:** High
- **External dependency:** Load-test environment
- **Approval and readiness layers:** Engineering: Implemented but without mapped acceptance-test evidence. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** NEEDS WORK BEFORE GO-LIVE
- **Reason:** High risk; test spike isolation. (High-risk rule: not accepted without complete evidence.)

#### NFR-API-1

- **Matrix status:** Partial
- **SRS v1.4 wording (line 3132):** **NFR-API-1.** Public content endpoints **must** respond within 300 ms at the 95th percentile under the load assumption in §1.8, and **must** be served from cache where possible. A cache invalidation **must** occur on the Admin change that affects them, so a venue change published at 10:00 is live immediately rather than after a cache expiry.
- **In plain words:** Public endpoints respond within 300 ms p95 under load.
- **NMIMS TechFiesta example:** The festival schedule responds in under 300 ms for 95 percent of visits during peak.
- **If it fails:** Pages could feel slow when many visit.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/content/announcement_public.py
- **Acceptance tests (matrix):** AT-CNT-10 (Tested), AT-SYS-02 (Pending)
- **Test evidence found:** 3 marked test(s) in 3 file(s): `tests/content/test_announcement_reads.py` (1); `tests/events/test_at_cnt_10_venue_change_is_live.py` (1); `tests_committed/test_event_feed_reads.py` (1)
- **Do the tests verify the whole requirement?** ETag tests only; no p95 measurement.
- **Risk:** High
- **External dependency:** Load-test environment
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** NEEDS WORK BEFORE GO-LIVE
- **Reason:** High risk; measure p95. (High-risk rule: not accepted without complete evidence.)

### Redemption and vendors (7)

#### FR-RDM-1

- **Matrix status:** Partial
- **SRS v1.4 wording (line 2550):** **FR-RDM-1.** Vendors at Techfiesta '26 are **the volunteer team running stalls**. They distribute merchandise, swag, food coupons and other goods, as rewards that make the festival more engaging.
- **In plain words:** Vendors are volunteer stalls giving swag and coupons.
- **NMIMS TechFiesta example:** Student volunteers run the T-shirt stall and the food-coupon stall and hand out items for coins.
- **If it fails:** Stalls and their goods would not be modelled.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/redemption/admin_views.py, apps/redemption/models.py
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** 1 marked test(s) in 1 file(s): `tests/redemption/test_redemption_admin.py` (1)
- **Do the tests verify the whole requirement?** One item-category test.
- **Risk:** Low
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Built.

#### FR-RDM-2

- **Matrix status:** Pending
- **SRS v1.4 wording (line 2552):** **FR-RDM-2.** **No real money flows to vendors.** The festival does not pay stalls for coins redeemed at them. `VENDOR_SETTLEMENT` (§11.6) is therefore an **internal reconciliation and inventory record**, not a payout obligation. > **Consequence, recorded deliberately.** Because the coin economy has no external payout, the coin float is not a financial liability. Reconciliation exists to explain where coins went and what stock left the stalls — an inventory and integrity concern, not an accounts-payable one.
- **In plain words:** No real money flows to vendors; settlement is an internal record.
- **NMIMS TechFiesta example:** The festival does not pay the stall in cash when students redeem coins there; the settlement list is only a stock and coin tally.
- **If it fails:** Someone could treat the tally as money owed.
- **Implementation status:** Implemented but without mapped acceptance-test evidence
- **Source location:** No source comment cites this ID. Matrix-listed endpoint: — (Redemption). Who: — (location not independently traced)
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** No acceptance-marked test cites this ID.
- **Do the tests verify the whole requirement?** No test; settlement is a record only.
- **Risk:** Low
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but without mapped acceptance-test evidence. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Built as record, no payout code.

#### FR-RDM-3

- **Matrix status:** Partial
- **SRS v1.4 wording (line 2558):** **FR-RDM-3.** A **Vendor account represents a stall, not a person.** It owns the stall's redemption QR code and its assigned inventory.
- **In plain words:** A vendor account is a stall, not a person.
- **NMIMS TechFiesta example:** "T-shirt Stall" has one stall account used by whichever volunteers are on shift.
- **If it fails:** Redemptions could not be tied to a stall.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/redemption/services/stalls.py
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** 6 marked test(s) in 3 file(s): `tests/redemption/test_redemption_admin.py` (3); `tests/redemption/test_redemption_guards.py` (1); `tests/redemption/test_redemption_schema.py` (2)
- **Do the tests verify the whole requirement?** Stall creation and vendor account tests.
- **Risk:** Low
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Built.

#### FR-RDM-6

- **Matrix status:** Partial
- **SRS v1.4 wording (line 2564):** **FR-RDM-6.** Admin **must** be able to configure, per vendor: stall name, location, operating hours, assigned inventory items, and active/suspended status.
- **In plain words:** Admin configures stall name, place, hours, items, status.
- **NMIMS TechFiesta example:** An Admin sets the T-shirt stall's location, opening hours and stock, and suspends it when it runs out.
- **If it fails:** A stall could keep redeeming when it should be closed.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/redemption/models.py, apps/redemption/services/flow.py, apps/redemption/services/stalls.py
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** 4 marked test(s) in 3 file(s): `tests/redemption/test_redemption_admin.py` (2); `tests/redemption/test_redemption_flow.py` (1); `tests/redemption/test_redemption_schema.py` (1)
- **Do the tests verify the whole requirement?** Stall edit, suspend and schema tests.
- **Risk:** Low
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Built.

#### FR-RDM-12a

- **Matrix status:** Partial
- **SRS v1.4 wording (line 2611):** **FR-RDM-12a.** Handover **must** be confirmed by the stall operator **entering the participant's short-lived redemption code** into the vendor portal. The portal **must** then display the participant's name and the item before the operator confirms.
- **In plain words:** Stall operator enters the student's short-lived code and sees name and item before confirming.
- **NMIMS TechFiesta example:** The volunteer types the student's short code, sees "Priya Sharma, T-shirt", and confirms handover.
- **If it fails:** Items could be handed to the wrong person or confirmed blindly.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/redemption/services/flow.py
- **Acceptance tests (matrix):** AT-RDM-16 (Pending)
- **Test evidence found:** 2 marked test(s) in 1 file(s): `tests/redemption/test_redemption_flow.py` (2)
- **Do the tests verify the whole requirement?** AT-RDM-16 is Pending; the lookup and wrong-code refusal are tested.
- **Risk:** High
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** NEEDS WORK BEFORE GO-LIVE
- **Reason:** High risk; add the short-lived-code expiry scenario. (High-risk rule: not accepted without complete evidence.)

#### FR-RDM-23

- **Matrix status:** Partial
- **SRS v1.4 wording (line 2643):** **FR-RDM-23.** The same item **may** be assigned to several vendors. Admin **must** be able to configure whether stock is shared platform-wide or allocated per stall.
- **In plain words:** Item may belong to several vendors; stock either shared or per stall.
- **NMIMS TechFiesta example:** The same mug is sold at two stalls; the Admin chooses whether they share one stock or each has its own.
- **If it fails:** Stock counts would be wrong at one or both stalls.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/redemption/services/inventory.py
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** 8 marked test(s) in 2 file(s): `tests/redemption/test_redemption_admin.py` (4); `tests/redemption/test_redemption_guards.py` (4)
- **Do the tests verify the whole requirement?** Per-vendor and shared stock tests.
- **Risk:** Medium
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Built.

#### FR-RDM-24

- **Matrix status:** Partial
- **SRS v1.4 wording (line 2645):** **FR-RDM-24.** Admin and Coin Manager **must** be able to see live stock levels across all items and stalls, with low-stock warnings at an Admin-configurable threshold.
- **In plain words:** Admin sees live stock and low-stock warnings.
- **NMIMS TechFiesta example:** The Coin Manager sees mugs are down to 5 across all stalls and gets a low-stock warning at 10.
- **If it fails:** Items could run out without warning.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/redemption/admin_views.py
- **Acceptance tests (matrix):** AT-RDM-15 (Pending)
- **Test evidence found:** 3 marked test(s) in 1 file(s): `tests/redemption/test_redemption_admin.py` (3)
- **Do the tests verify the whole requirement?** AT-RDM-15 is Pending; low and out flags tested.
- **Risk:** Medium
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Built.

### Registration and check-in (5)

#### FR-REG-16

- **Matrix status:** Partial
- **SRS v1.4 wording (line 1269):** **FR-REG-16.** For a **team** registration, the Base Coin reward **must** be divided **equally among all team members**. Where the division is not exact, each member's share **must** be rounded **up** to the next whole coin. > **Worked example.** A team event with a Base Coin reward of 50 and a team of 4: 50 ÷ 4 = 12.5, rounded up = **13 coins each**, total 52 coins issued. The total issued deliberately exceeds the configured reward; this is accepted, and §14.5 reconciliation reports the rounding surplus so the coin float is explained rather than mysterious.
- **In plain words:** Team registration reward is split among members; owner chose Option 2 (never exceed the reward).
- **NMIMS TechFiesta example:** 50 coins for 4: 13,13,12,12.
- **If it fails:** Reward over-issue.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/analytics/reports/circulation.py, apps/sidequest/leaderboard.py
- **Acceptance tests (matrix):** AT-REG-06 (Partial)
- **Test evidence found:** 8 marked test(s) in 2 file(s): `tests/registrations/test_team_confirmation.py` (1); `tests_committed/test_team_confirmation_races.py` (7)
- **Do the tests verify the whole requirement?** AT-REG-06 expects 13 each and conflicts with the owner's cap; one marked test of capped shares.
- **Risk:** Medium
- **External dependency:** SRS v1.5 errata approval
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: Explicit owner decision (ED-C26, ED-C48, ED-C51); SRS wording change not approved. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Built per owner Option 2; the AT and SRS wording need the errata.

#### FR-REG-17

- **Matrix status:** Partial
- **SRS v1.4 wording (line 1273):** **FR-REG-17.** Each member's share **must** be a separate ledger entry against that member's own balance, sharing one correlation ID, so that every participant's history shows their own credit.
- **In plain words:** Each member gets a separate ledger entry with a shared correlation ID.
- **NMIMS TechFiesta example:** Four teammates each see their own credit of coins in their own history.
- **If it fails:** A member's history would not show their own reward.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/registrations/confirmation.py
- **Acceptance tests (matrix):** AT-REG-06 (Partial)
- **Test evidence found:** 1 marked test(s) in 1 file(s): `tests/registrations/test_team_confirmation.py` (1)
- **Do the tests verify the whole requirement?** One test of capped shares and separate entries.
- **Risk:** Medium
- **External dependency:** SRS v1.5 errata approval
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: Explicit owner decision (ED-C51); AT wording change not approved. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Built.

#### FR-REG-31

- **Matrix status:** Partial
- **SRS v1.4 wording (line 1305):** **FR-REG-31.** The system **must** report, per event: registered, paid, confirmed, and checked-in counts, so that the gap between confirmed registration and actual attendance is measurable (§14.2).
- **In plain words:** Reports show registered, paid, confirmed, checked-in per event.
- **NMIMS TechFiesta example:** The coordinator sees 120 registered, 110 paid, 108 confirmed and 90 checked in for the hackathon.
- **If it fails:** Attendance and no-show gaps could not be measured.
- **Implementation status:** Implemented but partially tested
- **Source location:** admin-portal/src/pages/events/EventAttendance.tsx, apps/access/capabilities.py, apps/attendance/selectors.py, apps/attendance/views.py
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** 1 marked test(s) in 1 file(s): `tests/attendance/test_manual_lookup_reads.py` (1)
- **Project's own recorded reason for holding this Partial** (`scripts/srs_trace.py`, HELD_PARTIAL): 4.6e plan section 1 (TD-24): the per-event counts are proven; the section 14.2 funnel that reads them is 4.14a.
- **Do the tests verify the whole requirement?** One test of counts and attendance list.
- **Risk:** Medium
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Built.

#### FR-REG-32

- **Matrix status:** Partial
- **SRS v1.4 wording (line 1307):** **FR-REG-32.** Admin and Event Coordinators **must** be able to record a manual check-in where a participant cannot present a QR, with a mandatory reason and the staff member's identity recorded. Manual check-ins **must** be distinguishable from QR check-ins in reporting.
- **In plain words:** Manual check-in with reason and staff identity; distinguishable in reports.
- **NMIMS TechFiesta example:** Unreadable QR: manual check-in.
- **If it fails:** Blocked queue or abuse.
- **Implementation status:** Implemented but partially tested
- **Source location:** admin-portal/src/pages/events/EventAttendance.tsx, apps/access/capabilities.py, apps/attendance/selectors.py, apps/attendance/service.py
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** 2 marked test(s) in 1 file(s): `tests/attendance/test_manual_lookup_reads.py` (2)
- **Do the tests verify the whole requirement?** One mapped test covers the mandatory reason and audit; distinguishability in reports is not mapped.
- **Risk:** High
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** NEEDS WORK BEFORE GO-LIVE
- **Reason:** High risk. (High-risk rule: not accepted without complete evidence.)

#### FR-REG-41

- **Matrix status:** Partial
- **SRS v1.4 wording (line 1337):** **FR-REG-41.** For a winning **team**, the winner reward **must** be divided equally with fractional shares rounded **up**, exactly as Base Coins are (FR-REG-16).
- **In plain words:** Winning team reward is split as in FR-REG-16.
- **NMIMS TechFiesta example:** A winning team of three shares a 10-coin prize as 4, 3, 3 (never more than 10).
- **If it fails:** Winners could be paid more or less than intended.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/results/recipients.py, apps/results/migrations/0002_team_placements.py
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** 2 marked test(s) in 1 file(s): `tests/results/test_team_results.py` (2)
- **Do the tests verify the whole requirement?** Two team result tests; floor-plus-remainder differs from the SRS round-up.
- **Risk:** Medium
- **External dependency:** Owner decision on winner rotation
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: No owner decision recorded for winner rewards. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Built; wording needs the errata.

### Predictions (5)

#### FR-PRD-1

- **Matrix status:** Pending
- **SRS v1.4 wording (line 2327):** **FR-PRD-1.** The prediction mechanism specified in *Event Coin & Gamification System SRS v1.1* is **carried forward into this document unchanged in substance**. It is restated here for completeness and to bind it to the shared rules of §3. Predictions let participants stake coins on the outcome of festival events. Staking uses the hold pattern (§3.3.7): coins leave the available balance when staked, and are either lost, returned, or returned with a bonus on settlement.
- **In plain words:** Prediction rules carried forward from earlier SRS.
- **NMIMS TechFiesta example:** Participants stake coins on "Which team wins the hackathon?" under the rules carried from the earlier SRS.
- **If it fails:** The whole prediction feature would be missing.
- **Implementation status:** Implemented but without mapped acceptance-test evidence
- **Source location:** No source comment cites this ID. Matrix-listed endpoint: — (Predictions). Who: — (location not independently traced)
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** No acceptance-marked test cites this ID.
- **Project's own recorded reason for holding this Partial** (`scripts/srs_trace.py`, HELD_PARTIAL): Owner decision 17 December, number 26 (AI_DECISION_REGISTER.md): SRS v1.4 is treated as complete; the Event Coin and Gamification SRS v1.1 will not be supplied, so 'unchanged in substance' from v1.1 cannot be checked. The mechanism restated in section 9 is what tests/predictions/ covers; no SRS acceptance test and no test cites this requirement itself.
- **Do the tests verify the whole requirement?** Umbrella statement.
- **Risk:** Low
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but without mapped acceptance-test evidence. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Prediction module built.

#### FR-PRD-2

- **Matrix status:** Partial
- **SRS v1.4 wording (line 2333):** **FR-PRD-2.** Admin **must** be able to create a **prediction market** against an event, defining: | Field | |---| | Event reference | | Question / market description | | Available outcomes (two or more) | | Minimum stake (coins) | | Maximum stake per participant (coins) | | **Bonus multiplier or payout basis per outcome** | | Opens at | | **Closes at** — must be before the event's result is known | | Eligibility rules |
- **In plain words:** Admin creates prediction markets.
- **NMIMS TechFiesta example:** An Admin creates "Who wins the hackathon?" with two or more outcomes and a minimum and maximum stake.
- **If it fails:** Admins could not set up markets.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/predictions/models.py, apps/predictions/service.py, apps/predictions/views.py, apps/predictions/migrations/0001_initial.py
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** 6 marked test(s) in 3 file(s): `tests/predictions/test_markets.py` (3); `tests/predictions/test_migration.py` (1); `tests/predictions/test_schema.py` (2)
- **Project's own recorded reason for holding this Partial** (`scripts/srs_trace.py`, HELD_PARTIAL): 4.10 review M-7: the market fields are built and the 'eligibility rules' checker is now registered by the registrations app (FR-PRD-14). The rule is the FR-PRD-14 restriction only, and the checker is proven at infrastructure scope (tests/registrations/test_prd14_hook.py).
- **Do the tests verify the whole requirement?** Market creation tests.
- **Risk:** Low
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Built.

#### FR-PRD-5

- **Matrix status:** Partial
- **SRS v1.4 wording (line 2367):** **FR-PRD-5.** A market **must** close automatically at its configured close time, and in any case **must** be closed before the event it concerns reaches `RESULTS_PENDING`.
- **In plain words:** Markets close automatically before results.
- **NMIMS TechFiesta example:** The market closes at its set time, and always before the hackathon moves to results pending.
- **If it fails:** Students could stake after the result is known.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/events/transition_hooks.py, apps/predictions/apps.py, apps/predictions/hooks.py, apps/predictions/service.py
- **Acceptance tests (matrix):** AT-PRD-04 (Tested)
- **Test evidence found:** 7 marked test(s) in 4 file(s): `tests/predictions/test_hooks.py` (2); `tests/predictions/test_markets.py` (2); `tests/predictions/test_stakes.py` (2); `tests/results/test_submission.py` (1)
- **Project's own recorded reason for holding this Partial** (`scripts/srs_trace.py`, HELD_PARTIAL): 4.10 adoption (SD-120 C3): built, `close_open_markets` is registered for the move to RESULTS_PENDING and tests/results/test_submission.py proves the move closes open markets; held until an integration review collects full-scope evidence for both halves.
- **Do the tests verify the whole requirement?** AT-PRD-04 Tested; auto-close by hook tested; time-based close is not shown.
- **Risk:** Medium
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Built.

#### FR-PRD-14

- **Matrix status:** Partial
- **SRS v1.4 wording (line 2387):** **FR-PRD-14.** A participant **must not** be able to stake on a market concerning an event in which they are a registered participant, where Admin has set that restriction on the market. Admin **must** be able to configure this per market; the recommended default is to prohibit it.
- **In plain words:** Participants cannot stake on events they take part in if restricted.
- **NMIMS TechFiesta example:** Hackathon team cannot bet on it.
- **If it fails:** Conflict of interest.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/predictions/eligibility.py, apps/predictions/models.py, apps/predictions/selectors.py, apps/registrations/apps.py
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** 3 marked test(s) in 2 file(s): `tests/predictions/test_stakes.py` (2); `tests/registrations/test_prd14_hook.py` (1)
- **Project's own recorded reason for holding this Partial** (`scripts/srs_trace.py`, HELD_PARTIAL): 4.10 plan PR-10: the per-market restriction (default on, B-18 (a)) and the registration checker are both built; the checker is proven at infrastructure scope only (tests/registrations/test_prd14_hook.py).
- **Do the tests verify the whole requirement?** Restriction tests.
- **Risk:** Medium
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Built.

#### FR-PRD-21

- **Matrix status:** Partial
- **SRS v1.4 wording (line 2411):** **FR-PRD-21.** A participant **must** be able to see: open markets they are eligible for, their own active stakes with amounts and chosen outcomes, their settled stakes with outcomes and payouts, and their full prediction history.
- **In plain words:** Participants see their markets and stakes.
- **NMIMS TechFiesta example:** A student opens "My predictions" and sees open markets, their stakes, and past payouts.
- **If it fails:** Students could not see their own prediction history.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/predictions/selectors.py, apps/predictions/serializers.py, apps/predictions/views.py
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** 2 marked test(s) in 1 file(s): `tests/predictions/test_reads.py` (2)
- **Project's own recorded reason for holding this Partial** (`scripts/srs_trace.py`, HELD_PARTIAL): 4.10 review M-7: the registration checker for 'eligible' is registered; no test yet reads the open-market list as a registered and an unregistered participant through the real checker.
- **Do the tests verify the whole requirement?** Read tests.
- **Risk:** Low
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Built.

### Accommodation (5)

#### FR-ACM-12

- **Matrix status:** Partial
- **SRS v1.4 wording (line 2707):** **FR-ACM-12.** The total charge **must** be computed as **charge per person × number of people**, flat for the whole covered period, and **must** be shown before payment.
- **In plain words:** Charge per person times people, shown before payment.
- **NMIMS TechFiesta example:** Under the owner's decision NMIMS students pay nothing and an external guest pays the warden in cash, so the portal shows no charge.
- **If it fails:** The system could disagree with the approved policy and show a wrong amount.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/accommodation/models.py
- **Acceptance tests (matrix):** AT-ACM-06 (Partial)
- **Test evidence found:** 6 marked test(s) in 3 file(s): `tests/accommodation/test_booking_participant.py` (1); `tests/accommodation/test_booking_submission.py` (2); `tests_committed/test_accommodation_cash_races.py` (3)
- **Project's own recorded reason for holding this Partial** (`scripts/srs_trace.py`, HELD_PARTIAL): 4.13a plan section 1: the API returns the computed charge and the verbatim notices before payment; the form that shows them is the participant website's (Team A).
- **Do the tests verify the whole requirement?** Tests were rewritten to assert the free policy; v1.4 wording is superseded.
- **Risk:** Medium
- **External dependency:** SRS v1.5 errata approval
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: Policy decided (ED-C37, ED-C49, ED-C51); SRS wording change not approved. Institutional or legal approval: Finance and legal agreement on refunds not recorded. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Built per ED-C37/C49/C51; the errata is unapproved.

#### FR-ACM-12c

- **Matrix status:** Partial
- **SRS v1.4 wording (line 2713):** **FR-ACM-12c.** The form **must** state that the charge covers the configured period in full and is not pro-rated. > **Builder's call (B-30).** FR-ACM-13 collected arrival and departure dates while FR-ACM-12 charged a flat per-person rate, leaving it ambiguous whether a two-night stay cost less than three. Flat pricing is chosen because the hostel allocates a bed for the period whether or not it is occupied, and pro-rating would require the warden export to carry per-person pricing.
- **In plain words:** Form states the charge is not pro-rated.
- **NMIMS TechFiesta example:** The accommodation form no longer promises a charge or a refund; the warden decides the cash amount.
- **If it fails:** Students could be told a price the owner did not approve.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/accommodation/texts.py
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** 1 marked test(s) in 1 file(s): `tests/accommodation/test_booking_participant.py` (1)
- **Project's own recorded reason for holding this Partial** (`scripts/srs_trace.py`, HELD_PARTIAL): 4.13a plan section 1: the config route carries the 'not pro-rated' statement verbatim; the form that states it is the participant website's (Team A).
- **Do the tests verify the whole requirement?** Superseded by the free policy.
- **Risk:** Low
- **External dependency:** SRS v1.5 errata approval
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: Policy decided; SRS wording change not approved. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** The form promises no charge.

#### FR-ACM-13

- **Matrix status:** Partial
- **SRS v1.4 wording (line 2754):** **FR-ACM-13.** The application **must** collect: each person's identity key, name (resolved from their account), gender, college, mobile number, arrival date and departure date.
- **In plain words:** Collects identity, name, gender, college, mobile, dates.
- **NMIMS TechFiesta example:** An applicant fills in each guest's name, gender, college, mobile and arrival and departure details.
- **If it fails:** The warden would lack the details needed to allot rooms.
- **Implementation status:** Implemented but partially tested
- **Source location:** No source comment cites this ID. Matrix-listed endpoint: POST /api/accommodation/applications; POST /api/payments/initiate; POST /api/webhooks/paym (location not independently traced)
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** 1 marked test(s) in 1 file(s): `tests/accommodation/test_booking_admin.py` (1)
- **Do the tests verify the whole requirement?** One admin detail test; the form fields are covered elsewhere.
- **Risk:** Medium
- **External dependency:** Accommodation privacy approval
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: Fields decided (ED-33, ED-C12); intake not authorised to open. Institutional or legal approval: Accommodation privacy approval reference not supplied. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Built; intake stays closed.

#### FR-ACM-14

- **Matrix status:** Partial
- **SRS v1.4 wording (line 2756):** **FR-ACM-14.** Accommodation payment **must** be its own real-money flow (FR-PAY-2), with its own payment records and reconciliation, never mixed with registration fees or top-ups.
- **In plain words:** Accommodation payment as separate gateway flow.
- **NMIMS TechFiesta example:** There is no online accommodation payment; cash paid to the warden is recorded separately by an Admin.
- **If it fails:** Accommodation money could be mixed with registration fees.
- **Implementation status:** Implemented but without mapped acceptance-test evidence
- **Source location:** No source comment cites this ID. Matrix-listed endpoint: POST /api/accommodation/applications; POST /api/payments/initiate; POST /api/webhooks/paym (location not independently traced)
- **Acceptance tests (matrix):** AT-ACM-08 (Partial)
- **Test evidence found:** No acceptance-marked test cites this ID.
- **Do the tests verify the whole requirement?** No marked test; the payment path refuses new payments.
- **Risk:** Medium
- **External dependency:** SRS v1.5 errata approval
- **Approval and readiness layers:** Engineering: Implemented but without mapped acceptance-test evidence. Test verification: incomplete (see above). Owner approval: Policy decided (no online payment); SRS wording change not approved. Institutional or legal approval: Finance and legal agreement on refunds not recorded. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Owner decided no online payment.

#### FR-ACM-17

- **Matrix status:** Partial
- **SRS v1.4 wording (line 2762):** **FR-ACM-17.** The applicant and every named occupant **must** receive email confirmation on `CONFIRMED`, stating the nights covered, the amount paid and the group members.
- **In plain words:** Confirmation emails to applicant and occupants.
- **NMIMS TechFiesta example:** After a place is confirmed the applicant and each guest get an email with the stay details.
- **If it fails:** Guests would not know their place is confirmed.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/accommodation/emails.py, apps/accommodation/payable.py, apps/notifications/templates.py
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** 1 marked test(s) in 1 file(s): `tests/accommodation/test_payable.py` (1)
- **Do the tests verify the whole requirement?** One test of the confirmation email on the older payment path; the free-policy email is covered elsewhere.
- **Risk:** Medium
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required beyond the policy. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Emails built.

### Access control (4)

#### FR-RBAC-3d

- **Matrix status:** Partial
- **SRS v1.4 wording (line 313):** **FR-RBAC-3d.** The permission matrix in §2.4 expresses **role-level** capability. Where a cell is denied for a role, a named permission from the catalogue above **may** still confer it on an individual account. Admin **must** have a grant-management view showing, per account, every permission held, its scope and its expiry.
- **In plain words:** Admin grant-management view of per-account extra permissions.
- **NMIMS TechFiesta example:** An Admin opens a view showing a Volunteer was given extra permission to run the lab desk until Sunday.
- **If it fails:** Extra permissions could go unnoticed and linger.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/access/capabilities.py, apps/access/serializers.py, apps/access/views.py
- **Acceptance tests (matrix):** AT-RBAC-20 (Partial)
- **Test evidence found:** 25 marked test(s) in 7 file(s): `tests/access/test_capabilities.py` (1); `tests/access/test_grant_scope.py` (1); `tests/access/test_grants.py` (2); `tests/access/test_grants_effective_flag.py` (4); and 3 more file(s)
- **Project's own recorded reason for holding this Partial** (`scripts/srs_trace.py`, HELD_PARTIAL): Task 11 review, updated after slice 4.8a: grants carry an event scope (4.3) and a lab-session scope (4.8a, SQB-15), and no production route yet confers a denied matrix cell through a named permission (the named permissions gate result upload and review, which 4.8b and 4.8c build).
- **Do the tests verify the whole requirement?** AT-RBAC-20 is Partial; 25 grant tests.
- **Risk:** Medium
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Built.

#### FR-RBAC-4

- **Matrix status:** Partial
- **SRS v1.4 wording (line 366):** **FR-RBAC-4.** Every Coin Manager action **must** be audited with actor identity, target participant, amount, reason and timestamp.
- **In plain words:** Every Coin Manager action is audited.
- **NMIMS TechFiesta example:** The audit trail shows the Coin Manager who gave 20 coins to a student, why and when.
- **If it fails:** Coin changes by staff could not be traced.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/audit/actions.py, apps/ledger/corrections.py
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** 7 marked test(s) in 5 file(s): `tests/ledger/test_at_pay_14_correction.py` (1); `tests/ledger/test_correction_audit.py` (3); `tests/redemption/test_redemption_admin.py` (1); `tests/redemption/test_redemption_schema.py` (1); and 1 more file(s)
- **Project's own recorded reason for holding this Partial** (`scripts/srs_trace.py`, HELD_PARTIAL): 4.4b plan section 1 (TD-24): every 4.4b Coin Manager action is audited with the five facts, 4.12a audits every stock adjustment, 4.11a2 the top-up exception view and reversal, and 4.9 writes an audit row for each challenge pool action; no test yet asserts the five facts for those pool actions.
- **Do the tests verify the whole requirement?** Seven marked tests show one audit row with the five facts for each action; no AT is mapped.
- **Risk:** High
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** NEEDS WORK BEFORE GO-LIVE
- **Reason:** High risk; map the AT. (High-risk rule: not accepted without complete evidence.)

#### FR-RBAC-5

- **Matrix status:** Partial
- **SRS v1.4 wording (line 368):** **FR-RBAC-5.** Manual adjustments above an Admin-configurable threshold, and all reversals of settled transactions, **must** require explicit Admin approval before taking effect. Such requests are held in a pending state and **must not** alter any balance until approved.
- **In plain words:** Large adjustments and reversals need Admin approval and hold balances.
- **NMIMS TechFiesta example:** A Coin Manager's 500-coin credit waits for the Admin; the student's balance does not change until approval.
- **If it fails:** A single staff member could move large amounts of coins unchecked.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/ledger/verify.py
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** 36 marked test(s) in 9 file(s): `tests/ledger/test_at_pay_15_threshold.py` (4); `tests/ledger/test_at_pay_16_reversal_approval.py` (3); `tests/ledger/test_correction_guards.py` (5); `tests/ledger/test_correction_permissions.py` (1); and 5 more file(s)
- **Project's own recorded reason for holding this Partial** (`scripts/srs_trace.py`, HELD_PARTIAL): 4.4b review M-3, updated by 4.11a2: both halves are proven for manual credit, debit, adjustment, regular reversal and top-up reversal paths (`TOPUP_REVERSAL` via `4.11a2`), and an AST guard plus the ledger_verify converse check confine correction postings to the approval workflow; remains held until any remaining module reversal paths complete.
- **Do the tests verify the whole requirement?** Threshold, debit, approval and no-balance-change-while-pending tests exist, but the project holds this Partial until later reversal paths re-prove it.
- **Risk:** High
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** NEEDS WORK BEFORE GO-LIVE
- **Reason:** Held Partial by the project itself (srs_trace HELD_PARTIAL). (High-risk rule: not accepted without complete evidence.)

#### FR-RBAC-6

- **Matrix status:** Partial
- **SRS v1.4 wording (line 418):** **FR-RBAC-6.** Admin **must** be able to scope an Event Coordinator to a specific set of events. A Coordinator **must not** be able to view or modify events outside their assigned scope.
- **In plain words:** Event Coordinators see only their assigned events.
- **NMIMS TechFiesta example:** The Event Coordinator for the hackathon cannot open the Typing Quest roster.
- **If it fails:** A coordinator could see or change other events' data.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/events/scope.py, apps/events/staff.py, apps/events/views.py, apps/registrations/staff.py
- **Acceptance tests (matrix):** AT-RBAC-02 (Tested)
- **Test evidence found:** 25 marked test(s) in 7 file(s): `tests/attendance/test_scope.py` (1); `tests/events/test_at_rbac_02_coordinator_scope.py` (5); `tests/events/test_authorisation_matrix.py` (4); `tests/events/test_effective_assignment_service.py` (1); and 3 more file(s)
- **Project's own recorded reason for holding this Partial** (`scripts/srs_trace.py`, HELD_PARTIAL): 4.3 plan H M-4. The later surfaces are built and each has a scope test (registrations view, check-in and attendance, results submission); exports are Admin only, the Coordinator's scoped export being FR-ANL-23's open question. Held until an integration review re-proves AT-RBAC-02 across them.
- **Do the tests verify the whole requirement?** Coordinator scope, demotion and suspension tests exist and AT-RBAC-02 is Tested, but the project holds this Partial until an integration review re-proves AT-RBAC-02 across the later surfaces.
- **Risk:** High
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** NEEDS WORK BEFORE GO-LIVE
- **Reason:** Held Partial by the project itself (srs_trace HELD_PARTIAL). (High-risk rule: not accepted without complete evidence.)

### Security and privacy (6)

#### NFR-SEC-4

- **Matrix status:** Partial
- **SRS v1.4 wording (line 735):** **NFR-SEC-4.** Gateway secrets, webhook signing keys and database credentials **must** be supplied as environment configuration. They **must not** appear in source control, in logs, or in any API response.
- **In plain words:** Secrets only from environment; never in code, logs, responses.
- **NMIMS TechFiesta example:** Database passwords and payment keys come from the server's settings, never from the code repository or logs.
- **If it fails:** A leaked repository or log would expose the secrets.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/accounts/credentials.py, apps/core/checks.py, apps/core/logging.py
- **Acceptance tests (matrix):** AT-SEC-08 (Partial)
- **Test evidence found:** 55 marked test(s) in 4 file(s): `tests/core/test_logging_exception_redaction.py` (9); `tests/core/test_logging_redaction.py` (5); `tests/core/test_settings.py` (1); `tests/security/test_credential_sweep.py` (40)
- **Do the tests verify the whole requirement?** AT-SEC-08 is Partial; log redaction and credential sweep tests exist.
- **Risk:** High
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** NEEDS WORK BEFORE GO-LIVE
- **Reason:** High risk; close the secrets search across source, logs and responses. (High-risk rule: not accepted without complete evidence.)

#### NFR-SEC-5

- **Matrix status:** Partial
- **SRS v1.4 wording (line 919):** **NFR-SEC-5.** All traffic **must** be served over HTTPS. The system **must** reject plaintext HTTP.
- **In plain words:** All traffic over HTTPS; plaintext rejected.
- **NMIMS TechFiesta example:** A browser trying plain http:// is refused or redirected to https://.
- **If it fails:** Passwords and OTPs could be read on campus Wi-Fi.
- **Implementation status:** Cannot be verified yet because an external dependency is unavailable
- **Source location:** apps/core/middleware.py
- **Acceptance tests (matrix):** AT-SEC-01 (Partial)
- **Test evidence found:** 2 marked test(s) in 2 file(s): `tests/core/test_api_contract.py` (1); `tests/core/test_secure_proxy_header.py` (1)
- **Project's own recorded reason for holding this Partial** (`scripts/srs_trace.py`, HELD_PARTIAL): SD-96/R-1 implemented (header trusted only with TF_TRUSTED_PROXY_COUNT >= 1), but production terminates TLS at a proxy: rejection of plain HTTP reaching the app directly, and a proxy that overwrites X-Forwarded-Proto, depend on deployment topology; held until the Phase 7 deployment check.
- **Do the tests verify the whole requirement?** AT-SEC-01 is Partial; plain HTTP rejection tested locally.
- **Risk:** High
- **External dependency:** Production host configuration
- **Approval and readiness layers:** Engineering: Cannot be verified yet because an external dependency is unavailable. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** NEEDS WORK BEFORE GO-LIVE
- **Reason:** Cannot be verified until the real host exists. (High-risk rule: not accepted without complete evidence.)

#### NFR-SEC-6

- **Matrix status:** Partial
- **SRS v1.4 wording (line 921):** **NFR-SEC-6.** All input **must** be validated server-side against an explicit schema. Client-side validation is a convenience and **must never** be the only check. Every business rule the frontend enforces **must** be re-enforced on the server (§15.6).
- **In plain words:** All input validated server-side.
- **NMIMS TechFiesta example:** Even if the form allows it, the server refuses a 7-digit SAP ID.
- **If it fails:** Someone could bypass the website and send bad data directly.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/accounts/serializers.py
- **Acceptance tests (matrix):** AT-SEC-02 (Pending)
- **Test evidence found:** 2 marked test(s) in 2 file(s): `tests/accounts/test_campus_other.py` (1); `tests/accounts/test_signup_nmims.py` (1)
- **Do the tests verify the whole requirement?** AT-SEC-02 is Pending; two form-rule tests.
- **Risk:** High
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** NEEDS WORK BEFORE GO-LIVE
- **Reason:** High risk; map server-side validation for every endpoint. (High-risk rule: not accepted without complete evidence.)

#### NFR-SEC-7

- **Matrix status:** Partial
- **SRS v1.4 wording (line 923):** **NFR-SEC-7.** The system **must** be protected against SQL injection (parameterised queries only), cross-site scripting (output encoding on all admin-rendered views), and cross-site request forgery on all state-changing requests.
- **In plain words:** Protection from SQL injection, XSS, CSRF.
- **NMIMS TechFiesta example:** A forged request from another website cannot change a student's registration because it lacks the CSRF token.
- **If it fails:** An attacker could make changes in a signed-in user's name.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/accounts/authentication.py, apps/accounts/views.py
- **Acceptance tests (matrix):** AT-SEC-03 (Tested), AT-SEC-04 (Partial), AT-SEC-05 (Tested)
- **Test evidence found:** 12 marked test(s) in 6 file(s): `tests/accounts/test_login.py` (1); `tests/content/test_content_images.py` (1); `tests/core/test_api_contract.py` (1); `tests/notifications/test_email_template_api.py` (1); and 2 more file(s)
- **Do the tests verify the whole requirement?** AT-SEC-04 is Partial; CSRF and auth tests exist.
- **Risk:** High
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** NEEDS WORK BEFORE GO-LIVE
- **Reason:** High risk; map XSS and injection evidence. (High-risk rule: not accepted without complete evidence.)

#### NFR-PRIV-1

- **Matrix status:** Partial
- **SRS v1.4 wording (line 942):** **NFR-PRIV-1.** Personal data collected (name, email, mobile, SAP ID, college, year, gender for accommodation, uploaded ID documents) **must** be visible only to roles whose function requires it, as scoped by §2.4. A Vendor **must not** see a participant's personal data beyond what completing a redemption requires.
- **In plain words:** Personal data visible only to roles that need it.
- **NMIMS TechFiesta example:** A stall volunteer cannot see a student's mobile number; only roles that need it do.
- **If it fails:** Personal data could be seen by the wrong staff.
- **Implementation status:** Implemented but partially tested
- **Source location:** admin-portal/src/api/registrations.ts, admin-portal/src/api/teams.ts, apps/accommodation/texts.py, apps/accounts/models.py
- **Acceptance tests (matrix):** AT-RBAC-13 (Tested)
- **Test evidence found:** 19 marked test(s) in 15 file(s): `tests/accommodation/test_booking_submission.py` (1); `tests/accounts/test_signup_external.py` (4); `tests/analytics/test_privacy.py` (1); `tests/attendance/test_export.py` (1); and 11 more file(s)
- **Project's own recorded reason for holding this Partial** (`scripts/srs_trace.py`, HELD_PARTIAL): 4.12a plan section 1 (TD-24): AT-RBAC-13 is its only acceptance test and passes for the redemption routes; every later slice that returns personal data must re-prove it.
- **Do the tests verify the whole requirement?** AT-RBAC-13 Tested; 19 tests; vendor and role visibility not exhaustively mapped.
- **Risk:** High
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: Institutional privacy approval not recorded. Production readiness: Not verified: no production environment exists.
- **Recommended action:** NEEDS WORK BEFORE GO-LIVE
- **Reason:** High risk. (High-risk rule: not accepted without complete evidence.)

#### NFR-PRIV-3

- **Matrix status:** Partial
- **SRS v1.4 wording (line 946):** **NFR-PRIV-3.** Participant personal data **must** be retained only as long as the festival and its reconciliation require. Admin **must** be able to export and then purge participant personal data after an Admin-configurable retention period, leaving ledger and audit records intact in pseudonymised form (Unique User ID retained, personal fields cleared). ---
- **In plain words:** Retention, export then purge with approvals.
- **NMIMS TechFiesta example:** After the retention period the Admin exports and purges personal data while ledger and audit records stay anonymised.
- **If it fails:** Data would be kept longer than allowed or deleted without safeguards.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/access/capabilities.py, apps/accounts/models.py, apps/accounts/retention.py, apps/accounts/services/profile.py, apps/accounts/migrations/0006_personal_data_purged.py
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** 111 marked test(s) in 17 file(s): `tests/accommodation/test_pr4_hardening.py` (2); `tests/accommodation/test_welfare_purge_verify.py` (2); `tests/accounts/test_campus_other.py` (1); `tests/accounts/test_profile.py` (1); and 13 more file(s)
- **Project's own recorded reason for holding this Partial** (`scripts/srs_trace.py`, HELD_PARTIAL): 4.15a (RT-13): retention jobs SD-90/SD-92 built in 4.15a; export, purge and the Admin-configurable period are 4.15b (SD-94).
- **Do the tests verify the whole requirement?** 111 tests with synthetic data; no live enablement.
- **Risk:** High
- **External dependency:** Purge stays off until approvals
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: Retention, welfare and purge decisions recorded (ED-C36 onward); production purge not authorised. Institutional or legal approval: Institutional purge approval and the "no hold" statement not recorded. Production readiness: Not verified: no production environment exists.
- **Recommended action:** NEEDS WORK BEFORE GO-LIVE
- **Reason:** High risk; purge off by design. (High-risk rule: not accepted without complete evidence.)

### Analytics and reports (4)

#### FR-ANL-12

- **Matrix status:** Partial
- **SRS v1.4 wording (line 2974):** **FR-ANL-12.** The system **must** produce a **coin circulation report**: | Line | |---| | Coins issued, by transaction type | | **Leaderboard rewards, reported separately** from attempt rewards and event winner rewards (FR-SQ-64a) | | Coins issued by purchase vs by earning | | Coins redeemed at stalls | | Coins lost to predictions | | Coins collected as challenge acceptance fees | | Coins expired | | Coins reversed | | **Coins still in circulation** | | **Rounding surplus from team coin splitting** (FR-REG-16) |
- **In plain words:** Coin circulation report by type.
- **NMIMS TechFiesta example:** The Coin Manager sees coins issued by type (event rewards, challenges, leaderboard, top-ups) separately.
- **If it fails:** Staff could not see where coins came from.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/analytics/reports/circulation.py
- **Acceptance tests (matrix):** AT-ANL-03 (Partial), AT-SQ-45e (Tested)
- **Test evidence found:** 1 marked test(s) in 1 file(s): `tests/analytics/test_circulation.py` (1)
- **Project's own recorded reason for holding this Partial** (`scripts/srs_trace.py`, HELD_PARTIAL): 4.14a2: the report is built; its team rounding-surplus line waits on AT-ANL-03's wording (ED-C26).
- **Do the tests verify the whole requirement?** One mixed-ledger test.
- **Risk:** Medium
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Built.

#### FR-ANL-13

- **Matrix status:** Partial
- **SRS v1.4 wording (line 2989):** **FR-ANL-13.** The report **must** balance: coins issued, minus coins removed by every route, **must** equal coins in circulation. A failure to balance is a defect and **must** be surfaced prominently rather than quietly absorbed.
- **In plain words:** Report must balance; failure shown loudly.
- **NMIMS TechFiesta example:** Issued minus removed equals the balances held by students; if not, the report shows a loud warning.
- **If it fails:** Coin drift could go unnoticed.
- **Implementation status:** Implemented but partially tested
- **Source location:** admin-portal/src/api/analytics.ts, apps/reconciliation/checks.py
- **Acceptance tests (matrix):** AT-ANL-03 (Partial), AT-ANL-04 (Tested)
- **Test evidence found:** 4 marked test(s) in 2 file(s): `tests/analytics/test_circulation.py` (3); `tests/reconciliation/test_checks.py` (1)
- **Do the tests verify the whole requirement?** AT-ANL-03 is Partial; imbalance surfacing tested.
- **Risk:** High
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** NEEDS WORK BEFORE GO-LIVE
- **Reason:** High risk; close the AT. (High-risk rule: not accepted without complete evidence.)

#### FR-ANL-19

- **Matrix status:** Partial
- **SRS v1.4 wording (line 3022):** **FR-ANL-19.** The system **must** report every **unrecovered reversal shortfall** — reversals that could not reclaim their full amount because the coins were already spent (FR-LDG-18, FR-TOP-16, FR-REG-37).
- **In plain words:** Report of unrecovered reversal shortfalls.
- **NMIMS TechFiesta example:** The report lists a reversal that could only recover part of the coins because the student had spent them.
- **If it fails:** Losses would be hidden.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/ledger/models.py, apps/reconciliation/shortfalls.py, apps/reconciliation/views.py, apps/registrations/cancellation.py
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** 4 marked test(s) in 3 file(s): `tests/reconciliation/test_acknowledgements.py` (1); `tests/reconciliation/test_checks.py` (1); `tests/reconciliation/test_shortfalls.py` (2)
- **Do the tests verify the whole requirement?** Shortfall report tests.
- **Risk:** Medium
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Built.

#### FR-ANL-22

- **Matrix status:** Partial
- **SRS v1.4 wording (line 3030):** **FR-ANL-22.** Every export **must** be audited with the requesting Admin, scope and timestamp (FR-ACM-23 generalised), because exports move personal data out of the system.
- **In plain words:** Every export is audited.
- **NMIMS TechFiesta example:** The audit log records that Admin A exported the hostel list at 14:05 for 120 people.
- **If it fails:** A data leak by export could not be traced.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/access/capabilities.py, apps/audit/actions.py, apps/reconciliation/exports/csvfile.py, apps/reconciliation/exports/service.py
- **Acceptance tests (matrix):** AT-ANL-08 (Partial)
- **Test evidence found:** 11 marked test(s) in 6 file(s): `tests/accommodation/test_warden_export.py` (1); `tests/attendance/test_export.py` (1); `tests/challenges/test_closeout_and_reports.py` (1); `tests/reconciliation/test_b2_checks.py` (1); and 2 more file(s)
- **Do the tests verify the whole requirement?** AT-ANL-08 is Partial; export audit tested for several exports.
- **Risk:** High
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** NEEDS WORK BEFORE GO-LIVE
- **Reason:** High risk; confirm every export is audited. (High-risk rule: not accepted without complete evidence.)

### Coin ledger (3)

#### FR-LDG-3

- **Matrix status:** Partial
- **SRS v1.4 wording (line 745):** **FR-LDG-3.** Every ledger entry **must** carry: | Field | Purpose | |---|---| | Transaction ID | Unique, human-referenceable identifier | | Participant ID | Whose balance moves | | Transaction type | From the enumeration in §3.3.2 | | Amount | Positive integer; direction is implied by type | | Balance after | The participant's balance immediately after this entry | | Idempotency key | Unique; prevents duplicate application (§3.3.3) | | Correlation ID | Links every entry arising from one business event | | Source reference | The registration, attempt, challenge, prediction, redemption, payment or adjustment that caused it | | Actor ID and type | Who or what caused it — participant, staff member, or system | | Reason | Mandatory for manual and reversal entries | | Created at | Immutable [...]
- **In plain words:** Ledger entry fields.
- **NMIMS TechFiesta example:** Every coin movement has a transaction ID, the student, type, amount and time.
- **If it fails:** Transactions could not be referenced or traced.
- **Implementation status:** Implemented and fully tested
- **Source location:** apps/ledger/keys.py, apps/ledger/models.py, apps/ledger/sources.py, apps/predictions/apps.py
- **Acceptance tests (matrix):** AT-AUD-03 (Partial)
- **Test evidence found:** 5 marked test(s) in 3 file(s): `tests/ledger/test_at_pay_18_expiry_job.py` (1); `tests/ledger/test_correction_lookups.py` (1); `tests/ledger/test_entry_fields.py` (3)
- **Do the tests verify the whole requirement?** Every field is asserted populated.
- **Risk:** Medium
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented and fully tested. Test verification: complete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Built and tested.

#### FR-LDG-8

- **Matrix status:** Partial
- **SRS v1.4 wording (line 803):** **FR-LDG-8.** A coin movement and the business event that causes it **must** be committed in a **single database transaction**. If the ledger write fails, the business event **must** roll back, and vice versa. There **must** be no path by which an attempt is marked `REWARDED` without a corresponding ledger entry, or a ledger entry exists for an attempt that is not approved.
- **In plain words:** Coin movement and business event in one transaction.
- **NMIMS TechFiesta example:** A challenge reward and its ledger credit are saved together or not at all.
- **If it fails:** A student could be marked rewarded without receiving coins.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/audit/service.py
- **Acceptance tests (matrix):** AT-PAY-09 (Tested)
- **Test evidence found:** 6 marked test(s) in 3 file(s): `tests/ledger/test_at_pay_09_atomic.py` (4); `tests/predictions/test_stakes.py` (1); `tests/registrations/test_confirmation.py` (1)
- **Project's own recorded reason for holding this Partial** (`scripts/srs_trace.py`, HELD_PARTIAL): 4.4a LG-23 (TD-24): the engine proves its own postings are atomic with their audit row (AT-PAY-09 at the engine); 4.12a re-proves 'one transaction' for redemption (hold, reserve, settle and expiry); the other consumer slices (4.9 to 4.11) must each re-prove it (4.6b1a proves it for the registration confirmation: AT-PAY-09 with a real event), so the requirement is not yet fully evidenced.
- **Do the tests verify the whole requirement?** Atomicity tests for the engine; AT-PAY-09 Tested but not every coin-moving endpoint.
- **Risk:** High
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** NEEDS WORK BEFORE GO-LIVE
- **Reason:** High risk; extend to each caller. (High-risk rule: not accepted without complete evidence.)

#### FR-LDG-17

- **Matrix status:** Partial
- **SRS v1.4 wording (line 825):** **FR-LDG-17.** Reversal of an already-settled transaction **must** require Admin authorisation regardless of amount.
- **In plain words:** Reversals always need Admin authorisation.
- **NMIMS TechFiesta example:** Reversing a settled reward needs the Admin even for 5 coins.
- **If it fails:** Rewards could be undone without proper authority.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/ledger/corrections.py, apps/ledger/verify.py
- **Acceptance tests (matrix):** AT-PAY-16 (Tested)
- **Test evidence found:** 53 marked test(s) in 16 file(s): `tests/ledger/test_at_pay_16_reversal_approval.py` (6); `tests/ledger/test_correction_guards.py` (5); `tests/ledger/test_correction_inputs.py` (2); `tests/ledger/test_correction_lookups.py` (2); and 12 more file(s)
- **Project's own recorded reason for holding this Partial** (`scripts/srs_trace.py`, HELD_PARTIAL): 4.4b review M-3, updated by 4.11a2: a Coin Manager's reversal is held for an Admin and a direct reversal is refused (AT-PAY-16), now proven for 4.4b paths and top-up reversals (4.11a2; AT-TOP-08); remains held while remaining module reversal paths complete.
- **Do the tests verify the whole requirement?** Reversal-needs-Admin tests (AT-PAY-16 Tested) cover the coin and top-up reversal paths, but the project holds this Partial while the remaining module reversal paths complete.
- **Risk:** High
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** NEEDS WORK BEFORE GO-LIVE
- **Reason:** Held Partial by the project itself (srs_trace HELD_PARTIAL). (High-risk rule: not accepted without complete evidence.)

### Configuration (3)

#### FR-CFG-12

- **Matrix status:** Partial
- **SRS v1.4 wording (line 1029):** **FR-CFG-12.** Admin **must** be able to configure, outside any individual event: | Setting | Default | Notes | |---|---|---| | Festival start date | unset | §1.5 | | Festival end date | unset | §1.5 | | Day labels | unset | Per day | | Provisional timings flag | true | | | Festival name, edition, theme, tagline, host, city, contact email | per §13.2 | Feeds the public content API | | Social links | per §13.2 | | | Campus list | 8 NMIMS campuses + "Other" | Admin-maintained | | **Rupee-to-coin conversion rate** | **unset** | "₹1 = ___ coins". Admin enters the value; the field is deliberately left blank in this specification (§10.1) | | Minimum top-up amount | none | §10.2 | | Maximum top-up per participant | none | §10.2 | | **Coin expiry timestamp** | **unset** — no expiry until Admin [...]
- **In plain words:** Admin configures festival dates and settings.
- **NMIMS TechFiesta example:** An Admin sets the festival start and end dates, day labels and other global settings in the portal.
- **If it fails:** Festival days and limits would be wrong or fixed in code.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/festival/catalogue.py, apps/festival/models.py, apps/festival/service.py, apps/festival/views.py, apps/festival/migrations/0007_payment_settings.py
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** 35 marked test(s) in 18 file(s): `tests/accounts/test_identity_schema.py` (1); `tests/events/test_public_schedule.py` (1); `tests/festival/test_campus_other_reserved.py` (2); `tests/festival/test_catalogue_api.py` (2); and 14 more file(s)
- **Do the tests verify the whole requirement?** 35 tests; the owner-supplied values are not yet entered.
- **Risk:** Medium
- **External dependency:** Owner values F2/F6/F7
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: Values F2, F6, F7 still to be supplied. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Built; values pending.

#### FR-CFG-13

- **Matrix status:** Partial
- **SRS v1.4 wording (line 1059):** **FR-CFG-13.** Every configuration change **must** be audited with before and after values and the acting Admin's identity (FR-AUD-1).
- **In plain words:** Config changes audited with before/after.
- **NMIMS TechFiesta example:** Changing the coin expiry date records the old value, the new value and the Admin.
- **If it fails:** Setting changes could not be audited.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/audit/actions.py, apps/festival/serializers.py, apps/festival/service.py, apps/festival/views.py
- **Acceptance tests (matrix):** AT-CFG-07 (Partial)
- **Test evidence found:** 23 marked test(s) in 14 file(s): `tests/events/test_event_crud_api.py` (2); `tests/festival/test_config_api.py` (1); `tests/festival/test_config_audit.py` (4); `tests/festival/test_config_festival.py` (1); and 10 more file(s)
- **Do the tests verify the whole requirement?** AT-CFG-07 is Partial; audit with before and after values tested for main settings.
- **Risk:** High
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** NEEDS WORK BEFORE GO-LIVE
- **Reason:** High risk. (High-risk rule: not accepted without complete evidence.)

#### FR-CFG-16

- **Matrix status:** Partial
- **SRS v1.4 wording (line 1094):** **FR-CFG-16.** State transitions **must** follow the sequence above. Admin **may** move an event backward from `REGISTRATION_OPEN` to `PUBLISHED`, or reopen `REGISTRATION_CLOSED`, with a mandatory reason. Transitions from `ADMIN_FINALIZED` onward **must not** be reversible except by Admin with a mandatory reason and a full audit trail.
- **In plain words:** Event states follow sequence; reversals need reason.
- **NMIMS TechFiesta example:** An event moves Draft, Published, Registration Open, and so on; reopening needs a written reason.
- **If it fails:** Events could jump to invalid states.
- **Implementation status:** Implemented but partially tested
- **Source location:** admin-portal/src/pages/events/EventResults.tsx, apps/events/lifecycle.py, apps/results/service.py
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** 15 marked test(s) in 6 file(s): `tests/events/test_lifecycle.py` (8); `tests/events/test_team_live_rule.py` (2); `tests/results/test_guards_and_seams.py` (1); `tests/results/test_settle.py` (1); and 2 more file(s)
- **Do the tests verify the whole requirement?** 15 lifecycle tests; irreversibility after finalisation not fully shown.
- **Risk:** Medium
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Built.

### Top-ups and payments (5)

#### FR-TOP-5

- **Matrix status:** Partial
- **SRS v1.4 wording (line 2430):** **FR-TOP-5.** A participant with an `ACTIVE` account **must** be able to purchase coins with real money through the payment gateway, as its own payment flow (FR-PAY-2).
- **In plain words:** Participants buy coins via the gateway.
- **NMIMS TechFiesta example:** A student pays Rs 100 through the gateway and receives coins; today only a fake test gateway exists.
- **If it fails:** Students could not buy coins.
- **Implementation status:** Cannot be verified yet because an external dependency is unavailable
- **Source location:** apps/topups/initiation.py
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** 3 marked test(s) in 1 file(s): `tests/topups/test_at_top_03_credit.py` (3)
- **Project's own recorded reason for holding this Partial** (`scripts/srs_trace.py`, HELD_PARTIAL): 4.11a adoption M-5 (OD-01): ACTIVE is required to start a top-up and the TOPUP flow runs end to end with the signed fake gateway, but the live-gateway clause is FR-PAY-4's, which stays Partial until a real gateway is chosen.
- **Do the tests verify the whole requirement?** Fake gateway only.
- **Risk:** High
- **External dependency:** Payment gateway (deferred)
- **Approval and readiness layers:** Engineering: Cannot be verified yet because an external dependency is unavailable. Test verification: incomplete (see above). Owner approval: Provider not chosen (OD-01). Institutional or legal approval: Merchant agreement and finance and legal agreement not recorded. Production readiness: Not verified: no production environment exists.
- **Recommended action:** NEEDS WORK BEFORE GO-LIVE
- **Reason:** Cannot be verified against a real gateway. (High-risk rule: not accepted without complete evidence.)

#### FR-TOP-19b

- **Matrix status:** Partial
- **SRS v1.4 wording (line 2500):** **FR-TOP-19b.** Where **no** expiry timestamp is configured, coins **must** remain spendable indefinitely. The Admin Portal **must** warn that no expiry is set.
- **In plain words:** No expiry means coins never expire; Admin warned.
- **NMIMS TechFiesta example:** If no coin expiry is set, coins last indefinitely and the Admin screen warns that none is set.
- **If it fails:** Coins could expire unexpectedly or never, without anyone noticing.
- **Implementation status:** Implemented but partially tested
- **Source location:** admin-portal/src/pages/settings/Settings.tsx, apps/festival/models.py, apps/festival/registry.py, apps/festival/migrations/0004_coin_settings.py
- **Acceptance tests (matrix):** AT-TOP-11b (Partial)
- **Test evidence found:** 5 marked test(s) in 4 file(s): `tests/ledger/test_balance_api.py` (1); `tests/ledger/test_coin_expiry.py` (1); `tests/ledger/test_coin_settings_api.py` (1); `tests/ledger/test_cut_off.py` (2)
- **Project's own recorded reason for holding this Partial** (`scripts/srs_trace.py`, HELD_PARTIAL): 4.4a review M-7: unset means spendable and the configuration shows null (proven at the API), but the 'clear warning' clause is the Admin portal's, proven by Vitest, which srs_trace does not read.
- **Do the tests verify the whole requirement?** AT-TOP-11b is Partial.
- **Risk:** Low
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Built.

#### FR-TOP-22

- **Matrix status:** Partial
- **SRS v1.4 wording (line 2525):** **FR-TOP-22.** The top-up screen and the top-up confirmation email **must** both state, in plain language, that: - Coins are valid **until the stated expiry**, and have **no value afterwards** — the screen **must** show the configured expiry timestamp where one is set, and say that an expiry may be set where one is not - Top-ups are **non-refundable** - Coins **cannot** be converted back into money - Redemption is **subject to availability** — items may run out of stock (FR-RDM-20)
- **In plain words:** Top-up screen and email state expiry plainly.
- **NMIMS TechFiesta example:** The top-up email states the date after which coins have no value.
- **If it fails:** Students could complain they were not told about expiry.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/topups/emails.py, apps/topups/terms.py
- **Acceptance tests (matrix):** AT-TOP-12 (Partial), AT-TOP-18 (Tested)
- **Test evidence found:** 7 marked test(s) in 4 file(s): `tests/topups/test_at_top_12_disclosure.py` (3); `tests/topups/test_at_top_13_acknowledge.py` (1); `tests/topups/test_cutoff_and_late.py` (2); `tests/topups/test_topup_email.py` (1)
- **Project's own recorded reason for holding this Partial** (`scripts/srs_trace.py`, HELD_PARTIAL): 4.11a plan section 1 (TD-24): the API terms (four statements, the expiry date) and the confirmation email are proven; 'the top-up screen must state' is Team A's screen (Phase 5).
- **Do the tests verify the whole requirement?** Email and terms tested; screen wording is Team A.
- **Risk:** Medium
- **External dependency:** Team A screen wording
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Backend text built.

#### FR-PAY-3c

- **Matrix status:** Partial
- **SRS v1.4 wording (line 696):** **FR-PAY-3c.** The order **must** record: order ID, participant (payer) ID, line items, total amount, gateway order ID, gateway payment ID, payment state and full state history.
- **In plain words:** Order records IDs, amounts, states and history.
- **NMIMS TechFiesta example:** A registration order records the payer, the line items, the total and every payment state change.
- **If it fails:** Disputed payments could not be reconciled.
- **Implementation status:** Implemented but partially tested
- **Source location:** No source comment cites this ID. Matrix-listed endpoint: POST /api/registrations; POST /api/payments/initiate (Payments). Who: Participant (own) (location not independently traced)
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** 1 marked test(s) in 1 file(s): `tests/registrations/test_order_reads.py` (1)
- **Do the tests verify the whole requirement?** One order-detail test.
- **Risk:** Medium
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: Finance agreement not recorded. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Order model exists.

#### FR-PAY-4

- **Matrix status:** Partial
- **SRS v1.4 wording (line 710):** **FR-PAY-4.** All real-money collection **must** go through a configured payment gateway (Razorpay, UPI or equivalent). The system **must not** handle, store or transmit card numbers, UPI PINs, CVVs or bank credentials at any point.
- **In plain words:** All collection through a gateway; system never stores card data.
- **NMIMS TechFiesta example:** Card details are entered on the gateway's page; our system never sees or stores them.
- **If it fails:** The festival would take on card-data compliance risk.
- **Implementation status:** Cannot be verified yet because an external dependency is unavailable
- **Source location:** No source comment cites this ID. Matrix-listed endpoint: POST /api/payments/initiate (Payments). Who: Participant (own) (location not independently traced)
- **Acceptance tests (matrix):** No acceptance test is linked in the matrix
- **Test evidence found:** 9 marked test(s) in 2 file(s): `tests/payments/test_fake_guard.py` (8); `tests/payments/test_initiate_endpoint.py` (1)
- **Do the tests verify the whole requirement?** Fake gateway only; no card data fields exist.
- **Risk:** High
- **External dependency:** Payment gateway (deferred)
- **Approval and readiness layers:** Engineering: Cannot be verified yet because an external dependency is unavailable. Test verification: incomplete (see above). Owner approval: Provider not chosen (OD-01). Institutional or legal approval: Merchant agreement and finance and legal agreement not recorded. Production readiness: Not verified: no production environment exists.
- **Recommended action:** NEEDS WORK BEFORE GO-LIVE
- **Reason:** Cannot be verified until a gateway exists. (High-risk rule: not accepted without complete evidence.)

### Audit (2)

#### FR-AUD-1

- **Matrix status:** Partial
- **SRS v1.4 wording (line 869):** **FR-AUD-1.** The system **must** retain an immutable audit record for every one of the following: | Category | Audited events | |---|---| | Identity | Signup, OTP issue and verification (with purpose), external approval request, approval, rejection, login, failed login, logout, **password reset request, reset OTP issue, reset verification attempt**, password change, **setup-link issue and consumption, temporary-password issue, security-state set and cleared, Admin-forced reset**, profile change. **Credentials themselves are never recorded** | | Access | Role assignment, permission grant, permission revocation, permission expiry | | Configuration | Any change to festival calendar, exhibit, event, coin rule, rate, cap, deadline, threshold or operating window — with before and after values [...]
- **In plain words:** Immutable audit for listed event categories.
- **NMIMS TechFiesta example:** Signup, approvals, coin changes, exports and setting changes all leave permanent audit rows.
- **If it fails:** Important actions could be denied or invisible.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/access/services.py, apps/access/tasks.py, apps/accounts/sessions.py, apps/audit/actions.py
- **Acceptance tests (matrix):** AT-SQ-29 (Tested), AT-AUD-01 (Pending)
- **Test evidence found:** 37 marked test(s) in 22 file(s): `tests/access/test_grant_expiry.py` (2); `tests/access/test_grant_scope.py` (1); `tests/access/test_grants.py` (2); `tests/accounts/test_credential_audit_trail.py` (1); and 18 more file(s)
- **Do the tests verify the whole requirement?** AT-AUD-01 is Pending: each audited category is not exercised in one test.
- **Risk:** High
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** NEEDS WORK BEFORE GO-LIVE
- **Reason:** High risk. (High-risk rule: not accepted without complete evidence.)

#### FR-AUD-2

- **Matrix status:** Partial
- **SRS v1.4 wording (line 888):** **FR-AUD-2.** Every audit record **must** carry: | Field | Notes | |---|---| | Audit ID | Unique | | Actor ID | Account that acted, or `SYSTEM` for scheduled jobs | | Actor type | Role at the time of acting, plus any permission exercised | | Participant ID | Subject of the action, where applicable | | Event ID | Where applicable | | Attempt / challenge / registration / payment ID | Where applicable | | Terminal ID | Where applicable | | Action | Enumerated action code | | Reason | Mandatory where the action requires one | | Previous status | Where the action changed a status | | New status | Where the action changed a status | | Correlation ID | Groups all records arising from one business event | | Timestamp | Immutable server time | | Source address | Where the action came over the [...]
- **In plain words:** Audit record fields.
- **NMIMS TechFiesta example:** An audit row shows who acted, their role, the person affected, the action, the reason and the time.
- **If it fails:** Audit rows would be too thin to investigate with.
- **Implementation status:** Implemented and fully tested
- **Source location:** apps/accounts/serializers.py, apps/audit/actions.py, apps/audit/models.py, apps/audit/serializers.py
- **Acceptance tests (matrix):** AT-AUD-02 (Tested), AT-AUD-03 (Partial)
- **Test evidence found:** 6 marked test(s) in 4 file(s): `tests/accounts/test_profile_audit_privacy.py` (1); `tests/audit/test_audit_service.py` (3); `tests/ledger/test_coin_settings_api.py` (1); `tests/notifications/test_email_template_audit.py` (1)
- **Do the tests verify the whole requirement?** Every record field tested.
- **Risk:** Medium
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented and fully tested. Test verification: complete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Built and tested.

### Content and notifications (1)

#### FR-CNT-13

- **Matrix status:** Partial
- **SRS v1.4 wording (line 2861):** **FR-CNT-13.** The system **must** send email for: | Trigger | |---| | OTP for signup — **both** NMIMS and external paths (FR-TEAM-8a) | | **OTP for password reset** (FR-TEAM-15c) | | **Password changed confirmation** (FR-TEAM-15h) | | Staff initial credentials (FR-RBAC-14a) | | External account approval or rejection | | Team invitation | | Team invitation accepted or declined (to the leader) | | Removal from a team | | Registration confirmed, **with the per-event QR code** | | Registration voided at roster lock | | Registration cancelled by Admin | | Payment confirmed — registration, top-up or accommodation | | Top-up confirmed, with terms (FR-TOP-22) | | Accommodation confirmed or rejected | | Challenge assigned | | Challenge completion deadline approaching | | Announcements marked for [...]
- **In plain words:** System sends specified emails.
- **NMIMS TechFiesta example:** The system emails OTPs, password-change confirmations and registration confirmations as listed.
- **If it fails:** Students could miss important messages.
- **Implementation status:** Implemented but partially tested
- **Source location:** apps/accommodation/emails.py, apps/accommodation/export_notice.py, apps/challenges/emails.py, apps/challenges/sweep.py, apps/festival/migrations/0015_challenge_settings.py
- **Acceptance tests (matrix):** AT-CNT-05 (Tested)
- **Test evidence found:** 9 marked test(s) in 8 file(s): `tests/challenges/test_participation.py` (1); `tests/notifications/test_email_pipeline.py` (1); `tests/notifications/test_email_template_rendering.py` (1); `tests/notifications/test_fr_cnt_13_registry.py` (2); and 4 more file(s)
- **Project's own recorded reason for holding this Partial** (`scripts/srs_trace.py`, HELD_PARTIAL): 4.7a ET-19, 4.11a TU-17, 4.6d1, 4.6f, 4.6d2, 4.6b2, 4.6c2: templates and registry cover OTP, password changed, staff credentials, external decision, accommodation, top-up, announcements, Admin cancel, winner, roster-lock void, registration confirmed (with QR), payment confirmed, the three team emails and (4.9b) the two challenge emails. Every row of FR_CNT_13_TRIGGERS now names a registered template; the hold is left for the integration review to release.
- **Do the tests verify the whole requirement?** Registry test; not every trigger.
- **Risk:** Medium
- **External dependency:** None
- **Approval and readiness layers:** Engineering: Implemented but partially tested. Test verification: incomplete (see above). Owner approval: None required for this requirement. Institutional or legal approval: None identified in the project documents. Production readiness: Not verified: no production environment exists.
- **Recommended action:** ACCEPT FOR PHASE 4
- **Reason:** Built.

## 5. The open High-risk requirements, one by one

36 of the 37 High-risk requirements are not closed. For each: the exact gap, the evidence that exists today, the evidence that would close it, who closes it, what it depends on, and the recommended action.

| Requirement | Exact gap | Evidence available now | Required closure evidence | Responsible | Dependency | Recommended action |
|---|---|---|---|---|---|---|
| FR-CHL-19 | Registration and payment prerequisites are tested with the fake gateway only; no linked AT | 28 marked test(s) in 3 file(s): `tests/challenges/test_conditions.py` (16); `tests/challenges/test_followups.py` (11); `tests/challenges/test_participation.py` (1); No acceptance test is linked in the matrix | End-to-end sandbox test of registration and payment prerequisites through the chosen gateway, plus an acceptance test mapped to this ID | Engineering; owner chooses the provider | Payment gateway (deferred) | NEEDS WORK BEFORE GO-LIVE |
| FR-CHL-20 | Webhook-confirmed payment is tested with the fake adapter; AT-CHL-12 and AT-CHL-13 are Partial | 30 marked test(s) in 3 file(s): `tests/challenges/test_conditions.py` (16); `tests/challenges/test_review_fixes.py` (10); `tests/challenges/test_reward_recheck.py` (4); AT-CHL-12 (Partial), AT-CHL-13 (Partial) | Sandbox test that only a signed, in-time webhook satisfies a challenge and a browser success page does not; AT-CHL-12 and AT-CHL-13 closed | Engineering; owner chooses the provider | Payment gateway (deferred) | NEEDS WORK BEFORE GO-LIVE |
| FR-CHL-21 | Duplicate-callback handling is tested with the fake adapter; AT-CHL-14 is Partial | 16 marked test(s) in 1 file(s): `tests/challenges/test_conditions.py` (16); AT-CHL-14 (Partial) | Sandbox test of duplicate gateway callbacks producing one reward and a correct participant-and-assignment link; AT-CHL-14 closed | Engineering; owner chooses the provider | Payment gateway (deferred) | NEEDS WORK BEFORE GO-LIVE |
| FR-CHL-26 | AT-CHL-15 is Partial; the exactly-once rule has marked and race tests but the AT is not closed | 29 marked test(s) in 3 file(s): `tests/challenges/test_conditions.py` (16); `tests_committed/test_sidequest_challenge_cancellation_races.py` (4); `tests_committed/test_sidequest_challenge_condition_races.py` (9); AT-CHL-15 (Partial) | AT-CHL-15 closed: map the existing exactly-once and race tests to it and add the two-approvals scenario in one named test | Engineering and QA | None | NEEDS WORK BEFORE GO-LIVE |
| FR-CHL-27 | AT-CHL-10 is Partial; only two marked tests | 2 marked test(s) in 2 file(s): `tests/challenges/test_late_approval.py` (1); `tests/challenges/test_participation.py` (1); AT-CHL-10 (Partial) | AT-CHL-10 closed: a test where a rejected, expired or failed assignment is later satisfied and still earns nothing | Engineering and QA | None | NEEDS WORK BEFORE GO-LIVE |
| FR-TEAM-9 | Required fields, optional programme and gender are tested, but the project holds this Partial because the gender field is conditional (required only for accommodation, SRS L1440) and untested for that case | 3 marked test(s) in 1 file(s): `tests/accounts/test_signup_external.py` (3); No acceptance test is linked in the matrix | A test of the conditional gender field (required only for accommodation) so the project can release the hold | Engineering and QA | None | NEEDS WORK BEFORE GO-LIVE |
| FR-TEAM-46 | AT-TEAM-20 is Pending; team checkout is disabled by a code constant | No acceptance-marked test cites this ID.; AT-TEAM-20 (Pending) | With team checkout enabled in a test environment and a sandbox gateway: a test that the leader pays the whole fee and no member is charged; AT-TEAM-20 closed | Engineering; owner decides when team checkout may be enabled | Payment gateway and team checkout (off by owner instruction) | NEEDS WORK BEFORE GO-LIVE |
| FR-API-3 | One marked test (API closed by default); the admin role walk and route registries exist but are not mapped | 1 marked test(s) in 1 file(s): `tests/core/test_settings.py` (1); No acceptance test is linked in the matrix | Map the admin role walk and the route registry to this ID, plus a test that every state-changing route refuses an unauthorised role | Engineering and QA | None | NEEDS WORK BEFORE GO-LIVE |
| FR-API-27 | Suspended participant and suspended stall refusal tested; insufficient balance, zero stock and expired coins each with a distinct code are not mapped | 5 marked test(s) in 2 file(s): `tests/redemption/test_redemption_flow.py` (2); `tests/redemption/test_redemption_hardening.py` (3); No acceptance test is linked in the matrix | One test per refusal: insufficient balance, zero stock, suspended stall, expired coins, each asserting its distinct error code | Engineering and QA | None | NEEDS WORK BEFORE GO-LIVE |
| FR-API-29 | Several server-side rules tested; the rule-by-rule table in the SRS is not fully mapped | 5 marked test(s) in 3 file(s): `tests/accounts/test_campus_other.py` (2); `tests/accounts/test_signup_nmims.py` (2); `tests/registrations/test_checkout.py` (1); AT-SEC-02 (Pending) | A table of each SRS section 15.6 rule with a test that sends the bad value directly to the server | Engineering and QA | None | NEEDS WORK BEFORE GO-LIVE |
| FR-API-31a | AT-API-02 is Partial; no on-device camera test exists | 1 marked test(s) in 1 file(s): `tests/sidequest/mystery/test_mystery_config_and_api.py` (1); AT-API-02 (Partial) | Test notes from real volunteer phones scanning QR codes in the check-in and lab pages; AT-API-02 closed | Engineering and the staff lead | Real phones and Team A scanner pages | NEEDS WORK BEFORE GO-LIVE |
| FR-API-31b | AT-API-01 is Pending; lookup by SAP ID and Unique ID tested in check-in and lab | 4 marked test(s) in 4 file(s): `tests/attendance/test_manual_lookup_reads.py` (1); `tests/attendance/test_scan.py` (1); `tests/sidequest/mystery/test_mystery_config_and_api.py` (1); `tests/sidequest/test_lab_desk.py` (1); AT-API-01 (Pending) | A manual-entry fallback test for every scan flow (check-in, lab, attempt start, redemption); AT-API-01 closed | Engineering and QA | None | NEEDS WORK BEFORE GO-LIVE |
| FR-DATA-12 | The unique constraint exists in migration 0007; AT-CHL-15 is Partial and no marked test names this ID | No acceptance-marked test cites this ID.; AT-CHL-15 (Partial) | A test that the database itself refuses a second reward row for one assignment (raw insert), mapped to this ID and AT-CHL-15 | Engineering and QA | None | NEEDS WORK BEFORE GO-LIVE |
| FR-RDM-12a | AT-RDM-16 is Pending; the lookup and wrong-code refusal are tested | 2 marked test(s) in 1 file(s): `tests/redemption/test_redemption_flow.py` (2); AT-RDM-16 (Pending) | A test of the short-lived redemption code expiry and the name-and-item display before confirmation; AT-RDM-16 closed | Engineering and QA | None | NEEDS WORK BEFORE GO-LIVE |
| NFR-SYS-2 | One race test with production timeouts; no test at 300 concurrent users | 1 marked test(s) in 1 file(s): `tests_committed/test_registration_races.py` (1); AT-SYS-02 (Pending) | A load test at 2,000 accounts, 5,000 registrations and 300 concurrent users on a production-like environment, with the report | Engineering with hosting | Load-test environment | NEEDS WORK BEFORE GO-LIVE |
| NFR-SYS-2a | No spike test | No acceptance-marked test cites this ID.; AT-SYS-03 (Pending) | Spike tests for registration opening, payment, check-in, lab and redemption, with the report | Engineering with hosting | Load-test environment | NEEDS WORK BEFORE GO-LIVE |
| NFR-SYS-4 | AT-SYS-03/04/05 Pending | No acceptance-marked test cites this ID.; AT-SYS-03 (Pending), AT-SYS-04 (Pending), AT-SYS-05 (Pending) | Tests showing public browsing load does not slow registration and staff paths; AT-SYS-03, 04 and 05 closed | Engineering with hosting | Load-test environment | NEEDS WORK BEFORE GO-LIVE |
| FR-REG-32 | One mapped test covers the mandatory reason and audit; distinguishability in reports is not mapped | 2 marked test(s) in 1 file(s): `tests/attendance/test_manual_lookup_reads.py` (2); No acceptance test is linked in the matrix | A test that manual check-ins are distinguishable from QR check-ins in reporting, mapped to this ID | Engineering and QA | None | NEEDS WORK BEFORE GO-LIVE |
| FR-RBAC-4 | Seven marked tests show one audit row with the five facts for each action; no AT is mapped | 7 marked test(s) in 5 file(s): `tests/ledger/test_at_pay_14_correction.py` (1); `tests/ledger/test_correction_audit.py` (3); `tests/redemption/test_redemption_admin.py` (1); `tests/redemption/test_redemption_schema.py` (1); and 1 more file(s); No acceptance test is linked in the matrix | A test per Coin Manager action showing actor, target, amount, reason and time in the audit row, mapped to this ID | Engineering and QA | None | NEEDS WORK BEFORE GO-LIVE |
| FR-RBAC-5 | Threshold, debit, approval and no-balance-change-while-pending tests exist, but the project holds this Partial until later reversal paths re-prove it | 36 marked test(s) in 9 file(s): `tests/ledger/test_at_pay_15_threshold.py` (4); `tests/ledger/test_at_pay_16_reversal_approval.py` (3); `tests/ledger/test_correction_guards.py` (5); `tests/ledger/test_correction_permissions.py` (1); and 5 more file(s); No acceptance test is linked in the matrix | An integration review that re-proves both halves across every reversal and adjustment path, then release of the hold in the traceability map | Engineering and QA, with the test owners | None | NEEDS WORK BEFORE GO-LIVE |
| FR-RBAC-6 | Coordinator scope, demotion and suspension tests exist and AT-RBAC-02 is Tested, but the project holds this Partial until an integration review re-proves AT-RBAC-02 across the later surfaces | 25 marked test(s) in 7 file(s): `tests/attendance/test_scope.py` (1); `tests/events/test_at_rbac_02_coordinator_scope.py` (5); `tests/events/test_authorisation_matrix.py` (4); `tests/events/test_effective_assignment_service.py` (1); and 3 more file(s); AT-RBAC-02 (Tested) | An integration review that re-proves AT-RBAC-02 across the registrations view, check-in, attendance and results submission, then release of the hold | Engineering and QA | None | NEEDS WORK BEFORE GO-LIVE |
| NFR-SEC-4 | AT-SEC-08 is Partial; log redaction and credential sweep tests exist | 55 marked test(s) in 4 file(s): `tests/core/test_logging_exception_redaction.py` (9); `tests/core/test_logging_redaction.py` (5); `tests/core/test_settings.py` (1); `tests/security/test_credential_sweep.py` (40); AT-SEC-08 (Partial) | AT-SEC-08 closed: a search for secrets in source control, logs and API responses, run and recorded | Engineering and security reviewer | None | NEEDS WORK BEFORE GO-LIVE |
| NFR-SEC-5 | AT-SEC-01 is Partial; plain HTTP rejection tested locally | 2 marked test(s) in 2 file(s): `tests/core/test_api_contract.py` (1); `tests/core/test_secure_proxy_header.py` (1); AT-SEC-01 (Partial) | On the real host: plain HTTP refused, HTTPS and HSTS present, trusted-proxy setting correct; AT-SEC-01 closed | Hosting and engineering | Production host configuration | NEEDS WORK BEFORE GO-LIVE |
| NFR-SEC-6 | AT-SEC-02 is Pending; two form-rule tests | 2 marked test(s) in 2 file(s): `tests/accounts/test_campus_other.py` (1); `tests/accounts/test_signup_nmims.py` (1); AT-SEC-02 (Pending) | AT-SEC-02 closed: server-side validation test for every state-changing endpoint's schema | Engineering and QA | None | NEEDS WORK BEFORE GO-LIVE |
| NFR-SEC-7 | AT-SEC-04 is Partial; CSRF and auth tests exist | 12 marked test(s) in 6 file(s): `tests/accounts/test_login.py` (1); `tests/content/test_content_images.py` (1); `tests/core/test_api_contract.py` (1); `tests/notifications/test_email_template_api.py` (1); and 2 more file(s); AT-SEC-03 (Tested), AT-SEC-04 (Partial), AT-SEC-05 (Tested) | AT-SEC-04 closed: evidence for injection and output-encoding on admin views; CSRF already tested | Engineering and security reviewer | None | NEEDS WORK BEFORE GO-LIVE |
| FR-ANL-13 | AT-ANL-03 is Partial; imbalance surfacing tested | 4 marked test(s) in 2 file(s): `tests/analytics/test_circulation.py` (3); `tests/reconciliation/test_checks.py` (1); AT-ANL-03 (Partial), AT-ANL-04 (Tested) | AT-ANL-03 closed: a test that an imbalance is surfaced prominently in the report and the dashboard | Engineering and QA | None | NEEDS WORK BEFORE GO-LIVE |
| FR-ANL-22 | AT-ANL-08 is Partial; export audit tested for several exports | 11 marked test(s) in 6 file(s): `tests/accommodation/test_warden_export.py` (1); `tests/attendance/test_export.py` (1); `tests/challenges/test_closeout_and_reports.py` (1); `tests/reconciliation/test_b2_checks.py` (1); and 2 more file(s); AT-ANL-08 (Partial) | AT-ANL-08 closed: one test per export type showing admin, scope and time in the audit row | Engineering and QA | None | NEEDS WORK BEFORE GO-LIVE |
| FR-LDG-8 | Atomicity tests for the engine; AT-PAY-09 Tested but not every coin-moving endpoint | 6 marked test(s) in 3 file(s): `tests/ledger/test_at_pay_09_atomic.py` (4); `tests/predictions/test_stakes.py` (1); `tests/registrations/test_confirmation.py` (1); AT-PAY-09 (Tested) | A rollback test for every coin-moving caller (not only the engine), AT-PAY-09 extended | Engineering and QA | None | NEEDS WORK BEFORE GO-LIVE |
| FR-LDG-17 | Reversal-needs-Admin tests (AT-PAY-16 Tested) cover the coin and top-up reversal paths, but the project holds this Partial while the remaining module reversal paths complete | 53 marked test(s) in 16 file(s): `tests/ledger/test_at_pay_16_reversal_approval.py` (6); `tests/ledger/test_correction_guards.py` (5); `tests/ledger/test_correction_inputs.py` (2); `tests/ledger/test_correction_lookups.py` (2); and 12 more file(s); AT-PAY-16 (Tested) | Re-proof across every remaining module reversal path, then release of the hold | Engineering and QA | None | NEEDS WORK BEFORE GO-LIVE |
| FR-CFG-13 | AT-CFG-07 is Partial; audit with before and after values tested for main settings | 23 marked test(s) in 14 file(s): `tests/events/test_event_crud_api.py` (2); `tests/festival/test_config_api.py` (1); `tests/festival/test_config_audit.py` (4); `tests/festival/test_config_festival.py` (1); and 10 more file(s); AT-CFG-07 (Partial) | AT-CFG-07 closed: before and after values and acting Admin shown for every configuration group | Engineering and QA | None | NEEDS WORK BEFORE GO-LIVE |
| FR-TOP-5 | Fake gateway only | 3 marked test(s) in 1 file(s): `tests/topups/test_at_top_03_credit.py` (3); No acceptance test is linked in the matrix | Sandbox top-up purchase end to end through the chosen gateway | Engineering; owner chooses the provider | Payment gateway (deferred) | NEEDS WORK BEFORE GO-LIVE |
| FR-PAY-4 | Fake gateway only; no card data fields exist | 9 marked test(s) in 2 file(s): `tests/payments/test_fake_guard.py` (8); `tests/payments/test_initiate_endpoint.py` (1); No acceptance test is linked in the matrix | Provider integration review confirming no card, PIN or CVV passes through or is stored, plus a sandbox test | Engineering and security reviewer; owner chooses the provider | Payment gateway (deferred) | NEEDS WORK BEFORE GO-LIVE |
| FR-AUD-1 | AT-AUD-01 is Pending: each audited category is not exercised in one test | 37 marked test(s) in 22 file(s): `tests/access/test_grant_expiry.py` (2); `tests/access/test_grant_scope.py` (1); `tests/access/test_grants.py` (2); `tests/accounts/test_credential_audit_trail.py` (1); and 18 more file(s); AT-SQ-29 (Tested), AT-AUD-01 (Pending) | AT-AUD-01 closed: a test that exercises each audited category in the SRS table | Engineering and QA | None | NEEDS WORK BEFORE GO-LIVE |
| NFR-PRIV-1 | AT-RBAC-13 Tested; 19 tests; vendor and role visibility not exhaustively mapped | 19 marked test(s) in 15 file(s): `tests/accommodation/test_booking_submission.py` (1); `tests/accounts/test_signup_external.py` (4); `tests/analytics/test_privacy.py` (1); `tests/attendance/test_export.py` (1); and 11 more file(s); AT-RBAC-13 (Tested) | A role-by-role visibility test for personal data (vendor, volunteer, coordinator, coin manager), mapped to this ID | Engineering and QA | None | NEEDS WORK BEFORE GO-LIVE |
| NFR-PRIV-3 | 111 tests with synthetic data; no live enablement | 111 marked test(s) in 17 file(s): `tests/accommodation/test_pr4_hardening.py` (2); `tests/accommodation/test_welfare_purge_verify.py` (2); `tests/accounts/test_campus_other.py` (1); `tests/accounts/test_profile.py` (1); and 13 more file(s); No acceptance test is linked in the matrix | Evidence from a rehearsed purge in a non-production copy with the second-Admin approval and the institutional statement; production purge stays off until approved | Engineering; institution approves the purge | Purge stays off until approvals | NEEDS WORK BEFORE GO-LIVE |
| NFR-API-1 | ETag tests only; no p95 measurement | 3 marked test(s) in 3 file(s): `tests/content/test_announcement_reads.py` (1); `tests/events/test_at_cnt_10_venue_change_is_live.py` (1); `tests_committed/test_event_feed_reads.py` (1); AT-CNT-10 (Tested), AT-SYS-02 (Pending) | A measured p95 under 300 ms for public endpoints under the load assumption, with cache invalidation shown | Engineering with hosting | Load-test environment | NEEDS WORK BEFORE GO-LIVE |

High-risk items accepted: FR-DATA-13 (Implemented and fully tested).

## 6. Owner decision table

| Requirement | Simple explanation | Current status | Risk | Recommendation | Reason |
|---|---|---|---|---|---|
| FR-SQ-3 | The typing platform works out the score; our system only receives, checks, reviews, stores and pays for it. | Implemented but without mapped acceptance-test evidence | Low | ACCEPT FOR PHASE 4 | Import, validation, review and reward behaviour is built and tested under other names; only the ID mapping is missing. |
| FR-SQ-3c | The way results arrive (Excel today) must be swappable for a direct feed later without rebuilding. | Implemented but without mapped acceptance-test evidence | Low | ACCEPT FOR PHASE 4 | The source-reader split is in sidequest/sources.py; a stub-source test exists but is not mapped to this ID. |
| FR-SQ-16 | A student who is not registered, ineligible or suspended cannot be checked in to the typing lab, and is told why. | Implemented but partially tested | Medium | ACCEPT FOR PHASE 4 | The refusal path is built and one refusal is mapped; the other two refusal reasons lack a mapped test. |
| FR-SQ-27 | Typing tiers are played on the external platform; our system shows no typing content. | External responsibility | Low | EXTERNAL RESPONSIBILITY | The typing content lives on the external platform by design. |
| FR-SQ-28a | The six-step v1 flow: play, staff prepare Excel, upload, system validates, rankings, rewards after review. | Implemented but without mapped acceptance-test evidence | Medium | ACCEPT FOR PHASE 4 | Each step is built; run one rehearsal with synthetic data before the festival. |
| FR-SQ-28b | A hand-made Excel is acceptable; one bad row is reported but does not reject the whole file. | Implemented but without mapped acceptance-test evidence | Low | ACCEPT FOR PHASE 4 | Reader and per-row reporting are built; mapping missing. |
| FR-SQ-28c | Rankings are calculated on import so students see them before coins are paid; coins wait for review approval. | Implemented but without mapped acceptance-test evidence | Medium | ACCEPT FOR PHASE 4 | Leaderboard and review gating are separate and built; the ordering is by design. |
| FR-SQ-30b | A file missing a required column is rejected naming the column; missing optional columns still import. | Implemented but without mapped acceptance-test evidence | Medium | ACCEPT FOR PHASE 4 | Required-column check is in sidequest/columns.py. |
| FR-SQ-35 | Same as FR-SQ-3c: platform API can replace the file upload later. | Implemented but without mapped acceptance-test evidence | Low | ACCEPT FOR PHASE 4 | Replaceable source is built; mapping missing. |
| FR-SQ-37 | A failed check puts the result in REJECTED or REVIEW and records which check failed. | Implemented but without mapped acceptance-test evidence | Medium | ACCEPT FOR PHASE 4 | Built in sidequest/routing.py. |
| FR-SQ-51b | Admin/SideQuest Manager may set minimum score, speed or accuracy per tier; no threshold means approval alone passes. | Implemented but without mapped acceptance-test evidence | Low | ACCEPT FOR PHASE 4 | Threshold fields are in sidequest/models/config.py. |
| FR-SQ-54 | The Mystery Quest is part of v1; only its content is configurable. | Implemented but without mapped acceptance-test evidence | Low | ACCEPT FOR PHASE 4 | Mystery Quest is built (models, API, review path). |
| FR-SQ-54a | Mystery Quest has its own Admin-configured difficulty levels, coin reward and optional attempt limit. | Implemented but partially tested | Low | ACCEPT FOR PHASE 4 | Levels, rewards and attempt limits are built. |
| FR-SQ-55a | Seven kinds of Mystery activity are supported (booth visit, clue, and so on). | Implemented but partially tested | Low | ACCEPT FOR PHASE 4 | Activity kinds are built in sidequest/mystery_verification.py. |
| FR-SQ-55b | Each Mystery configuration declares how completion is verified: automatic, staff, or file import. | Implemented but without mapped acceptance-test evidence | Low | ACCEPT FOR PHASE 4 | The three verification methods exist in the model. |
| FR-SQ-59a | Rankings are separate per festival day, activity and difficulty tier. | Implemented but without mapped acceptance-test evidence | Medium | ACCEPT FOR PHASE 4 | A mistake would mis-rank, so the settlement tests should be mapped before go-live review, but the behaviour exists. |
| FR-SQ-62c | Accuracy and time are required import fields; a board cannot be ranked without them. | Implemented but without mapped acceptance-test evidence | Low | ACCEPT FOR PHASE 4 | Built; mapping missing. |
| FR-CHL-1 | Challenges are grouped into daily pools. | Implemented but without mapped acceptance-test evidence | Low | ACCEPT FOR PHASE 4 | Pools are built in challenges/models.py and service.py. |
| FR-CHL-2 | Coin Manager and SideQuest Manager can create and maintain pools; proposed rewards and deadlines. | Implemented but without mapped acceptance-test evidence | Low | ACCEPT FOR PHASE 4 | Pool routes are role-checked; mapping missing. |
| FR-CHL-5 | The list of sample challenges is illustrative; Admin defines the real ones. | Implemented but without mapped acceptance-test evidence | Low | ACCEPT FOR PHASE 4 | Illustrative text in the SRS. |
| FR-CHL-6 | Each challenge defines name, description, eligibility, period, acceptance deadline, completion deadline and more. | Implemented but without mapped acceptance-test evidence | Medium | ACCEPT FOR PHASE 4 | Fields are in the challenge definition model. |
| FR-CHL-10a | The reward is paid only after every requirement is verified; accepting and paying a fee only buys the attempt. | Implemented but without mapped acceptance-test evidence | Medium | ACCEPT FOR PHASE 4 | Covered by the FR-CHL-24 tests. |
| FR-CHL-19 | Registration or payment prerequisites must be completed before the challenge deadline. | Implemented but partially tested | High | NEEDS WORK BEFORE GO-LIVE | Real-gateway behaviour cannot be proven until a provider is chosen, and this is High risk. |
| FR-CHL-20 | Payment for a challenge counts only if the gateway confirms it before the deadline; the browser success page is not enough. | Cannot be verified yet because an external dependency is unavailable | High | NEEDS WORK BEFORE GO-LIVE | Cannot be verified against a real gateway; High risk. |
| FR-CHL-21 | A successful payment is linked to the participant and the assignment; duplicate callbacks make no duplicate reward. | Cannot be verified yet because an external dependency is unavailable | High | NEEDS WORK BEFORE GO-LIVE | Cannot be verified against a real gateway; High risk. |
| FR-CHL-22 | Evidence must be uploaded before the deadline and reviewed by a manager before reward. | Implemented but partially tested | Medium | ACCEPT FOR PHASE 4 | Evidence upload and review are built; remaining AT gap is mapping. |
| FR-CHL-24 | A reward issues only when every configured condition is verified. | Implemented but partially tested | Medium | ACCEPT FOR PHASE 4 | Behaviour looks well covered; not confirmed against every clause. |
| FR-CHL-25 | The reward record carries participant, challenge, config version, assignment, evidence, verifier, time, and ID. | Implemented but without mapped acceptance-test evidence | Medium | ACCEPT FOR PHASE 4 | Reward fields and guards are in migration 0007 and challenges/rewards.py. |
| FR-CHL-26 | A completed challenge is rewarded exactly once, enforced by an idempotency key. | Implemented but partially tested | High | NEEDS WORK BEFORE GO-LIVE | High risk (double payout); close the AT mapping before go-live. |
| FR-CHL-27 | A rejected, expired or failed challenge can never be rewarded later. | Implemented but partially tested | High | NEEDS WORK BEFORE GO-LIVE | High risk (reward after failure); add the late-satisfaction scenario test. |
| FR-TEAM-2 | Signup first asks whether the applicant is an NMIMS student. | Implemented but partially tested | Low | ACCEPT FOR PHASE 4 | Signup routes are separated. |
| FR-TEAM-3 | NMIMS applicants give name, college email, SAP ID, mobile; SAP ID unique. | Implemented but partially tested | Medium | ACCEPT FOR PHASE 4 | Built in accounts/models.py and serializers. |
| FR-TEAM-4 | Account starts PENDING_OTP; becomes ACTIVE only after the college-email OTP. | Implemented but partially tested | Medium | ACCEPT FOR PHASE 4 | OTP flow built and tested broadly. |
| FR-TEAM-8 | External applicants use a separate form and join the approval queue only after email verification. | Implemented but partially tested | Medium | ACCEPT FOR PHASE 4 | External flow built; approval queue entry after OTP tested. |
| FR-TEAM-9 | External form collects name, email, mobile, college, city, year and a college ID card upload. | Implemented but partially tested | High | NEEDS WORK BEFORE GO-LIVE | Held Partial by the project itself (srs_trace HELD_PARTIAL); risk is High because ID documents are personal data. |
| FR-TEAM-11 | Admin sees pending external requests with details and ID, and can approve or reject with a reason. | Implemented but partially tested | Medium | ACCEPT FOR PHASE 4 | Approve and reject with reason tested via approval routes. |
| FR-TEAM-16 | External participants have no SAP ID; everywhere a SAP ID works, a Unique User ID must too. | Implemented but partially tested | Medium | ACCEPT FOR PHASE 4 | Lookup supports both identifiers. |
| FR-TEAM-18 | The Unique User ID is stable, shown on the dashboard, and shareable. | Implemented but partially tested | Low | ACCEPT FOR PHASE 4 | Exposed in the me endpoint. |
| FR-TEAM-34 | An all-external team is led by an external member who pays for the team. | Implemented but without mapped acceptance-test evidence | Medium | ACCEPT FOR PHASE 4 | External leaders are allowed in code; end-to-end payment cannot run while checkout is off. |
| FR-TEAM-40 | Admin sets a roster lock time per event that may differ from registration close. | Implemented but partially tested | Medium | ACCEPT FOR PHASE 4 | Lock time field is in the event model. |
| FR-TEAM-46 | The leader pays the whole team fee; the system never splits or collects from members. | Cannot be verified yet because an external dependency is unavailable | High | NEEDS WORK BEFORE GO-LIVE | Cannot be verified end to end until checkout is enabled with a gateway; High risk. |
| FR-TEAM-47 | Members reimburse the leader outside the system. | External responsibility | Low | EXTERNAL RESPONSIBILITY | Reimbursement is outside the system by SRS design. |
| FR-API-2 | Endpoints fall into public, participant and staff classes. | Implemented but partially tested | Medium | ACCEPT FOR PHASE 4 | Built and registry-checked. |
| FR-API-3 | Every change is authorised on the server, regardless of what the screen shows. | Implemented but partially tested | High | NEEDS WORK BEFORE GO-LIVE | High risk; map the existing role-walk and registry tests so this ID has direct evidence. |
| FR-API-9 | Money is whole paise; coins are whole numbers. | Implemented and fully tested | Medium | ACCEPT FOR PHASE 4 | Built and tested at the API layer; storage is covered by FR-DATA-19. |
| FR-API-10 | Public content is cacheable with cache headers and ETags. | Implemented but partially tested | Medium | ACCEPT FOR PHASE 4 | Caching built; performance is covered by NFR-API-1. |
| FR-API-19a | A pre-checkout validation endpoint shows the total without reserving anything. | Implemented but partially tested | Medium | ACCEPT FOR PHASE 4 | Endpoint built. |
| FR-API-20c | Order detail shows each child registration state. | Implemented but partially tested | Low | ACCEPT FOR PHASE 4 | Built. |
| FR-API-27 | Redemption refused with distinct codes for low balance, no stock, vendor suspended, or coins expired. | Implemented but partially tested | High | NEEDS WORK BEFORE GO-LIVE | High risk; add a test per code. |
| FR-API-28 | Errors use distinct codes (validation, inactive account, OTP...). | Implemented and fully tested | Low | ACCEPT FOR PHASE 4 | Built and tested. |
| FR-API-29 | Every frontend rule is re-checked on the server. | Implemented but partially tested | High | NEEDS WORK BEFORE GO-LIVE | High risk; map each rule or add the missing ones. |
| FR-API-31 | Registration cannot work end to end until Team A finishes frontend items 1, 2, 3 and 10. | External responsibility | Medium | EXTERNAL RESPONSIBILITY | Frontend is Team A's. |
| FR-API-31a | Staff scan pages must work on a volunteer's phone browser with camera QR and manual fallback. | Implemented but partially tested | High | NEEDS WORK BEFORE GO-LIVE | High risk; test on real phones. |
| FR-API-31b | Every scan flow falls back to typing a SAP ID or Unique User ID. | Implemented but partially tested | High | NEEDS WORK BEFORE GO-LIVE | High risk; map a manual-fallback test for every scan flow. |
| FR-DATA-2d | The database blocks two ACTIVE reservations for the same order and event. | Implemented but without mapped acceptance-test evidence | Medium | ACCEPT FOR PHASE 4 | Constraint present in registrations/models.py. |
| FR-DATA-11d | A challenge free flag must match its fee. | Implemented but without mapped acceptance-test evidence | Medium | ACCEPT FOR PHASE 4 | Built; mapping missing. |
| FR-DATA-12 | The database blocks two reward rows for one assignment. | Implemented but without mapped acceptance-test evidence | High | NEEDS WORK BEFORE GO-LIVE | High risk; add a direct test of the database refusing a second reward row. |
| FR-DATA-13 | Stock is decreased under a row lock inside the redemption transaction. | Implemented and fully tested | High | ACCEPT FOR PHASE 4 | Built and tested; risk High because stock integrity. |
| FR-DATA-18 | Configuration is versioned and settled records store the version. | Implemented but partially tested | Medium | ACCEPT FOR PHASE 4 | Built for settings and challenges. |
| FR-DATA-19 | No floats for money or coins. | Implemented but partially tested | Medium | ACCEPT FOR PHASE 4 | Integer fields used throughout. |
| FR-DATA-20 | Timestamps keep timezone; festival days use India time. | Implemented but partially tested | Medium | ACCEPT FOR PHASE 4 | Built; not shown for every table. |
| FR-DATA-21 | Events, challenges, items that history uses are soft-deleted. | Implemented but partially tested | Low | ACCEPT FOR PHASE 4 | Built for the main entities. |
| FR-DATA-22 | Tables carry created and updated times. | Implemented but partially tested | Low | ACCEPT FOR PHASE 4 | Convention applied in models. |
| FR-DATA-24 | Foreign keys are enforced. | Implemented but partially tested | Low | ACCEPT FOR PHASE 4 | Foreign keys are real constraints. |
| FR-SYS-1 | All participant features are exposed as a JSON API. | Implemented but without mapped acceptance-test evidence | Low | ACCEPT FOR PHASE 4 | All participant functions are JSON endpoints. |
| FR-SYS-2 | Team B provides the Admin Portal. | Implemented but without mapped acceptance-test evidence | Low | ACCEPT FOR PHASE 4 | The Admin Portal is built and has its own test suite. |
| FR-SYS-3 | One application and one database. | Implemented but partially tested | Low | ACCEPT FOR PHASE 4 | Single application and database. |
| FR-SYS-7 | Deployments must be rollback-capable; rollbacks must not delete ledger or audit rows. | Cannot be verified yet because an external dependency is unavailable | Medium | NEEDS WORK BEFORE GO-LIVE | Cannot be verified until a deployment exists. |
| FR-SYS-8 | Irreversible migrations only outside festival hours with a verified backup. | Cannot be verified yet because an external dependency is unavailable | Medium | NEEDS WORK BEFORE GO-LIVE | Cannot be verified until a deployment exists. |
| FR-SYS-9 | No offline queueing; staff need connectivity. | Implemented but partially tested | Low | ACCEPT FOR PHASE 4 | By design nothing is queued. |
| FR-SYS-10 | Every staff action has a documented manual fallback. | Partially implemented | Medium | NEEDS WORK BEFORE GO-LIVE | Needs the staff manual and a check of each action. |
| FR-SYS-12 | The SRS stays stack-agnostic. | External responsibility | Low | EXTERNAL RESPONSIBILITY | Documentary. |
| FR-SYS-13 | Superseded clause on technology stack. | External responsibility | Low | EXTERNAL RESPONSIBILITY | Superseded clause. |
| FR-RDM-1 | Vendors are volunteer stalls giving swag and coupons. | Implemented but partially tested | Low | ACCEPT FOR PHASE 4 | Built. |
| FR-RDM-2 | No real money flows to vendors; settlement is an internal record. | Implemented but without mapped acceptance-test evidence | Low | ACCEPT FOR PHASE 4 | Built as record, no payout code. |
| FR-RDM-3 | A vendor account is a stall, not a person. | Implemented but partially tested | Low | ACCEPT FOR PHASE 4 | Built. |
| FR-RDM-6 | Admin configures stall name, place, hours, items, status. | Implemented but partially tested | Low | ACCEPT FOR PHASE 4 | Built. |
| FR-RDM-12a | Stall operator enters the student's short-lived code and sees name and item before confirming. | Implemented but partially tested | High | NEEDS WORK BEFORE GO-LIVE | High risk; add the short-lived-code expiry scenario. |
| FR-RDM-23 | Item may belong to several vendors; stock either shared or per stall. | Implemented but partially tested | Medium | ACCEPT FOR PHASE 4 | Built. |
| FR-RDM-24 | Admin sees live stock and low-stock warnings. | Implemented but partially tested | Medium | ACCEPT FOR PHASE 4 | Built. |
| NFR-SYS-1 | Needs ACID DB, stable HTTPS webhook endpoint, and scheduled jobs. | Cannot be verified yet because an external dependency is unavailable | Medium | NEEDS WORK BEFORE GO-LIVE | Cannot be verified until hosting exists. |
| NFR-SYS-2 | System must handle 2,000 accounts, 5,000 registrations, 300 concurrent users. | Implemented but without mapped acceptance-test evidence | High | NEEDS WORK BEFORE GO-LIVE | High risk; run a load test. |
| NFR-SYS-2a | Each spike (registration open, payment, check-in, lab, redemption) must stay responsive. | Implemented but without mapped acceptance-test evidence | High | NEEDS WORK BEFORE GO-LIVE | High risk; run a spike test. |
| NFR-SYS-3 | Reports may be computed synchronously. | Implemented but without mapped acceptance-test evidence | Low | ACCEPT FOR PHASE 4 | Reports are synchronous. |
| NFR-SYS-4 | Spikes must be isolatable; public browsing must not hurt registration. | Implemented but without mapped acceptance-test evidence | High | NEEDS WORK BEFORE GO-LIVE | High risk; test spike isolation. |
| FR-REG-16 | Team registration reward is split among members; owner chose Option 2 (never exceed the reward). | Implemented but partially tested | Medium | ACCEPT FOR PHASE 4 | Built per owner Option 2; the AT and SRS wording need the errata. |
| FR-REG-17 | Each member gets a separate ledger entry with a shared correlation ID. | Implemented but partially tested | Medium | ACCEPT FOR PHASE 4 | Built. |
| FR-REG-31 | Reports show registered, paid, confirmed, checked-in per event. | Implemented but partially tested | Medium | ACCEPT FOR PHASE 4 | Built. |
| FR-REG-32 | Manual check-in with reason and staff identity; distinguishable in reports. | Implemented but partially tested | High | NEEDS WORK BEFORE GO-LIVE | High risk. |
| FR-REG-41 | Winning team reward is split as in FR-REG-16. | Implemented but partially tested | Medium | ACCEPT FOR PHASE 4 | Built; wording needs the errata. |
| FR-PRD-1 | Prediction rules carried forward from earlier SRS. | Implemented but without mapped acceptance-test evidence | Low | ACCEPT FOR PHASE 4 | Prediction module built. |
| FR-PRD-2 | Admin creates prediction markets. | Implemented but partially tested | Low | ACCEPT FOR PHASE 4 | Built. |
| FR-PRD-5 | Markets close automatically before results. | Implemented but partially tested | Medium | ACCEPT FOR PHASE 4 | Built. |
| FR-PRD-14 | Participants cannot stake on events they take part in if restricted. | Implemented but partially tested | Medium | ACCEPT FOR PHASE 4 | Built. |
| FR-PRD-21 | Participants see their markets and stakes. | Implemented but partially tested | Low | ACCEPT FOR PHASE 4 | Built. |
| FR-ACM-12 | Charge per person times people, shown before payment. | Implemented but partially tested | Medium | ACCEPT FOR PHASE 4 | Built per ED-C37/C49/C51; the errata is unapproved. |
| FR-ACM-12c | Form states the charge is not pro-rated. | Implemented but partially tested | Low | ACCEPT FOR PHASE 4 | The form promises no charge. |
| FR-ACM-13 | Collects identity, name, gender, college, mobile, dates. | Implemented but partially tested | Medium | ACCEPT FOR PHASE 4 | Built; intake stays closed. |
| FR-ACM-14 | Accommodation payment as separate gateway flow. | Implemented but without mapped acceptance-test evidence | Medium | ACCEPT FOR PHASE 4 | Owner decided no online payment. |
| FR-ACM-17 | Confirmation emails to applicant and occupants. | Implemented but partially tested | Medium | ACCEPT FOR PHASE 4 | Emails built. |
| FR-RBAC-3d | Admin grant-management view of per-account extra permissions. | Implemented but partially tested | Medium | ACCEPT FOR PHASE 4 | Built. |
| FR-RBAC-4 | Every Coin Manager action is audited. | Implemented but partially tested | High | NEEDS WORK BEFORE GO-LIVE | High risk; map the AT. |
| FR-RBAC-5 | Large adjustments and reversals need Admin approval and hold balances. | Implemented but partially tested | High | NEEDS WORK BEFORE GO-LIVE | Held Partial by the project itself (srs_trace HELD_PARTIAL). |
| FR-RBAC-6 | Event Coordinators see only their assigned events. | Implemented but partially tested | High | NEEDS WORK BEFORE GO-LIVE | Held Partial by the project itself (srs_trace HELD_PARTIAL). |
| NFR-SEC-4 | Secrets only from environment; never in code, logs, responses. | Implemented but partially tested | High | NEEDS WORK BEFORE GO-LIVE | High risk; close the secrets search across source, logs and responses. |
| NFR-SEC-5 | All traffic over HTTPS; plaintext rejected. | Cannot be verified yet because an external dependency is unavailable | High | NEEDS WORK BEFORE GO-LIVE | Cannot be verified until the real host exists. |
| NFR-SEC-6 | All input validated server-side. | Implemented but partially tested | High | NEEDS WORK BEFORE GO-LIVE | High risk; map server-side validation for every endpoint. |
| NFR-SEC-7 | Protection from SQL injection, XSS, CSRF. | Implemented but partially tested | High | NEEDS WORK BEFORE GO-LIVE | High risk; map XSS and injection evidence. |
| FR-ANL-12 | Coin circulation report by type. | Implemented but partially tested | Medium | ACCEPT FOR PHASE 4 | Built. |
| FR-ANL-13 | Report must balance; failure shown loudly. | Implemented but partially tested | High | NEEDS WORK BEFORE GO-LIVE | High risk; close the AT. |
| FR-ANL-19 | Report of unrecovered reversal shortfalls. | Implemented but partially tested | Medium | ACCEPT FOR PHASE 4 | Built. |
| FR-ANL-22 | Every export is audited. | Implemented but partially tested | High | NEEDS WORK BEFORE GO-LIVE | High risk; confirm every export is audited. |
| FR-LDG-3 | Ledger entry fields. | Implemented and fully tested | Medium | ACCEPT FOR PHASE 4 | Built and tested. |
| FR-LDG-8 | Coin movement and business event in one transaction. | Implemented but partially tested | High | NEEDS WORK BEFORE GO-LIVE | High risk; extend to each caller. |
| FR-LDG-17 | Reversals always need Admin authorisation. | Implemented but partially tested | High | NEEDS WORK BEFORE GO-LIVE | Held Partial by the project itself (srs_trace HELD_PARTIAL). |
| FR-CFG-12 | Admin configures festival dates and settings. | Implemented but partially tested | Medium | ACCEPT FOR PHASE 4 | Built; values pending. |
| FR-CFG-13 | Config changes audited with before/after. | Implemented but partially tested | High | NEEDS WORK BEFORE GO-LIVE | High risk. |
| FR-CFG-16 | Event states follow sequence; reversals need reason. | Implemented but partially tested | Medium | ACCEPT FOR PHASE 4 | Built. |
| FR-TOP-5 | Participants buy coins via the gateway. | Cannot be verified yet because an external dependency is unavailable | High | NEEDS WORK BEFORE GO-LIVE | Cannot be verified against a real gateway. |
| FR-TOP-19b | No expiry means coins never expire; Admin warned. | Implemented but partially tested | Low | ACCEPT FOR PHASE 4 | Built. |
| FR-TOP-22 | Top-up screen and email state expiry plainly. | Implemented but partially tested | Medium | ACCEPT FOR PHASE 4 | Backend text built. |
| FR-PAY-3c | Order records IDs, amounts, states and history. | Implemented but partially tested | Medium | ACCEPT FOR PHASE 4 | Order model exists. |
| FR-PAY-4 | All collection through a gateway; system never stores card data. | Cannot be verified yet because an external dependency is unavailable | High | NEEDS WORK BEFORE GO-LIVE | Cannot be verified until a gateway exists. |
| FR-AUD-1 | Immutable audit for listed event categories. | Implemented but partially tested | High | NEEDS WORK BEFORE GO-LIVE | High risk. |
| FR-AUD-2 | Audit record fields. | Implemented and fully tested | Medium | ACCEPT FOR PHASE 4 | Built and tested. |
| NFR-PRIV-1 | Personal data visible only to roles that need it. | Implemented but partially tested | High | NEEDS WORK BEFORE GO-LIVE | High risk. |
| NFR-PRIV-3 | Retention, export then purge with approvals. | Implemented but partially tested | High | NEEDS WORK BEFORE GO-LIVE | High risk; purge off by design. |
| FR-CNT-13 | System sends specified emails. | Implemented but partially tested | Medium | ACCEPT FOR PHASE 4 | Built. |
| NFR-API-1 | Public endpoints respond within 300 ms p95 under load. | Implemented but partially tested | High | NEEDS WORK BEFORE GO-LIVE | High risk; measure p95. |

## 7. The items that need work before go-live (reconciliation list)

40 items: 36 High-risk (section 5) and 4 Medium. The Medium items are: FR-SYS-7 (Production deployment process), FR-SYS-8 (Production deployment process), FR-SYS-10 (Operations documentation), NFR-SYS-1 (Production hosting).

IDs: FR-CHL-19, FR-CHL-20, FR-CHL-21, FR-CHL-26, FR-CHL-27, FR-TEAM-9, FR-TEAM-46, FR-API-3, FR-API-27, FR-API-29, FR-API-31a, FR-API-31b, FR-DATA-12, FR-SYS-7, FR-SYS-8, FR-SYS-10, FR-RDM-12a, NFR-SYS-1, NFR-SYS-2, NFR-SYS-2a, NFR-SYS-4, FR-REG-32, FR-RBAC-4, FR-RBAC-5, FR-RBAC-6, NFR-SEC-4, NFR-SEC-5, NFR-SEC-6, NFR-SEC-7, FR-ANL-13, FR-ANL-22, FR-LDG-8, FR-LDG-17, FR-CFG-13, FR-TOP-5, FR-PAY-4, FR-AUD-1, NFR-PRIV-1, NFR-PRIV-3, NFR-API-1

## 8. Decision summary

- Accept for Phase 4: 84. Needs work before go-live: 40. Defer: 0. External: 5.
- Items listed as accepted are recommendations only; none is accepted until you decide.
- Several accepted items depend on the SRS v1.5 errata (FR-REG-16, FR-REG-41, FR-ACM-12, 12c, 13, 14); those stay conditional until you approve the errata separately.
- Payment gateway, team checkout, accommodation intake and purge stay off.
