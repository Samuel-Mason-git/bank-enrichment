"""A dashboard read that loses its database connection is run once more on a fresh one. An error on a connection that's
still fine isn't retried, and a second failure is raised."""
import psycopg
import pytest

import database_functions


class _Connection:
    def __init__(self, closed=False, broken=False):
        self.closed, self.broken = closed, broken


def test_a_read_that_lost_its_connection_is_run_once_more(monkeypatch):
    monkeypatch.setattr(database_functions, "_con", _Connection(broken=True))
    calls = []

    @database_functions.with_retry_on_drop
    def read():
        calls.append(1)
        if len(calls) == 1:
            raise psycopg.OperationalError("server closed the connection unexpectedly")
        return "rows"

    assert read() == "rows"
    assert len(calls) == 2


def test_an_error_on_a_healthy_connection_is_not_retried(monkeypatch):
    monkeypatch.setattr(database_functions, "_con", _Connection())
    calls = []

    @database_functions.with_retry_on_drop
    def read():
        calls.append(1)
        raise psycopg.OperationalError("statement timeout")

    with pytest.raises(psycopg.OperationalError):
        read()
    assert len(calls) == 1


def test_a_second_failure_is_raised(monkeypatch):
    monkeypatch.setattr(database_functions, "_con", _Connection(closed=True))
    calls = []

    @database_functions.with_retry_on_drop
    def read():
        calls.append(1)
        raise psycopg.OperationalError("still down")

    with pytest.raises(psycopg.OperationalError):
        read()
    assert len(calls) == 2


def test_the_wrapped_name_is_kept_for_the_cache_and_the_log():
    @database_functions.with_retry_on_drop
    def load_things():
        return 1

    assert load_things.__name__ == "load_things"
