"""A real Postgres for the tests: TEST_DATABASE_URL, an owner's address of a server that may be filled and emptied.

    docker run -d --name deepcut-test -e POSTGRES_PASSWORD=test -p 127.0.0.1:55432:5432 postgres:17-alpine
    TEST_DATABASE_URL=postgresql://postgres:test@127.0.0.1:55432/postgres python -m pytest tests/hosted
"""
import os, sys, uuid
from pathlib import Path
import psycopg, pytest
from psycopg.conninfo import make_conninfo

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
from hosted.app import create_app
from hosted.db import Database
from hosted.identity import Person, person
from hosted.library import Library
from hosted.migrate import migrate
from engine import Engine
from test_library import TOPICS, seed

ORIGIN = "https://deepcut.test"
SECRET = "only-for-tests"


@pytest.fixture(scope="session")
def urls():
    """{owner, api, worker}: one new database with every migration, for the whole run."""
    owner = os.environ.get("TEST_DATABASE_URL") or pytest.exit("Set TEST_DATABASE_URL, as tests/hosted/conftest.py says.", 2)
    name = f"deepcut_test_{uuid.uuid4().hex[:8]}"
    with psycopg.connect(owner, autocommit=True) as db: db.execute(f"CREATE DATABASE {name}")
    owner_url = make_conninfo(owner, dbname=name)
    migrate(owner_url, {"deepcut_api": SECRET, "deepcut_worker": SECRET})
    yield {"owner": owner_url, **{r: make_conninfo(owner_url, user=f"deepcut_{r}", password=SECRET) for r in ("api", "worker")}}
    with psycopg.connect(owner, autocommit=True) as db: db.execute(f"DROP DATABASE {name} WITH (FORCE)")


@pytest.fixture
def owner(urls):
    """The owner's own connection, on empty tables."""
    with psycopg.connect(urls["owner"], autocommit=True) as db:
        names = [r[0] for r in db.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public' AND tablename != 'migrations'")]
        db.execute(f"TRUNCATE {', '.join(names)} RESTART IDENTITY CASCADE")
        yield db


@pytest.fixture
def databases(urls, owner):
    made = {r: Database(urls[r]) for r in ("api", "worker")}
    for d in made.values(): d.open()
    yield made
    for d in made.values(): d.close()


@pytest.fixture
def filled(databases, tmp_path):
    """The small library of tests/test_library.py."""
    Library(databases["worker"], None, TOPICS).prepare(seed=seed(tmp_path))
    return databases


@pytest.fixture
def someone(owner):
    """someone("a@example.com") -> Person"""
    def make(email): return Person(owner.execute("INSERT INTO people (email, created_at, seen_at) VALUES (%s, 0, 0) RETURNING id", (email,)).fetchone()[0], email, "test")
    return make


@pytest.fixture
def client(urls, filled, tmp_path):
    """client(person) -> TestClient signed in as this person, or as nobody."""
    from fastapi.testclient import TestClient
    opened = []
    def make(who=None):
        app = create_app(Database(urls["api"]), ORIGIN, TOPICS, engine=Engine(tmp_path / "no-program"))
        if who: app.dependency_overrides[person] = lambda: who
        c = TestClient(app, base_url=ORIGIN, headers={"X-Feed": "1"}, raise_server_exceptions=False)
        opened.append(c.__enter__())
        return c
    yield make
    for c in opened: c.__exit__(None, None, None)
