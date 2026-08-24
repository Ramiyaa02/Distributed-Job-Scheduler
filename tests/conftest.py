import os

import pytest
from sqlalchemy import create_engine, inspect

from scheduler_db.config import settings
from scheduler_db.models import Base


@pytest.fixture(scope="session")
def engine():
    database_url = os.getenv("TEST_DATABASE_URL", settings.TEST_DATABASE_URL)
    engine = create_engine(database_url, pool_pre_ping=True, future=True)
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def inspector(engine):
    return inspect(engine)


@pytest.fixture(scope="session", autouse=True)
def ensure_schema(engine):
    Base.metadata.create_all(bind=engine)
    yield
