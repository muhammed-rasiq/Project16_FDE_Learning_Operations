"""P01 API behaviour, organised by the runbook checks (F01, S01, S02, I01, U01 API side, H01).

World (S1 shape, unique keys per test run):
  Org Alpha: admin A1, learners L1 and L2, facilitators F1 and F2; circles C1 and C2;
             project refs OPS-1 "BuildOne" and OPS-2 "BuildTwo".
             L1 is in C1 and C2 and may view BuildOne only; L2 is in C2 and may view BuildTwo only.
  Org Beta:  admin B1, member BM; circle C1; project ref OPS-1 (same external key as Alpha's).
"""
import logging
import unittest
import uuid

from tests.support import Client, DataFactory

logging.getLogger("operations").setLevel(logging.WARNING)
NOT_FOUND = {"error": {"code": "NOT_FOUND"}}
FORBIDDEN = {"error": {"code": "FORBIDDEN"}}


class P01World(unittest.TestCase):
    def setUp(self):
        d = self.d = DataFactory()
        self.alpha, self.alpha_key = d.org("alpha")
        self.beta, self.beta_key = d.org("beta")
        self.p = {}
        for name, org in [("a1", self.alpha), ("l1", self.alpha), ("l2", self.alpha), ("f1", self.alpha),
                          ("f2", self.alpha), ("b1", self.beta), ("bm", self.beta)]:
            pid, subject = d.principal(name)
            self.p[name] = {"id": pid, "subject": subject, "membership": d.member(org, pid)}
        d.org_admin(self.alpha, self.p["a1"]["id"])
        d.org_admin(self.beta, self.p["b1"]["id"])
        self.c1 = d.circle(self.alpha, "c1")
        self.c2 = d.circle(self.alpha, "c2")
        self.beta_c1 = d.circle(self.beta, "c1")
        self.build_one = d.project(self.alpha, "OPS-1", "BuildOne")
        self.build_two = d.project(self.alpha, "OPS-2", "BuildTwo")
        self.beta_ops1 = d.project(self.beta, "OPS-1", "Beta secret build")
        d.join(self.alpha, self.c1, self.p["l1"]["id"])
        d.join(self.alpha, self.c2, self.p["l1"]["id"])
        d.join(self.alpha, self.c2, self.p["l2"]["id"])
        d.join(self.beta, self.beta_c1, self.p["bm"]["id"])
        d.project_grant(self.alpha, self.build_one, self.p["l1"]["id"])
        d.project_grant(self.alpha, self.build_two, self.p["l2"]["id"])

    def tearDown(self):
        self.d.cleanup()

    def as_(self, name):
        client = Client()
        org_key = self.beta_key if name in ("b1", "bm") else self.alpha_key
        status, _, _ = client.sign_in(self.p[name]["subject"], org_key)
        self.assertEqual(status, 200, f"sign-in {name}")
        return client

    def membership(self, admin, name):
        status, body, _ = admin.request("GET", f"/api/v1/admin/memberships/{self.p[name]['membership']}")
        self.assertEqual(status, 200)
        return body

    def keys(self, client):
        return {item["external_key"] + ":" + item["title"] for item in
                client.request("GET", "/api/v1/project-references")[1]["items"]}


