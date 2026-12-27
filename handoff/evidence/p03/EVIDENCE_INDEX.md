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

## Review correction (P03 completion review 2026-12-26, findings A and B) · tag p03-review2

Corrected tested commit: 68c3538019869517241eb666613f339cc74f09c6 | Base: evidence commit 5affab0 (tag p03-review1) | Accepted evidence above is unchanged; correction evidence is in review-correction/.

Reproduction: before the correction (6f6f06b) a circle participant received a facilitators-only original recap and its restricted correction reason (finding A), and a follow-up owner kept seeing, and could still change, a commitment raised from a BuildOne item after the grant was revoked, in the open commitments, the brief's follow-ups and the agenda's follow-ups (finding B, wider than reported). The new tests and validation sections fail on 6f6f06b (6 of 7 tests; 11 C01/C02 assertions, every other section passing) and pass on 68c3538.

| Check | Result | Files |
|---|---|---|
| Unit/integration tests (150, incl. 7 new in test_p03_review_corrections.py) | PASS | review-correction/p03-c-unittest.txt |
| P00 smoke | PASS | review-correction/p03-c-smoke.txt |
| P02 authorization regression on fresh S2 (87/87, incl. C01 replay) | PASS | review-correction/p02-regression/ |
| P03 validation on fresh S2-P03 (103/103) | PASS | review-correction/p03-validation-summary.txt |
| P03-C01 historical recap visibility (finding A) | PASS (9/9) | review-correction/p03-c01-historical-recap-visibility.txt |
| P03-C02 personal commitments follow readership (finding B) | PASS (9/9) | review-correction/p03-c02-personal-commitments-readership.txt |
| P03-S01 and P03-I01 regression | PASS (20/20, 17/17) | review-correction/p03-s01-publication-and-recap-access.txt, review-correction/p03-i01-snapshot-addendum-carry-forward.txt |
| Other P03 checks rerun unchanged (F01, H01, U01 API, F02) | PASS | review-correction/ |

Not repeated: P01 regression and the U01 browser walkthrough (no screen or P01 code changed; the unit suite covers P01). Registers: GAP-019 (finding A) and GAP-020 (finding B) recorded separately; reviewer dispositions recorded for GAP-005, GAP-014 to GAP-018.

Acceptance: P03 PASS WITH ACCEPTED LIMITATIONS (P03 correction review 2026-12-27) at corrected tested commit 68c3538019869517241eb666613f339cc74f09c6 (tag p03-corrected), correction evidence commit 37c3fd5b2eefa249f84ea7c8f7450cb569825310 (tag p03-review2), Repomix p03-review2 (231 files, SHA-256 ac59e32cd481fcd66254f6f97f54430f006b0dd3cdc477b3048602bbdae75b22). Original submission: tested commit 6f6f06bd419feacd81416fb97804dd7e4b9c182e (tag p03-tested), evidence commit 5affab0a51e9fd988758e6b6481c7eaee422ea4f (tag p03-review1), Repomix 208 files, SHA-256 278fe68da5156413e84a6468b11b5a8ea8e597130454f71a4e6f73eeca83b8a1. GAP-019 and GAP-020 corrections accepted. Accepted limitations: worker-side revocation NOT EXERCISED (GAP-008); GAP-013 and GAP-015 open, synthetic data only, to be addressed through P03.1 before controlled real-user adoption. Closure revision changes registers and this index only; runtime source is identical to the corrected tested commit.
