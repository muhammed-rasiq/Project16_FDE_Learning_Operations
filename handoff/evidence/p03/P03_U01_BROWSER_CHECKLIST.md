# P03-U01 browser checklist (with screen side of F01, I01, S01, F02, H01)

Run on its **own fresh load**, after `p03_validate.py` (the validation run changes the S2-P03 world):

```powershell
docker compose down -v
docker compose up --build -d
Start-Sleep 30
docker compose exec -T api python -m app.fixtures --scenario S2-P03 --seed-version v1
```

Open http://localhost:3000/sign-in in Chrome. Organization is always `alpha`.
To change person: **Sign out**, then sign in as the next person.
Narrow width: DevTools (F12) → device toolbar (Ctrl+Shift+M) → iPhone (about 390 px wide).
F1 and L1 are in two circles: on **Sessions**, always choose the **Circle One** tab first.
Save each screenshot into `handoff/evidence/p03/` with the exact name given.

| # | Person, width | Do this | Expect | Screenshot |
|---|---|---|---|---|
| 1 | `f1`, desktop | **Sessions** → **Circle One** → **Plan the session** (leave "Next free time from the circle's cadence") | Console opens: "Planned", next Wednesday 10:00 IST (UTC+05:30). Side panel "Shared before the session" offers L4's BuildOne achievement and L1's general update; no private reflection | `p03-u01-console-empty-desktop.png` |
| 2 | `f1`, desktop | On the BuildOne card tick **Early discovery** → **Add**. On L1's card → **Add**. Under "Raised in the session" type `How do we share test data across products?`, timebox `10` → **Add to the agenda** | One agenda with 3 items labelled "Shared before the session" / "Raised in the session", the first also "Early discovery"; summary line "1 early · 2 shared before · 1 raised live…" | — |
| 3 | `f1`, desktop | On item 3 press **↑ Up** | The live topic is now item 2 | — |
| 4 | `f1`, desktop, keyboard | **Start the session**. Then press Tab until "Discuss now" on item 1 is focused (outline visible) and press **Enter** | "In progress"; the "Now discussing" box shows item 1 | — |
| 5 | `f1`, desktop | Item 1 → **Notes and follow-up**: Outcome `Move the tag step after the build; other teams can reuse it.` Follow-up `Share the checklist template with Circle Two`, Owner **L1 Learner**, any due date → **Save outcome and follow-up**. Item 2 → **Park for later**. Item 3 → **Discuss now** → Outcome `Reuse one connection in all fixture loaders.` → **Save outcome**. Then "Add a follow-up not tied to an item": `Write up the shared test-data idea`, Owner **L3 Learner** → **Add follow-up** | Item 1 discussed with its Outcome; item 2 "Parked for later"; two follow-ups listed with one owner each | `p03-u01-console-live-desktop.png` |
| 6 | `f1`, narrow | Same page | Everything readable, no sideways scrolling | `p03-u01-console-live-narrow.png` |
| 7 | `f1`, desktop | **End the session** → **Write and publish the recap**. Recap: `We automated a release checklist and agreed to share the template. Test-data sharing is parked for a later session.` Tick milestone **1. Early achievement…** → **Save the recap** | Publish review shows "Recap (not yet published)" and the preview with "Milestones worth revisiting" | `p03-u01-publish-review-desktop.png` |
| 8 | `f1`, desktop | **Publish to the circle** | Catch-up brief opens; note "Attendance is not recorded…"; section "Added after the session" | — |
| 9 | `l1`, narrow | **Sessions** → **Circle One** → **Read the catch-up brief** | Recap, milestone, "Your open commitments in Circle One" with the template follow-up; no attendance indicators | `p03-u01-brief-l1-narrow.png` |
| 10 | `l1`, narrow | "Add something after the session": `Later I found the loader trick also works for seeds.` Attach your shared update → **Add to the brief**. Then **Mark done** on your commitment | The addition appears under "Added after the session" with "added to recap version 1"; the recap is unchanged; follow-up shows "done (was open at the recap)"; no sideways scrolling | `p03-u01-brief-after-addendum-narrow.png` |
| 11 | `m1`, desktop | **Sessions** → **Circle One** → **Read the catch-up brief** | No BuildOne item, link or milestone; items numbered 1 and 2; "0 milestones" | `p03-u01-brief-mentor-redacted-desktop.png` |
| 12 | `f1`, desktop | Open the session → **Correct the recap** → "Make a correction (version 2)": change the text, reason `Named the owner of the template follow-up.` → **Save the correction**. Open the brief | "corrected (version 2)", the reason, and "Read the original recap (version 1…)" | `p03-u01-brief-corrected-desktop.png` |
| 13 | `f1`, desktop | **Sessions** → **Circle One** → **Plan the session** → in "Carry forward" press **Carry forward** on "Write up the shared test-data idea" | Agenda shows it as "Carried forward"; it is no longer offered; the done follow-up was never offered | — |
| 14 | `f1`, desktop | **Cancel this session** → reason `Public holiday in the circle's city` → **Cancel this session**. Then **Sessions** → **Circle One** | Banner with the reason; list shows "Cancelled: Public holiday…" under "Earlier and cancelled" | `p03-u01-sessions-desktop.png` |
| 15 | `f1`, desktop | **Circles** → **Circle One** → **Change the cadence**: Thursday, 16:00 → **Save the cadence**. Then open the first session again | "Every Thursday at 16:00 … · version 2"; the first session still says Wed … 10:00 IST | — |
| 16 | `a1`, desktop | Paste the first session's brief address (`/sessions/<id>/brief`); then **Sessions** | "Not available"; Sessions says you are not part of a learning circle (admin rights do not include reading circle content) | `p03-u01-a1-denied-desktop.png` |
| 17 | `l3`, desktop | **Sessions** → **Circle One** → **Agenda** of the first session | Read-only agenda (no Up/Down, no Discuss now) with a link to the brief | — |

Then fill in `p03-u01-notes.txt` (template below) and commit it with the screenshots.

```text
P03-U01 Browser Notes

Chrome version:
Desktop width:
Narrow width (device):
Validation environment: fresh load (down -v, up --build) at commit <hash>; S2-P03 fixture loaded

Steps 1-17 done: YES / NO (list any step that behaved differently)
Keyboard: "Discuss now" reached with Tab and activated with Enter, focus visible (step 4): YES / NO
No sideways scrolling at narrow width (steps 6, 9, 10): YES / NO
Recap and addenda clearly separate; original recap readable after correction (steps 10, 12): YES / NO
No attendance indicators, rankings or scores anywhere: YES / NO
Anything confusing or worth improving (UX ideas go to the gap register):
```
