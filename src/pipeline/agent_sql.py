"""The finance agent's read-only database connection, the query helper, and the small helpers that turn query results into the JSON the tools return. The agent can read only what its login is granted."""
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo
import json
import os
import psycopg

from db_connection import has_dropped


LONDON = ZoneInfo("Europe/London")
SQL_TIMEOUT_MS = 5_000
SQL_MAX_ROWS = 200
MAX_RESULT_CHARS = 15_000
class AgentNotConfigured(Exception):
    pass
_con: psycopg.Connection | None = None
def is_configured() -> bool:
    return bool(os.getenv("AGENT_DB_USER") and os.getenv("AGENT_DB_PASSWORD"))
def _connect() -> psycopg.Connection:
    if not is_configured():
        raise AgentNotConfigured(
            "The agent's read-only database login isn't set up: add AGENT_DB_USER and AGENT_DB_PASSWORD "
            "to config/.env (see SETUP.md for creating the role).")
    e = os.environ
    return psycopg.connect(
        host=e["DB_HOST"], port=e.get("DB_PORT", "5432"), dbname=e["DB_NAME"],
        user=e["AGENT_DB_USER"], password=e["AGENT_DB_PASSWORD"], connect_timeout=10, autocommit=True,
        # Read-only even if the login's own setting were ever lost.
        options="-c TimeZone=UTC -c default_transaction_read_only=on", application_name="finance_agent",
    )
def agent_con() -> psycopg.Connection:
    """The agent's connection, made again if it has dropped."""
    global _con
    if _con is None or has_dropped(_con):
        _con = _connect()
    return _con
def _q(sql: str, params: list | None = None) -> list[dict]:
    cur = agent_con().execute(sql, params or [])
    cols = [c.name for c in cur.description]
    return [dict(zip(cols, row)) for row in cur.fetchall()]
def _plain(value):
    if isinstance(value, Decimal):
        return round(float(value), 2)
    if isinstance(value, float):
        return round(value, 2)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return value
def _json(obj) -> str:
    text = json.dumps(obj, default=_plain, ensure_ascii=False)
    if len(text) > MAX_RESULT_CHARS:
        text = text[:MAX_RESULT_CHARS] + ' ... [cut short: narrow the question or the date range]'
    return text
def _clean(row: dict) -> dict:
    """Plain values, and no zero/empty fields -- fewer tokens, same meaning."""
    out = {}
    for k, v in row.items():
        v = _plain(v)
        if v in (None, "", 0, 0.0):
            continue
        out[k] = v
    return out
def _date(value, name: str) -> date | None:
    if value in (None, ""):
        return None
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        raise ToolError(f"{name} must be a date like 2026-10-31, not {value!r}")
class ToolError(Exception):
    """A problem with how a tool was called: shown to the model so it can retry."""
