# Customer Validation Queue — phase-wise business clarifications

Purpose: collect and consolidate unanswered **customer-specific business-policy or access questions** without changing the approved development plan. This folder is not the technical/UI/UX `docs/gap-analysis/` folder.

## Daily use

1. When a genuine question is discovered in a phase, create `Pxx_Business_Questions.md` from `templates/CUSTOMER_PHASE_QUESTIONS_TEMPLATE.md` using the **actual phase label**. Do not create empty files.
2. Add one record per question with stable `CQ-Pxx-###` ID, evidence, business owner, approved fallback citation or `NONE`, impact, affected capability, classification and disposition.
3. Update `00_Consolidated_Customer_Agenda.md` as an index of open questions. Deduplicate across phases and cross-reference technical gaps if relevant.
4. `SAFE_TO_DEFER` means a pre-approved fallback allows unaffected implementation. `AFFECTED_WORK_DEFERRED` means only the affected path is deferred; `MANDATORY_GATE` means required authorization/acceptance must not be bypassed.
5. Customer validation is consolidated at the **appropriate business milestone**, before any dependent UAT or release, not automatically only at the last development phase. Capture owner sign-offs and impacted tests before adopting policy changes.

No open question authorizes new features, architecture changes or new phases. Protect documented in-phase acceptance and critical security/data-integrity controls.
