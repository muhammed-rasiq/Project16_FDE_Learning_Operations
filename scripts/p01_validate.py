"""P01 validation runner: executes P01-F01, S01, I01, S02, H01 and the API side of U01 against a
running stack loaded with a FRESH S1 fixture, and writes readable transcripts as evidence.

    docker compose down -v && docker compose up --build -d
    docker compose exec -T api python -m app.fixtures --scenario S1 --seed-version v1
    python scripts/p01_validate.py --out handoff/evidence/p01

Standard library only. Session cookies and CSRF tokens are never written to the transcripts.
The run changes the S1 world (that is the test), so start from a fresh S1 load each time.
"""
import argparse
import datetime
import json
import subprocess
import sys
import urllib.error
import urllib.request
import uuid
from http.cookiejar import CookieJar
from pathlib import Path

from smoke import EXPECTED_REVISION  # same directory; one place to update per migration

SECRET_KEYS = {"csrf_token"}


class Run:
    def __init__(self, api, out):
        self.api, self.out = api.rstrip("/"), Path(out)
        self.out.mkdir(parents=True, exist_ok=True)
        self.run_id = uuid.uuid4().hex[:6]
        self.results, self.lines, self.check = [], [], None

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
        name = {"PRE": "p01-preconditions", "F01": "p01-f01-enrollment-facilitator-audit",
                "S01": "p01-s01-isolation", "I01": "p01-i01-idempotency-ownership",
                "S02": "p01-s02-revocation-in-session", "H01": "p01-h01-rotation-transfer",
                "U01": "p01-u01-api-role-journeys"}[self.check]
        (self.out / f"{name}.txt").write_text("\n".join(self.lines) + "\n", encoding="utf-8")


class Person:
    def __init__(self, run, name, subject, org):
        self.run, self.name = run, name
        self.jar = CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        status, body, _ = self.call("POST", "/api/v1/session/dev-sign-in", {"subject": subject, "org_key": org})
        if status != 200:
            raise SystemExit(f"Sign-in failed for {subject}@{org}: {status} {body}. Is the S1 fixture loaded?")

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
            shown = {k: ("<redacted>" if k in SECRET_KEYS else v) for k, v in parsed.items()} \
                if isinstance(parsed, dict) else parsed
            text = json.dumps(shown, default=str)
            self.run.lines.append(f"{self.name}: {method} {path}" + (f"  body={json.dumps(body)}" if body else "")
                                  + (f"  Idempotency-Key={key}" if key else ""))
            self.run.lines.append(f"   -> {status} {text[:700]}{' …' if len(text) > 700 else ''}"
                                  + ("  [Idempotent-Replay]" if headers.get("Idempotent-Replay") else ""))
        return status, parsed, headers


def refs(person):
    return {f"{r['external_key']}:{r['title']}" for r in person.call("GET", "/api/v1/project-references")[1]["items"]}


