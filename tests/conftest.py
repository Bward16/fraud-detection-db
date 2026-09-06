import sys
from pathlib import Path

import pytest
import sqlalchemy as sa

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.config import DATABASE_URL  # noqa: E402


@pytest.fixture(scope="session")
def engine():
    engine = sa.create_engine(DATABASE_URL)
    try:
        with engine.connect() as conn:
            conn.execute(sa.text("SELECT 1"))
    except sa.exc.OperationalError as exc:
        pytest.skip(f"PostgreSQL is not reachable, run `docker compose up -d` first ({exc.__class__.__name__})")
    return engine


@pytest.fixture
def connection(engine):
    """A connection whose work is always rolled back, so tests leave no trace."""
    with engine.connect() as conn:
        transaction = conn.begin()
        try:
            yield conn
        finally:
            transaction.rollback()
