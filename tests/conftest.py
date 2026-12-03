import os
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

# Stub out load_dotenv before any source module is imported so the real
# config/.env file is never read and real credentials can't leak into tests.
patch("dotenv.load_dotenv", return_value=False).start()

# Set all required env vars to safe, test-only values.
os.environ["ANTHROPIC_API_KEY"] = "test-claude-secret"
os.environ["TELEGRAM_BOT_TOKEN"] = "test-telegram-token"
os.environ["TELEGRAM_CHAT_ID"] = "12345"

_repo = Path(__file__).parent.parent
sys.path.insert(0, str(_repo / "src" / "dashboard"))
sys.path.insert(0, str(_repo / "src" / "pipeline"))
sys.path.insert(0, str(_repo / "src" / "server"))

import pytest

_PG_SCHEMA_PATH = _repo / "sql" / "postgres" / "schema.sql"


# Fingerprints the structure of a test schema: its tables, columns, constraints, indexes and views. Compared
# before each test, so a test that changes the structure (drops a table, alters a constraint) is noticed.
_FINGERPRINT_SQL = """
SELECT md5(coalesce(string_agg(x, E'\\n' ORDER BY x), ''))
FROM (
    SELECT 'table ' || tablename AS x FROM pg_tables WHERE schemaname = %(s)s
    UNION ALL SELECT 'column ' || table_name || '.' || column_name || ' ' || data_type || ' ' || is_nullable
                  || ' ' || coalesce(column_default, '')
        FROM information_schema.columns WHERE table_schema = %(s)s
    UNION ALL SELECT 'constraint ' || c.conrelid::regclass::text || ' ' || c.conname || ' '
                  || pg_get_constraintdef(c.oid)
        FROM pg_constraint c WHERE c.connamespace = %(s)s::regnamespace
    UNION ALL SELECT 'index ' || indexdef FROM pg_indexes WHERE schemaname = %(s)s
    UNION ALL SELECT 'view ' || viewname || ' ' || definition FROM pg_views WHERE schemaname = %(s)s
) t
"""


