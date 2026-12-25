# P03 Evidence Index

Tested commit: 6f6f06bd419feacd81416fb97804dd7e4b9c182e (tag p03-tested) | Branch: p03/daily-learning-circle-operations | Scenarios: S2-P03 / seed v1 (fresh load, includes S1 and S2); P02 regression on S2 / seed v1 (fresh load); P01 regression on S1 / seed v1 | Host: Windows 11, Docker Desktop, Chrome 159.0.8154.113

Each run used its own clean start (docker compose down -v, up --build) at the tested commit. In run A the unit tests ran first, then smoke, then the P01 regression on S1; validation runs B and C each started from a fresh database, because the validation scripts change their worlds.

| Check | Result | Files |
|---|---|---|
| Baseline (P02 closure 14eba07, tag p02-closure; P02 tested commit 094205a; closure Repomix SHA-256 verified) | verified | p03-baseline-verify.txt |
| Run A: unit/integration tests (143, incl. P03 schema, sessions, cadence, agenda, recap, fixture and replay tests) | PASS | p03-c1-unittest.txt |
| Run A: P00 smoke | PASS | p03-p00-smoke.txt |
| Run A: P01 regression (61/61) | PASS | p01-regression/p01-validation-summary.txt and P01 transcripts in p01-regression/ |
| Run B: P02 regression on fresh S2 (87/87, incl. C01 replay authorization) | PASS | p02-regression/p02-validation-summary.txt and P02 transcripts in p02-regression/ |
| Run C: clean start, S2-P03 fixture twice (73, then 0) | PASS | p03-c1-compose.txt, p03-c1-fixture.txt |
| Run C: validation summary (85/85) | PASS | p03-validation-summary.txt, p03-preconditions.txt |
| P03-F01 Hybrid agenda ordering, auditability, async accessibility | PASS (15/15) | p03-f01-hybrid-agenda.txt |
| P03-H01 Equal review of live and async contributions, no scoring | PASS (4/4) | p03-h01-equal-review-no-scoring.txt |
| P03-I01 Stable snapshot, separate addendum, non-duplicating carry-forward | PASS (17/17) | p03-i01-snapshot-addendum-carry-forward.txt |
| P03-U01 API side (catch-up after missing the session) | PASS (8/8) | p03-u01-api-catch-up.txt |
| P03-S01 Unauthorized publication and recap access denied or redacted (incl. revocation, withdrawal and replay after role loss) | PASS (20/20) | p03-s01-publication-and-recap-access.txt |
| P03-F02 Time zones, daylight saving (Europe/London gap and repeated hour), cancellation, versioned cadence | PASS (17/17) | p03-f02-timezone-dst-cancellation.txt |
| Run D: P03-U01 browser (17 steps, desktop about 1876 px and 393x852 narrow, keyboard) | PASS | P03_U01_BROWSER_CHECKLIST.md, p03-u01-notes.txt, p03-u01-*.png (10) |

Screenshots: f1 console empty and live (desktop), live console (narrow); publish review with preview; l1 catch-up brief, then with addendum and completed commitment (narrow); m1 redacted brief; corrected recap with original kept; sessions list with cancellation reason; a1 refused.

Additive routes (declared): PATCH /api/v1/sessions/{id}/agenda/{item} (item status, outcome, timebox, early flag); PATCH /api/v1/sessions/{id}/follow-ups/{followup} (owner or facilitator changes state); PATCH /api/v1/circles/{id}/cadence (GAP-005, approved bounded addition in the P03 entry review).
Not exercised in P03: worker-side revocation (no P03 worker jobs; GAP-008 NOT EXERCISED). Notifications for published briefs are not in scope (GAP-017). Optional automation scripts/p03_browser_journeys.py was run during development only and was not used for this evidence.
Registers: docs/gap-analysis/GAP_REGISTER.csv (GAP-005 resolved; P03 updates to GAP-007, GAP-011, GAP-013; new GAP-015..018) | docs/Customer_Validation_Queue/P03_Business_Questions.md (no new CQ IDs) | docs/Customer_Validation_Queue/00_Consolidated_Customer_Agenda.md (P03 note)
Transcripts never contain session cookies or CSRF tokens; URL user-info is masked as <user-info>. All data is synthetic (CQ-001, CQ-005, CQ-009).