def main():
    sys.stdout.reconfigure(errors="replace")  # Windows consoles may lack some characters
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    parser.add_argument("--out", default="handoff/evidence/p01")
    args = parser.parse_args()
    r = Run(args.api, args.out)
    try:
        commit = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10).stdout.strip()
    except OSError:
        commit = "unknown"

    # ---- preconditions ---------------------------------------------------------
    r.begin("PRE", "Fresh S1 world and expected schema")
    a1 = Person(r, "A1", "a1", "alpha")
    ready = a1.call("GET", "/health/ready")
    # Later phases add migrations; P01 checks still run as a regression against the current head.
    r.expect(f"readiness at {EXPECTED_REVISION}",
             ready[0] == 200 and ready[1]["schema_revision"] == EXPECTED_REVISION)
    members = {m["subject"]: m for m in a1.call("GET", "/api/v1/admin/memberships")[1]["items"]}
    circles = {c["key"]: c["id"] for c in a1.call("GET", "/api/v1/circles")[1]["items"]}
    projects = {p["external_key"]: p for p in a1.call("GET", "/api/v1/project-references")[1]["items"]}
    l1 = Person(r, "L1", "l1", "alpha")
    l1_circles = {c["key"] for c in l1.call("GET", "/api/v1/session/capabilities")[1]["circles"]}
    fresh = r.expect("S1 is fresh (L1 only in c1, 7 Alpha members)", l1_circles == {"c1"} and len(members) == 7)
    r.save()
    if not fresh:
        print("\nThe S1 world has already been changed. Run on a fresh load:\n"
              "  docker compose down -v; docker compose up --build -d; "
              "docker compose exec -T api python -m app.fixtures --scenario S1 --seed-version v1")
        return 2
    b1 = Person(r, "B1", "b1", "beta")  # Beta admin, used only to learn Beta ids for the isolation probes
    beta_circle = b1.call("GET", "/api/v1/circles", quiet=True)[1]["items"][0]["id"]
    beta_ref = b1.call("GET", "/api/v1/project-references", quiet=True)[1]["items"][0]
    beta_member = next(m for m in b1.call("GET", "/api/v1/admin/memberships", quiet=True)[1]["items"]
                       if m["subject"] == "bl1")

    # ---- F01 -------------------------------------------------------------------
    r.begin("F01", "Invite two learners and change facilitator effective scope")
    invited = []
    for n in (1, 2):
        s, body, _ = a1.call("POST", "/api/v1/admin/invitations",
                             {"subject": f"v{n}-{r.run_id}", "display_name": f"V{n} Validation {r.run_id}"})
        r.expect(f"invitation {n} created as invited", s == 201 and body["status"] == "invited")
        invited.append(body)
    pending = {i["id"] for i in a1.call("GET", "/api/v1/admin/invitations")[1]["items"]}
    r.expect("both invitations listed", {i["id"] for i in invited} <= pending)
    for i, m in enumerate(invited):
        s, body, _ = a1.call("PATCH", f"/api/v1/admin/memberships/{m['id']}", {"version": m["version"], "status": "active"})
        invited[i] = body
        r.expect(f"invitation {i + 1} activated (version 2)", s == 200 and body["status"] == "active" and body["version"] == 2)
        s, _, _ = a1.call("POST", f"/api/v1/circles/{circles['c1']}/members", {"membership_id": m["id"]})
        r.expect(f"learner {i + 1} enrolled in c1", s == 201)
    f1m = a1.call("GET", f"/api/v1/admin/memberships/{members['f1']['id']}")[1]
    c1_grant = next(g["id"] for g in f1m["role_grants"] if g["role"] == "facilitator")
    r.note("Change F1's effective facilitator scope from c1 to c2 (one versioned command)")
    s, f1m, _ = a1.call("PATCH", f"/api/v1/admin/memberships/{f1m['id']}", {
        "version": f1m["version"], "revoke_role_grant_ids": [c1_grant],
        "add_role_grants": [{"role": "facilitator", "scope_id": circles["c2"]}]})
    c2_grant = next(g["id"] for g in f1m["role_grants"] if g["role"] == "facilitator")
    r.expect("F1 now holds exactly one facilitator grant, on c2",
             s == 200 and [(g["role"], g["scope_id"]) for g in f1m["role_grants"]] == [("facilitator", circles["c2"])])
    f1 = Person(r, "F1", "f1", "alpha")
    caps = f1.call("GET", "/api/v1/session/capabilities")[1]
    r.expect("F1 capabilities list facilitator on c2 only", [(x["role"], x["scope_id"]) for x in caps["roles"]]
             == [("facilitator", circles["c2"])])
    r.expect("F1 can open c2 roster", f1.call("GET", f"/api/v1/circles/{circles['c2']}/members")[0] == 200)
    r.expect("F1 can no longer open c1 roster", f1.call("GET", f"/api/v1/circles/{circles['c1']}/members")[0] == 404)
    roster = a1.call("GET", f"/api/v1/circles/{circles['c1']}/members")[1]
    r.expect("c1 roster includes both new learners", {i["display_name"] for i in invited}
             <= {m["display_name"] for m in roster["items"]})
    events = a1.call("GET", "/api/v1/audit?limit=200")[1]["items"]
    def audited(action, target=None):
        return [e for e in events if e["action"] == action and e["result"] == "success"
                and (target is None or e["target_id"] == target)]
    r.expect("audit: one invite per invitation", all(len(audited("membership.invite", m["id"])) == 1 for m in invited))
    r.expect("audit: status change per invitation", all(len(audited("membership.status", m["id"])) == 1 for m in invited))
    r.expect("audit: two circle enrolments", len(audited("circle.member_add")) == 2)
    r.expect("audit: c1 facilitator grant revoked", len(audited("role_grant.revoke", c1_grant)) == 1)
    r.expect("audit: c2 facilitator grant granted", len(audited("role_grant.grant", c2_grant)) == 1)
    r.save()

    # ---- S01 -------------------------------------------------------------------
    r.begin("S01", "Other-org and hidden project ids on list, detail and write")
    missing = str(uuid.uuid4())
    probes = [("GET", "/api/v1/circles/{}/members", beta_circle, None),
              ("POST", "/api/v1/circles/{}/members", beta_circle, {"membership_id": members["l1"]["id"]}),
              ("PUT", "/api/v1/project-references/{}/grants", beta_ref["id"], {"version": 1, "grants": []}),
              ("GET", "/api/v1/admin/memberships/{}", beta_member["id"], None),
              ("PATCH", "/api/v1/admin/memberships/{}", beta_member["id"], {"version": 1, "status": "suspended"})]
    for method, path, foreign, body in probes:
        r.note(f"Alpha admin uses a Beta id, then a random id, on {method} {path}")
        foreign_answer = a1.call(method, path.format(foreign), body)[:2]
        missing_answer = a1.call(method, path.format(missing), body)[:2]
        r.expect(f"{method} {path}: Beta id answered exactly like a missing id (404)",
                 foreign_answer == missing_answer == (404, {"error": {"code": "NOT_FOUND"}}))
    r.expect("Alpha registry lists only Alpha references", refs(a1) == {"OPS-1:BuildOne", "OPS-2:BuildTwo"})
    r.expect("Alpha circles list only Alpha circles", set(circles) == {"c1", "c2"})
    r.note("Learner L1: hidden BuildTwo vs missing id vs visible-without-rights")
    r.expect("L1 sees BuildOne only", refs(l1) == {"OPS-1:BuildOne"})
    hidden = l1.call("PUT", f"/api/v1/project-references/{projects['OPS-2']['id']}/grants", {"version": 1, "grants": []})[:2]
    absent = l1.call("PUT", f"/api/v1/project-references/{missing}/grants", {"version": 1, "grants": []})[:2]
    r.expect("hidden BuildTwo answered exactly like a missing id", hidden == absent == (404, {"error": {"code": "NOT_FOUND"}}))
    r.expect("visible BuildOne without manage rights is 403",
             l1.call("PUT", f"/api/v1/project-references/{projects['OPS-1']['id']}/grants",
                     {"version": 1, "grants": []})[:2] == (403, {"error": {"code": "FORBIDDEN"}}))
    r.expect("L1 cannot open c2 roster (not a member)", l1.call("GET", f"/api/v1/circles/{circles['c2']}/members")[0] == 404)
    after = b1.call("GET", "/api/v1/project-references")[1]["items"][0]
    r.expect("Beta reference unchanged (version and grants)", after["version"] == beta_ref["version"]
             and after["grants"] == beta_ref["grants"])
    bl1 = b1.call("GET", f"/api/v1/admin/memberships/{beta_member['id']}")[1]
    r.expect("Beta member unchanged", bl1["status"] == "active" and bl1["version"] == beta_member["version"])
    r.save()

    # ---- I01 -------------------------------------------------------------------
    r.begin("I01", "Retry identical commands; attempt wrong-organization references")
    body = {"subject": f"dup-{r.run_id}", "display_name": f"Dup {r.run_id}"}
    key = f"val-invite-{r.run_id}"
    first = a1.call("POST", "/api/v1/admin/invitations", body, key=key)
    again = a1.call("POST", "/api/v1/admin/invitations", body, key=key)
    r.expect("identical invitation retry replays the same result", first[0] == again[0] == 201 and first[1] == again[1]
             and again[2].get("Idempotent-Replay") == "true")
    count = sum(1 for m in a1.call("GET", "/api/v1/admin/memberships")[1]["items"] if m["subject"] == body["subject"])
    r.expect("only one membership exists for the retried invitation", count == 1)
    r.expect("same key with different content is refused (409)",
             a1.call("POST", "/api/v1/admin/invitations", body | {"display_name": "Changed"}, key=key)[:2]
             == (409, {"error": {"code": "IDEMPOTENCY_KEY_REUSED"}}))
    ref = a1.call("GET", "/api/v1/project-references", quiet=True)[1]["items"]
    build_two = next(p for p in ref if p["external_key"] == "OPS-2")
    grants = [{"membership_id": members["l2"]["id"], "rights": "contribute"},
              {"membership_id": members["l3"]["id"], "rights": "view"}]
    gkey = f"val-grants-{r.run_id}"
    g1 = a1.call("PUT", f"/api/v1/project-references/{build_two['id']}/grants",
                 {"version": build_two["version"], "grants": grants}, key=gkey)
    g2 = a1.call("PUT", f"/api/v1/project-references/{build_two['id']}/grants",
                 {"version": build_two["version"], "grants": grants}, key=gkey)
    r.expect("identical grant retry changes the version once", g1[0] == g2[0] == 200
             and g2[1]["version"] == build_two["version"] + 1)
    stale = a1.call("PUT", f"/api/v1/project-references/{build_two['id']}/grants",
                    {"version": build_two["version"], "grants": grants})[:2]
    r.expect("stale version refused with current version", stale ==
             (409, {"error": {"code": "VERSION_CONFLICT", "current_version": build_two["version"] + 1}}))
    r.note("Wrong-organization references (Beta member / Beta circle / Beta project) inside Alpha commands")
    r.expect("Alpha project grant to a Beta member rejected",
             a1.call("PUT", f"/api/v1/project-references/{build_two['id']}/grants",
                     {"version": build_two["version"] + 1, "grants": [{"membership_id": beta_member["id"]}]})[:2]
             == (404, {"error": {"code": "NOT_FOUND"}}))
    r.expect("Beta member cannot be enrolled in an Alpha circle",
             a1.call("POST", f"/api/v1/circles/{circles['c1']}/members", {"membership_id": beta_member["id"]})[0] == 404)
    l2m = a1.call("GET", f"/api/v1/admin/memberships/{members['l2']['id']}", quiet=True)[1]
    for role, scope_id in (("facilitator", beta_circle), ("project_owner", beta_ref["id"])):
        r.expect(f"{role} grant scoped to a Beta object rejected",
                 a1.call("PATCH", f"/api/v1/admin/memberships/{l2m['id']}", {
                     "version": l2m["version"], "add_role_grants": [{"role": role, "scope_id": scope_id}]})[0] == 404)
    l2m_after = a1.call("GET", f"/api/v1/admin/memberships/{l2m['id']}")[1]
    r.expect("L2 gained no role grants and kept its version", l2m_after["role_grants"] == []
             and l2m_after["version"] == l2m["version"])
    r.save()

    # ---- S02 -------------------------------------------------------------------
    r.begin("S02", "Remove a grant during an existing session")
    l3 = Person(r, "L3", "l3", "alpha")
    r.expect("L3 (existing session) sees BuildOne and BuildTwo", refs(l3) == {"OPS-1:BuildOne", "OPS-2:BuildTwo"})
    build_one = next(p for p in a1.call("GET", "/api/v1/project-references", quiet=True)[1]["items"]
                     if p["external_key"] == "OPS-1")
    keep = [{"membership_id": g["membership_id"], "rights": g["rights"]} for g in build_one["grants"]
            if g["membership_id"] != members["l3"]["id"]]
    s, _, _ = a1.call("PUT", f"/api/v1/project-references/{build_one['id']}/grants",
                      {"version": build_one["version"], "grants": keep})
    r.expect("admin removed L3's BuildOne grant", s == 200)
    r.expect("L3's very next request no longer lists BuildOne", refs(l3) == {"OPS-2:BuildTwo"})
    r.note("Revoke F1's facilitator grant while F1's session is open")
    f1m = a1.call("GET", f"/api/v1/admin/memberships/{members['f1']['id']}", quiet=True)[1]
    a1.call("PATCH", f"/api/v1/admin/memberships/{f1m['id']}",
            {"version": f1m["version"], "revoke_role_grant_ids": [c2_grant]})
    r.expect("F1's next request to the c2 roster is refused", f1.call("GET", f"/api/v1/circles/{circles['c2']}/members")[0] == 404)
    r.expect("F1's capabilities no longer show a facilitator role", f1.call("GET", "/api/v1/session/capabilities")[1]["roles"] == [])
    r.save()

    # ---- H01 -------------------------------------------------------------------
    r.begin("H01", "Rotate a facilitator, then transfer an engineer across circles")
    v1, v2 = invited
    s, v1m, _ = a1.call("PATCH", f"/api/v1/admin/memberships/{v1['id']}", {
        "version": v1["version"], "add_role_grants": [{"role": "facilitator", "scope_id": circles["c1"]}]})
    r.expect("V1 becomes c1 facilitator", s == 200)
    r.note("Handoff: V1 → V2 through versioned role grants")
    a1.call("PATCH", f"/api/v1/admin/memberships/{v1m['id']}",
            {"version": v1m["version"], "revoke_role_grant_ids": [v1m["role_grants"][0]["id"]]})
    a1.call("PATCH", f"/api/v1/admin/memberships/{v2['id']}",
            {"version": v2["version"], "add_role_grants": [{"role": "facilitator", "scope_id": circles["c1"]}]})
    leads = a1.call("GET", f"/api/v1/circles/{circles['c1']}/members")[1]["leads"]
    r.expect("c1 now led by V2 only", [l["display_name"] for l in leads] == [v2["display_name"]])
    trail = [e for e in a1.call("GET", "/api/v1/audit?limit=200")[1]["items"]
             if e["action"] in ("role_grant.grant", "role_grant.revoke") and e["details"].get("scope_id") == circles["c1"]]
    r.expect("handoff history kept in audit (grant V1, revoke V1, grant V2, plus earlier F1 revoke)", len(trail) >= 4)
    r.note("Transfer L1 from c1 to c2. c2's members hold BuildTwo; L1 must not inherit it.")
    before = refs(l1)
    s, _, _ = a1.call("POST", f"/api/v1/circles/{circles['c2']}/members",
                      {"membership_id": members["l1"]["id"], "transfer_from_circle_id": circles["c1"]})
    r.expect("transfer recorded", s == 201)
    caps = l1.call("GET", "/api/v1/session/capabilities")[1]
    r.expect("L1 is now in c2 only", {c["key"] for c in caps["circles"]} == {"c2"})
    r.expect("L1 can no longer open c1 roster", l1.call("GET", f"/api/v1/circles/{circles['c1']}/members")[0] == 404)
    r.expect("L1's projects unchanged (BuildOne only, no BuildTwo)", refs(l1) == before == {"OPS-1:BuildOne"})
    r.expect("L1 gained no roles or coaching capability", caps["roles"] == []
             and not [c for c in caps["capabilities"] if "coach" in c or c.endswith(".manage")])
    r.save()

    # ---- U01 (API side; screenshots are taken in the browser) ----------------------
    r.begin("U01", "Admin and learner role journeys (API side)")
    admin_caps = a1.call("GET", "/api/v1/session/capabilities")[1]["capabilities"]
    learner_caps = l1.call("GET", "/api/v1/session/capabilities")[1]["capabilities"]
    r.expect("admin capabilities include member, grant, circle, project and audit management",
             {"members.manage", "grants.manage", "circles.manage", "projects.manage", "audit.read"} <= set(admin_caps))
    r.expect("learner capabilities are view-only", learner_caps == ["projects.view_authorized", "session.read"])
    for method, path, body in (("GET", "/api/v1/admin/memberships", None), ("GET", "/api/v1/audit", None),
                               ("POST", "/api/v1/project-references", {"external_key": "X-1", "title": "X"})):
        r.expect(f"learner {method} {path} refused (403)", l1.call(method, path, body)[0] == 403)
    denied = [e for e in a1.call("GET", "/api/v1/audit?limit=200")[1]["items"] if e["result"] == "denied"]
    r.expect("refused learner attempts are audited", len(denied) >= 3)
    r.save()

    # ---- summary -----------------------------------------------------------------
    failed = [x for x in r.results if x[2] == "FAIL"]
    summary = [f"P01 validation summary · run {r.run_id}",
               f"utc {datetime.datetime.now(datetime.timezone.utc).isoformat()}",
               f"commit {commit}", f"api {r.api}", "scenario S1 / seed v1 (fresh load)", ""]
    for check in ("PRE", "F01", "S01", "I01", "S02", "H01", "U01"):
        rows = [x for x in r.results if x[0] == check]
        verdict = "PASS" if rows and all(x[2] == "PASS" for x in rows) else "FAIL"
        summary.append(f"{check if check == 'PRE' else 'P01-' + check}: {verdict} ({sum(x[2] == 'PASS' for x in rows)}/{len(rows)})")
    summary.append("")
    summary.append(f"TOTAL: {len(r.results) - len(failed)}/{len(r.results)} assertions passed")
    (r.out / "p01-validation-summary.txt").write_text("\n".join(summary) + "\n", encoding="utf-8")
    print("\n" + "\n".join(summary))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
