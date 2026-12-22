# P01 — Business Questions

Project: Project16 FDE Learning Operations · Phase: P01 · Discovery checkpoint: bfd707ec5f40cfe96c4f1f539552a426737bd657

## CQ-P01-001 — Must a circle have exactly one active facilitator at a time?

| Field | Record |
|---|---|
| Discovered in phase/work item | P01 / P01-H01 facilitator rotation; role grants via PATCH /admin/memberships |
| Origination requirement | BR-004 (circle ownership); Set 01 01_PRODUCT_BIBLE.md "Rotating facilitator" |
| Evidence/source and status | backend/app/api_p01.py; index uq_role_grant_active is per person, role and circle; handoff/evidence/p01/p01-h01-rotation-transfer.txt. Observed. |
| Exact business question | Should the product enforce at most one active facilitator per circle (handoff = revoke then grant), or may several facilitators share one circle at the same time? |
| Accountable business owner | Product Lead / learning owner |
| Existing **authorized** fallback | NONE |
| Affected output / rule / test | Single-facilitator constraint (not added). P01-H01 validates rotation as explicit revoke + grant with history; the P03 facilitator console depends on the answer. |
| Classification | AFFECTED_WORK_DEFERRED |
| Development disposition | Several active facilitators permitted; duplicate active grant per person/role/circle refused; single-facilitator enforcement deferred pending decision |
| Customer decision | APPROVED ENGINEERING DIRECTION - proceed with multiple explicitly authorized facilitators for a circle; do not introduce a single-facilitator constraint for P03 unless subsequently required by an approved business policy |
| Owner, date, evidence | Product Lead, 2026-12-19 (P01 Senior Engineering Review section 6) and 2026-12-22 (P02 senior engineering review 2026-12-22 section 4) |
| Follow-up/retest / release impact | If "exactly one": add a partial unique index on (org, circle, role = facilitator) and retest P01-F01/H01 before P03 |

## Phase completion note

New IDs: CQ-P01-001. Count safe-to-defer: 0. Affected-path deferred: 1. Mandatory gates: 0. Existing CQ-001 (no restricted-project disclosure; circle rosters show people, never their projects) and CQ-005 (synthetic identity adapter only) respected. No business approval is claimed.