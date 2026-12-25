"""Synthetic scenario fixtures (local-synthetic mode only).

    python -m app.fixtures --scenario S1 --seed-version v1
    python -m app.fixtures --scenario S2 --seed-version v1     (loads S1 first)
    python -m app.fixtures --scenario S2-P03 --seed-version v1 (loads S2 first; P03 validation world)

S1 · dual scope (Set 02, 03_SYNTHETIC_SCENARIOS_AND_FIXTURES):
  Org Alpha and Org Beta both hold external project key OPS-1.
  Alpha has circles C1 and C2. L1 is in C1 and may view BuildOne (OPS-1) but not BuildTwo (OPS-2);
  L2 is in C2 with BuildTwo access. A1 administers Alpha and has no coaching rights.
  P01 additions: L3 is in both C1 and C2 with BuildOne only (member of two circles, different project
  grants); F1 facilitates C1, M1 mentors C2; I1 is an open invitation.

S2 · hybrid day, P02 part (check-ins only; sessions and briefs belong to P03), Asia/Kolkata, today's window:
  L4 is in C1 and C2 and may contribute to BuildOne and BuildTwo (multi-circle member, two projects).
  C1: L1 shares a general summary first; L4 shares a BuildOne achievement with a restricted link and
      expands it later (two revisions); L3 keeps a private reflection (never in the pulse).
  C2: L2 shares asynchronously about BuildTwo (confidential link); L4 shares a BuildTwo experience;
      L3 holds a draft; L2 withdrew a general update.
  Unequal grants mean each viewer's pulse differs, which P02-S01 and P02-H02 check.

S2-P03 · hybrid day, P03 part (loads S2 first; sessions themselves are created through the API by the
validation run, so the run exercises planning, agenda, recap and brief end to end):
  F1 may now view BuildOne (so the facilitator can add L4's BuildOne achievement to the agenda).
  F2 is a second facilitator of C1 with no project grants (CQ-P01-001: more than one facilitator; a
      facilitator with fewer grants sees fewer agenda items).
  M1 also mentors C1, with no project grants (a reader whose brief must be redacted).
  C3 "Circle London" uses Europe/London (daylight-saving checks, P03-F02); L1 and L4 are members and F1
      facilitates it. Its cadence is a neutral weekly sample, like the CQ-003 fallback.

The command only inserts what is missing (natural keys), so it is safe to run repeatedly and never
overwrites changes made through the API. Everyone signs in through the synthetic dev adapter.
"""
import argparse
import json
import sys
import uuid

from sqlalchemy import text

from app.db import engine, settings
from app.identity import DEV_ISSUER

ORGS = {"alpha": "Org Alpha", "beta": "Org Beta"}
PEOPLE = {  # subject: (display name, org, membership status)
    "a1": ("A1 Admin", "alpha", "active"),
    "f1": ("F1 Facilitator", "alpha", "active"),
    "m1": ("M1 Mentor", "alpha", "active"),
    "l1": ("L1 Learner", "alpha", "active"),
    "l2": ("L2 Learner", "alpha", "active"),
    "l3": ("L3 Learner", "alpha", "active"),
    "i1": ("I1 Invitee", "alpha", "invited"),
    "b1": ("B1 Admin", "beta", "active"),
    "bl1": ("BL1 Learner", "beta", "active"),
}
CIRCLES = [("alpha", "c1", "Circle One"), ("alpha", "c2", "Circle Two"), ("beta", "c1", "Beta Circle One")]
CADENCE = {"frequency": "weekly", "weekday": 2, "local_time": "10:00"}  # neutral sample (CQ-003 fallback)
PROJECTS = [("alpha", "OPS-1", "BuildOne", "restricted"), ("alpha", "OPS-2", "BuildTwo", "confidential"),
            ("beta", "OPS-1", "Beta Operations", "restricted")]
CIRCLE_MEMBERS = [("alpha", "c1", "l1"), ("alpha", "c2", "l2"), ("alpha", "c1", "l3"), ("alpha", "c2", "l3"),
                  ("beta", "c1", "bl1")]