class F01EnrollmentAndFacilitatorScope(P01World):
    def test_invite_two_learners_change_facilitator_scope_and_audit_matches(self):
        a1 = self.as_("a1")
        invited = []
        for name in ("n1", "n2"):
            status, body, _ = a1.request("POST", "/api/v1/admin/invitations",
                                         {"subject": f"{name}-{self.d.tag}", "display_name": name.upper()})
            self.assertEqual((status, body["status"]), (201, "invited"))
            invited.append(body)
        self.d.principals += [self.d.scalar("SELECT principal_id FROM membership WHERE id=:m", m=i["id"])
                              for i in invited]
        listed = a1.request("GET", "/api/v1/admin/invitations")[1]["items"]
        self.assertEqual({i["id"] for i in listed}, {i["id"] for i in invited})

        for member in invited:  # activate and enrol into C1
            status, body, _ = a1.request("PATCH", f"/api/v1/admin/memberships/{member['id']}",
                                         {"version": member["version"], "status": "active"})
            self.assertEqual((status, body["status"], body["version"]), (200, "active", 2))
            status, _, _ = a1.request("POST", f"/api/v1/circles/{self.c1}/members", {"membership_id": member["id"]})
            self.assertEqual(status, 201)

        f1 = self.membership(a1, "f1")
        status, f1, _ = a1.request("PATCH", f"/api/v1/admin/memberships/{f1['id']}", {
            "version": f1["version"], "add_role_grants": [{"role": "facilitator", "scope_id": str(self.c1)}]})
        self.assertEqual(status, 200)
        roster = a1.request("GET", f"/api/v1/circles/{self.c1}/members")[1]
        self.assertEqual([(l["role"], l["display_name"]) for l in roster["leads"]], [("facilitator", "F1")])
        self.assertTrue({"N1", "N2", "L1"} <= {m["display_name"] for m in roster["items"]})

        facilitator = self.as_("f1")
        caps = facilitator.request("GET", "/api/v1/session/capabilities")[1]
        self.assertEqual([(r["role"], r["scope_id"]) for r in caps["roles"]], [("facilitator", str(self.c1))])
        self.assertEqual(facilitator.request("GET", f"/api/v1/circles/{self.c1}/members")[0], 200)
        self.assertEqual(facilitator.request("GET", f"/api/v1/circles/{self.c2}/members")[0], 404)

        # Change the facilitator's effective scope from C1 to C2.
        grant_id = f1["role_grants"][0]["id"]
        status, f1, _ = a1.request("PATCH", f"/api/v1/admin/memberships/{f1['id']}", {
            "version": f1["version"], "revoke_role_grant_ids": [grant_id],
            "add_role_grants": [{"role": "facilitator", "scope_id": str(self.c2)}]})
        self.assertEqual(status, 200)
        self.assertEqual([g["scope_id"] for g in f1["role_grants"]], [str(self.c2)])
        self.assertEqual(facilitator.request("GET", f"/api/v1/circles/{self.c1}/members")[0], 404)
        self.assertEqual(facilitator.request("GET", f"/api/v1/circles/{self.c2}/members")[0], 200)

        actions = [e["action"] for e in a1.request("GET", "/api/v1/audit?limit=200")[1]["items"]
                   if e["result"] == "success"]
        for action, count in [("membership.invite", 2), ("membership.status", 2), ("circle.member_add", 2),
                              ("role_grant.grant", 2), ("role_grant.revoke", 1)]:
            self.assertEqual(actions.count(action), count, action)
        active = self.d.scalar("SELECT count(*) FROM role_grant WHERE org_id=:o AND principal_id=:p "
                               "AND valid_until IS NULL", o=self.alpha, p=self.p["f1"]["id"])
        self.assertEqual(active, 1)


