# Gap Analysis — Continuous Recording, Deferred Correction

**STATUS: TRACKING ONLY — THIS FOLDER DOES NOT AUTHORIZE SCOPE, CODE, UI, ARCHITECTURE OR PHASE CHANGES.**

This directory exists from project setup or the next active phase and is maintained through **every phase**. Its purpose is to collect non-blocking UI/UX, reporting and product-improvement observations in one place without interrupting approved phase execution.

During each phase:

1. Review approved requirements, phase contract, latest tested commit/Repomix and real runtime evidence.
2. Add a unique, evidence-linked gap to `GAP_REGISTER.csv` when new optional improvement is found; link duplicates rather than re-entering.
3. **Do not implement deferred items or move them into the current phase.** Finish the current phase on its originally approved scope and validation.
4. List new/updated gap IDs or `NO_NEW_NONBLOCKING_GAPS` in the phase completion comment.

**Exceptions:** Current-phase acceptance defects **must** be fixed and tested within the phase; security/data-integrity failures require immediate escalation and remediation. Do not disguise them as future enhancements. Approved later-phase features stay in their original phases. Real architecture/scope dependency must go through explicit owner change control.

At the project's **actual final implementation stage**, use `FINAL_STAGE_RECONCILIATION.md` to prioritize open non-blocking gaps. Any correction work is performed **after** that stage and only under a separate, approved scope and validation plan. No fixed phase number is assumed.

Keep evidence sanitized and shareable; do not copy secrets, customer private data or complete ChatGPT transcripts into public repositories.
