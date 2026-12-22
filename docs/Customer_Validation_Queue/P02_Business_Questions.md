# P02 — Business Questions

Project: Project16 FDE Learning Operations · Phase: P02 · Discovery checkpoint: 094205af3f8406e33ed145f41a118c3d591ceb9e

## CQ-P02-001 — What period is one check-in "window"?

| Field | Record |
|---|---|
| Discovered in phase/work item | P02 / P02-B1 schema (window_key), P02-F01 and P02-U01 |
| Origination requirement | BR-006 (FDE updates); P02 domain contract "one live check-in per author/circle/project/window" |
| Evidence/source and status | backend/migrations/versions/0003_p02.py (window_key DATE); backend/app/api_p02.py; handoff/evidence/p02/p02-u01-api-authoring-path.txt, p02-u01-l3-duplicate-kept-narrow.png. Observed. |
| Exact business question | Is a check-in window one calendar day in the circle's time zone, or the circle's cadence period (for example the week between two circle sessions, defined in P03)? |
| Accountable business owner | Product Lead / learning owner |
| Existing **authorized** fallback | NONE |
| Affected output / rule / test | One-live-update rule, "late" flag, pulse window defaults; P02-F01, P02-I01, P02-U01; P03 cadence and session work |
| Classification | AFFECTED_WORK_DEFERRED |
| Development disposition | Calendar day in the circle time zone implemented for the synthetic build; a cadence-based window would change window_key and need a migration plus retest of P02-F01/I01/U01 |
| Customer decision | APPROVED ENGINEERING DIRECTION - the contribution window remains a calendar day in the circle's configured time zone; circle meetings and facilitation cadence remain independently configurable under P03; contribution activity must never become an attendance or compliance score. Production business-policy authorization remains separate |
| Owner, date, evidence | Product Lead, 2026-12-21 (entry review section 2) and 2026-12-22 (P02 senior engineering review 2026-12-22 section 4) |
| Follow-up/retest / release impact | Decide before P03 cadence work; related UX observation GAP-010 |

## Phase completion note

New IDs: CQ-P02-001. Count safe-to-defer: 0. Affected-path deferred: 1. Mandatory gates: 0 new. Existing CQ-001 (no restricted-project disclosure; synthetic projects and links only), CQ-005 (synthetic identity adapter only) and CQ-009 MANDATORY_GATE (private reflections visible to their author only; synthetic data only) respected. No business approval is claimed.
