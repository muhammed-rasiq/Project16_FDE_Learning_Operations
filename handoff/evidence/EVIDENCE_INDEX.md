# P00 Evidence Index

Tested commit: 340f914d323ca78619bc2f4cc164f31cd31449d3 | Runs: 2026-12-10, 13:27-16:30 UTC | Host: Windows 11 Pro, Docker Engine 29.9.3, Compose v5.7.1

| Check | Result | Files |
|---|---|---|
| Environment | - | p00-env.txt |
| P00-F01 Clean start, migrate/seed twice | PASS | p00-f01-compose-up.txt, p00-f01-smoke.txt, p00-f01-unittest.txt, p00-f01-migrate-second.txt, p00-f01-db-counts.txt, p00-f01-api-summary.json, p00-u01-healthy-desktop.png |
| P00-I01 Repeat/restart worker | PASS | p00-i01-before.txt, p00-i01-restart.txt, p00-i01-after-restart1.txt, p00-i01-after-restart2.txt, p00-i01-worker-log.txt, p00-i01-api-summary.json |
| P00-S01 Refuse unsafe config | PASS | p00-s01-live-mode.txt, p00-s01-remote-host.txt, p00-s01-missing-password.txt |
| P00-U01 Browser desktop/narrow, API lost | PASS | p00-u01-healthy-desktop.png, p00-u01-healthy-narrow.png, p00-u01-api-down-desktop.png, p00-u01-api-down-narrow.png, p00-u01-api-stop.txt, p00-u01-recovery-smoke.txt, p00-u01-notes.txt |
| P00-R01 Pinned rebuild, DB outage | PASS | p00-r01-rebuild.txt, p00-r01-after-rebuild-smoke.txt, p00-r01-db-outage.txt, p00-r01-db-down-desktop.png, p00-r01-db-recovery.txt, p00-r01-restart.txt |
| Authoring background (baseline) | carried forward | native-smoke.txt |

Gap register: docs/gap-analysis/GAP_REGISTER.csv | Customer queue: docs/Customer_Validation_Queue/ (NO_NEW_CUSTOMER_QUESTIONS)
