"""A run that loses its database connection is tried once more, straight away, rather than waiting an hour."""
from datetime import datetime
from zoneinfo import ZoneInfo

import psycopg

import process
import worker

LONDON = ZoneInfo("Europe/London")
NOW = datetime(2026, 12, 2, 14, 0, tzinfo=LONDON)


def test_a_dropped_connection_gets_one_more_try(monkeypatch):
    calls = []

    def main():
        calls.append(1)
        if len(calls) == 1:
            raise psycopg.OperationalError("terminating connection due to administrator command")
        return 0

    monkeypatch.setattr(process, "main", main)
    monkeypatch.setattr(worker.alerts, "send_telegram", lambda text: True)
    monkeypatch.setattr(worker, "_failing_since", None)
    assert worker.run_once(NOW) == 0
    assert len(calls) == 2


def test_a_failure_that_persists_is_reported_not_retried_forever(monkeypatch):
    calls = []

    def main():
        calls.append(1)
        raise psycopg.OperationalError("still down")

    monkeypatch.setattr(process, "main", main)
    sent = []
    monkeypatch.setattr(worker.alerts, "send_telegram", lambda text: sent.append(text) or True)
    monkeypatch.setattr(worker, "_failing_since", None)
    assert worker.run_once(NOW) == 1
    assert len(calls) == 2 and sent
