import os
from collections.abc import Iterator
from datetime import date

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from shiftcover.models import Base
from shiftcover.seed import seed, wipe

TEST_DB = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+psycopg://shiftcover:shiftcover@localhost:5433/shiftcover_test",
)
BASE_DATE = date(2026, 3, 2)  # a Monday, the week before the US spring-forward change


@pytest.fixture(scope="session")
def engine():
    eng = create_engine(TEST_DB, future=True)
    try:
        with eng.connect():
            pass
    except Exception as exc:  # pragma: no cover - only when Postgres is not running
        pytest.skip(f"Postgres not available at {TEST_DB}: {exc}")
    Base.metadata.drop_all(eng)
    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


@pytest.fixture
def make_session(engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False)


@pytest.fixture
def seeded(make_session) -> Iterator[sessionmaker[Session]]:
    """A freshly seeded database. Yields the session factory."""
    with make_session() as s:
        wipe(s)
        seed(s, BASE_DATE)
        s.commit()
    yield make_session


@pytest.fixture
def session(seeded) -> Iterator[Session]:
    with seeded() as s:
        yield s
