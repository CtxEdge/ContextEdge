import os

os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://ce:ce@localhost:5432/contextedge_test")
os.environ["WA_MODE"] = "fake"
os.environ["LLM_PROVIDER"] = "fake"
os.environ["WA_APP_SECRET"] = ""
os.environ["WA_VERIFY_TOKEN"] = "test-token"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.db import Base, get_engine, session_factory  # noqa: E402
from app.main import app  # noqa: E402
from app.seed import seed  # noqa: E402
from app.whatsapp.sender import FakeSender, set_sender  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_db():
    engine = get_engine()
    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with session_factory()() as s:
        seed(s)
        s.commit()
    yield


@pytest.fixture
def sender():
    s = FakeSender()
    set_sender(s)
    return s


@pytest.fixture
def client(sender):
    return TestClient(app)


@pytest.fixture
def db():
    s = session_factory()()
    yield s
    s.close()
