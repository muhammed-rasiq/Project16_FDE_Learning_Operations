"""Verify the running API and server-rendered local foundation."""
import argparse
import json
from urllib.error import HTTPError
from urllib.request import urlopen
from uuid import UUID

# Alembic head expected after all migrations; update together with each new migration.
EXPECTED_REVISION = "0002_p01_org_scope"


def read(url):
    with urlopen(url, timeout=8) as result:
        return result.read(), result.headers


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    parser.add_argument("--web", default="http://127.0.0.1:3000")
    args = parser.parse_args()
    raw, headers = read(args.api + "/health/live")
    UUID(headers["X-Correlation-ID"])
    assert json.loads(raw) == {"status": "alive"}
    raw, _ = read(args.api + "/health/ready")
    assert json.loads(raw) == {"status": "ready", "schema_revision": EXPECTED_REVISION}
    raw, _ = read(args.api + "/api/v1/foundation/summary")
    data = json.loads(raw)
    assert data["mode"] == "local-synthetic"
    assert [row["id"] for row in data["samples"]] == ["brief", "help", "practice"]
    assert data["worker"]["state"] == "active"
    assert data["probe"]["state"] == "succeeded" and data["probe"]["completed_at"]
    page, _ = read(args.web + "/")
    for marker in (b"Learning workspace", b"Ask a peer for help", EXPECTED_REVISION.encode(), b"succeeded"):
        assert marker in page, marker
    try:
        read(args.api + "/api/v1/unknown")
    except HTTPError as error:
        assert error.code == 404
    else:
        raise AssertionError("Unknown route did not return 404")
    print("PASS: liveness, readiness, correlation, DB summary, durable probe, SSR and unknown route")


if __name__ == "__main__":
    main()
