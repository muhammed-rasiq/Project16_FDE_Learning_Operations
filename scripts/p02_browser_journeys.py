"""OPTIONAL automated P02 browser journeys (U01 and the screen side of F01, F02, I01, S01, H01, H02).

Not required for P02 evidence: U01 is checked by hand with P02_U01_BROWSER_CHECKLIST.md. This script
repeats the same journeys automatically where Playwright is available:

    pip install playwright && python -m playwright install chromium
    (fresh stack + S2 fixture, as for the checklist)
    python scripts/p02_browser_journeys.py --out <folder for screenshots> [--chrome <path to chrome>]

It changes the S2 world, so run it on its own fresh load.
"""
import argparse
import re
import sys
from datetime import date, timedelta
from playwright.sync_api import sync_playwright

options = argparse.ArgumentParser()
options.add_argument("--base", default="http://127.0.0.1:3000")
options.add_argument("--out", default="p02-browser-shots")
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


def body(page):
    return page.locator("main").inner_text()


def circle_tab(page, name):
    page.get_by_role("navigation", name="Circles").get_by_role("link", name=name).click()
    page.wait_for_load_state("networkidle")


with sync_playwright() as p:
    import os
    os.makedirs(SHOTS, exist_ok=True)
    browser = p.chromium.launch(executable_path=args.chrome)
    desktop = {"viewport": {"width": 1440, "height": 900}}
    narrow = {"viewport": {"width": 375, "height": 812}, "device_scale_factor": 2, "is_mobile": True, "has_touch": True}

    # --- L1, desktop: Learning Circle home and pulse cards ---------------------------------
    l1 = sign_in(browser.new_context(**desktop), "l1")
    l1.get_by_role("navigation", name="Primary").get_by_role("link", name="Learning Circle").click()
    l1.wait_for_url(BASE + "/learning")
    text = body(l1)
    check("L1 home: one-box share is labelled", l1.get_by_label("What would you like to share?").count() == 1)
    check("L1 home: optional section starts collapsed", not l1.locator("details").first.get_attribute("open"))
    check("L1 home: audience preview names the circle", "Members, facilitators and mentors of Circle One" in text)
    check("L1 home: sees L4 BuildOne achievement and own summary",
          "BuildOne release checklist" in text and "Summary first" in text)
    check("L1 home: private reflection of L3 absent", "Private reflection" not in text)
    check("L1 home: coverage counts only visible items", "2 contributions visible to you" in text)
    check("L1 home: no peer-help buttons", l1.get_by_role("button", name=re.compile("help|offer", re.I)).count() == 0)
    l1.screenshot(path=f"{SHOTS}/p02-l1-home-desktop.png", full_page=True)

    # --- L3, narrow: quick share, keep text on duplicate, expand later (U01 / F01 / H01) ---
    ctx = browser.new_context(**narrow)
    l3 = sign_in(ctx, "l3")
    l3.goto(BASE + "/learning")
    check("L3 narrow: circle tabs for two circles",
          l3.get_by_role("navigation", name="Circles").get_by_role("link").count() == 2)
    circle_tab(l3, "Circle Two")
    text = body(l3)
    check("L3 narrow C2: nothing visible and quiet-window wording", "0 contributions visible to you" in text
          and "says nothing about anyone" in text)
    check("L3 narrow C2: no BuildTwo name or link leaks", "BuildTwo" not in text and "build-two" not in text)
    check("L3 narrow: no horizontal overflow",
          l3.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"))
    # L3 already holds a draft in C2 today: a new share is refused, text kept, link to the draft
    box = l3.get_by_label("What would you like to share?")
    box.fill("Second thought for today that I do not want to lose.")
    l3.get_by_role("button", name="Share", exact=True).click()
    l3.locator("main [role=alert]").wait_for()
    check("L3 narrow: duplicate explained", "already have an update in this circle today" in body(l3))
    check("L3 narrow: typed text kept after refusal",
          l3.get_by_label("What would you like to share?").input_value() == "Second thought for today that I do not want to lose.")
    l3.screenshot(path=f"{SHOTS}/p02-l3-duplicate-kept-narrow.png", full_page=True)
    l3.get_by_role("link", name="Open your update to add to it").click()
    l3.wait_for_url(re.compile(r".*/learning/updates/.*"))
    check("L3 narrow: draft opened, marked only-you", "Draft. Only you can see it" in body(l3))
    l3.get_by_role("textbox", name="Detail").fill("Second thought: keep shared test data in one fixture file.")
    l3.get_by_role("button", name="Share now").click()
    l3.wait_for_url(re.compile(r".*notice=updated.*"))
    text = body(l3)
    check("L3 narrow: draft finished and shared", "Draft. Only you" not in text and "keep shared test data" in text)
    l3.goto(BASE + "/learning")
    circle_tab(l3, "Circle Two")
    check("L3 narrow: shared draft now in C2 pulse", "an idea about shared test data" in body(l3))

    # --- L2, narrow: the clean quick share, then expand later (U01 / F01 / H01) ----------
    l2 = sign_in(browser.new_context(**narrow), "l2")
    l2.goto(BASE + "/learning")
    l2.get_by_label("What would you like to share?").fill(
        "Async discovery: pinning the container digest made the build reproducible.")
    l2.screenshot(path=f"{SHOTS}/p02-l2-quick-share-narrow.png", full_page=True)
    l2.get_by_role("button", name="Share", exact=True).click()
    l2.wait_for_url(re.compile(r".*notice=shared.*"))
    check("L2 narrow: quick share done with one box", "Shared with your circle." in body(l2))
    check("L2 narrow: own share now in C2 pulse", "pinning the container digest" in body(l2))
    l2.get_by_role("link", name="Open the update you just saved").click()
    l2.wait_for_url(re.compile(r".*/learning/updates/.*"))
    l2.get_by_role("textbox", name="Detail").fill("Also pinned the base image of the worker.")
    l2.get_by_label("Label").select_option("learning")
    l2.get_by_role("button", name="Save changes").click()
    l2.wait_for_url(re.compile(r".*notice=updated.*"))
    text = body(l2)
    check("L2 narrow: expanded later, same update, two versions",
          "Version 1" in text and "Version 2" in text and "base image of the worker" in text)
    check("L2 narrow: no feelings field required", l2.get_by_label(re.compile("feel|mood", re.I)).count() == 0)
    check("L2 narrow: no horizontal overflow on detail",
          l2.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"))
    l2.screenshot(path=f"{SHOTS}/p02-l2-expanded-narrow.png", full_page=True)

    # --- L4, desktop: audience preview, links, conflict between two tabs (I01) ------------
    c4 = browser.new_context(**desktop)
    l4 = sign_in(c4, "l4")
    l4.goto(BASE + "/learning")
    l4.locator("summary", has_text="Add more").click()
    l4.get_by_label("Project").select_option(label="OPS-1 · BuildOne (restricted)")
    check("L4: audience preview follows the project choice",
          "who also have access to OPS-1 BuildOne" in l4.locator(".audience").inner_text())
    check("L4: links field appears only with a project", l4.get_by_label(re.compile("Code or repository links")).count() == 1)
    l4.get_by_label("Only me (private reflection)").check()
    check("L4: audience preview for private", l4.locator(".audience").inner_text().startswith("Who will see this: Only you"))
    l4.get_by_label("My circle").check()
    l4.get_by_label("Project").select_option("")
    check("L4: links field hidden again without project", l4.get_by_label(re.compile("Code or repository links")).count() == 0)
    l4.screenshot(path=f"{SHOTS}/p02-l4-audience-desktop.png", full_page=True)
    # bad link keeps everything typed
    l4.get_by_label("Project").select_option(label="OPS-1 · BuildOne (restricted)")
    l4.get_by_label("What would you like to share?").fill("BuildOne pipeline note")
    l4.get_by_label(re.compile("Code or repository links")).fill("http://git.example.test/insecure")
    l4.get_by_role("button", name="Share", exact=True).click()
    l4.locator("main [role=alert]").wait_for()
    check("L4: unsafe link refused with field named, nothing echoed",
          "check the links" in body(l4) and "insecure" not in l4.locator("main [role=alert]").inner_text())
    check("L4: text kept after invalid link",
          l4.get_by_label("What would you like to share?").input_value() == "BuildOne pipeline note")

    # the expanded BuildOne achievement belongs to L4; open in two tabs
    l4.goto(BASE + "/learning/mine")
    l4.get_by_role("link", name="Open, add detail or withdraw").first.wait_for()
    card = l4.locator("li.card", has_text="BuildOne release checklist")
    href = card.get_by_role("link").get_attribute("href")
    tab_a, tab_b = l4, c4.new_page()
    tab_a.goto(BASE + href)
    tab_b.goto(BASE + href)
    tab_a.get_by_role("textbox", name="Detail").fill("Tab A wording.")
    tab_a.get_by_role("button", name="Save changes").click()
    tab_a.wait_for_url(re.compile(r".*notice=updated.*"))
    tab_b.get_by_role("textbox", name="Detail").fill("Tab B wording I typed carefully.")
    tab_b.get_by_role("button", name="Save changes").click()
    tab_b.locator("main [role=alert]").wait_for()
    tab_b.wait_for_load_state("networkidle")
    alert = tab_b.locator("main [role=alert]").inner_text()
    check("I01: second tab told about the conflict", "changed somewhere else" in alert)
    check("I01: second tab keeps its typed text", tab_b.get_by_role("textbox", name="Detail").input_value() == "Tab B wording I typed carefully.")
    check("I01: second tab shows latest version above",
          "Tab A wording." in tab_b.locator("section", has=tab_b.get_by_role("heading", name="Current version")).inner_text())
    tab_b.screenshot(path=f"{SHOTS}/p02-i01-conflict-desktop.png", full_page=True)
    tab_b.get_by_role("button", name="Save changes").click()
    tab_b.wait_for_url(re.compile(r".*notice=updated.*"))
    check("I01: second tab saves after reload", "Tab B wording I typed carefully." in
          tab_b.locator("section", has=tab_b.get_by_role("heading", name="Current version")).inner_text())
    achievement_url = tab_b.url.split("?")[0]

    # L1 can open the achievement (C1 + BuildOne view) and sees no edit/withdraw controls
    l1.goto(achievement_url)
    text = body(l1)
    check("L1: reads L4's update with link", "Update from L4 Learner" in text and "build-one/pull/7" in text)
    check("L1: no version numbers for non-authors", "Version " not in text)
    check("L1: no edit or withdraw controls", l1.get_by_role("button").filter(has_text=re.compile("Save|Withdraw")).count() == 0)

    # --- F02: withdraw, old reference suppressed for others, history kept for author ------
    tab_b.locator("summary", has_text="Withdraw this update").click()
    tab_b.get_by_label("I want to withdraw this update").check()
    tab_b.get_by_role("button", name="Withdraw update").click()
    tab_b.wait_for_url(re.compile(r".*notice=withdrawn.*"))
    text = body(tab_b)
    check("F02: author sees withdrawn banner and history", "You withdrew this update" in text and "History" in text)
    check("F02: author has no edit form after withdrawal", tab_b.get_by_role("button", name="Save changes").count() == 0)
    tab_b.screenshot(path=f"{SHOTS}/p02-f02-withdrawn-author-desktop.png", full_page=True)
    l1.goto(achievement_url)
    check("F02: old reference shows not-available to others", "does not exist or is not available to you" in body(l1))
    l1.goto(BASE + "/learning")
    check("F02: withdrawn update gone from L1 pulse", "BuildOne release checklist" not in body(l1))
    l1.screenshot(path=f"{SHOTS}/p02-f02-withdrawn-viewer-desktop.png", full_page=True)

    # --- Pulse page: stale window, window controls -------------------------------------
    l1.goto(BASE + "/learning")
    l1.get_by_role("link", name="Open the full project pulse").click()
    l1.wait_for_url(re.compile(r".*/learning/pulse.*"))
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    l1.get_by_label("Up to").fill(yesterday)
    l1.get_by_label("Days").select_option("1")
    l1.get_by_role("button", name="Show").click()
    l1.wait_for_url(re.compile(r".*as_of=.*"))
    text = body(l1)
    check("Pulse: earlier window flagged as stale", "You are looking at an earlier window" in text)
    check("Pulse: empty window wording", "Nothing shared in this window" in text)
    l1.screenshot(path=f"{SHOTS}/p02-pulse-stale-desktop.png", full_page=True)

    # --- H02: L3's private reflection never on other surfaces; L3 sees it in My updates ---
    l3.goto(BASE + "/learning/mine")
    text = body(l3)
    check("H02: author sees own private reflection marked Only you",
          "Private reflection: unsure" in text and "Only you" in text)
    l3.goto(BASE + "/learning")
    check("H02: private reflection absent from author's own circle pulse", "Private reflection: unsure" not in body(l3))
    f1 = sign_in(browser.new_context(**desktop), "f1")
    f1.goto(BASE + "/learning")
    text = body(f1)
    check("H02/S01: facilitator without grants sees general only", "1 contribution visible to you" in text
          and "Private reflection" not in text and "BuildOne" not in text)

    # --- Admin without a circle role ----------------------------------------------------
    a1 = sign_in(browser.new_context(**desktop), "a1")
    a1.goto(BASE + "/learning")
    check("A1: not part of a learning circle", "not part of a learning circle yet" in body(a1))
    a1.goto(BASE + "/circles")
    first_circle = a1.get_by_role("link", name="Circle One").get_attribute("href").split("/")[-1]
    a1.goto(BASE + f"/learning/pulse?circle={first_circle}")
    check("A1: pulse explains admin is not participation", "does not include reading circle contributions" in body(a1))
    a1.screenshot(path=f"{SHOTS}/p02-a1-pulse-denied-desktop.png", full_page=True)

    # --- Keyboard: share entirely by keyboard (desktop) ---------------------------------
    m1 = sign_in(browser.new_context(**desktop), "m1")
    m1.goto(BASE + "/learning")
    m1.get_by_label("What would you like to share?").focus()
    m1.keyboard.type("Mentor note: the experience session is moving to Thursday.")
    m1.keyboard.press("Tab")                 # to "Add more"
    m1.keyboard.press("Enter")               # open it
    opened = m1.locator("details").first.get_attribute("open") is not None
    for _ in range(40):
        m1.keyboard.press("Tab")
        if m1.evaluate("document.activeElement.textContent") == "Share":
            break
    focused = m1.evaluate("document.activeElement.textContent")
    m1.keyboard.press("Enter")
    m1.wait_for_url(re.compile(r".*notice=shared.*"))
    check("Keyboard: optional section opens with Enter", opened)
    check("Keyboard: Share reachable by Tab and works", focused == "Share" and "Shared with your circle." in body(m1))
    browser.close()

failed = [n for n, ok in results if not ok]
print(f"\nTOTAL: {len(results) - len(failed)}/{len(results)} checks passed")
sys.exit(1 if failed else 0)
