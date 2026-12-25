"""OPTIONAL automated P03 browser journeys (U01 and the screen side of F01, I01, S01, F02, H01).

Not required for P03 evidence: U01 is checked by hand with P03_U01_BROWSER_CHECKLIST.md. This script
repeats the same journeys automatically where Playwright is available:

    pip install playwright && python -m playwright install chromium
    (fresh stack + S2-P03 fixture, as for the checklist)
    python scripts/p03_browser_journeys.py --out <folder for screenshots> [--chrome <path to chrome>]

It changes the S2-P03 world, so run it on its own fresh load (not after p03_validate.py).
"""
import argparse
import os
import re
import sys
from playwright.sync_api import sync_playwright

options = argparse.ArgumentParser()
options.add_argument("--base", default="http://127.0.0.1:3000")
options.add_argument("--out", default="p03-browser-shots")
options.add_argument("--chrome", default=None, help="Chrome executable; default is Playwright's Chromium")
args = options.parse_args()
BASE, SHOTS = args.base.rstrip("/"), args.out
results = []

def check(name, condition):
    results.append((name, bool(condition)))
    print(("PASS " if condition else "FAIL ") + name)


def sign_in(context, subject):
    page = context.new_page()
    page.goto(BASE + "/sign-in")
    page.locator("#subject").fill(subject)
    page.locator("[name=org_key]").fill("alpha")
    page.locator("[name=org_key]").press("Enter")
    page.wait_for_url(BASE + "/workspace")
    return page


def main_text(page):
    return page.locator("main").inner_text()


def settle(page):
    page.wait_for_load_state("networkidle")


def submit(locator):
    """Click a form button and wait for the server action's response and the re-render."""
    page = locator.page
    with page.expect_response(lambda r: r.request.method == "POST" and r.url.startswith(BASE)):
        locator.click()
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(250)


def press(page, key):
    with page.expect_response(lambda r: r.request.method == "POST" and r.url.startswith(BASE)):
        page.keyboard.press(key)
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(250)


def circle_tab(page, name):
    page.get_by_role("navigation", name="Circles").get_by_role("link", name=name).click()
    page.wait_for_url(re.compile(r"circle="))
    settle(page)


def item(page, text):
    return page.locator("ol.agenda > li").filter(has_text=text)