PROJECT_GRANTS = [("alpha", "OPS-1", "l1", "view"), ("alpha", "OPS-2", "l2", "contribute"),
                  ("alpha", "OPS-1", "l3", "view"), ("beta", "OPS-1", "bl1", "view")]
ROLE_GRANTS = [("alpha", "org_admin", None, "a1"), ("beta", "org_admin", None, "b1"),
               ("alpha", "facilitator", "c1", "f1"), ("alpha", "mentor", "c2", "m1")]


def load_s1(connection) -> dict:
    created = {k: 0 for k in ("organization", "principal", "membership", "circle", "project_ref",
                              "circle_member", "project_grant", "role_grant")}

    def insert(kind, sql, **params):
        if connection.execute(text(sql), params).rowcount:
            created[kind] += 1

    for key, name in ORGS.items():
        insert("organization", "INSERT INTO organization(key,name) VALUES (:k,:n) ON CONFLICT (key) DO NOTHING",
               k=key, n=name)
    org = {k: connection.execute(text("SELECT id FROM organization WHERE key=:k"), {"k": k}).scalar_one()
           for k in ORGS}

    for subject, (name, _, _) in PEOPLE.items():
        insert("principal", "INSERT INTO principal(issuer,subject,display_name) VALUES (:i,:s,:n) "
                            "ON CONFLICT (issuer,subject) DO NOTHING", i=DEV_ISSUER, s=subject, n=name)
    person = {s: connection.execute(text("SELECT id FROM principal WHERE issuer=:i AND subject=:s"),
                                    {"i": DEV_ISSUER, "s": s}).scalar_one() for s in PEOPLE}
    for subject, (_, org_key, status) in PEOPLE.items():
        insert("membership", "INSERT INTO membership(org_id,principal_id,status) VALUES (:o,:p,:st) "
                             "ON CONFLICT (org_id,principal_id) DO NOTHING",
               o=org[org_key], p=person[subject], st=status)

    for org_key, key, name in CIRCLES:
        insert("circle", "INSERT INTO circle(org_id,key,name,timezone,cadence) "
                         "VALUES (:o,:k,:n,'Asia/Kolkata',CAST(:c AS jsonb)) ON CONFLICT (org_id,key) DO NOTHING",
               o=org[org_key], k=key, n=name, c=json.dumps(CADENCE))
    circle = {(o, k): connection.execute(text("SELECT id FROM circle WHERE org_id=:o AND key=:k"),
                                         {"o": org[o], "k": k}).scalar_one() for o, k, _ in CIRCLES}

    for org_key, ext, title, classification in PROJECTS:
        insert("project_ref", "INSERT INTO project_ref(org_id,source_kind,external_key,title,classification) "
                              "VALUES (:o,'synthetic',:k,:t,:c) ON CONFLICT (org_id,source_kind,external_key) DO NOTHING",
               o=org[org_key], k=ext, t=title, c=classification)
    project = {(o, k): connection.execute(text(
        "SELECT id FROM project_ref WHERE org_id=:o AND source_kind='synthetic' AND external_key=:k"),
        {"o": org[o], "k": k}).scalar_one() for o, k, _, _ in PROJECTS}

    # "Missing" below means: no row ever existed, so later API changes (leaving, revoking) are not undone.
    for org_key, ckey, subject in CIRCLE_MEMBERS:
        insert("circle_member", "INSERT INTO circle_member(org_id,circle_id,principal_id) SELECT :o,:c,:p "
                                "WHERE NOT EXISTS (SELECT 1 FROM circle_member WHERE circle_id=:c AND principal_id=:p)",
               o=org[org_key], c=circle[(org_key, ckey)], p=person[subject])
    for org_key, ext, subject, rights in PROJECT_GRANTS:
        insert("project_grant", "INSERT INTO project_grant(org_id,project_ref_id,principal_id,rights) "
                                "SELECT :o,:r,:p,:g WHERE NOT EXISTS (SELECT 1 FROM project_grant "
                                "WHERE project_ref_id=:r AND principal_id=:p)",
               o=org[org_key], r=project[(org_key, ext)], p=person[subject], g=rights)
    for org_key, role, ckey, subject in ROLE_GRANTS:
        scope_id = org[org_key] if ckey is None else circle[(org_key, ckey)]
        circle_id = None if ckey is None else scope_id
        insert("role_grant", "INSERT INTO role_grant(org_id,principal_id,role,scope_type,scope_id,circle_id) "
                             "SELECT :o,:p,:r,:t,:s,:c WHERE NOT EXISTS (SELECT 1 FROM role_grant "
                             "WHERE org_id=:o AND principal_id=:p AND role=:r AND scope_id=:s)",
               o=org[org_key], p=person[subject], r=role, t="organization" if ckey is None else "circle",
               s=scope_id, c=circle_id)

    for org_key in ORGS:
        connection.execute(text("""
            INSERT INTO audit_event(org_id, action, target_type, target_id, result, correlation_id, details)
            VALUES (:o, 'fixture.load', 'organization', :o, 'success', :cid, CAST(:d AS jsonb))
        """), {"o": org[org_key], "cid": uuid.uuid4(),
               "d": json.dumps({"scenario": "S1", "seed_version": "v1", "created": created})})
    return created