class S01Isolation(P01World):
    def test_other_org_ids_behave_exactly_like_missing_ids(self):
        a1 = self.as_("a1")
        missing = str(uuid.uuid4())
        probes = [
            ("GET", "/api/v1/circles/{}/members", self.beta_c1, None),
            ("POST", "/api/v1/circles/{}/members", self.beta_c1, {"membership_id": str(self.p["l1"]["membership"])}),
            ("PUT", "/api/v1/project-references/{}/grants", self.beta_ops1, {"version": 1, "grants": []}),
            ("GET", "/api/v1/admin/memberships/{}", self.p["bm"]["membership"], None),
            ("PATCH", "/api/v1/admin/memberships/{}", self.p["bm"]["membership"], {"version": 1, "status": "suspended"}),
        ]
        for method, path, foreign, body in probes:
            foreign_answer = a1.request(method, path.format(foreign), body)[:2]
            missing_answer = a1.request(method, path.format(missing), body)[:2]
            self.assertEqual(foreign_answer, (404, NOT_FOUND), path)
            self.assertEqual(missing_answer, foreign_answer, path)
        self.assertEqual(a1.request("GET", "/api/v1/circles/not-a-uuid/members")[:2], (404, NOT_FOUND))

        titles = self.keys(a1)
        self.assertEqual(titles, {"OPS-1:BuildOne", "OPS-2:BuildTwo"})  # never Beta's OPS-1
        circles = a1.request("GET", "/api/v1/circles")[1]["items"]
        self.assertEqual({c["id"] for c in circles}, {str(self.c1), str(self.c2)})
        # Nothing changed in Beta.
        self.assertEqual(self.d.scalar("SELECT version FROM project_ref WHERE id=:r", r=self.beta_ops1), 1)
        self.assertEqual(self.d.scalar("SELECT status FROM membership WHERE id=:m", m=self.p["bm"]["membership"]),
                         "active")
        self.assertEqual(self.d.scalar("SELECT count(*) FROM circle_member WHERE circle_id=:c", c=self.beta_c1), 1)

    def test_learner_sees_only_granted_references_and_hidden_ones_do_not_leak(self):
        l1 = self.as_("l1")
        self.assertEqual(self.keys(l1), {"OPS-1:BuildOne"})
        item = l1.request("GET", "/api/v1/project-references")[1]["items"][0]
        self.assertNotIn("grants", item)          # no other people's grants
        self.assertNotIn("version", item)
        hidden = l1.request("PUT", f"/api/v1/project-references/{self.build_two}/grants", {"version": 1, "grants": []})
        missing = l1.request("PUT", f"/api/v1/project-references/{uuid.uuid4()}/grants", {"version": 1, "grants": []})
        self.assertEqual(hidden[:2], (404, NOT_FOUND))
        self.assertEqual(missing[:2], hidden[:2])
        visible_no_rights = l1.request("PUT", f"/api/v1/project-references/{self.build_one}/grants",
                                       {"version": 1, "grants": []})
        self.assertEqual(visible_no_rights[:2], (403, FORBIDDEN))
        self.assertEqual(self.d.scalar("SELECT version FROM project_ref WHERE id=:r", r=self.build_one), 1)

    def test_learner_cannot_use_admin_routes_and_attempt_is_audited(self):
        l1 = self.as_("l1")
        for method, path, body in [("GET", "/api/v1/admin/invitations", None),
                                   ("POST", "/api/v1/admin/invitations", {"subject": "x1", "display_name": "X"}),
                                   ("GET", "/api/v1/audit", None),
                                   ("POST", "/api/v1/circles", {"key": "c9", "name": "C9", "timezone": "UTC"})]:
            self.assertEqual(l1.request(method, path, body)[:2], (403, FORBIDDEN), path)
        denied = self.d.scalar("SELECT count(*) FROM audit_event WHERE org_id=:o AND actor_principal_id=:p "
                               "AND result='denied'", o=self.alpha, p=self.p["l1"]["id"])
        self.assertEqual(denied, 4)
        self.assertEqual(self.d.scalar("SELECT count(*) FROM circle WHERE org_id=:o", o=self.alpha), 2)

    def test_learner_circle_view_is_limited_to_own_circles(self):
        l2 = self.as_("l2")
        self.assertEqual({c["key"] for c in l2.request("GET", "/api/v1/circles")[1]["items"]}, {"c2"})
        self.assertEqual(l2.request("GET", f"/api/v1/circles/{self.c1}/members")[:2], (404, NOT_FOUND))
        roster = l2.request("GET", f"/api/v1/circles/{self.c2}/members")[1]
        self.assertNotIn("membership_id", roster["items"][0])  # only managers see internal ids


class S02RevocationInSession(P01World):
    def test_removed_project_grant_fails_next_request(self):
        l1, a1 = self.as_("l1"), self.as_("a1")
        self.assertEqual(self.keys(l1), {"OPS-1:BuildOne"})
        status, _, _ = a1.request("PUT", f"/api/v1/project-references/{self.build_one}/grants",
                                  {"version": 1, "grants": []})
        self.assertEqual(status, 200)
        self.assertEqual(self.keys(l1), set())  # same session, next request

    def test_revoked_project_owner_loses_write_on_next_request(self):
        a1 = self.as_("a1")
        l2 = self.membership(a1, "l2")
        _, l2, _ = a1.request("PATCH", f"/api/v1/admin/memberships/{l2['id']}", {
            "version": l2["version"], "add_role_grants": [{"role": "project_owner", "scope_id": str(self.build_two)}]})
        owner = self.as_("l2")
        status, ref, _ = owner.request("PUT", f"/api/v1/project-references/{self.build_two}/grants", {
            "version": 1, "grants": [{"membership_id": str(self.p["l2"]["membership"]), "rights": "contribute"}]})
        self.assertEqual((status, ref["version"]), (200, 2))
        a1.request("PATCH", f"/api/v1/admin/memberships/{l2['id']}", {
            "version": l2["version"], "revoke_role_grant_ids": [l2["role_grants"][0]["id"]]})
        status, _, _ = owner.request("PUT", f"/api/v1/project-references/{self.build_two}/grants",
                                     {"version": 2, "grants": []})
        self.assertEqual(status, 403)  # still sees BuildTwo through the view grant, no longer manages it

    def test_suspended_member_session_stops(self):
        l1, a1 = self.as_("l1"), self.as_("a1")
        m = self.membership(a1, "l1")
        a1.request("PATCH", f"/api/v1/admin/memberships/{m['id']}", {"version": m["version"], "status": "suspended"})
        self.assertEqual(l1.request("GET", "/api/v1/project-references")[0], 401)


