"""A connection the database has ended is noticed before it is used, so the
first query after a restart doesn't fail."""
import os
import time

import psycopg
import pytest

import agent_sql
import database_functions
import server_db
from db_connection import has_dropped


def _open():
    return psycopg.connect(os.environ["TEST_POSTGRES_URL"], autocommit=True)


@pytest.fixture
def con(pg):
    con = _open()
    yield con
    con.close()


def _ended_by_the_server(pg, con):
    """End it as a restart does, without the client having tried it since."""
    pid = con.info.backend_pid
    pg.execute("SELECT pg_terminate_backend(%s)", [pid])
    for _ in range(100):
        if not pg.execute("SELECT 1 FROM pg_stat_activity WHERE pid = %s", [pid]).fetchone():
            break
        time.sleep(0.05)
    time.sleep(0.1)
    assert not con.closed and not con.broken  # what used to be relied on


class TestHasDropped:
    def test_a_working_connection_hasnt(self, con):
        for _ in range(3):
            assert not has_dropped(con)
            assert con.execute("SELECT 1").fetchone() == (1,)

    def test_one_the_server_ended_has(self, pg, con):
        _ended_by_the_server(pg, con)
        assert has_dropped(con)

    def test_a_closed_one_has(self, con):
        con.close()
        assert has_dropped(con)

    def test_a_server_notice_isnt_a_drop(self, con):
        con.execute("DO $$ BEGIN RAISE NOTICE 'hello'; END $$")
        assert not has_dropped(con)

    def test_in_a_transaction_it_is_left_alone(self, pg, con):
        with con.transaction():
            con.execute("SELECT 1")
            assert not has_dropped(con)
            con.execute("SELECT 1")

    def test_a_drop_mid_transaction_isnt_replaced(self, pg, con):
        with pytest.raises(psycopg.OperationalError):
            with con.transaction():
                con.execute("SELECT 1")
                _ended_by_the_server(pg, con)
                assert not has_dropped(con)
                con.execute("SELECT 1")
        assert has_dropped(con)

    def test_in_use_by_another_thread_it_is_left_alone(self, pg, con):
        _ended_by_the_server(pg, con)
        with con.lock:
            assert not has_dropped(con)
        assert has_dropped(con)


class TestTheFirstQueryAfterARestartWorks:
    def test_server(self, pg, con, monkeypatch):
        monkeypatch.setattr(server_db, "_con", con)
        monkeypatch.setattr(server_db, "_connect", _open)
        _ended_by_the_server(pg, con)
        assert server_db.get_con().execute("SELECT 1").fetchone() == (1,)
        server_db.get_con().close()

    def test_pipeline_and_dashboard(self, pg, con, monkeypatch):
        database_functions._con = con  # put back by conftest's _reset_db
        monkeypatch.setattr(database_functions, "_connect", lambda read_only: _open())
        _ended_by_the_server(pg, con)
        assert database_functions.get_con().execute("SELECT 1").fetchone() == (1,)

    def test_agent(self, pg, con, monkeypatch):
        monkeypatch.setattr(agent_sql, "_con", con)
        monkeypatch.setattr(agent_sql, "_connect", _open)
        _ended_by_the_server(pg, con)
        assert agent_sql.agent_con().execute("SELECT 1").fetchone() == (1,)
        agent_sql.agent_con().close()