with sync_playwright() as p:
    os.makedirs(SHOTS, exist_ok=True)
    browser = p.chromium.launch(executable_path=args.chrome)
    desktop = {"viewport": {"width": 1440, "height": 900}}
    narrow = {"viewport": {"width": 375, "height": 812}, "device_scale_factor": 2, "is_mobile": True, "has_touch": True}

    # --- F1 plans a session from the cadence ------------------------------------------------
    f1 = sign_in(browser.new_context(**desktop), "f1")
    f1.get_by_role("navigation", name="Primary").get_by_role("link", name="Sessions").click()
    f1.wait_for_url(BASE + "/sessions")
    settle(f1)
    circle_tab(f1, "Circle One")
    t = main_text(f1)
    check("F1 sessions: cadence shown", "Every Wednesday at 10:00" in t)
    check("F1 sessions: plan form", f1.get_by_role("button", name="Plan the session").count() == 1)
    f1.get_by_role("button", name="Plan the session").click()
    f1.wait_for_url(re.compile(r"/sessions/[0-9a-f-]{36}\?notice=session_planned"))
    session_url = f1.url.split("?")[0]
    t = main_text(f1)
    check("F1 console: planned, local time with zone", "Planned" in t and "IST (UTC+05:30)" in t and "Wed" in t)
    check("F1 console: candidates include L4 BuildOne and L1 general",
          "BuildOne release checklist" in t and "Summary first" in t)
    check("F1 console: private reflection never offered", "Private reflection" not in t)
    f1.screenshot(path=f"{SHOTS}/p03-u01-console-empty-desktop.png", full_page=True)

    # add updates: L4 as early discovery, L1 plain; a live topic
    card = f1.locator("aside .card").filter(has_text="BuildOne release checklist")
    card.get_by_label("Early discovery").check()
    submit(card.get_by_role("button", name=re.compile("^Add to the agenda")))
    submit(f1.locator("aside .card").filter(has_text="Summary first").get_by_role("button"))
    f1.get_by_label("Topic raised in the session").fill("How do we share test data across products?")
    f1.get_by_label("Timebox (minutes, optional)").fill("10")
    submit(f1.get_by_role("button", name="Add to the agenda", exact=True))
    check("F1 console: three items in one agenda", f1.locator("ol.agenda > li").count() == 3)
    t = main_text(f1)
    check("F1 console: origins labelled", all(x in t for x in ("Shared before the session", "Raised in the session",
                                                               "Early discovery")))
    check("F1 console: composition line", "1 early · 2 shared before · 1 raised live · 0 carried forward · 0 parked" in t)
    # reorder: move the live topic up
    submit(f1.get_by_role("button", name="Move item 3 up"))
    order = [li.locator(".summary").first.inner_text() for li in f1.locator("ol.agenda > li").all()]
    check("F1 console: reorder moved live topic to 2", order[1].startswith("How do we share test data"))

    # start; keyboard: focus "Discuss now: item 1" and press Enter
    submit(f1.get_by_role("button", name="Start the session"))
    check("F1 console: in progress", "In progress" in main_text(f1))
    button = f1.get_by_role("button", name="Discuss now: item 1")
    button.focus()
    press(f1, "Enter")
    now = f1.locator("section.now").inner_text()
    check("F1 console: now discussing item 1 (keyboard)", "1. Early achievement" in now)
    first = item(f1, "BuildOne release checklist")
    first.get_by_label("Outcome or what was learned").fill("Move the tag step after the build; other teams can reuse it.")
    first.get_by_label("What will happen next").fill("Share the checklist template with Circle Two")
    first.get_by_label("Owner").select_option(label="L1 Learner")
    first.get_by_label("Due (optional)").fill("2027-01-15")
    submit(first.get_by_role("button", name="Save outcome and follow-up"))
    t = main_text(f1)
    check("F1 console: outcome and follow-up saved together", "Outcome" in t and "Share the checklist template" in t
          and item(f1, "BuildOne release checklist").locator(".badge.status-discussed").count() == 1)
    submit(f1.get_by_role("button", name="Park for later: item 2"))
    check("F1 console: live topic parked", item(f1, "share test data").locator(".badge.status-parked").count() == 1)
    third = item(f1, "Summary first")
    submit(third.get_by_role("button", name="Discuss now: item 3"))
    third = item(f1, "Summary first")
    third.get_by_label("Outcome or what was learned").fill("Reuse one connection in all fixture loaders.")
    submit(third.get_by_role("button", name="Save outcome"))
    f1.locator("summary", has_text="Add a follow-up not tied to an item").click()
    form = f1.locator("#followups form").last
    form.get_by_label("Follow-up").fill("Write up the shared test-data idea")
    form.get_by_label("Owner").select_option(label="L3 Learner")
    submit(form.get_by_role("button", name="Add follow-up"))
    check("F1 console: two follow-ups", f1.locator("#followups ul.rows > li").count() == 2)
    f1.screenshot(path=f"{SHOTS}/p03-u01-console-live-desktop.png", full_page=True)
    n = browser.new_context(**narrow)
    f1n = n.new_page()
    f1n.context.add_cookies(f1.context.cookies())
    f1n.goto(session_url)
    settle(f1n)
    overflow = f1n.evaluate("document.documentElement.scrollWidth > window.innerWidth + 1")
    check("F1 console narrow: no horizontal overflow", not overflow)
    f1n.screenshot(path=f"{SHOTS}/p03-u01-console-live-narrow.png", full_page=True)

    # end, write recap, preview, publish
    submit(f1.get_by_role("button", name="End the session"))
    f1.get_by_role("link", name="Write and publish the recap").first.click()
    f1.wait_for_url(re.compile(r"/publish$"))
    settle(f1)
    f1.get_by_role("textbox", name="Recap", exact=True).fill("We automated a release checklist and agreed to share the template. "
                                  "Test-data sharing is parked for a later session.")
    f1.get_by_label(re.compile("1\\. Early achievement")).check()
    submit(f1.get_by_role("button", name="Save the recap"))
    t = main_text(f1)
    check("F1 publish review: preview shown, not yet published", "Recap (not yet published)" in t and "Preview" in t)
    check("F1 publish review: preview has milestone", "Milestones worth revisiting" in t)
    f1.screenshot(path=f"{SHOTS}/p03-u01-publish-review-desktop.png", full_page=True)
    f1.get_by_role("button", name="Publish to the circle").click()
    f1.wait_for_url(re.compile(r"/brief\?notice=session_published"))
    t = main_text(f1)
    check("F1 brief: attendance not recorded note", "Attendance is not recorded" in t)
    check("F1 brief: addenda section separate", "Added after the session" in t)

    # --- L1 narrow: catch-up, own commitment, addendum --------------------------------------
    l1 = sign_in(browser.new_context(**narrow), "l1")
    l1.goto(BASE + "/sessions")
    settle(l1)
    circle_tab(l1, "Circle One")
    l1.get_by_role("link", name="Read the catch-up brief").first.click()
    l1.wait_for_url(re.compile(r"/brief$"))
    settle(l1)
    t = main_text(l1)
    check("L1 brief: recap, milestone, agenda, own commitment",
          "We automated a release checklist" in t and "Milestones worth revisiting" in t
          and "Your open commitments in Circle One" in t and "Share the checklist template" in t)
    check("L1 brief: no attendance indicators beyond the note",
          len(re.findall(r"attend", t, re.I)) == 1 and not re.search(r"absent|present|score|rank", t, re.I))
    l1.screenshot(path=f"{SHOTS}/p03-u01-brief-l1-narrow.png", full_page=True)
    l1.get_by_label("Add something after the session").fill("Later I found the loader trick also works for seeds.")
    l1.get_by_label("Attach one of your shared updates (optional)").select_option(index=1)
    submit(l1.get_by_role("button", name="Add to the brief"))
    add = l1.locator("#addenda").inner_text()
    check("L1 brief: addendum shown separately with recap version", "loader trick" in add and "recap version 1" in add
          and "Attached update" in add)
    check("L1 brief: recap unchanged", "We automated a release checklist" in l1.locator("section.recap").inner_text())
    submit(l1.get_by_role("button", name="Mark done: Share the checklist template with Circle Two"))
    t = main_text(l1)
    check("L1 brief: commitment done, state at recap kept", "was open at the recap" in t
          and "Your open commitments" not in t)
    overflow = l1.evaluate("document.documentElement.scrollWidth > window.innerWidth + 1")
    check("L1 brief narrow: no horizontal overflow", not overflow)
    l1.screenshot(path=f"{SHOTS}/p03-u01-brief-after-addendum-narrow.png", full_page=True)

    # --- M1 (mentor, no BuildOne grant): redacted brief -----------------------------------------
    m1 = sign_in(browser.new_context(**desktop), "m1")
    m1.goto(session_url + "/brief")
    settle(m1)
    t = main_text(m1)
    agenda_text = m1.locator("ol.agenda").inner_text()
    check("M1 brief: no BuildOne item or milestone", "BuildOne" not in agenda_text and "BuildOne" not in t
          and "Milestones worth revisiting" not in t and "pull/7" not in t)
    check("M1 brief: numbered without gaps",
          [x.inner_text() for x in m1.locator("ol.agenda .item-number").all()] == ["1", "2"])
    check("M1 brief: counts only visible", "2 items on the agenda" in t and "0 milestones" in t)
    m1.screenshot(path=f"{SHOTS}/p03-u01-brief-mentor-redacted-desktop.png", full_page=True)

    # --- F1 corrects the recap ------------------------------------------------------------------
    f1.goto(session_url + "/publish")
    settle(f1)
    f1.locator("summary", has_text="Make a correction (version 2)").click()
    f1.get_by_role("textbox", name=re.compile("^Corrected recap")).fill(
        "We automated a release checklist; L1 will share the template. Test-data sharing is parked.")
    f1.get_by_label("Reason for the correction").fill("Named the owner of the template follow-up.")
    submit(f1.get_by_role("button", name="Save the correction"))
    f1.goto(session_url + "/brief")
    t = main_text(f1)
    check("F1 brief: corrected recap with reason and original kept",
          "corrected (version 2)" in t and "Named the owner" in t and "Read the original recap" in t)
    f1.screenshot(path=f"{SHOTS}/p03-u01-brief-corrected-desktop.png", full_page=True)

    # --- next session: carry forward once; then cancel one with a reason --------------------
    f1.goto(BASE + "/sessions")
    circle_tab(f1, "Circle One")
    f1.get_by_role("button", name="Plan the session").click()
    f1.wait_for_url(re.compile(r"/sessions/[0-9a-f-]{36}\?notice=session_planned"))
    settle(f1)
    second = f1.url.split("?")[0]
    carry = f1.locator("aside").inner_text()
    check("F1 next session: open follow-up offered, done one not",
          "Write up the shared test-data idea" in carry and "Share the checklist template" not in carry)
    submit(f1.get_by_role("button", name="Carry forward: Write up the shared test-data idea"))
    check("F1 next session: carried item on agenda, no longer offered",
          "Carried forward" in main_text(f1) and "Write up the shared" not in f1.locator("aside").inner_text())
    f1.locator("summary", has_text="Cancel this session").click()
    f1.get_by_label("Why is it cancelled?").fill("Public holiday in the circle's city")
    submit(f1.get_by_role("button", name="Cancel this session"))
    check("F1: cancelled with reason, history kept", "This session was cancelled: Public holiday" in main_text(f1))
    f1.goto(BASE + "/sessions")
    circle_tab(f1, "Circle One")
    t = main_text(f1)
    check("F1 sessions: cancelled listed with reason", "Cancelled: Public holiday" in t)
    f1.screenshot(path=f"{SHOTS}/p03-u01-sessions-desktop.png", full_page=True)

    # --- cadence change on the circle page -------------------------------------------------------
    f1.goto(BASE + "/circles")
    f1.get_by_role("link", name="Circle One").first.click()
    f1.wait_for_url(re.compile(r"/circles/[0-9a-f-]{36}$"))
    settle(f1)
    f1.locator("summary", has_text="Change the cadence").click()
    f1.get_by_label("Day").select_option(label="Thursday")
    f1.get_by_label(re.compile("^Time")).fill("16:00")
    submit(f1.get_by_role("button", name="Save the cadence"))
    t = main_text(f1)
    check("F1 circle: cadence saved as version 2", "Every Thursday at 16:00" in t and "version 2" in t)
    f1.goto(session_url)
    check("F1: first session keeps its Wednesday time", "Wed" in main_text(f1) and "10:00 IST" in main_text(f1))

    # --- admin: may set cadence, gains no session content ---------------------------------------
    a1 = sign_in(browser.new_context(**desktop), "a1")
    a1.goto(session_url + "/brief")
    check("A1 brief: not available", "Not available" in main_text(a1))
    a1.goto(BASE + "/sessions")
    check("A1 sessions: not a participant", "not part of a learning circle" in main_text(a1))

    # --- L3 before publish of a planned session: brief waits -------------------------------------
    l3 = sign_in(browser.new_context(**desktop), "l3")
    l3.goto(second + "/brief")
    check("L3 brief of unpublished session: waits", "has not been published yet" in main_text(l3))
    l3.goto(session_url)
    t = main_text(l3)
    check("L3 agenda read-only", l3.get_by_role("button", name=re.compile("Discuss now|Move")).count() == 0
          and "Read the catch-up brief" in t)
    browser.close()

failed = [n for n, ok in results if not ok]
print(f"TOTAL {len(results) - len(failed)}/{len(results)}")
sys.exit(1 if failed else 0)