class I01IdempotencyAndOwnership(P01World):
    def test_identical_retry_replays_and_changed_retry_is_rejected(self):
        a1 = self.as_("a1")
        body = {"subject": f"dup-{self.d.tag}", "display_name": "Dup"}
        first = a1.request("POST", "/api/v1/admin/invitations", body, key="invite-dup-0001")
        self.d.principals.append(self.d.scalar("SELECT id FROM principal WHERE subject=:s", s=body["subject"]))
        again = a1.request("POST", "/api/v1/admin/invitations", body, key="invite-dup-0001")
        self.assertEqual((first[0], again[0]), (201, 201))
        self.assertEqual(first[1], again[1])
        self.assertEqual(again[2]["Idempotent-Replay"], "true")
        self.assertEqual(self.d.scalar("SELECT count(*) FROM membership m JOIN principal p ON p.id=m.principal_id "
                                       "WHERE p.subject=:s", s=body["subject"]), 1)
        changed = a1.request("POST", "/api/v1/admin/invitations", body | {"display_name": "Other"}, key="invite-dup-0001")
        self.assertEqual(changed[:2], (409, {"error": {"code": "IDEMPOTENCY_KEY_REUSED"}}))
        missing_key = a1.request("POST", "/api/v1/admin/invitations", body, key=False)
        self.assertEqual(missing_key[:2], (400, {"error": {"code": "IDEMPOTENCY_KEY_REQUIRED"}}))

    def test_grant_retry_changes_version_once(self):
        a1 = self.as_("a1")
        body = {"version": 1, "grants": [{"membership_id": str(self.p["l2"]["membership"]), "rights": "view"}]}
        path = f"/api/v1/project-references/{self.build_one}/grants"
        first = a1.request("PUT", path, body, key="grant-retry-0001")
        second = a1.request("PUT", path, body, key="grant-retry-0001")
        self.assertEqual((first[0], second[0], second[1]["version"]), (200, 200, 2))
        self.assertEqual(self.d.scalar("SELECT version FROM project_ref WHERE id=:r", r=self.build_one), 2)
        stale = a1.request("PUT", path, body)  # new key, old version
        self.assertEqual(stale[:2], (409, {"error": {"code": "VERSION_CONFLICT", "current_version": 2}}))

    def test_wrong_org_references_are_rejected_without_change(self):
        a1 = self.as_("a1")
        beta_member = str(self.p["bm"]["membership"])
        self.assertEqual(a1.request("PUT", f"/api/v1/project-references/{self.build_one}/grants",
                                    {"version": 1, "grants": [{"membership_id": beta_member}]})[:2], (404, NOT_FOUND))
        self.assertEqual(a1.request("POST", f"/api/v1/circles/{self.c1}/members",
                                    {"membership_id": beta_member})[:2], (404, NOT_FOUND))
        l1 = self.membership(a1, "l1")
        for scope_id in (self.beta_c1, self.beta, self.beta_ops1):
            role = {self.beta_c1: "facilitator", self.beta: "org_admin", self.beta_ops1: "project_owner"}[scope_id]
            answer = a1.request("PATCH", f"/api/v1/admin/memberships/{l1['id']}", {
                "version": l1["version"], "add_role_grants": [{"role": role, "scope_id": str(scope_id)}]})
            self.assertEqual(answer[:2], (404, NOT_FOUND), role)
        self.assertEqual(self.d.scalar("SELECT count(*) FROM role_grant WHERE principal_id=:p", p=self.p["l1"]["id"]), 0)
        self.assertEqual(self.d.scalar("SELECT version FROM project_ref WHERE id=:r", r=self.build_one), 1)

    def test_stale_membership_version_and_last_admin_are_refused(self):
        a1 = self.as_("a1")
        m = self.membership(a1, "l1")
        a1.request("PATCH", f"/api/v1/admin/memberships/{m['id']}", {"version": m["version"], "status": "suspended"})
        stale = a1.request("PATCH", f"/api/v1/admin/memberships/{m['id']}", {"version": m["version"], "status": "active"})
        self.assertEqual(stale[:2], (409, {"error": {"code": "VERSION_CONFLICT", "current_version": 2}}))
        me = self.membership(a1, "a1")
        last = a1.request("PATCH", f"/api/v1/admin/memberships/{me['id']}", {
            "version": me["version"], "revoke_role_grant_ids": [me["role_grants"][0]["id"]]})
        self.assertEqual(last[:2], (409, {"error": {"code": "LAST_ADMIN"}}))

    def test_invalid_input_is_rejected_without_echo(self):
        a1 = self.as_("a1")
        status, body, _ = a1.request("POST", "/api/v1/circles",
                                     {"key": "c9", "name": "C9", "timezone": "Mars/Base", "secret": "do-not-echo"})
        self.assertEqual(status, 422)
        self.assertNotIn("do-not-echo", str(body))
        status, body, _ = a1.request("POST", "/api/v1/circles", {"key": "c9", "name": "C9", "timezone": "Mars/Base"})
        self.assertEqual((status, body["error"]["fields"]), (422, ["timezone"]))