S2_PEOPLE = {"l4": "L4 Learner"}
S2_MEMBERS = [("c1", "l4"), ("c2", "l4")]
S2_GRANTS = [("OPS-1", "l4", "contribute"), ("OPS-2", "l4", "contribute")]
# (author, circle, project or None, status, revisions[(summary, detail, intent, visibility)], links)
S2_CHECKINS = [
    ("l1", "c1", None, "submitted",
     [("Summary first: the fixture loader now reuses one connection, setup time halved.", None, "learning",
       "circle")], []),
    ("l2", "c2", "OPS-2", "submitted",
     [("Async: BuildTwo integration test flakes on the second run; looking for a pairing partner.", None,
       "help", "circle")], ["https://git.example.test/alpha/build-two/issues/12"]),
    ("l4", "c1", "OPS-1", "corrected",
     [("Early achievement: BuildOne release checklist is automated.", None, "achievement", "circle"),
      ("Early achievement: BuildOne release checklist is automated.",
       "What failed first: the tag step ran before the build. Moving it after the build fixed it.",
       "achievement", "circle")], ["https://git.example.test/alpha/build-one/pull/7"]),
    ("l4", "c2", "OPS-2", "submitted",
     [("BuildTwo: the retry-policy experiment did not help; notes are in the pull request.", None,
       "experience", "circle")], ["https://git.example.test/alpha/build-two/pull/31"]),
    ("l3", "c1", None, "submitted",
     [("Private reflection: unsure about my approach to code review.", None, None, "private")], []),
    ("l3", "c2", None, "draft", [("Draft: an idea about shared test data.", None, "discussion", "circle")], []),
    ("l2", "c2", None, "withdrawn", [("Posted in the wrong circle.", None, None, "circle")], []),
]


