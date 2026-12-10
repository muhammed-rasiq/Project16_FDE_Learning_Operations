from sqlalchemy import text

from app.db import engine


def seed():
    with engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO foundation_sample(id,label) VALUES "
            "('brief','Share a short project update'), "
            "('help','Ask a peer for help'), "
            "('practice','Apply a lesson on another project') "
            "ON CONFLICT (id) DO NOTHING"
        ))
        connection.execute(text(
            "INSERT INTO probe_job(id,idempotency_key,state) "
            "VALUES ('initial-probe','p00-seed-v1','queued') ON CONFLICT (idempotency_key) DO NOTHING"
        ))


if __name__ == "__main__":
    seed()
