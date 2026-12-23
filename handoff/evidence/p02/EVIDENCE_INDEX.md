# P02 Evidence Index

Tested commit: 094205af3f8406e33ed145f41a118c3d591ceb9e (tag p02-tested) | Branch: p02/fde-updates-project-pulse | Scenarios: S2 / seed v1 (fresh load, includes S1); P01 regression on S1 / seed v1 (fresh load) | Host: Windows 11, Docker Desktop, Chrome 158.0.8127.108

Runs A and B each used their own clean start (docker compose down -v, up --build) at the tested commit; in run A the unit tests ran first, then smoke, then the P01 regression on S1.
Run C (U01 browser) was done on its own clean start at 390356e. Changes from 390356e to the tested commit: P02-B6 (a test input and transcript masking), P02-B7 (database constraints keeping previous/latest revision links within one check-in) and P02-B8 (authorization re-checked before an idempotent replay is answered). None changes a screen; the senior review accepted the browser evidence without a rerun.

| Check | Result | Files |
|---|---|---|
| Baseline (P01 closure b80b91e, Repomix 3b40c11c…5371) | verified | p02-baseline-verify.txt |
| Run A: unit/integration tests (87, incl. 6 replay tests) | PASS | p02-c1-unittest.txt |
| Run A: P00 smoke | PASS | p02-p00-smoke.txt |
| Run A: P01 regression (61/61) | PASS | p01-regression/p01-validation-summary.txt and P01 transcripts in p01-regression/ |
| Run B: clean start, S2 fixture twice (64, then 0) | PASS | p02-c1-compose.txt, p02-c1-fixture.txt |
| Run B: validation summary (87/87) | PASS | p02-validation-summary.txt, p02-preconditions.txt |
| P02-S01 Pulse across circles with unequal grants | PASS | p02-s01-pulse-unequal-grants.txt |
| P02-H02 Private reflection never surfaces | PASS | p02-h02-private-reflection.txt |
| P02-F01 Short summary first, detail later | PASS | p02-f01-quick-then-expand.txt |
| P02-I01 Two tabs edit one revision concurrently | PASS | p02-i01-concurrent-edit.txt |
| P02-H01 Async discovery/achievement, no scoring | PASS | p02-h01-async-no-scoring.txt |
| P02-F02 Withdraw and old reference | PASS | p02-f02-withdraw-old-reference.txt |
| P02-U01 API side | PASS | p02-u01-api-authoring-path.txt |
| P02-C01 Replay after revocation (senior review correction, GAP-014) | PASS | p02-c01-replay-authorization.txt |
| Run C: P02-U01 browser (17 steps, desktop and 393x852 narrow, keyboard) | PASS | P02_U01_BROWSER_CHECKLIST.md, p02-u01-notes.txt, p02-u01-*.png (13) |

Screenshots: l2 quick share / shared / expanded (narrow); l3 Circle Two, duplicate refused with text kept (narrow); l3 My updates (desktop); l4 audience preview; I01 conflict with text kept; F02 withdrawn (author) and old reference (other person); f1 pulse; a1 pulse refused; stale pulse window.

Repomix secret scan: the first pack at 60ed8c9 excluded 3 files because a negative test input looked like a URL credential; fixed by P02-B6 (no real credential existed). Transcripts mask URL user-info as <user-info>.
Not exercised in P02: worker-side revocation (no worker jobs; GAP-008). Optional automation scripts/p02_browser_journeys.py was not used for this evidence.
Registers: docs/gap-analysis/GAP_REGISTER.csv (GAP-005..013 dispositions per senior review; GAP-014 new) | docs/Customer_Validation_Queue/P02_Business_Questions.md (CQ-P02-001)
Transcripts never contain session cookies or CSRF tokens.

Acceptance: P02 PASS WITH ACCEPTED LIMITATIONS (P02 correction review 2026-12-23) at tested commit 094205af3f8406e33ed145f41a118c3d591ceb9e, evidence commit 56e0c1185d6f34643a614f40cc4dcb285d905239, Repomix p02-review2 (155 files, SHA-256 816e7fdab5eae7cfcb4fbdda9838a5b1710f652428630419578667dcdfffb6ba). Accepted limitation: worker-side revocation NOT EXERCISED (GAP-008); GAP-013 open privacy limitation (synthetic only).