def load_s2(connection) -> dict:
    created = load_s1(connection)
    created.update({"checkin": 0, "checkin_revision": 0, "scoped_evidence_ref": 0})
    alpha = connection.execute(text("SELECT id FROM organization WHERE key='alpha'")).scalar_one()

    def one(sql, **params):
        return connection.execute(text(sql), params).scalar_one()

    for subject, name in S2_PEOPLE.items():
        if connection.execute(text("INSERT INTO principal(issuer,subject,display_name) VALUES (:i,:s,:n) "
                                   "ON CONFLICT (issuer,subject) DO NOTHING"),
                              {"i": DEV_ISSUER, "s": subject, "n": name}).rowcount:
            created["principal"] += 1
    person = {s: one("SELECT id FROM principal WHERE issuer=:i AND subject=:s", i=DEV_ISSUER, s=s)
              for s in ("l1", "l2", "l3", "l4")}
    if connection.execute(text("INSERT INTO membership(org_id,principal_id,status) VALUES (:o,:p,'active') "
                               "ON CONFLICT (org_id,principal_id) DO NOTHING"),
                          {"o": alpha, "p": person["l4"]}).rowcount:
        created["membership"] += 1
    circle = {k: one("SELECT id FROM circle WHERE org_id=:o AND key=:k", o=alpha, k=k) for k in ("c1", "c2")}
    project = {k: one("SELECT id FROM project_ref WHERE org_id=:o AND source_kind='synthetic' AND external_key=:k",
                      o=alpha, k=k) for k in ("OPS-1", "OPS-2")}
    classification = {k: one("SELECT classification FROM project_ref WHERE id=:r", r=v) for k, v in project.items()}
    for ckey, subject in S2_MEMBERS:
        created["circle_member"] += connection.execute(text(
            "INSERT INTO circle_member(org_id,circle_id,principal_id) SELECT :o,:c,:p WHERE NOT EXISTS "
            "(SELECT 1 FROM circle_member WHERE circle_id=:c AND principal_id=:p)"),
            {"o": alpha, "c": circle[ckey], "p": person[subject]}).rowcount
    for ext, subject, rights in S2_GRANTS:
        created["project_grant"] += connection.execute(text(
            "INSERT INTO project_grant(org_id,project_ref_id,principal_id,rights) SELECT :o,:r,:p,:g "
            "WHERE NOT EXISTS (SELECT 1 FROM project_grant WHERE project_ref_id=:r AND principal_id=:p)"),
            {"o": alpha, "r": project[ext], "p": person[subject], "g": rights}).rowcount

    for subject, ckey, ext, status, revisions, links in S2_CHECKINS:
        params = {"o": alpha, "c": circle[ckey], "p": project.get(ext), "a": person[subject]}
        if connection.execute(text(  # natural key: one fixture update per author/circle/project, any day
                "SELECT 1 FROM checkin WHERE org_id=:o AND circle_id=:c AND author_principal_id=:a "
                "AND project_ref_id IS NOT DISTINCT FROM CAST(:p AS uuid)"), params).first():
            continue
        checkin_id = one("""
            INSERT INTO checkin(org_id, circle_id, project_ref_id, author_principal_id, window_key, status,
                                created_at, updated_at)
            SELECT :o, :c, :p, :a, (now() AT TIME ZONE c.timezone)::date, 'draft', clock_timestamp(),
                   clock_timestamp()
            FROM circle c WHERE c.id = :c RETURNING id""", **params)
        created["checkin"] += 1
        previous = None
        for number, (summary, detail, intent, visibility) in enumerate(revisions, start=1):
            previous = one("""
                INSERT INTO checkin_revision(org_id, checkin_id, previous_revision_id, revision_number, summary,
                                             detail, intent, visibility, created_at, submitted_at)
                VALUES (:o, :k, :prev, :n, :s, :d, :i, :v, clock_timestamp(),
                        CASE WHEN :shared THEN clock_timestamp() END) RETURNING id""",
                           o=alpha, k=checkin_id, prev=previous, n=number, s=summary, d=detail, i=intent,
                           v=visibility, shared=status != "draft")
            created["checkin_revision"] += 1
            for link in links:
                connection.execute(text(
                    "INSERT INTO scoped_evidence_ref(org_id, revision_id, opaque_reference, classification) "
                    "VALUES (:o, :r, :l, :cl)"), {"o": alpha, "r": previous, "l": link, "cl": classification[ext]})
                created["scoped_evidence_ref"] += 1
        connection.execute(text("""
            UPDATE checkin SET latest_revision_id = :r, status = :s, version = :n, updated_at = clock_timestamp(),
                   withdrawn_at = CASE WHEN :s = 'withdrawn' THEN clock_timestamp() END
            WHERE id = :k"""), {"r": previous, "s": status, "n": len(revisions) + (status == "withdrawn"),
                                "k": checkin_id})
    connection.execute(text("""
        INSERT INTO audit_event(org_id, action, target_type, target_id, result, correlation_id, details)
        VALUES (:o, 'fixture.load', 'organization', :o, 'success', :cid, CAST(:d AS jsonb))
    """), {"o": alpha, "cid": uuid.uuid4(), "d": json.dumps({"scenario": "S2", "seed_version": "v1",
                                                              "created": created})})
    return created


P03_PEOPLE = {"f2": "F2 Facilitator"}
P03_CIRCLE = ("c3", "Circle London", "Europe/London", {"frequency": "weekly", "weekday": 3, "local_time": "09:00"})
P03_MEMBERS = [("c3", "l1"), ("c3", "l4")]
P03_GRANTS = [("OPS-1", "f1", "view")]
P03_ROLES = [("facilitator", "c1", "f2"), ("mentor", "c1", "m1"), ("facilitator", "c3", "f1")]


