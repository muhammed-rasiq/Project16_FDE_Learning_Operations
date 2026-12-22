"""P02 validation runner: executes P02-F01, F02, I01, S01, H01, H02 and the API side of U01 against a
running stack loaded with a FRESH S2 fixture, and writes readable transcripts as evidence.

    docker compose down -v; docker compose up --build -d
    docker compose exec -T api python -m app.fixtures --scenario S2 --seed-version v1
    python scripts/p02_validate.py --out handoff/evidence/p02

Standard library only. Session cookies, CSRF tokens and URL user-info are never written to the transcripts.
The run changes the S2 world (that is the test), so start from a fresh S2 load each time.
U01 screens are checked in a browser afterwards, on a second fresh load (see the U01 checklist).
"""
import argparse
import datetime
import json
import re
import subprocess
import sys
import threading
import urllib.error
import urllib.request
import uuid
from http.cookiejar import CookieJar
from pathlib import Path

from smoke import EXPECTED_REVISION  # same directory; one place to update per migration

USERINFO = re.compile(r"(https?://)[^/@\s\"]+@")  # never write credential-shaped text into transcripts
FILES = {"PRE": "p02-preconditions", "S01": "p02-s01-pulse-unequal-grants", "H02": "p02-h02-private-reflection",
         "F01": "p02-f01-quick-then-expand", "I01": "p02-i01-concurrent-edit", "H01": "p02-h01-async-no-scoring",
         "F02": "p02-f02-withdraw-old-reference", "U01": "p02-u01-api-authoring-path",
         "C01": "p02-c01-replay-authorization"}


class Run:
    def __init__(self, api, out):
        self.api, self.out = api.rstrip("/"), Path(out)
        self.out.mkdir(parents=True, exist_ok=True)
        self.run_id = uuid.uuid4().hex[:6]
        self.results, self.lines, self.check = [], [], None
        self.lock = threading.Lock()

    def begin(self, check, title):
        self.check = check
        self.lines = [f"{check} · {title}", f"run {self.run_id} · {datetime.datetime.now(datetime.timezone.utc).isoformat()}", ""]

    def note(self, text):
        self.lines.append(f"# {text}")

    def expect(self, label, condition):
        status = "PASS" if condition else "FAIL"
        self.results.append((self.check, label, status))
        self.lines.append(f"[{status}] {label}")
        print(f"{status}  {self.check}  {label}")
        return condition

    def save(self):
        (self.out / f"{FILES[self.check]}.txt").write_text("\n".join(self.lines) + "\n", encoding="utf-8")


class Person:
    def __init__(self, run, name, subject, org="alpha"):
        self.run, self.name = run, name
        self.jar = CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        status, body, _ = self.call("POST", "/api/v1/session/dev-sign-in", {"subject": subject, "org_key": org},
                                    quiet=True)
        if status != 200:
            raise SystemExit(f"Sign-in failed for {subject}@{org}: {status} {body}. Is the S2 fixture loaded?")

    def csrf(self):
        return next((c.value for c in self.jar if c.name == "fde_csrf"), "")

    def call(self, method, path, body=None, key=None, quiet=False):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.run.api + path, data=data, method=method)
        req.add_header("Content-Type", "application/json")
        if method != "GET":
            req.add_header("X-CSRF-Token", self.csrf())
            if "/session/" not in path:
                req.add_header("Idempotency-Key", key or f"val-{uuid.uuid4().hex}")
        try:
            with self.opener.open(req, timeout=15) as res:
                status, raw, headers = res.status, res.read(), res.headers
        except urllib.error.HTTPError as err:
            status, raw, headers = err.code, err.read(), err.headers
        parsed = json.loads(raw) if raw else None
        if not quiet:
            text = USERINFO.sub(r"\1<user-info>@", json.dumps(parsed, default=str, ensure_ascii=False))
            with self.run.lock:
                shown = USERINFO.sub(r"\1<user-info>@", json.dumps(body)) if body else ""
                self.run.lines.append(f"{self.name}: {method} {path}" + (f"  body={shown}" if body else "")
                                      + (f"  Idempotency-Key={key}" if key else ""))
                self.run.lines.append(f"   -> {status} {text[:900]}{' …' if len(text) > 900 else ''}"
                                      + ("  [Idempotent-Replay]" if headers.get("Idempotent-Replay") else ""))
        return status, parsed, headers


