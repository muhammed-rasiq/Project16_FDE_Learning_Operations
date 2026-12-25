# P03 — Business Questions

Project: Project16 FDE Learning Operations · Phase: P03 · Discovery checkpoint: b870444462a94f41f3ed06eb4293ba5456c84a40

No new customer question was raised in P03. The phase was built on the directions approved in the P03 entry review
(2026-12-24) and earlier reviews:

| ID | Direction applied in P03 | Where |
|---|---|---|
| CQ-001 | Restricted projects never disclosed: agenda items, milestones, counts, follow-ups raised from hidden items and attachments follow the reader's current access; withdrawal and revocation after publication remove them from the brief | backend/app/api_p03.py; p03-s01-publication-and-recap-access.txt |
| CQ-003 | The circle's configured cadence is the synthetic scheduling fallback (fixture: weekly Wednesday 10:00 Asia/Kolkata; Circle London weekly Thursday 09:00 Europe/London) | backend/app/occurrence.py; p03-f01-hybrid-agenda.txt; p03-f02-timezone-dst-cancellation.txt |
| CQ-005 | Synthetic identities and data only (S2-P03 fixture, dev sign-in adapter) | backend/app/fixtures.py |
| CQ-009 | Private reflections never reach agendas, recaps, milestones, counts or attachments | p03-f01-hybrid-agenda.txt; GAP-013 P03 update |
| CQ-010 | Shared milestones are chosen by facilitators from shared updates and shown inside the recap boundary, filtered per reader | p03-i01-snapshot-addendum-carry-forward.txt; p03-s01-publication-and-recap-access.txt |
| CQ-P01-001 | More than one explicitly authorized facilitator per circle (F1 and F2 in C1); stale changes refused with 409 | p03-f01-hybrid-agenda.txt |
| CQ-P02-001 | The contribution window stays a calendar day; session cadence is configured separately and nothing becomes an attendance or compliance score | p03-h01-equal-review-no-scoring.txt; p03-u01-api-catch-up.txt |

Open production policy points stay in the consolidated agenda and gap register: what a recap may say about
restricted work (GAP-015), and the CQ-009 audit-access policy (GAP-013) before any live employee data.

## Phase completion note

New IDs: none. Count safe-to-defer: 0. Affected-path deferred: 0. Mandatory gates: 0 new. Existing CQ-001, CQ-003,
CQ-005, CQ-009 (MANDATORY_GATE), CQ-010, CQ-P01-001 and CQ-P02-001 respected. No business approval is claimed.