def load_s2_p03(connection) -> dict:
    created = load_s2(connection)
    alpha = connection.execute(text("SELECT id FROM organization WHERE key='alpha'")).scalar_one()

    def add(kind, sql, **params):
        created[kind] = created.get(kind, 0) + connection.execute(text(sql), params).rowcount

    for subject, name in P03_PEOPLE.items():
        add("principal", "INSERT INTO principal(issuer,subject,display_name) VALUES (:i,:s,:n) "
                         "ON CONFLICT (issuer,subject) DO NOTHING", i=DEV_ISSUER, s=subject, n=name)
    person = {s: connection.execute(text("SELECT id FROM principal WHERE issuer=:i AND subject=:s"),
                                    {"i": DEV_ISSUER, "s": s}).scalar_one()
              for s in ("f1", "f2", "m1", "l1", "l4")}
    add("membership", "INSERT INTO membership(org_id,principal_id,status) VALUES (:o,:p,'active') "
                      "ON CONFLICT (org_id,principal_id) DO NOTHING", o=alpha, p=person["f2"])
    key, name, zone, cadence = P03_CIRCLE
    add("circle", "INSERT INTO circle(org_id,key,name,timezone,cadence) VALUES (:o,:k,:n,:z,CAST(:c AS jsonb)) "
                  "ON CONFLICT (org_id,key) DO NOTHING", o=alpha, k=key, n=name, z=zone, c=json.dumps(cadence))
    circle = {k: connection.execute(text("SELECT id FROM circle WHERE org_id=:o AND key=:k"),
                                    {"o": alpha, "k": k}).scalar_one() for k in ("c1", "c3")}
    project = {k: connection.execute(text("SELECT id FROM project_ref WHERE org_id=:o AND source_kind='synthetic' "
                                          "AND external_key=:k"), {"o": alpha, "k": k}).scalar_one()
               for k in ("OPS-1",)}
    for ckey, subject in P03_MEMBERS:
        add("circle_member", "INSERT INTO circle_member(org_id,circle_id,principal_id) SELECT :o,:c,:p WHERE NOT "
                             "EXISTS (SELECT 1 FROM circle_member WHERE circle_id=:c AND principal_id=:p)",
            o=alpha, c=circle[ckey], p=person[subject])
    for ext, subject, rights in P03_GRANTS:
        add("project_grant", "INSERT INTO project_grant(org_id,project_ref_id,principal_id,rights) SELECT :o,:r,:p,:g "
                             "WHERE NOT EXISTS (SELECT 1 FROM project_grant WHERE project_ref_id=:r AND principal_id=:p)",
            o=alpha, r=project[ext], p=person[subject], g=rights)
    for role, ckey, subject in P03_ROLES:
        add("role_grant", "INSERT INTO role_grant(org_id,principal_id,role,scope_type,scope_id,circle_id) "
                          "SELECT :o,:p,:r,'circle',:c,:c WHERE NOT EXISTS (SELECT 1 FROM role_grant "
                          "WHERE org_id=:o AND principal_id=:p AND role=:r AND scope_id=:c)",
            o=alpha, p=person[subject], r=role, c=circle[ckey])
    return created


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Load a synthetic scenario (local-synthetic mode only).")
    parser.add_argument("--scenario", required=True, choices=["S1", "S2", "S2-P03"])
    parser.add_argument("--seed-version", required=True, choices=["v1"])
    args = parser.parse_args(argv)
    if settings.mode != "local-synthetic":  # Settings already refuses other modes; kept explicit here.
        print("Fixtures are available only in local-synthetic mode", file=sys.stderr)
        return 2
    with engine.begin() as connection:
        loader = {"S1": load_s1, "S2": load_s2, "S2-P03": load_s2_p03}[args.scenario]
        created = loader(connection)
    print(json.dumps({"event": "fixture_loaded", "scenario": args.scenario, "seed_version": args.seed_version,
                      "created": created, "created_total": sum(created.values())}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
