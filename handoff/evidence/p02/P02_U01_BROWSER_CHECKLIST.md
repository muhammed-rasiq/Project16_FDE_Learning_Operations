# P02-U01 browser checklist (with screen side of F02, I01, S01, H01, H02)

Run on its **own fresh load**, after `p02_validate.py` (the validation run changes the S2 world):

```powershell
docker compose down -v
docker compose up --build -d
Start-Sleep 30
docker compose exec -T api python -m app.fixtures --scenario S2 --seed-version v1
```

Open http://localhost:3000/sign-in in Chrome. Organization is always `alpha`.
To change person: **Sign out**, then sign in as the next person.
Narrow width: DevTools (F12) → device toolbar (Ctrl+Shift+M) → iPhone (about 390 px wide).
Save each screenshot into `handoff/evidence/p02/` with the exact name given.

| # | Person, width | Do this | Expect | Screenshot |
|---|---|---|---|---|
| 1 | `l2`, narrow | Learning Circle. Type in "What would you like to share?": `Async discovery: pinning the container digest made the build reproducible.` | One box, "Add more (optional)" closed, "Who will see this: Members, facilitators and mentors of Circle Two." | `p02-u01-l2-quick-share-narrow.png` |
| 2 | `l2`, narrow | Press **Share** | "Shared with your circle." and the card appears under "Recently shared". No sideways scrolling | `p02-u01-l2-shared-narrow.png` |
| 3 | `l2`, narrow | **Open the update you just saved**. In Detail type `Also pinned the base image of the worker.` Label: "Something I learned". **Save changes** | "Update saved…", History shows Version 1 and Version 2, no feelings field anywhere | `p02-u01-l2-expanded-narrow.png` |
| 4 | `l3`, narrow | Learning Circle → **Circle Two** tab | Pulse shows L2's update; nothing about BuildTwo (no title, key or link) | `p02-u01-l3-circle-two-narrow.png` |
| 5 | `l3`, narrow | Type `Second thought I do not want to lose.` → **Share** | Refused: "You already have an update in this circle today…", **your text is still in the box**, link "Open your update to add to it" | `p02-u01-l3-duplicate-kept-narrow.png` |
| 6 | `l3`, narrow | Click the link (it opens your draft) → Detail `Keep shared test data in one fixture file.` → **Share now** | Draft banner gone, update shared | — |
| 7 | `l3`, desktop | **My updates** | The private reflection is listed with "Only you"; Circle One pulse on Learning Circle does **not** show it | `p02-u01-l3-my-updates-desktop.png` |
| 8 | `l4`, desktop | Learning Circle → **Add more** → Project `OPS-1 · BuildOne` | Preview: "…who also have access to OPS-1 BuildOne." Links box appears. Choose "Only me" → preview "Only you…". Choose "My circle" and "Not about a specific project" again | `p02-u01-l4-audience-desktop.png` (with OPS-1 chosen) |
| 9 | `l4`, desktop | **My updates** → open "Early achievement: BuildOne release checklist…" → copy the address, open it in a **second tab** too | Same update in two tabs | — |
| 10 | `l4`, desktop | Tab 1: Detail `Tab one wording.` → **Save changes**. Tab 2 (not reloaded): Detail `Tab two wording.` → **Save changes** | Tab 2: "This update was changed somewhere else…", Current version shows "Tab one wording.", **"Tab two wording." still in the form** | `p02-u01-i01-conflict-desktop.png` |
| 11 | `l4`, desktop | Tab 2: **Save changes** again | Saves; History shows the versions | — |
| 12 | `l4`, desktop | **Withdraw this update** → tick the box → **Withdraw update**. Copy the page address | Banner "You withdrew this update…", history still shown, no edit form | `p02-u01-f02-withdrawn-author-desktop.png` |
| 13 | `l1`, desktop | Paste the copied address | "This item does not exist or is not available to you." Learning Circle pulse no longer shows it | `p02-u01-f02-old-reference-desktop.png` |
| 14 | `f1`, desktop | Learning Circle | Circle One: only the general update(s); no BuildOne, no private reflection | `p02-u01-f1-pulse-desktop.png` |
| 15 | `a1`, desktop | Learning Circle; then Circles → Circle One, copy its id from the address, open `/learning/pulse?circle=<id>` | "not part of a learning circle yet"; pulse page explains admin rights do not include reading contributions | `p02-u01-a1-pulse-denied-desktop.png` |
| 16 | `m1`, desktop, keyboard only | Learning Circle. Click once in the share box, then only keyboard: type a sentence, Tab to "Add more", Enter, Tab through to **Share**, Enter | Shared; the focus outline is visible at every step | — |
| 17 | `l1`, desktop | Learning Circle → **Open the full project pulse** → "Up to" = yesterday, Days = 1 → **Show** | Banner "You are looking at an earlier window…", "Nothing shared in this window…" | `p02-u01-pulse-stale-desktop.png` |

Then fill in `p02-u01-notes.txt` (template below) and commit it with the screenshots.

```text
P02-U01 Browser Notes

Chrome version:
Desktop width:
Narrow width (device):
Validation environment: fresh load (down -v, up --build) at commit <hash>; S2 created_total 64

Steps 1-17 done: YES / NO (list any step that behaved differently)
Typed text kept after refusal (step 5) and after conflict (step 10): YES / NO
No sideways scrolling at narrow width (steps 1-6): YES / NO
Keyboard-only share with visible focus (step 16): YES / NO
Anything confusing or worth improving (UX ideas go to the gap register):
```
