"""Expected database schema revision, read from the Alembic scripts shipped with the app.

Readiness compares the database against this head, so adding a migration moves
the expected revision forward without editing the health endpoints.
"""
from functools import lru_cache
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

ALEMBIC_INI = Path(__file__).resolve().parent.parent / "alembic.ini"


@lru_cache(maxsize=1)
def expected_revision() -> str:
    heads = ScriptDirectory.from_config(Config(str(ALEMBIC_INI))).get_heads()
    if len(heads) != 1:
        raise RuntimeError(f"Expected exactly one Alembic head, found {len(heads)}")
    return heads[0]