class H01RotationAndTransfer(P01World):
    def test_facilitator_handoff_keeps_history(self):
        a1 = self.as_("a1")
        self.d.circle_role(self.alpha, self.c1, self.p["f1"]["id"], "facilitator")
        f1, f2 = self.membership(a1, "f1"), self.membership(a1, "f2")
        a1.request("PATCH", f"/api/v1/admin/memberships/{f1['id']}",
                   {"version": f1["version"], "revoke_role_grant_ids": [f1["role_grants"][0]["id"]]})
        a1.request("PATCH", f"/api/v1/admin/memberships/{f2['id']}", {
            "version": f2["version"], "add_role_grants": [{"role": "facilitator", "scope_id": str(self.c1)}]})
        leads = a1.request("GET", f"/api/v1/circles/{self.c1}/members")[1]["leads"]
        self.assertEqual([l["display_name"] for l in leads], ["F2"])
        history = self.d.run("SELECT principal_id, valid_until IS NOT NULL AS ended FROM role_grant "
                             "WHERE circle_id=:c AND role='facilitator' ORDER BY valid_from", c=self.c1).all()
        self.assertEqual([(r.principal_id, r.ended) for r in history],
                         [(self.p["f1"]["id"], True), (self.p["f2"]["id"], False)])

    def test_transfer_moves_circle_access_but_no_project_or_coaching_access(self):
        a1 = self.as_("a1")
        before_projects = self.keys(self.as_("l2"))
        status, _, _ = a1.request("POST", f"/api/v1/circles/{self.c1}/members", {
            "membership_id": str(self.p["l2"]["membership"]), "transfer_from_circle_id": str(self.c2)})
        self.assertEqual(status, 201)
        l2 = self.as_("l2")
        self.assertEqual({c["key"] for c in l2.request("GET", "/api/v1/circles")[1]["items"]}, {"c1"})
        self.assertEqual(l2.request("GET", f"/api/v1/circles/{self.c2}/members")[0], 404)
        # C1's members hold BuildOne, but moving into C1 grants L2 nothing new.
        self.assertEqual(self.keys(l2), before_projects)
        self.assertEqual(before_projects, {"OPS-2:BuildTwo"})
        caps = l2.request("GET", "/api/v1/session/capabilities")[1]
        self.assertEqual(caps["roles"], [])
        self.assertEqual(caps["capabilities"], ["projects.view_authorized", "session.read"])
        transfer = [e for e in a1.request("GET", "/api/v1/audit")[1]["items"] if e["action"] == "circle.member_transfer"]
        self.assertEqual(len(transfer), 1)

    def test_member_in_two_circles_keeps_independent_project_grants(self):
        l1 = self.as_("l1")
        self.assertEqual({c["key"] for c in l1.request("GET", "/api/v1/circles")[1]["items"]}, {"c1", "c2"})
        self.assertEqual(self.keys(l1), {"OPS-1:BuildOne"})  # C2 contains L2 (BuildTwo) — nothing inherited


if __name__ == "__main__":
    unittest.main()
