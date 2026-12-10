import argparse
import json
import logging
from time import sleep

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.db import engine

logging.basicConfig(level=logging.INFO, format="%(message)s")


def tick():
    with engine.begin() as connection:
        # The probe has no external side effect. Its claim and completion share a transaction.
        probe = connection.execute(text(
            "SELECT id FROM probe_job WHERE state='queued' ORDER BY id "
            "LIMIT 1 FOR UPDATE SKIP LOCKED"
        )).scalar_one_or_none()
        if probe:
            connection.execute(text(
                "UPDATE probe_job SET state='succeeded', completed_at=now() WHERE id=:id"
            ), {"id": probe})
        connection.execute(text(
            "INSERT INTO worker_heartbeat(worker_id,last_seen_at) VALUES ('main',now()) "
            "ON CONFLICT (worker_id) DO UPDATE SET last_seen_at=EXCLUDED.last_seen_at"
        ))
    if probe:
        logging.info(json.dumps({"event": "probe_completed", "probe_id": probe}))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    while True:
        try:
            tick()
        except SQLAlchemyError:
            logging.error(json.dumps({"event": "worker_database_unavailable"}))
            if args.once:
                return 1
        if args.once:
            return 0
        sleep(5)


if __name__ == "__main__":
    raise SystemExit(main())
