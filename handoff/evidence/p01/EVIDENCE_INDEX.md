# P01 Evidence Index

Tested commit: bfd707ec5f40cfe96c4f1f539552a426737bd657 | Branch: p01/organizations-circles-projects | Scenario: S1 / seed v1 (fresh load) | Host: Windows 11 Pro, Docker Engine 29.9.3, Compose v5.7.1, Chrome 158.0.8127.108

| Check | Result | Files |
|---|---|---|
| Baseline | verified | p01-baseline-verify.txt |
| Clean start, migrate twice, fixture twice | PASS | p01-c1-compose.txt, p01-c1-fixture.txt |
| Unit/integration tests (42) | PASS | p01-c2-unittest-tested-commit.txt (at tested commit), p01-c1-unittest.txt (at 82fec1c, same runtime) |
| Validation run summary (61/61) | PASS | p01-validation-summary.txt, p01-preconditions.txt |
| P01-F01 Enrollment, facilitator scope, audit | PASS | p01-f01-enrollment-facilitator-audit.txt |
| P01-S01 Cross-org and hidden-project isolation | PASS | p01-s01-isolation.txt |
| P01-S02 Revocation within an existing session | PASS | p01-s02-revocation-in-session.txt |
| P01-I01 Idempotency and wrong-org ownership | PASS | p01-i01-idempotency-ownership.txt |
| P01-U01 Admin and learner journeys | PASS | p01-u01-api-role-journeys.txt, p01-u01-notes.txt, p01-u01-*.png (desktop and 393x852 narrow) |
| P01-H01 Facilitator rotation and circle transfer | PASS | p01-h01-rotation-transfer.txt |
| P00 regression | PASS | p01-p00-smoke.txt, p01-p00-worker-restart.txt, p01-p00-db-outage.txt, p01-p00-unsafe-config.txt |

Registers: docs/gap-analysis/GAP_REGISTER.csv (GAP-003..006) | docs/Customer_Validation_Queue/P01_Business_Questions.md (CQ-P01-001)
Transcripts never contain session cookies or CSRF tokens.