def find(items, needle):
    return next((i for i in items if needle in i["current"]["summary"]), None)


def main():
    sys.stdout.reconfigure(errors="replace")  # Windows consoles may lack some characters
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    parser.add_argument("--out", default="handoff/evidence/p02")
    args = parser.parse_args()
    r = Run(args.api, args.out)
    try:
        commit = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10).stdout.strip()
    except OSError:
        commit = "unknown"

    # ---- preconditions -----------------------------------------------------------
    r.begin("PRE", "Fresh S2 world and expected schema")
    people = {s: Person(r, s.upper(), s) for s in ("a1", "f1", "m1", "l1", "l2", "l3", "l4")}
    a1, f1, m1, l1, l2, l3, l4 = (people[s] for s in ("a1", "f1", "m1", "l1", "l2", "l3", "l4"))
    bl1 = Person(r, "BL1", "bl1", "beta")
    ready = a1.call("GET", "/health/ready")
    r.expect(f"readiness at {EXPECTED_REVISION}", ready[0] == 200 and ready[1]["schema_revision"] == EXPECTED_REVISION)
    circles = {c["key"]: c["id"] for c in a1.call("GET", "/api/v1/circles")[1]["items"]}
    mine = {s: people[s].call("GET", "/api/v1/check-ins/mine")[1]["items"] for s in ("l1", "l2", "l3", "l4")}
    statuses = {s: sorted(i["status"] for i in items) for s, items in mine.items()}
    fresh = r.expect("S2 is fresh (fixture updates untouched)", statuses == {
        "l1": ["submitted"], "l2": ["submitted", "withdrawn"], "l3": ["draft", "submitted"],
        "l4": ["corrected", "submitted"]})
    r.save()
    if not fresh:
        print("\nThe S2 world has already been changed. Run on a fresh load:\n"
              "  docker compose down -v; docker compose up --build -d; "
              "docker compose exec -T api python -m app.fixtures --scenario S2 --seed-version v1")
        return 2
    c1, c2 = circles["c1"], circles["c2"]
    l4_ops1 = find(mine["l4"], "BuildOne release checklist")
    l4_ops2 = find(mine["l4"], "retry-policy")
    l2_ops2 = find(mine["l2"], "integration test flakes")
    l3_private = find(mine["l3"], "Private reflection")
    l3_draft = find(mine["l3"], "Draft:")

    def pulse(person, circle, query=""):
        return person.call("GET", f"/api/v1/pulse?circle_id={circle}{query}")

    def shape(body):
        return body["coverage"]["visible_contributions"], [p["external_key"] for p in body["coverage"]["projects"]]

    # ---- S01 ---------------------------------------------------------------------
    r.begin("S01", "Pulse across circles with unequal project grants")
    r.note("Grants: L1 C1+BuildOne view; L2 C2+BuildTwo contribute; L3 C1+C2+BuildOne view; "
           "L4 C1+C2+both contribute; F1 facilitates C1, M1 mentors C2, no project grants; A1 admin only.")
    matrix = [(l1, c1, 2, ["OPS-1"]), (l3, c1, 2, ["OPS-1"]), (l4, c1, 2, ["OPS-1"]), (f1, c1, 1, []),
              (l2, c2, 2, ["OPS-2"]), (l4, c2, 2, ["OPS-2"]), (l3, c2, 0, []), (m1, c2, 0, [])]
    for person, circle, count, keys in matrix:
        s, body, _ = pulse(person, circle)
        name = "C1" if circle == c1 else "C2"
        r.expect(f"{person.name} {name}: {count} visible, projects {keys or 'none'}", s == 200 and shape(body) == (count, keys))
        seen = json.dumps(body)
        if "OPS-2" not in keys:
            r.expect(f"{person.name} {name}: no BuildTwo title, key or link in response",
                     not any(t in seen for t in ("BuildTwo", "OPS-2", "build-two")))
        if "OPS-1" not in keys:
            r.expect(f"{person.name} {name}: no BuildOne title, key or link in response",
                     not any(t in seen for t in ("BuildOne", "OPS-1", "build-one")))
    hidden = l3.call("GET", f"/api/v1/check-ins/{l4_ops2['id']}/history")
    missing = l3.call("GET", f"/api/v1/check-ins/{uuid.uuid4()}/history")
    r.expect("L3 opening L4's BuildTwo update directly: 404 identical to a missing id",
             hidden[0] == missing[0] == 404 and hidden[1] == missing[1])
    s, body, _ = l1.call("GET", f"/api/v1/check-ins/{l4_ops1['id']}/history")
    r.expect("L1 (BuildOne view) reads L4's BuildOne update with its restricted link",
             s == 200 and body["checkin"]["current"]["evidence_links"][0]["classification"] == "restricted")
    r.expect("A1 (admin, no circle role): pulse 403", pulse(a1, c1)[0] == 403)
    r.expect("BL1 (Org Beta) asking for Alpha C1 pulse: 404", pulse(bl1, c1)[0] == 404)
    r.expect("BL1 (Org Beta) opening an Alpha update: 404",
             bl1.call("GET", f"/api/v1/check-ins/{l4_ops1['id']}/history")[0] == 404)
    audit = a1.call("GET", "/api/v1/audit?limit=100")[1]["items"]
    r.expect("A1's refused pulse read is audited as denied",
             any(e["action"] == "pulse.read" and e["result"] == "denied" for e in audit))
    r.save()

    # ---- H02 ---------------------------------------------------------------------
    r.begin("H02", "Private reflection never surfaces in cards, pulse, history or counts")
    r.expect("L3's own pulse in C1 excludes their private reflection (2, not 3)", shape(pulse(l3, c1)[1])[0] == 2)
    for person in (l1, l4, f1):
        r.expect(f"{person.name}: private reflection 404 by direct id",
                 person.call("GET", f"/api/v1/check-ins/{l3_private['id']}/history")[0] == 404)
        r.expect(f"{person.name}: private text absent from C1 pulse",
                 "Private reflection" not in json.dumps(pulse(person, c1)[1]))
    r.note("L4 turns the BuildOne update private, then shares a new version: the private version must leave no gap.")
    s, body, _ = l4.call("POST", f"/api/v1/check-ins/{l4_ops1['id']}/revisions", {
        "expected_revision": 2, "summary": "Private aside: I was nervous presenting this.", "visibility": "private",
        "evidence_links": ["https://git.example.test/alpha/build-one/pull/7"]})
    r.expect("L4 revision 3 saved as private", s == 201 and body["current"]["visibility"] == "private")
    r.expect("while private: L1 gets 404 and the C1 count drops to 1",
             l1.call("GET", f"/api/v1/check-ins/{l4_ops1['id']}/history")[0] == 404 and shape(pulse(l1, c1)[1])[0] == 1)
    s, body, _ = l4.call("POST", f"/api/v1/check-ins/{l4_ops1['id']}/revisions", {
        "expected_revision": 3, "summary": "Early achievement: BuildOne release checklist is automated.",
        "detail": "Shared again after a private note.", "intent": "achievement",
        "evidence_links": ["https://git.example.test/alpha/build-one/pull/7"]})
    r.expect("L4 revision 4 shared with the circle again", s == 201 and body["current"]["revision"] == 4)
    s, body, _ = l1.call("GET", f"/api/v1/check-ins/{l4_ops1['id']}/history")
    r.expect("L1 history: 3 shared versions, no numbers, no private text",
             s == 200 and len(body["items"]) == 3 and all("revision" not in i for i in body["items"])
             and "nervous" not in json.dumps(body))
    s, body, _ = l4.call("GET", f"/api/v1/check-ins/{l4_ops1['id']}/history")
    r.expect("L4 (author) history keeps all 4 versions including the private one",
             s == 200 and [i["revision"] for i in body["items"]] == [1, 2, 3, 4])
    audit = json.dumps(a1.call("GET", "/api/v1/audit?limit=100")[1])
    r.expect("audit log holds no narrative, private or otherwise",
             not any(t in audit for t in ("nervous", "Private reflection", "Private aside", "release checklist")))
    r.save()

    # ---- F01 ---------------------------------------------------------------------
    r.begin("F01", "Submit a short summary, then add detail later")
    s, quick, _ = l4.call("POST", "/api/v1/check-ins",
                          {"circle_id": c1, "summary": "Quick: found why the nightly job skips Mondays."})
    r.expect("quick share with only circle and summary: 201 submitted, revision 1, no label",
             s == 201 and quick["status"] == "submitted" and quick["current"]["revision"] == 1
             and quick["current"]["intent"] is None)
    s, expanded, _ = l4.call("POST", f"/api/v1/check-ins/{quick['id']}/revisions", {
        "expected_revision": 1, "summary": "Quick: found why the nightly job skips Mondays.",
        "detail": "The cron expression used day 1-5 in UTC; the circle runs in Asia/Kolkata.", "intent": "learning"})
    r.expect("detail added later: same id, revision 2, status corrected",
             s == 201 and expanded["id"] == quick["id"] and expanded["current"]["revision"] == 2
             and expanded["status"] == "corrected")
    s, body, _ = l1.call("GET", f"/api/v1/check-ins/{quick['id']}/history")
    r.expect("L1 sees the current projection with the detail and two versions",
             s == 200 and body["checkin"]["current"]["detail"].startswith("The cron expression") and len(body["items"]) == 2)
    card = next(i for i in pulse(l1, c1)[1]["items"] if i["id"] == quick["id"])
    r.expect("pulse card shows it as updated with more detail", card["corrected"] and card["has_detail"])
    r.save()

    # ---- I01 ---------------------------------------------------------------------
    r.begin("I01", "Two tabs edit one revision concurrently")
    outcomes = []
    tabs = [Person(r, f"L4-tab{n}", "l4") for n in ("A", "B")]

    def edit(tab, text):
        outcomes.append((tab.name, *tab.call("POST", f"/api/v1/check-ins/{quick['id']}/revisions", {
            "expected_revision": 2, "summary": "Quick: found why the nightly job skips Mondays.", "detail": text})[:2]))

    threads = [threading.Thread(target=edit, args=(t, f"Edited in {t.name}")) for t in tabs]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    codes = sorted(o[1] for o in outcomes)
    r.expect("simultaneous edits from revision 2: one 201, one 409", codes == [201, 409])
    loser = next(o for o in outcomes if o[1] == 409)
    r.expect("the 409 says REVISION_CONFLICT and current_revision 3",
             loser[2]["error"] == {"code": "REVISION_CONFLICT", "current_revision": 3})
    s, body, _ = l4.call("GET", f"/api/v1/check-ins/{quick['id']}/history")
    r.expect("reload shows the winner's text as current", s == 200 and body["checkin"]["current"]["detail"] ==
             f"Edited in {next(o for o in outcomes if o[1] == 201)[0]}")
    s, body, _ = l4.call("POST", f"/api/v1/check-ins/{quick['id']}/revisions", {
        "expected_revision": 3, "summary": "Quick: found why the nightly job skips Mondays.",
        "detail": f"Edited in {loser[0]} after reload"})
    r.expect("the second tab saves after reloading (revision 4)", s == 201 and body["current"]["revision"] == 4)
    key = f"val-replay-{r.run_id}"
    first = l4.call("POST", f"/api/v1/check-ins/{quick['id']}/revisions", {
        "expected_revision": 4, "summary": "Quick: found why the nightly job skips Mondays.", "detail": "Once"}, key=key)
    again = l4.call("POST", f"/api/v1/check-ins/{quick['id']}/revisions", {
        "expected_revision": 4, "summary": "Quick: found why the nightly job skips Mondays.", "detail": "Once"}, key=key)
    r.expect("double submit replays the first result (no extra revision)",
             first[0] == again[0] == 201 and again[2].get("Idempotent-Replay") == "true"
             and again[1]["current"]["revision"] == 5)
    r.save()

    # ---- H01 ---------------------------------------------------------------------
    r.begin("H01", "Asynchronous discovery and early achievement, then elaboration; absence is not scored")
    s, disc, _ = l2.call("POST", "/api/v1/check-ins",
                         {"circle_id": c2, "summary": "Discovery: the flaky test depends on test order."})
    r.expect("L2 shares an unlabelled discovery asynchronously (no other fields required)",
             s == 201 and disc["current"]["intent"] is None)
    s, body, _ = l2.call("POST", f"/api/v1/check-ins/{disc['id']}/revisions", {
        "expected_revision": 1, "summary": "Discovery: the flaky test depends on test order.",
        "detail": "Shuffling test order reproduces it every time.", "intent": "learning"})
    r.expect("L2 elaborates later with a label; the earlier version stays", s == 201 and body["current"]["revision"] == 2)
    r.expect("L4's early achievement (fixture) is shared with label 'achievement'",
             any(i["intent"] == "achievement" for i in pulse(l4, c1)[1]["items"]))
    s, body, _ = l3.call("POST", f"/api/v1/check-ins/{l3_private['id']}/revisions", {
        "expected_revision": 1, "summary": "Private reflection: unsure about my approach to code review.",
        "detail": "Next time I will ask for a pairing session first.", "visibility": "private"})
    r.expect("L3's optional private reflection is versioned (revision 2, still private)",
             s == 201 and body["current"]["revision"] == 2 and body["current"]["visibility"] == "private")
    s, body, _ = pulse(m1, c2)
    r.expect("pulse has no per-person totals, attendance or 'not shared' list",
             set(body["coverage"]) == {"visible_contributions", "general", "projects", "note"}
             and "not who attended" in body["coverage"]["note"])
    r.expect("M1 (shared nothing) is not named anywhere in the C2 pulse", "M1 Mentor" not in json.dumps(body))
    r.expect("no feelings or mood field exists: an extra field is rejected",
             l2.call("POST", "/api/v1/check-ins", {"circle_id": c2, "summary": "x", "mood": "tired"})[0] == 422)
    r.save()

    # ---- F02 ---------------------------------------------------------------------
    r.begin("F02", "Withdraw an update and inspect the old reference")
    before = shape(pulse(l4, c2)[1])[0]
    r.expect("L4 can open L2's BuildTwo update before withdrawal",
             l4.call("GET", f"/api/v1/check-ins/{l2_ops2['id']}/history")[0] == 200)
    s, body, _ = l2.call("POST", f"/api/v1/check-ins/{l2_ops2['id']}/withdraw", {"expected_revision": 1})
    r.expect("L2 withdraws: 200, status withdrawn", s == 200 and body["status"] == "withdrawn")
    old = l4.call("GET", f"/api/v1/check-ins/{l2_ops2['id']}/history")
    r.expect("old reference for L4 now 404, same as a missing id",
             old[0] == 404 and old[1] == l4.call("GET", f"/api/v1/check-ins/{uuid.uuid4()}/history")[1])
    r.expect("L4's C2 pulse count drops by one", shape(pulse(l4, c2)[1])[0] == before - 1)
    s, body, _ = l2.call("GET", f"/api/v1/check-ins/{l2_ops2['id']}/history")
    r.expect("author still sees the history and withdrawn status",
             s == 200 and body["checkin"]["status"] == "withdrawn" and len(body["items"]) == 1)
    r.expect("withdrawn update cannot be revised (409 CHECKIN_WITHDRAWN)",
             l2.call("POST", f"/api/v1/check-ins/{l2_ops2['id']}/revisions",
                     {"expected_revision": 1, "summary": "late edit"})[1]["error"]["code"] == "CHECKIN_WITHDRAWN")
    r.expect("someone else cannot withdraw: L4 gets 404 now that it is hidden",
             l4.call("POST", f"/api/v1/check-ins/{l2_ops2['id']}/withdraw", {"expected_revision": 1})[0] == 404)
    audit = a1.call("GET", "/api/v1/audit?limit=100")[1]["items"]
    r.expect("withdrawal is audited (checkin.withdraw, success)",
             any(e["action"] == "checkin.withdraw" and e["result"] == "success" for e in audit))
    r.save()

    # ---- U01 (API side; screens are checked in the browser) ----------------------
    r.begin("U01", "Authoring path behind the quick form (API side)")
    s, body, _ = l3.call("POST", "/api/v1/check-ins", {"circle_id": c2, "summary": "Another idea"})
    r.expect("second update in the same window is refused with the person's own id",
             s == 409 and body["error"] == {"code": "CHECKIN_EXISTS", "checkin_id": l3_draft["id"]})
    s, body, _ = l3.call("POST", f"/api/v1/check-ins/{l3_draft['id']}/revisions", {
        "expected_revision": 1, "summary": "Draft: an idea about shared test data.", "detail": "One fixture file."})
    r.expect("the draft is finished and shared through the same update", s == 201 and body["status"] == "submitted")
    s, body, _ = l4.call("POST", "/api/v1/check-ins", {"circle_id": c2, "summary": "Link check",
                                                       "project_ref_id": l4_ops2["project"]["id"],
                                                       "evidence_links": ["https://user:pw@git.example.test/x"]})
    r.expect("unsafe link refused naming only the field, nothing echoed",
             s == 422 and body["error"]["fields"] == ["evidence_links"] and "user:pw" not in json.dumps(body))
    s, body, _ = l1.call("POST", "/api/v1/check-ins", {"circle_id": c1, "summary": "   "})
    r.expect("blank summary refused (422 summary)", s == 422 and body["error"]["fields"] == ["summary"])
    today = pulse(l1, c1)[1]["window"]["today"]
    future = (datetime.date.fromisoformat(today) + datetime.timedelta(days=1)).isoformat()
    earlier = (datetime.date.fromisoformat(today) - datetime.timedelta(days=1)).isoformat()
    r.expect("pulse for a future date refused (422 as_of)", pulse(l1, c1, f"&as_of={future}")[0] == 422)
    r.expect("pulse for an earlier date is marked stale", pulse(l1, c1, f"&as_of={earlier}&days=1")[1]["window"]["stale"])
    page1 = pulse(l4, c1, "&limit=1")[1]
    page2 = pulse(l4, c1, f"&limit=1&cursor={page1['next_cursor']}")[1]
    r.expect("pulse pages with a cursor, counts unchanged across pages",
             page1["items"][0]["id"] != page2["items"][0]["id"] and page1["coverage"] == page2["coverage"])
    r.save()

    # ---- C01 (senior review correction) -------------------------------------------
    r.begin("C01", "Identical replay after access revocation (senior review correction)")
    r.note("Each command is sent with a fixed Idempotency-Key; access is then revoked through the admin API;")
    r.note("the identical request is sent again. Expected: answered like a fresh request now, nothing disclosed.")
    members = {m["subject"]: m for m in a1.call("GET", "/api/v1/admin/memberships", quiet=True)[1]["items"]}
    projects = {p["external_key"]: p for p in a1.call("GET", "/api/v1/project-references", quiet=True)[1]["items"]}

    def revoke(ext, subject):
        ref = next(p for p in a1.call("GET", "/api/v1/project-references", quiet=True)[1]["items"]
                   if p["external_key"] == ext)
        keep = [{"membership_id": g["membership_id"], "rights": g["rights"]} for g in ref["grants"]
                if g["membership_id"] != members[subject]["id"]]
        return a1.call("PUT", f"/api/v1/project-references/{ref['id']}/grants",
                       {"version": ref["version"], "grants": keep})[0]

    def clean(body, *secrets):
        return not any(x in json.dumps(body) for x in secrets)

    k1 = f"val-c01-create-{r.run_id}"
    create = {"circle_id": c1, "project_ref_id": projects["OPS-2"]["id"], "summary": "Retry policy notes",
              "evidence_links": ["https://git.example.test/alpha/build-two/pull/44"]}
    s, made, _ = l4.call("POST", "/api/v1/check-ins", create, key=k1)
    r.expect("L4 shares a BuildTwo update in C1 (201, project shown)", s == 201 and made["project"]["title"] == "BuildTwo")
    r.expect("admin removes L4's BuildTwo grant", revoke("OPS-2", "l4") == 200)
    s, body, h = l4.call("POST", "/api/v1/check-ins", create, key=k1)
    r.expect("1. identical create replay after grant revocation: 404, no replay, nothing disclosed",
             s == 404 and not h.get("Idempotent-Replay") and clean(body, "BuildTwo", "OPS-2", "build-two"))
    r.expect("   no duplicate update was created",
             sum(1 for i in l4.call("GET", "/api/v1/check-ins/mine?limit=100", quiet=True)[1]["items"]
                 if i["id"] == made["id"]) == 1
             and len(l4.call("GET", "/api/v1/check-ins/mine?limit=100", quiet=True)[1]["items"]) == 4)

    k2 = f"val-c01-revise-{r.run_id}"
    revise = {"expected_revision": 4, "summary": "Early achievement: BuildOne release checklist is automated.",
              "detail": "Revised before the grant was removed.",
              "evidence_links": ["https://git.example.test/alpha/build-one/pull/7"]}
    s, _, _ = l4.call("POST", f"/api/v1/check-ins/{l4_ops1['id']}/revisions", revise, key=k2)
    r.expect("L4 revises the BuildOne update (revision 5)", s == 201)
    r.expect("admin removes L4's BuildOne grant", revoke("OPS-1", "l4") == 200)
    s, body, h = l4.call("POST", f"/api/v1/check-ins/{l4_ops1['id']}/revisions", revise, key=k2)
    r.expect("2. identical revision replay after grant revocation: 404, nothing disclosed",
             s == 404 and not h.get("Idempotent-Replay") and clean(body, "BuildOne", "OPS-1", "build-one"))
    hist = l4.call("GET", f"/api/v1/check-ins/{l4_ops1['id']}/history?limit=100", quiet=True)[1]
    r.expect("   no extra revision (still 5); author view hides the project",
             len(hist["items"]) == 5 and hist["checkin"]["project"] is None and hist["checkin"]["project_hidden"])

    k3 = f"val-c01-circle-{r.run_id}"
    circle_create = {"circle_id": c2, "project_ref_id": projects["OPS-2"]["id"], "summary": "Pairing notes"}
    s, l2made, _ = l2.call("POST", "/api/v1/check-ins", circle_create, key=k3)
    r.expect("L2 shares a BuildTwo update in C2 (201)", s == 201 and l2made["circle"]["name"] == "Circle Two")
    s, _, _ = a1.call("POST", f"/api/v1/circles/{c1}/members",
                      {"membership_id": members["l2"]["id"], "transfer_from_circle_id": c2})
    r.expect("admin transfers L2 from C2 to C1 (C2 access ends)", s == 201)
    s, body, h = l2.call("POST", "/api/v1/check-ins", circle_create, key=k3)
    r.expect("3. identical replay after circle revocation: 404, circle not disclosed",
             s == 404 and not h.get("Idempotent-Replay") and clean(body, "Circle Two", "BuildTwo"))

    k4 = f"val-c01-withdraw-{r.run_id}"
    s, w, _ = l4.call("POST", f"/api/v1/check-ins/{made['id']}/withdraw", {"expected_revision": 1}, key=k4)
    r.expect("4. L4 withdraws the BuildTwo update after losing the grant (approved ownership exception)",
             s == 200 and w["status"] == "withdrawn")
    r.expect("   withdrawal response hides project title, key and links",
             w["project"] is None and w["project_hidden"] and clean(w, "BuildTwo", "OPS-2", "build-two"))
    s, again, h = l4.call("POST", f"/api/v1/check-ins/{made['id']}/withdraw", {"expected_revision": 1}, key=k4)
    r.expect("   withdrawal replay: 200 replayed, still nothing disclosed",
             s == 200 and h.get("Idempotent-Replay") == "true" and clean(again, "BuildTwo", "OPS-2", "build-two"))
    r.expect("   withdrawal grants no editing (revise refused 404)",
             l4.call("POST", f"/api/v1/check-ins/{made['id']}/revisions",
                     {"expected_revision": 1, "summary": "edit"})[0] == 404)
    audit = a1.call("GET", "/api/v1/audit?limit=100", quiet=True)[1]["items"]
    r.expect("   audit history kept: exactly one withdraw event for it",
             sum(1 for e in audit if e["action"] == "checkin.withdraw" and e.get("target_id") == made["id"]) == 1)
    r.save()

    # ---- summary -----------------------------------------------------------------
    failed = [x for x in r.results if x[2] == "FAIL"]
    summary = [f"P02 validation summary · run {r.run_id}",
               f"utc {datetime.datetime.now(datetime.timezone.utc).isoformat()}",
               f"commit {commit}", f"api {r.api}", "scenario S2 / seed v1 (fresh load; includes S1)", ""]
    for check in ("PRE", "S01", "H02", "F01", "I01", "H01", "F02", "U01", "C01"):
        rows = [x for x in r.results if x[0] == check]
        verdict = "PASS" if rows and all(x[2] == "PASS" for x in rows) else "FAIL"
        label = check if check == "PRE" else f"P02-{check}" + {"U01": " (API side)",
                                                                "C01": " (replay authorization correction)"}.get(check, "")
        summary.append(f"{label}: {verdict} ({sum(x[2] == 'PASS' for x in rows)}/{len(rows)})")
    summary.append("")
    summary.append(f"TOTAL: {len(r.results) - len(failed)}/{len(r.results)} assertions passed")
    (r.out / "p02-validation-summary.txt").write_text("\n".join(summary) + "\n", encoding="utf-8")
    print("\n" + "\n".join(summary))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
