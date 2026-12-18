"""Synthetic scenario fixtures (local-synthetic mode only).

    python -m app.fixtures --scenario S1 --seed-version v1

S1 · dual scope (Set 02, 03_SYNTHETIC_SCENARIOS_AND_FIXTURES):
  Org Alpha and Org Beta both hold external project key OPS-1.
  Alpha has circles C1 and C2. L1 is in C1 and may view BuildOne (OPS-1) but not BuildTwo (OPS-2);
  L2 is in C2 with BuildTwo access. A1 administers Alpha and has no coaching rights.
  P01 additions: L3 is in both C1 and C2 with BuildOne only (member of two circles, different project
  grants); F1 facilitates C1, M1 mentors C2; I1 is an open invitation.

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


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Load a synthetic scenario (local-synthetic mode only).")
    parser.add_argument("--scenario", required=True, choices=["S1"])
    parser.add_argument("--seed-version", required=True, choices=["v1"])
    args = parser.parse_args(argv)
    if settings.mode != "local-synthetic":  # Settings already refuses other modes; kept explicit here.
        print("Fixtures are available only in local-synthetic mode", file=sys.stderr)
        return 2
    with engine.begin() as connection:
        created = load_s1(connection)
    print(json.dumps({"event": "fixture_loaded", "scenario": args.scenario, "seed_version": args.seed_version,
                      "created": created, "created_total": sum(created.values())}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
