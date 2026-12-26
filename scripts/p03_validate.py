"""P03 validation runner: executes P03-F01, H01, I01, U01 (API side), S01 and F02 against a running stack
loaded with a FRESH S2-P03 fixture, and writes readable transcripts as evidence.

    docker compose down -v; docker compose up --build -d
    docker compose exec -T api python -m app.fixtures --scenario S2-P03 --seed-version v1
    python scripts/p03_validate.py --out handoff/evidence/p03

Standard library only (no tzdata needed: London expectations come from the fixed EU daylight-saving rule).
Session cookies, CSRF tokens and URL user-info are never written to the transcripts. The run creates
sessions, recaps and follow-ups and changes grants (that is the test), so start from a fresh load each time.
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

USERINFO = re.compile(r"(https?://)[^/@\s\"]+@")
FILES = {"PRE": "p03-preconditions", "F01": "p03-f01-hybrid-agenda", "H01": "p03-h01-equal-review-no-scoring",
         "I01": "p03-i01-snapshot-addendum-carry-forward", "U01": "p03-u01-api-catch-up",
         "S01": "p03-s01-publication-and-recap-access", "F02": "p03-f02-timezone-dst-cancellation",
         "C01": "p03-c01-historical-recap-visibility", "C02": "p03-c02-personal-commitments-readership"}
CHECKS = ("PRE", "F01", "H01", "I01", "U01", "C01", "C02", "S01", "F02")
LABELS = {"C01": "P03-C01 (review correction A: historical recap visibility)",
          "C02": "P03-C02 (review correction B: personal commitments follow readership)"}
SCORING_KEYS = {"score", "scores", "rank", "ranking", "attended", "attendees", "attendance_rate", "present",
                "absent", "participation", "participation_rate", "streak", "leaderboard"}


class Run:
    def __init__(self, api, out):
        self.api, self.out = api.rstrip("/"), Path(out)
        self.out.mkdir(parents=True, exist_ok=True)
        self.run_id = uuid.uuid4().hex[:6]
        self.results, self.lines, self.check = [], [], None
        self.lock = threading.Lock()

    def begin(self, check, title):
        self.check = check
        self.lines = [f"{check} · {title}",
                      f"run {self.run_id} · {datetime.datetime.now(datetime.timezone.utc).isoformat()}", ""]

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
            raise SystemExit(f"Sign-in failed for {subject}@{org}: {status} {body}. Is the S2-P03 fixture loaded?")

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
                shown = USERINFO.sub(r"\1<user-info>@", json.dumps(body, ensure_ascii=False)) if body else ""
                self.run.lines.append(f"{self.name}: {method} {path}" + (f"  body={shown}" if body else "")
                                      + (f"  Idempotency-Key={key}" if key else ""))
                self.run.lines.append(f"   -> {status} {text[:900]}{' …' if len(text) > 900 else ''}"
                                      + ("  [Idempotent-Replay]" if headers.get("Idempotent-Replay") else ""))
        return status, parsed, headers


def clean(obj, *words):
    text = json.dumps(obj, ensure_ascii=False)
    return not any(w in text for w in words)


def keys_in(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k
            yield from keys_in(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from keys_in(v)


def last_sunday(year, month):
    day = datetime.date(year, month, 31)
    return day - datetime.timedelta(days=(day.weekday() - 6) % 7)


def utc(text):
    return datetime.datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(datetime.timezone.utc)


def consistent(s):
    """starts_at (UTC) plus the reported offset equals the reported local start."""
    sign = 1 if s["utc_offset"][0] == "+" else -1
    hours, minutes = map(int, s["utc_offset"][1:].split(":"))
    local = utc(s["starts_at"]) + sign * datetime.timedelta(hours=hours, minutes=minutes)
    return local.strftime("%Y-%m-%dT%H:%M") == s["local_start"]


def main():
    sys.stdout.reconfigure(errors="replace")
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    parser.add_argument("--out", default="handoff/evidence/p03")
    args = parser.parse_args()
    r = Run(args.api, args.out)
    try:
        commit = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10).stdout.strip()
    except OSError:
        commit = "unknown"

    # ---- preconditions -----------------------------------------------------------
    r.begin("PRE", "Fresh S2-P03 world and expected schema")
    subjects = ("a1", "f1", "f2", "m1", "l1", "l2", "l3", "l4")
    people = {s: Person(r, s.upper(), s) for s in subjects}
    a1, f1, f2, m1, l1, l2, l3, l4 = (people[s] for s in subjects)
    bl1 = Person(r, "BL1", "bl1", "beta")
    ready = a1.call("GET", "/health/ready")
    r.expect(f"readiness at {EXPECTED_REVISION}", ready[0] == 200 and ready[1]["schema_revision"] == EXPECTED_REVISION)
    circles = {c["key"]: c for c in a1.call("GET", "/api/v1/circles")[1]["items"]}
    r.expect("circles C1, C2 and C3 (Circle London, Europe/London) exist",
             {"c1", "c2", "c3"} <= set(circles) and circles["c3"]["timezone"] == "Europe/London")
    c1, c3 = circles["c1"]["id"], circles["c3"]["id"]
    mine = {s: people[s].call("GET", "/api/v1/check-ins/mine")[1]["items"] for s in ("l1", "l2", "l3", "l4")}
    statuses = {s: sorted(i["status"] for i in items) for s, items in mine.items()}
    no_sessions = all(people[s].call("GET", f"/api/v1/sessions?circle_id={cid}")[1]["items"] == []
                      for s, cid in (("f1", c1), ("f1", c3)))
    fresh = r.expect("S2-P03 is fresh (fixture updates untouched, no sessions yet)", no_sessions and statuses == {
        "l1": ["submitted"], "l2": ["submitted", "withdrawn"], "l3": ["draft", "submitted"],
        "l4": ["corrected", "submitted"]} and circles["c3"]["cadence_version"] == 1)
    r.expect("F2 and M1 take part in C1 (sessions list 200); L2 outside C1 gets 404",
             f2.call("GET", f"/api/v1/sessions?circle_id={c1}")[0] == 200
             and m1.call("GET", f"/api/v1/sessions?circle_id={c1}")[0] == 200
             and l2.call("GET", f"/api/v1/sessions?circle_id={c1}")[0] == 404)
    r.save()
    if not fresh:
        print("\nThe world has already been changed. Run on a fresh load:\n"
              "  docker compose down -v; docker compose up --build -d; "
              "docker compose exec -T api python -m app.fixtures --scenario S2-P03 --seed-version v1")
        return 2
    l4_ops1 = next(i for i in mine["l4"] if "BuildOne release checklist" in i["current"]["summary"])
    l1_general = next(i for i in mine["l1"] if "Summary first" in i["current"]["summary"])

    def agenda(person, sid, quiet=False):
        return person.call("GET", f"/api/v1/sessions/{sid}/agenda", quiet=quiet)

    def brief(person, sid, quiet=False):
        return person.call("GET", f"/api/v1/sessions/{sid}/brief", quiet=quiet)

    def item(view, needle):
        for i in view["items"]:
            text = (i.get("topic") or "") + (i.get("source", {}).get("pinned", {}).get("summary", "") if i.get("source")
                                             else "")
            if needle in text:
                return i
        return None

    def transition(person, sid, action, reason=None):
        version = agenda(f1, sid, quiet=True)[1]["session"]["version"]
        body = {"action": action, "expected_version": version}
        if reason is not None:
            body["reason"] = reason
        return person.call("POST", f"/api/v1/sessions/{sid}/transitions", body)

    # ---- F01 · hybrid agenda ------------------------------------------------------
    r.begin("F01", "Hybrid agenda ordering, auditability and asynchronous contribution accessibility")
    r.note("F1 plans the next C1 session from the circle's cadence (weekly Wednesday 10:00, Asia/Kolkata).")
    s, planned, _ = f1.call("POST", "/api/v1/sessions", {"circle_id": c1, "mode": "hybrid"})
    r.expect("session planned from cadence: Wednesday 10:00 IST (UTC+05:30), cadence version 1",
             s == 201 and planned["local_start"].endswith("T10:00") and planned["zone_abbreviation"] == "IST"
             and planned["utc_offset"] == "+05:30" and planned["cadence_version"] == 1
             and datetime.date.fromisoformat(planned["local_start"][:10]).weekday() == 2 and consistent(planned))
    sid = planned["id"]
    view = agenda(f1, sid)[1]
    offered = [c["summary"] for c in view["candidates"]]
    r.expect("facilitator is offered both shared C1 updates (L1 general, L4 BuildOne)",
             any("Summary first" in o for o in offered) and any("BuildOne release checklist" in o for o in offered))
    r.expect("private reflections and drafts are never offered", clean(view["candidates"], "Private reflection", "Draft:"))
    s1_ = f1.call("POST", f"/api/v1/sessions/{sid}/agenda", {"source_checkin_id": l4_ops1["id"], "early": True})[0]
    s2_ = f1.call("POST", f"/api/v1/sessions/{sid}/agenda", {"source_checkin_id": l1_general["id"]})[0]
    s3_ = f1.call("POST", f"/api/v1/sessions/{sid}/agenda",
                  {"topic": "How do we share test data across products?", "timebox_minutes": 10})[0]
    r.expect("async early discovery, async update and live topic added to one agenda (201 x3)",
             (s1_, s2_, s3_) == (201, 201, 201))
    r.expect("adding the same update twice is refused (409 ALREADY_ON_AGENDA)",
             f1.call("POST", f"/api/v1/sessions/{sid}/agenda", {"source_checkin_id": l1_general["id"]})[1]["error"]["code"]
             == "ALREADY_ON_AGENDA")
    view = agenda(f1, sid)[1]
    a_item, b_item = item(view, "BuildOne release checklist"), item(view, "Summary first")
    c_item = item(view, "share test data")
    r.expect("origins recorded: async, async, live; early flag on the BuildOne discovery",
             (a_item["origin"], b_item["origin"], c_item["origin"]) == ("async", "async", "live") and a_item["early"])
    order = [c_item["id"], a_item["id"], b_item["id"]]
    s, _, _ = f1.call("PUT", f"/api/v1/sessions/{sid}/agenda-order",
                      {"expected_version": view["session"]["version"], "item_ids": order})
    view = agenda(f1, sid)[1]
    r.expect("F1 reorders: live topic first; numbers follow the order 1..3",
             s == 200 and [i["id"] for i in view["items"]] == order and [i["number"] for i in view["items"]] == [1, 2, 3])
    stale = view["session"]["version"] - 1
    s, body, _ = f2.call("PUT", f"/api/v1/sessions/{sid}/agenda-order",
                         {"expected_version": stale, "item_ids": [b_item["id"], c_item["id"]]})
    r.expect("second facilitator with a stale version: 409 VERSION_CONFLICT (no lost update)",
             s == 409 and body["error"]["code"] == "VERSION_CONFLICT")
    f2_view = agenda(f2, sid)[1]
    r.expect("F2 (facilitator without the BuildOne grant) sees 2 items numbered 1..2, nothing of BuildOne",
             [i["number"] for i in f2_view["items"]] == [1, 2] and clean(f2_view["items"], "BuildOne", "build-one", "OPS-1"))
    s, _, _ = f2.call("PUT", f"/api/v1/sessions/{sid}/agenda-order",
                      {"expected_version": f2_view["session"]["version"], "item_ids": [b_item["id"], c_item["id"]]})
    view = agenda(f1, sid)[1]
    r.expect("F2 reorders only what F2 sees; the hidden BuildOne item keeps its slot (2nd)",
             s == 200 and [i["id"] for i in view["items"]] == [b_item["id"], a_item["id"], c_item["id"]])
    r.expect("F2 cannot order a set different from the visible one (422 item_ids)",
             f2.call("PUT", f"/api/v1/sessions/{sid}/agenda-order",
                     {"expected_version": view["session"]["version"], "item_ids": [b_item["id"]]})[0] == 422)
    m1_view = agenda(m1, sid)[1]
    r.expect("M1 (mentor, no BuildOne grant): read-only view of 2 items, no BuildOne, no facilitator lists",
             len(m1_view["items"]) == 2 and clean(m1_view, "BuildOne", "build-one", "OPS-1")
             and "candidates" not in m1_view and "owners" not in m1_view)
    r.note("L4 edits the BuildOne update after it was added: the agenda keeps the pinned version.")
    s, _, _ = l4.call("POST", f"/api/v1/check-ins/{l4_ops1['id']}/revisions",
                      {"expected_revision": l4_ops1["current"]["revision"], "summary": l4_ops1["current"]["summary"],
                       "detail": "Later note: the same checklist now also runs on release branches.",
                       "intent": "achievement", "visibility": "circle"})
    pinned = item(agenda(l1, sid)[1], "BuildOne release checklist")
    r.expect("L1 (member with BuildOne view) reads the pinned version; newer version is flagged, not swapped in",
             s == 201 and "tag step ran before the build" in pinned["source"]["pinned"]["detail"]
             and pinned["source"]["newer_version_available"] is True and "revision" not in pinned["source"]["pinned"])
    audit = a1.call("GET", "/api/v1/audit?limit=200", quiet=True)[1]["items"]
    agenda_events = [e for e in audit if e["action"].startswith("agenda.") and e["result"] == "success"]
    adds = [e for e in agenda_events if e["action"] == "agenda.add"]
    reorders = [e for e in agenda_events if e["action"] == "agenda.reorder"]
    r.expect("audit: 3 agenda.add and 2 agenda.reorder successes, actor recorded",
             len(adds) == 3 and len(reorders) == 2 and all(e["actor"] for e in agenda_events))
    r.expect("audit details never contain topic, summary or project text",
             clean([e["details"] for e in agenda_events], "share test data", "Summary first", "BuildOne"))
    r.save()

    # ---- H01 · equal review, no scoring ------------------------------------------------
    r.begin("H01", "Equal review opportunity for eligible live and asynchronous contributions, without scoring")
    view = agenda(f1, sid)[1]
    a_item, c_item = item(view, "BuildOne release checklist"), item(view, "share test data")
    r.expect("async and live items carry the same fields (async adds only its pinned source)",
             set(a_item) - {"source"} == set(c_item))
    s, _, _ = f1.call("PATCH", f"/api/v1/sessions/{sid}/agenda/{c_item['id']}",
                      {"expected_version": c_item["version"], "early": True})
    view = agenda(f1, sid)[1]
    r.expect("a live topic can be marked as an early discovery exactly like an async one",
             s == 200 and item(view, "share test data")["early"] is True)
    r.expect("every eligible shared update reached the agenda; none left unoffered (eligibility by access, not author)",
             len(view["candidates"]) == 0 and len([i for i in view["items"] if i["origin"] == "async"]) == 2)
    bodies = [view, agenda(l1, sid, quiet=True)[1], f1.call("GET", f"/api/v1/sessions?circle_id={c1}", quiet=True)[1]]
    r.expect("no scoring, ranking or attendance fields in session or agenda responses",
             not (set(keys_in(bodies)) & SCORING_KEYS) and "attendance" not in set(keys_in(bodies)))
    r.save()

    # ---- I01 · snapshot, addendum, carry-forward ------------------------------------------
    r.begin("I01", "Stable published snapshot, separate addendum and non-duplicating carry-forward")
    r.expect("F1 starts the session", transition(f1, sid, "open")[0] == 200)
    view = agenda(f1, sid)[1]
    owners = {o["display_name"]: o["principal_id"] for o in view["owners"]}
    a_item = item(view, "BuildOne release checklist")
    f1.call("PATCH", f"/api/v1/sessions/{sid}/agenda/{a_item['id']}",
            {"expected_version": a_item["version"], "status": "discussing"})
    a_item = item(agenda(f1, sid, quiet=True)[1], "BuildOne release checklist")
    s, _, _ = f1.call("POST", f"/api/v1/sessions/{sid}/follow-ups",
                      {"owner_principal_id": owners["L3 Learner"], "title": "Try the release checklist on BuildOne branch builds",
                       "due_on": None, "agenda_item_id": a_item["id"], "item_expected_version": a_item["version"],
                       "decision": "Move the tag step after the build; reuse the checklist elsewhere."})
    view = agenda(f1, sid)[1]
    a_item = item(view, "BuildOne release checklist")
    r.expect("outcome note and follow-up saved together; item marked discussed",
             s == 201 and a_item["status"] == "discussed" and a_item["decision"].startswith("Move the tag step")
             and len(view["followups"]) == 1)
    fu1 = view["followups"][0]
    s, _, _ = f1.call("POST", f"/api/v1/sessions/{sid}/follow-ups",
                      {"owner_principal_id": owners["L1 Learner"], "title": "Write up the shared test-data idea"})
    c_item = item(agenda(f1, sid, quiet=True)[1], "share test data")
    f1.call("PATCH", f"/api/v1/sessions/{sid}/agenda/{c_item['id']}",
            {"expected_version": c_item["version"], "status": "parked"})
    view = agenda(f1, sid)[1]
    fu2 = next(f for f in view["followups"] if f["title"].startswith("Write up"))
    r.expect("second follow-up (not tied to an item) added; live topic parked",
             s == 201 and len(view["followups"]) == 2 and item(view, "share test data")["status"] == "parked")
    r.expect("publishing before a recap is refused (409 after closing: RECAP_REQUIRED)",
             transition(f1, sid, "close")[0] == 200 and transition(f1, sid, "publish")[1]["error"]["code"] == "RECAP_REQUIRED")
    recap_v1 = ("We automated a release checklist and agreed who tries it next. "
                "Sharing test data across products is parked for a later session.")
    s, _, _ = f1.call("POST", f"/api/v1/sessions/{sid}/recaps",
                      {"content": recap_v1, "visibility": "circle", "milestone_item_ids": [a_item["id"]]})
    preview = brief(f1, sid)[1]
    r.expect("recap v1 saved; facilitator preview before publishing", s == 201 and preview["status"] == "preview")
    r.expect("members cannot read the brief before publishing (409 BRIEF_NOT_PUBLISHED)",
             brief(l1, sid)[1]["error"]["code"] == "BRIEF_NOT_PUBLISHED")
    r.expect("F1 publishes", transition(f1, sid, "publish")[0] == 200)
    published = brief(l1, sid)[1]
    r.expect("published brief: recap v1, 1 milestone, 3 items, 2 follow-ups, attendance not recorded",
             published["status"] == "published" and published["recap"]["content"] == recap_v1
             and len(published["milestones"]) == 1 and len(published["items"]) == 3 and len(published["followups"]) == 2
             and published["attendance"] == "not recorded")
    a_item = item(agenda(f1, sid, quiet=True)[1], "BuildOne release checklist")
    s, body, _ = f1.call("PATCH", f"/api/v1/sessions/{sid}/agenda/{a_item['id']}",
                         {"expected_version": a_item["version"], "decision": "Changed after publishing"})
    r.expect("after publishing, item notes are locked (409 SESSION_LOCKED); the snapshot cannot drift",
             s == 409 and body["error"]["code"] == "SESSION_LOCKED")
    r.expect("a correction needs a reason (422)",
             f1.call("POST", f"/api/v1/sessions/{sid}/recaps",
                     {"content": "x", "supersedes_id": published["recap"]["id"]})[0] == 422)
    recap_v2 = recap_v1.replace("agreed who tries it next", "agreed that L3 tries it on branch builds")
    s, _, _ = f1.call("POST", f"/api/v1/sessions/{sid}/recaps",
                      {"content": recap_v2, "visibility": "circle", "milestone_item_ids": [a_item["id"]],
                       "supersedes_id": published["recap"]["id"], "correction_reason": "Named the follow-up owner."})
    s2, body, _ = f1.call("POST", f"/api/v1/sessions/{sid}/recaps",
                          {"content": "parallel", "supersedes_id": published["recap"]["id"],
                           "correction_reason": "Second facilitator, same base"})
    corrected = brief(l1, sid)[1]
    r.expect("correction v2 published; original v1 kept unchanged and readable with the reason",
             s == 201 and corrected["recap"]["content_version"] == 2 and corrected["recap"]["content"] == recap_v2
             and corrected["original_recap"]["content"] == recap_v1
             and corrected["recap"]["correction_reason"] == "Named the follow-up owner.")
    r.expect("a correction based on an old version is refused (409 RECAP_CONFLICT), history stays linear",
             s2 == 409 and body["error"]["code"] == "RECAP_CONFLICT" and len(corrected["revisions"]) == 2)
    s, _, _ = l1.call("POST", f"/api/v1/sessions/{sid}/addenda",
                      {"content": "Later I found the same loader trick also works for seed data.",
                       "source_checkin_id": l1_general["id"]})
    after = brief(l1, sid)[1]
    add = after["addenda"][0] if after["addenda"] else {}
    r.expect("L1's addendum is listed separately, with author, recap version 2 and the attached update",
             s == 201 and add.get("author", {}).get("is_you") and add.get("recap_version_at_time") == 2
             and add.get("attached_update", {}).get("checkin_id") == l1_general["id"])
    r.expect("the recap and its snapshot are unchanged by the addendum",
             after["recap"] == corrected["recap"] and after["items"] == corrected["items"])
    r.note("Next session: carry the open follow-up forward exactly once.")
    s, nxt, _ = f1.call("POST", "/api/v1/sessions", {"circle_id": c1, "mode": "hybrid"})
    sid2 = nxt["id"]
    carry = agenda(f1, sid2)[1]["carry_candidates"]
    r.expect("next session planned one week later; both open follow-ups offered to carry",
             s == 201 and utc(nxt["starts_at"]) - utc(planned["starts_at"]) == datetime.timedelta(days=7)
             and {f["id"] for f in carry} == {fu1["id"], fu2["id"]})
    s1_ = f1.call("POST", f"/api/v1/sessions/{sid2}/agenda", {"carried_followup_id": fu2["id"]})[0]
    s2_, body, _ = f1.call("POST", f"/api/v1/sessions/{sid2}/agenda", {"carried_followup_id": fu2["id"]})
    view2 = agenda(f1, sid2)[1]
    r.expect("carried once (201); the second carry is refused (409 ALREADY_ON_AGENDA)",
             s1_ == 201 and s2_ == 409 and body["error"]["code"] == "ALREADY_ON_AGENDA"
             and [i["origin"] for i in view2["items"]] == ["carried"])
    r.expect("no duplicate commitment: still 2 follow-ups in the first session, none created in the second",
             len(agenda(f1, sid, quiet=True)[1]["followups"]) == 2 and view2["followups"] == []
             and fu2["id"] not in {f["id"] for f in view2["carry_candidates"]})
    r.save()

    # ---- U01 · catch-up (API side) ----------------------------------------------------------
    r.begin("U01", "Meaningful catch-up for an engineer who missed or left the session (API side)")
    r.note("L3 did not join the call. Nothing records that; L3 simply opens the brief.")
    listing = l3.call("GET", f"/api/v1/sessions?circle_id={c1}")[1]
    r.expect("L3 sees both sessions in the list; the first shows its recap is published",
             len(listing["items"]) == 2 and any(x["id"] == sid and x["state"] == "published" for x in listing["items"]))
    b = brief(l3, sid)[1]
    r.expect("brief gives the corrected recap, the milestone and outcomes of discussed items",
             b["recap"]["content"] == recap_v2 and len(b["milestones"]) == 1
             and any(i["decision"] for i in b["items"] if i["status"] == "discussed"))
    r.expect("L3's own open commitment is surfaced (my_open_followups)",
             [f["id"] for f in b["my_open_followups"]] == [fu1["id"]])
    r.expect("brief states attendance is not recorded and holds no attendance or scoring fields",
             b["attendance"] == "not recorded" and not (set(keys_in(b)) & SCORING_KEYS))
    s, _, _ = l3.call("POST", f"/api/v1/sessions/{sid}/addenda",
                      {"content": "Could not join; I will try the checklist on branch builds this week."})
    r.expect("L3 adds to the brief afterwards (201)", s == 201)
    s, _, _ = l3.call("PATCH", f"/api/v1/sessions/{sid}/follow-ups/{fu1['id']}",
                      {"expected_version": fu1["version"], "state": "done"})
    b = brief(l3, sid)[1]
    row = next(f for f in b["followups"] if f["id"] == fu1["id"])
    r.expect("L3 marks the commitment done; brief shows done now and open at the recap",
             s == 200 and row["state"] == "done" and row["state_at_recap"] == "open" and b["my_open_followups"] == [])
    r.expect("other people's follow-ups cannot be changed by L3 (403)",
             l3.call("PATCH", f"/api/v1/sessions/{sid}/follow-ups/{fu2['id']}",
                     {"expected_version": fu2["version"], "state": "done"})[0] == 403)
    s, body, _ = f1.call("POST", f"/api/v1/sessions/{sid2}/agenda", {"carried_followup_id": fu1["id"]})
    r.expect("a done follow-up can no longer be carried forward (409 FOLLOWUP_NOT_OPEN)",
             s == 409 and body["error"]["code"] == "FOLLOWUP_NOT_OPEN")
    r.save()

    # ---- C01 · review correction A: historical recap visibility ----------------------------------
    r.begin("C01", "Review correction A: historical recaps keep their own visibility")
    r.note("Reproduction from the P03 completion review: a facilitators-only original recap, then a circle-visible")
    r.note("successor. Before the correction an ordinary participant received the original content and the reason.")
    s, s4, _ = f1.call("POST", "/api/v1/sessions", {"circle_id": c1, "mode": "hybrid"})
    sid4 = s4["id"]
    f1.call("POST", f"/api/v1/sessions/{sid4}/agenda", {"source_checkin_id": l4_ops1["id"]})
    f1.call("POST", f"/api/v1/sessions/{sid4}/agenda", {"topic": "Pairing across products"})
    view4 = agenda(f1, sid4)[1]
    restricted_item = item(view4, "BuildOne release checklist")
    owners4 = {o["display_name"]: o["principal_id"] for o in view4["owners"]}
    transition(f1, sid4, "open")
    s1_ = f1.call("POST", f"/api/v1/sessions/{sid4}/follow-ups",
                  {"owner_principal_id": owners4["L1 Learner"], "title": "Port the BuildOne checklist to branch builds",
                   "agenda_item_id": restricted_item["id"], "item_expected_version": restricted_item["version"],
                   "decision": "L1 ports the checklist."})[0]
    s2_ = f1.call("POST", f"/api/v1/sessions/{sid4}/follow-ups",
                  {"owner_principal_id": owners4["L1 Learner"], "title": "Pair with another product team"})[0]
    transition(f1, sid4, "close")
    secret = "FACILITATOR-ONLY: vendor escalation on the release tooling"
    reason = "RESTRICTED REASON: removed the vendor escalation"
    s3_ = f1.call("POST", f"/api/v1/sessions/{sid4}/recaps", {"content": secret, "visibility": "facilitators"})[0]
    s4_ = transition(f1, sid4, "publish")[0]
    v1 = brief(f1, sid4, quiet=True)[1]["recap"]["id"]
    s5_ = f1.call("POST", f"/api/v1/sessions/{sid4}/recaps",
                  {"content": "Circle recap: release checklist ported; pairing planned.", "visibility": "circle",
                   "supersedes_id": v1, "correction_reason": reason})[0]
    r.expect("setup: two follow-ups for L1, facilitators-only recap v1 published, circle-visible successor v2",
             (s1_, s2_, s3_, s4_, s5_) == (201, 201, 201, 200, 201))
    for person in (l1, m1, l3):
        b = brief(person, sid4)[1]
        r.expect(f"{person.name}: only the circle-visible recap, as version 1, with no original, no hidden reason",
                 b["recap"]["content"].startswith("Circle recap") and b["recap"]["content_version"] == 1
                 and b["recap"]["correction_reason"] is None and b["original_recap"] is None
                 and [x["content_version"] for x in b["revisions"]] == [1])
        r.expect(f"{person.name}: no restricted content, reason or metadata anywhere in the brief",
                 clean(b, "FACILITATOR-ONLY", "vendor escalation", "RESTRICTED REASON"))
    for person in (f1, f2):
        b = brief(person, sid4)[1]
        r.expect(f"{person.name} (facilitator) keeps the full history: v1 original, v2 with its reason",
                 b["original_recap"]["content"] == secret and b["recap"]["content_version"] == 2
                 and b["recap"]["correction_reason"] == reason and [x["content_version"] for x in b["revisions"]] == [1, 2])
    r.save()

    # ---- C02 · review correction B: personal commitments ------------------------------------------
    r.begin("C02", "Review correction B: personal open commitments follow current readership")
    r.note("Reproduction from the P03 completion review: L1 owns a commitment raised from a BuildOne item. Before")
    r.note("the correction it stayed visible to L1 (open commitments, follow-ups, agenda) after the grant was revoked.")
    restricted_title, open_title = "Port the BuildOne checklist to branch builds", "Pair with another product team"

    def l1_titles():
        b, a = brief(l1, sid4)[1], agenda(l1, sid4)[1]
        return ({f["title"] for f in b["my_open_followups"]}, {f["title"] for f in b["followups"]},
                {f["title"] for f in a["followups"]})

    before = l1_titles()
    r.expect("with the BuildOne grant, L1 sees the restricted commitment in all three places",
             all(restricted_title in t for t in before) and all(open_title in t for t in before))
    refs = a1.call("GET", "/api/v1/project-references", quiet=True)[1]["items"]
    ops1 = next(x for x in refs if x["external_key"] == "OPS-1")
    members = a1.call("GET", "/api/v1/admin/memberships?status=active", quiet=True)[1]["items"]
    l1_member = next(m["id"] for m in members if m["display_name"] == "L1 Learner")
    original_grants = [{"membership_id": g["membership_id"], "rights": g["rights"]} for g in ops1["grants"]]
    s = a1.call("PUT", f"/api/v1/project-references/{ops1['id']}/grants",
                {"version": ops1["version"], "grants": [g for g in original_grants if g["membership_id"] != l1_member]})[0]
    after = l1_titles()
    r.expect("admin revokes L1's BuildOne grant (200)", s == 200)
    r.expect("the restricted commitment is gone from open commitments, brief follow-ups and agenda follow-ups",
             all(restricted_title not in t for t in after))
    r.expect("the unrestricted commitment stays (legitimate access preserved)", all(open_title in t for t in after))
    r.expect("no BuildOne text anywhere in L1's brief or agenda",
             clean(brief(l1, sid4, quiet=True)[1], "BuildOne") and clean(agenda(l1, sid4, quiet=True)[1], "BuildOne"))
    hidden = next(f for f in agenda(f1, sid4, quiet=True)[1]["followups"] if f["title"] == restricted_title)
    s, body, _ = l1.call("PATCH", f"/api/v1/sessions/{sid4}/follow-ups/{hidden['id']}",
                         {"expected_version": hidden["version"], "state": "done"})
    r.expect("L1 cannot act on the hidden commitment (404, identical to missing, no text)",
             s == 404 and clean(body, "BuildOne", "Port the"))
    still = next(f for f in agenda(f1, sid4)[1]["followups"] if f["id"] == hidden["id"])
    r.expect("its state, owner and version are preserved (facilitator with access sees it unchanged)",
             (still["state"], still["version"], still["owner"]["display_name"]) == ("open", hidden["version"], "L1 Learner"))
    refs = a1.call("GET", "/api/v1/project-references", quiet=True)[1]["items"]
    ops1 = next(x for x in refs if x["external_key"] == "OPS-1")
    s = a1.call("PUT", f"/api/v1/project-references/{ops1['id']}/grants",
                {"version": ops1["version"], "grants": original_grants})[0]
    restored = l1_titles()
    r.expect("grant restored: the commitment is back for L1, unchanged",
             s == 200 and all(restricted_title in t for t in restored))
    audit = a1.call("GET", "/api/v1/audit?limit=200", quiet=True)[1]["items"]
    r.expect("follow-up audit history kept (two followup.create successes for this session)",
             len([e for e in audit if e["action"] == "followup.create" and e["result"] == "success"
                  and e.get("target_id") in {hidden["id"], next(f["id"] for f in agenda(f1, sid4, quiet=True)[1]["followups"]
                                                                 if f["title"] == open_title)}]) == 2)
    r.save()

    # ---- S01 · publication and recap access ----------------------------------------------------
    r.begin("S01", "Unauthorized publication and recap access denied or safely redacted")
    for person, expected in ((l1, 403), (m1, 403), (l2, 404), (a1, 404), (bl1, 404)):
        s = person.call("POST", f"/api/v1/sessions/{sid2}/transitions", {"action": "publish", "expected_version": 1})[0]
        r.expect(f"{person.name} cannot publish ({expected})", s == expected)
    r.expect("L1 cannot write a recap (403)",
             l1.call("POST", f"/api/v1/sessions/{sid2}/recaps", {"content": "Not mine to write"})[0] == 403)
    denied = [e for e in a1.call("GET", "/api/v1/audit?limit=200", quiet=True)[1]["items"]
              if e["result"] == "denied" and e["action"] in ("session.transition", "recap.create")]
    r.expect("refused publish/recap attempts by participants are audited as denied", len(denied) >= 3)
    for person in (a1, bl1, l2):
        s, body, _ = brief(person, sid)
        r.expect(f"{person.name} reads no brief (404, identical to missing)", s == 404 and clean(body, "release checklist"))
    b = brief(m1, sid)[1]
    r.expect("M1 (no BuildOne grant): item and milestone redacted, numbering 1..2, counts follow",
             [i["number"] for i in b["items"]] == [1, 2] and b["milestones"] == []
             and clean(b, "BuildOne", "build-one", "OPS-1", "tag step"))
    r.expect("M1 does not see the follow-up raised from the hidden item; its owner L3 (with access) does",
             fu1["id"] not in {f["id"] for f in b["followups"]}
             and fu1["id"] in {f["id"] for f in brief(l3, sid, quiet=True)[1]["followups"]})
    b = brief(f2, sid)[1]
    r.expect("F2 (facilitator without the grant) gets the same redaction", b["milestones"] == []
             and clean(b["items"], "BuildOne", "build-one"))
    r.note("Permission revocation: the admin removes L3's BuildOne grant.")
    refs = a1.call("GET", "/api/v1/project-references", quiet=True)[1]["items"]
    ops1 = next(x for x in refs if x["external_key"] == "OPS-1")
    members = a1.call("GET", "/api/v1/admin/memberships?status=active", quiet=True)[1]["items"]
    l3_member = next(m["id"] for m in members if m["display_name"] == "L3 Learner")
    keep = [{"membership_id": g["membership_id"], "rights": g["rights"]} for g in ops1["grants"]
            if g["membership_id"] != l3_member]
    s = a1.call("PUT", f"/api/v1/project-references/{ops1['id']}/grants",
                {"version": ops1["version"], "grants": keep})[0]
    b = brief(l3, sid)[1]
    r.expect("after revocation L3's brief drops the BuildOne item, milestone and follow-up text",
             s == 200 and b["milestones"] == [] and [i["number"] for i in b["items"]] == [1, 2]
             and clean(b["items"] + b["milestones"], "BuildOne", "build-one", "tag step"))
    r.note("Withdrawal: L4 withdraws the BuildOne update after publication.")
    current = l4.call("GET", "/api/v1/check-ins/mine", quiet=True)[1]["items"]
    rev = next(i for i in current if i["id"] == l4_ops1["id"])["current"]["revision"]
    s = l4.call("POST", f"/api/v1/check-ins/{l4_ops1['id']}/withdraw", {"expected_revision": rev})[0]
    b = brief(l1, sid)[1]
    r.expect("after withdrawal L1's brief drops the item and the milestone (published history kept in storage)",
             s == 200 and b["milestones"] == [] and len(b["items"]) == 2 and clean(b["items"], "BuildOne", "tag step")
             and b["recap"]["content"] == recap_v2)
    own = item(agenda(l4, sid)[1], "BuildOne release checklist")
    r.expect("the author still sees their own withdrawn item, marked withdrawn", own and own["source"]["withdrawn"])
    r.note("Facilitators-only recap on the second session.")
    transition(f1, sid2, "open")
    transition(f1, sid2, "close")
    s1_ = f1.call("POST", f"/api/v1/sessions/{sid2}/recaps",
                  {"content": "Facilitator notes only.", "visibility": "facilitators"})[0]
    s2_ = transition(f1, sid2, "publish")[0]
    r.expect("facilitators-only recap published", (s1_, s2_) == (201, 200))
    r.expect("members and mentors get 404 for it; F2 (facilitator) reads it",
             brief(l1, sid2)[0] == 404 and brief(m1, sid2)[0] == 404 and brief(f2, sid2)[0] == 200)
    r.expect("members cannot add to a brief they cannot read (404)",
             l1.call("POST", f"/api/v1/sessions/{sid2}/addenda", {"content": "hello"})[0] == 404)
    r.note("Replay authorization (GAP-014 correction applied to P03): F2 loses the facilitator role.")
    s, s3, _ = f1.call("POST", "/api/v1/sessions", {"circle_id": c1, "mode": "live"})
    sid3 = s3["id"]
    key = f"val-s01-replay-{r.run_id}"
    body = {"topic": "Replay probe topic", "timebox_minutes": 5}
    first = f2.call("POST", f"/api/v1/sessions/{sid3}/agenda", body, key=key)[0]
    detail = a1.call("GET", f"/api/v1/admin/memberships/"
                            f"{next(m['id'] for m in members if m['display_name'] == 'F2 Facilitator')}", quiet=True)[1]
    grant = next(g["id"] for g in detail["role_grants"] if g["role"] == "facilitator" and g["scope_id"] == c1)
    revoked = a1.call("PATCH", f"/api/v1/admin/memberships/{detail['id']}",
                      {"version": detail["version"], "revoke_role_grant_ids": [grant]})[0]
    s, again, h = f2.call("POST", f"/api/v1/sessions/{sid3}/agenda", body, key=key)
    r.expect("identical replay after role revocation: 404, not replayed, no agenda content",
             (first, revoked) == (201, 200) and s == 404 and not h.get("Idempotent-Replay")
             and clean(again, "Replay probe topic", "BuildOne"))
    r.save()

    # ---- F02 · time zones, daylight saving, cancellation --------------------------------------
    r.begin("F02", "Correct time-zone handling, daylight-saving behaviour and safe cancellation")
    today = datetime.date.today()
    year = today.year
    while last_sunday(year, 3) - datetime.timedelta(days=7) <= today + datetime.timedelta(days=1):
        year += 1
    spring, autumn = last_sunday(year, 3), last_sunday(year, 10)
    before = spring - datetime.timedelta(days=7)
    r.note(f"Europe/London: clocks go forward on {spring} (01:00 GMT -> 02:00 BST) and back on {autumn}.")

    def plan(local, mode="live"):
        return f1.call("POST", "/api/v1/sessions", {"circle_id": c3, "mode": mode, "local_start": local})

    s, gmt, _ = plan(f"{before}T10:00")
    r.expect(f"{before} 10:00 London = 10:00 UTC (GMT, +00:00)",
             s == 201 and utc(gmt["starts_at"]) == datetime.datetime(before.year, before.month, before.day, 10,
                                                                    tzinfo=datetime.timezone.utc)
             and gmt["zone_abbreviation"] == "GMT" and gmt["utc_offset"] == "+00:00")
    s, bst, _ = plan(f"{spring}T10:00")
    r.expect(f"{spring} 10:00 London = 09:00 UTC (BST, +01:00) across the change",
             s == 201 and utc(bst["starts_at"]) == datetime.datetime(spring.year, spring.month, spring.day, 9,
                                                                    tzinfo=datetime.timezone.utc)
             and bst["zone_abbreviation"] == "BST" and bst["utc_offset"] == "+01:00")
    s, body, _ = plan(f"{spring}T01:30")
    r.expect(f"{spring} 01:30 does not exist in London: refused (422), never silently moved",
             s == 422 and "local_start" in json.dumps(body))
    s, fold, _ = plan(f"{autumn}T01:30")
    r.expect(f"{autumn} 01:30 happens twice: the first (BST) is used, 00:30 UTC",
             s == 201 and utc(fold["starts_at"]) == datetime.datetime(autumn.year, autumn.month, autumn.day, 0, 30,
                                                                     tzinfo=datetime.timezone.utc)
             and fold["utc_offset"] == "+01:00")
    s, body, _ = plan(f"{spring}T10:00")
    r.expect("a second session at the same time is refused (409 SESSION_EXISTS, points to the existing one)",
             s == 409 and body["error"]["code"] == "SESSION_EXISTS" and body["error"].get("session_id") == bst["id"])
    r.expect("a time in the past is refused (422)",
             plan(f"{today - datetime.timedelta(days=1)}T10:00")[0] == 422)
    s, cad, _ = f1.call("POST", "/api/v1/sessions", {"circle_id": c3, "mode": "hybrid"})
    r.expect("cadence plan in London: Thursday 09:00 local, offset consistent with UTC, cadence version 1",
             s == 201 and cad["local_start"].endswith("T09:00") and consistent(cad) and cad["cadence_version"] == 1
             and datetime.date.fromisoformat(cad["local_start"][:10]).weekday() == 3)
    kolkata = agenda(f1, sid, quiet=True)[1]["session"]
    r.expect("Asia/Kolkata sessions stay at +05:30 IST (no daylight saving)",
             kolkata["utc_offset"] == "+05:30" and kolkata["zone_abbreviation"] == "IST" and consistent(kolkata))
    r.note("Cancellation keeps history and frees the slot.")
    r.expect("cancel without a reason is refused (422 reason)",
             f1.call("POST", f"/api/v1/sessions/{gmt['id']}/transitions",
                     {"action": "cancel", "expected_version": gmt["version"]})[0] == 422)
    s, cancelled, _ = f1.call("POST", f"/api/v1/sessions/{gmt['id']}/transitions",
                              {"action": "cancel", "expected_version": gmt["version"],
                               "reason": "Bank holiday for most of the circle"})
    r.expect("cancelled with its reason and time", s == 200 and cancelled["state"] == "cancelled"
             and cancelled["cancel_reason"] == "Bank holiday for most of the circle" and cancelled["cancelled_at"])
    r.expect("a cancelled session cannot be opened (409 INVALID_TRANSITION)",
             f1.call("POST", f"/api/v1/sessions/{gmt['id']}/transitions",
                     {"action": "open", "expected_version": cancelled["version"]})[1]["error"]["code"]
             == "INVALID_TRANSITION")
    s, again, _ = plan(f"{before}T10:00")
    listing = l4.call("GET", f"/api/v1/sessions?circle_id={c3}")[1]["items"]
    r.expect("the same time can be planned again; both sessions are listed, the cancelled one with its reason",
             s == 201 and again["id"] != gmt["id"]
             and any(x["id"] == gmt["id"] and x["cancel_reason"] for x in listing)
             and any(x["id"] == again["id"] and x["state"] == "planned" for x in listing))
    r.expect("a published session cannot be cancelled (409 INVALID_TRANSITION)",
             transition(f1, sid, "cancel", reason="too late")[1]["error"]["code"] == "INVALID_TRANSITION")
    cancel_audit = [e for e in a1.call("GET", "/api/v1/audit?limit=200", quiet=True)[1]["items"]
                    if e["action"] == "session.transition" and e["target_id"] == gmt["id"] and e["result"] == "success"]
    r.expect("cancellation audited (from planned to cancelled) without the reason text",
             len(cancel_audit) == 1 and cancel_audit[0]["details"].get("to") == "cancelled"
             and clean(cancel_audit, "Bank holiday"))
    r.note("GAP-005: versioned cadence update does not alter existing sessions.")
    s, updated, _ = f1.call("PATCH", f"/api/v1/circles/{c3}/cadence",
                            {"expected_cadence_version": 1, "frequency": "weekly", "weekday": 4, "local_time": "18:00"})
    listing = {x["id"]: x for x in f1.call("GET", f"/api/v1/sessions?circle_id={c3}", quiet=True)[1]["items"]}
    r.expect("cadence updated to version 2; existing sessions keep their time and cadence version 1",
             s == 200 and updated["cadence_version"] == 2 and listing[cad["id"]]["starts_at"] == cad["starts_at"]
             and all(x["cadence_version"] == 1 for x in listing.values()))
    s, newer, _ = f1.call("POST", "/api/v1/sessions", {"circle_id": c3, "mode": "hybrid"})
    r.expect("a new cadence session uses version 2: Friday 18:00 local",
             s == 201 and newer["cadence_version"] == 2 and newer["local_start"].endswith("T18:00")
             and datetime.date.fromisoformat(newer["local_start"][:10]).weekday() == 4 and consistent(newer))
    r.expect("a member cannot change the cadence (403); the admin may (scheduling policy only)",
             l4.call("PATCH", f"/api/v1/circles/{c3}/cadence",
                     {"expected_cadence_version": 2, "frequency": "weekly", "weekday": 1, "local_time": "08:00"})[0] == 403
             and a1.call("PATCH", f"/api/v1/circles/{c3}/cadence",
                         {"expected_cadence_version": 2, "frequency": "weekly", "weekday": 4, "local_time": "18:30"})[0] == 200
             and a1.call("GET", f"/api/v1/sessions/{newer['id']}/agenda")[0] == 404)
    r.save()

    # ---- summary -----------------------------------------------------------------
    failed = [x for x in r.results if x[2] == "FAIL"]
    summary = [f"P03 validation summary · run {r.run_id}",
               f"utc {datetime.datetime.now(datetime.timezone.utc).isoformat()}",
               f"commit {commit}", f"api {r.api}", "scenario S2-P03 / seed v1 (fresh load; includes S1 and S2)", ""]
    for check in CHECKS:
        rows = [x for x in r.results if x[0] == check]
        verdict = "PASS" if rows and all(x[2] == "PASS" for x in rows) else "FAIL"
        label = LABELS.get(check) or (check if check == "PRE" else f"P03-{check}" + (" (API side)" if check == "U01" else ""))
        summary.append(f"{label}: {verdict} ({sum(x[2] == 'PASS' for x in rows)}/{len(rows)})")
    summary.append("")
    summary.append(f"TOTAL: {len(r.results) - len(failed)}/{len(r.results)} assertions passed")
    (r.out / "p03-validation-summary.txt").write_text("\n".join(summary) + "\n", encoding="utf-8")
    print("\n" + "\n".join(summary))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