class _SharedSchema:
    """One Postgres schema, built from sql/postgres/schema.sql, shared by the Postgres tests in a run. Before each
    test its tables are emptied (TRUNCATE ... RESTART IDENTITY), so every test starts from the tables as the schema
    made them. Building the schema is the slow part, so it's done once rather than for every test.

    A test that changes the schema's structure itself is caught by the fingerprint, and the schema is rebuilt
    before the next test, so no test sees another test's changes to the structure."""

    def __init__(self, url):
        import uuid
        import psycopg
        self.url = url
        self.name = f"test_{uuid.uuid4().hex[:12]}"
        # UTC, as the app's own connections are -- whatever the test server's setting.
        self.con = psycopg.connect(url, autocommit=True, options="-c TimeZone=UTC")
        self.build()

    def build(self):
        self.con.execute(f"DROP SCHEMA IF EXISTS {self.name} CASCADE")
        self.con.execute(f"CREATE SCHEMA {self.name}")
        self.con.execute(f"SET search_path TO {self.name}")
        self.con.execute(_PG_SCHEMA_PATH.read_text(encoding="utf-8"))
        self.fingerprint = self._fingerprint()

    def _fingerprint(self):
        return self.con.execute(_FINGERPRINT_SQL, {"s": self.name}).fetchone()[0]

    def reset(self):
        tables = [r[0] for r in self.con.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = %s", [self.name]).fetchall()]
        if tables:
            names = ", ".join(f'"{self.name}"."{t}"' for t in tables)
            self.con.execute(f"TRUNCATE {names} RESTART IDENTITY CASCADE")
        if self._fingerprint() != self.fingerprint:
            self.build()

    def close(self):
        self.con.execute(f"DROP SCHEMA IF EXISTS {self.name} CASCADE")
        self.con.close()


@pytest.fixture(scope="session")
def _shared_schema():
    """The session's shared schema (see _SharedSchema). Needs TEST_POSTGRES_URL, which CI sets (a Postgres service
    GitHub starts empty for each run). Without it the test is skipped, so the suite still runs on a machine with no
    Postgres -- unless REQUIRE_POSTGRES_TESTS is set, as it is in CI, where a missing Postgres has to fail rather than
    quietly skip."""
    url = os.environ.get("TEST_POSTGRES_URL")
    if not url:
        if os.environ.get("REQUIRE_POSTGRES_TESTS"):
            pytest.fail("REQUIRE_POSTGRES_TESTS is set but TEST_POSTGRES_URL isn't")
        pytest.skip("No TEST_POSTGRES_URL -- the Postgres tests run in CI")
    shared = _SharedSchema(url)
    yield shared
    shared.close()


@pytest.fixture
def pg(_shared_schema):
    """A connection to the session's Postgres schema with the tables and views from sql/postgres/schema.sql, emptied
    before the test so tests can't see each other's rows."""
    import psycopg
    _shared_schema.reset()
    con = psycopg.connect(_shared_schema.url, autocommit=True, options="-c TimeZone=UTC")
    con.execute(f"SET search_path TO {_shared_schema.name}")
    yield con
    con.close()


@pytest.fixture(autouse=True)
def _reset_db():
    """Ensure database_functions._con is None before and after every test."""
    import database_functions
    database_functions._con = None
    database_functions._provider = None
    yield
    if database_functions._con is not None:
        try:
            database_functions._con.close()
        except Exception:
            pass
    database_functions._con = None
    database_functions._provider = None


@pytest.fixture
def db(pg):
    """The pipeline's database, as it really connects: a connection of its own
    to the throwaway Postgres schema (the `pg` fixture), set as the connection
    database_functions hands out. Writes through it land in the same tables
    `pg` sees."""
    import psycopg
    import database_functions
    schema = pg.execute("SELECT current_schema()").fetchone()[0]
    con = psycopg.connect(os.environ["TEST_POSTGRES_URL"], autocommit=True, options="-c TimeZone=UTC")
    con.execute(f"SET search_path TO {schema}")
    database_functions._con = con
    yield con
    con.close()
    database_functions._con = None


@pytest.fixture(autouse=True)
def alert_post(monkeypatch):
    """Keep the pipeline's Telegram messages off the network in every test, and
    start each one with nothing already sent (alerts.py sends each kind at most
    once per process). Yields the mocked requests.post so a test can assert on
    what would have been sent."""
    import alerts
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test-token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "12345")
    alerts._sent.clear()
    with patch.object(alerts.requests, "post", return_value=MagicMock(status_code=200, ok=True)) as post:
        yield post
    alerts._sent.clear()


@pytest.fixture(autouse=True)
def retry_waits(monkeypatch):
    """Retries never really wait in a test. Yields the list of waits asked
    for, so a test can check how long something would have waited."""
    import monzo_oauth
    import telegram
    import worker
    waits = []
    for module in (telegram, monzo_oauth, worker):
        monkeypatch.setattr(module, "_sleep", waits.append)
    yield waits


@pytest.fixture(autouse=True)
def _fresh_worker(monkeypatch):
    """Each test starts with a worker that has just started: no failing
    streak, no alerts reset yet today, no check-in sent."""
    import worker
    monkeypatch.setattr(worker, "_failing_since", None)
    monkeypatch.setattr(worker, "_alerts_day", None)
    monkeypatch.setattr(worker, "_checked_in", None)


@pytest.fixture(autouse=True)
def _backups_in_tmp(tmp_path, monkeypatch):
    """Every backup a test takes goes in its own temporary folder, never the
    real one (BACKUP_DIR, or ~/bank-enrichment-backups)."""
    monkeypatch.setenv("BACKUP_DIR", str(tmp_path / "backups"))


@pytest.fixture(autouse=True)
def _no_real_monzo_tokens(tmp_path):
    """Point the server at a token file that doesn't exist, so a test webhook
    arriving without a merchant can never reach Monzo's real API, even on a
    machine that holds real tokens."""
    import monzo_oauth
    with patch.object(monzo_oauth, "TOKENS_PATH", str(tmp_path / "no-tokens.json")):
        yield


@pytest.fixture(autouse=True)
def _reset_server_db():
    """Ensure server_db._con is None before and after every test."""
    import server_db
    server_db._con = None
    yield
    if server_db._con is not None:
        try:
            server_db._con.close()
        except Exception:
            pass
    server_db._con = None


@pytest.fixture
def server_con(pg):
    """The server's database: a throwaway Postgres schema with the new tables
    (the `pg` fixture), set as the connection server_db hands out."""
    import server_db
    server_db._con = pg
    yield pg
    server_db._con = None
