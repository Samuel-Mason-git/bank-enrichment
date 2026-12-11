"""The pipeline's and the dashboard's side of the one Postgres database (the
project's Postgres database, schema `bank_enrichment`).

Transactions are read through the `transactions` view, under the column names
the old table had. Writes to a transaction are history, not updates: a label is
a new label_events row, a corrected date or context a new context_events row."""
import functools
import io
import json
import logging
import os
import shutil
import statistics
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import psycopg
from psycopg.types.json import Jsonb

import app_config  # noqa: F401  (loads config/.env)
from db_connection import has_dropped

log = logging.getLogger(__name__)

_con: psycopg.Connection | None = None
_read_only = False

# What "a day" means to the dashboards and summaries (the views show London time).
LONDON = ZoneInfo("Europe/London")

# What a parent category counts as when no role has been set for it -- the same
# defaults the transaction_roles view uses (sql/postgres/schema.sql).
_DEFAULT_ROLE = """CASE p.name WHEN 'Income' THEN 'income'
                               WHEN 'Investments' THEN 'investment'
                               WHEN 'Transfers' THEN 'transfer' END"""

# Each labelled transaction's current label, as a CTE body: its newest label
# event, with the parent its subcategory has now -- exactly what the
# transactions view gives as parent_id/subcategory_id. For counting what each
# category holds, it reads only label_events, where joining the view rebuilt
# every transaction's current version first (seconds, per query).
CURRENT_LABELS = """SELECT DISTINCT ON (l.txn_id) l.txn_id, l.subcategory_id,
                          COALESCE(sc.parent_id, l.parent_id) AS parent_id
                   FROM label_events l
                   LEFT JOIN subcategories sc ON sc.id = l.subcategory_id
                   ORDER BY l.txn_id, l.event_id DESC"""


def log_path(filename: str) -> str:
    """Where a script's log file goes: LOG_DIR, or logs/ in the repo."""
    folder = Path(os.getenv("LOG_DIR") or Path(__file__).parent.parent.parent / "logs")
    folder.mkdir(parents=True, exist_ok=True)
    return str(folder / filename)


# ── Connection ────────────────────────────────────────────────────────────────

def _connect(read_only: bool = False) -> psycopg.Connection:
    """The login's own schema is first on its search path, so unqualified table
    names are bank_enrichment's. Each statement commits on its own, as the
    server's do."""
    e = os.environ
    con = psycopg.connect(
        host=e["DB_HOST"], port=e.get("DB_PORT", "5432"), dbname=e["DB_NAME"],
        user=e["DB_USER"], password=e["DB_PASSWORD"], connect_timeout=10, autocommit=True,
        # Times are read and written in UTC whatever the server's own setting.
        options="-c TimeZone=UTC",
        # Who made a change, in settings_changes (schema.sql's trigger reads
        # it): the worker by default; the dashboard sets DB_APP_NAME.
        application_name=e.get("DB_APP_NAME", "worker"),
    )
    if read_only:
        con.execute("SET default_transaction_read_only = on")
    return con


_provider = None


def use_connection_from(get_con_fn) -> None:
    """For a process that has a connection of its own (the server): the
    pipeline functions it calls -- the Ask agent's cost records and daily
    limit -- use that one, reconnects and all, rather than opening another."""
    global _provider
    _provider = get_con_fn


def get_con() -> psycopg.Connection:
    """The connection, made again if it has dropped (the VPN blinking, the data
    box restarting) -- a long-lived dashboard would otherwise fail every query
    until restarted."""
    global _con
    if _provider is not None:
        return _provider()
    if _con is None:
        raise RuntimeError("Database not initialised — call init_db() first")
    if has_dropped(_con):
        log.warning("Database connection lost -- reconnecting")
        _con = _connect(_read_only)
    return _con


def with_retry_on_drop(fn):
    """Run a read once more if the database connection dropped under it (a network blip, say). get_con() makes a new
    connection when the old one is broken, so the second run uses a fresh one. Only when the connection really is
    broken: a slow query isn't run twice. Only for reads, since the whole call runs again."""
    @functools.wraps(fn)
    def run(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except psycopg.OperationalError as e:
            if _con is None or not (_con.closed or _con.broken):
                raise
            log.warning(f"The database connection dropped during {fn.__name__} ({e}); trying once more")
            return fn(*args, **kwargs)
    return run


def init_db(read_only: bool = False) -> None:
    """Connect to Postgres. The tables themselves are made by the server (it
    applies sql/postgres/schema.sql on every start). read_only refuses every
    write, for looking without touching."""
    global _con, _read_only
    if _con is not None:
        return
    _read_only = read_only
    _con = _connect(read_only)
    if not read_only:
        _seed_taxonomy()


_DEFAULT_TAXONOMY = {
    "Bills & Utilities": [
        "Council Tax", "Electricity", "Gas", "Insurance", "Internet",
        "Mobile Phone", "Rent", "Water",
    ],
    "Career & Learning": [
        "Books", "Certifications", "Online Learning",
        "Professional Memberships", "Software Tools",
    ],
    "Entertainment": [
        "Cinema", "Events", "Hobbies", "Streaming", "Video Games",
    ],
    "Food & Drink": [
        "Bars & Pubs", "Coffee Shops", "Groceries", "Lunches Out",
        "Restaurants", "Snacks", "Soft Drinks", "Takeaway",
    ],
    "Health": [
        "Dental", "GP / Medical", "Optical & Vision Care", "Pharmacy & Medication",
    ],
    "Holidays": [
        "Accommodation", "Car Rental", "Holiday Drinks",
        "Holiday Food", "Holiday Shopping", "Local Transport",
    ],
    "Income": [
        "Dividends", "Gifts Received", "Interest", "Other Income",
        "Property Income", "Refunds", "Salary",
    ],
    "Investments": [
        "Cash ISA Contributions", "Crypto Purchases",
        "General Investment Account Contributions", "Pension Contributions",
        "Savings Deposits", "Stocks & Shares ISA Contributions",
    ],
    "Personal Care & Consumables": [
        "Haircuts", "Personal Care & Hygiene", "Tobacco & Nicotine", "Toiletries",
    ],
    "Shopping": [
        "Clothing", "Electronics", "General Retail", "Gifts",
        "Home Goods", "Stationery & Office", "Technology",
    ],
    "Subscriptions & Software": [
        "AI Tools", "Cloud Storage", "News & Publications", "Streaming",
    ],
    "Transfers": [
        "Inbound Transfer", "Outbound Transfer",
    ],
    "Transport": [
        "Car Insurance", "Car Maintenance", "Fuel", "Parking",
        "Public Transport", "Taxi & Rideshare", "Vehicle Tax",
    ],
}


def _seed_taxonomy() -> None:
    """Insert the default taxonomy, but only when there are no live categories
    at all -- a new install, or after the taxonomy has been wiped. Once any
    live parent category exists (default or custom), seeding is skipped, so a
    taxonomy you've rebuilt your own way never gets the defaults added back
    alongside it."""
    from subcategory_profiles import upsert_parent, upsert_subcategory  # lazy: that module imports this one
    con = get_con()
    if con.execute("SELECT COUNT(*) FROM parent_categories WHERE archived_at IS NULL").fetchone()[0] > 0:
        return
    for parent_name, subs in _DEFAULT_TAXONOMY.items():
        parent_id = upsert_parent(parent_name)
        for sub_name in subs:
            upsert_subcategory(sub_name, parent_id)

    # Refunds are money you already spent coming back, not new income — excluded
    # from Income totals by default (overridable in the dashboard's Settings page).
    refunds = con.execute(
        """SELECT s.id, s.parent_id FROM subcategories s
           JOIN parent_categories p ON p.id = s.parent_id
           WHERE s.name = 'Refunds' AND p.name = 'Income'
             AND s.archived_at IS NULL AND p.archived_at IS NULL"""
    ).fetchone()
    if refunds:
        refunds_id, income_parent_id = refunds
        con.execute(
            "INSERT INTO category_roles (parent_id, subcategory_id, role) VALUES (%s, %s, 'excluded')",
            [income_parent_id, refunds_id]
        )


# ── Fetch ─────────────────────────────────────────────────────────────────────



def search(term: str) -> list[dict]:
    like = f"%{term}%"
    return _rows(
        """SELECT * FROM transactions
           WHERE description ILIKE %s
           OR user_context ILIKE %s
           OR merchant_name ILIKE %s
           OR counterparty_name ILIKE %s
           ORDER BY created_at DESC""",
        [like, like, like, like]
    )


# ── Stats ─────────────────────────────────────────────────────────────────────



# ── Writing history ───────────────────────────────────────────────────────────

def now() -> datetime:
    """The time now, in UTC -- every time is stored zone-aware."""
    return datetime.now(timezone.utc)


_now = now


# What each kind of classification is recorded as. Anything else came from the
# classifier itself.


def insert_with_next_id(con, sql: str, params, table: str, attempts: int = 3) -> int:
    """Run an INSERT whose id is (SELECT COALESCE(MAX(id), 0) + 1 FROM table),
    ending RETURNING id, and return that id. Two writers at once (the worker,
    a dashboard edit, the server) can pick the same one; the second then tries
    again. Only a clash on the id itself is retried -- any other unique rule
    broken (a name already taken) raises as it always has."""
    for attempt in range(attempts):
        try:
            return con.execute(sql, params).fetchone()[0]
        except psycopg.errors.UniqueViolation as e:
            if e.diag.constraint_name != f"{table}_pkey" or attempt == attempts - 1:
                raise


# ── The queue and one payment (the dashboard's Queue and Payment pages) ──────
#
# Written the way the server writes them (server_db.record_context), so a skip
# or an answer from the dashboard is the same as one from Telegram.

# Where a payment is up to: no answer yet, answered but not yet classified,
# held behind a new-category card waiting for your pick, classified, or skipped.


# 'rule "Gym"' for a row a rule wrote (by its name now, or its number if it's
# since been deleted); NULL otherwise. Needs rules joined as r.


def apply_quick_tap_classifications(review=None) -> int:
    """Classify transactions filed by a Telegram quick-tap button, skipping the
    LLM entirely for those: the subcategory tapped (tapped_subcategory_id), or,
    for a tap from before that was recorded, a context that exactly matches an
    existing 'Category - Subcategory' pair. Returns the number classified.

    review, if given, is called as review(transaction, category, subcategory)
    before each tap is applied and returns True when it has taken the
    transaction over -- the placement judge does this when it thinks a tap was a
    mis-tap, holding the transaction behind a Telegram card. It is then left
    unclassified here, and excluded from later runs by the hold rather than
    matched again."""
    from payment_store import update_classification  # lazy: that module imports this one
    con = get_con()
    live = con.execute(
        """SELECT s.id, p.name, s.name FROM subcategories s
           JOIN parent_categories p ON p.id = s.parent_id
           WHERE s.archived_at IS NULL AND p.archived_at IS NULL"""
    ).fetchall()
    by_id = {sub_id: (parent, sub) for sub_id, parent, sub in live}
    by_name = {f"{parent} - {sub}": (parent, sub) for _, parent, sub in live}
    unclassified = _rows("SELECT * FROM needs_label WHERE user_context IS NOT NULL OR tapped_subcategory_id IS NOT NULL")
    count = 0
    for txn in unclassified:
        if txn["tapped_subcategory_id"] is not None:
            match = by_id.get(txn["tapped_subcategory_id"])
        else:
            match = by_name.get(txn["user_context"])
        if match:
            category, subcategory = match
            if review is not None and review(txn, category, subcategory):
                continue
            update_classification(txn["id"], category, subcategory, confidence=1.0, model="quick-tap")
            count += 1
    return count


# ── Subcategory profiles (context for the classifier and the placement judge) ─



# ── Editing the taxonomy (the dashboard's Settings page) ───────────────────────
#
# Labels point at ids, so renaming or moving a category is one row and every
# transaction follows. A deleted category is archived rather than removed --
# old labels in the history still name it -- and the transactions it held get
# a "cleared" label, so the change is itself part of the history.



def get_setting(key: str, default=None):
    """A dashboard setting (app_settings), or default when it's never been set
    -- or when the table isn't there yet: the server makes it on start, and the
    dashboard can be running newer code than the server for a while."""
    try:
        row = get_con().execute("SELECT value FROM app_settings WHERE key = %s", [key]).fetchone()
    except psycopg.errors.UndefinedTable:
        return default
    return default if row is None else row[0]


def set_setting(key: str, value) -> None:
    get_con().execute(
        """INSERT INTO app_settings (key, value, updated_at) VALUES (%s, %s, now())
           ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = EXCLUDED.updated_at""",
        [key, Jsonb(value)],
    )


# ── Display ───────────────────────────────────────────────────────────────────

def print_transactions(transactions: list[dict]) -> None:
    if not transactions:
        print("No transactions found.")
        return
    for t in transactions:
        print("─" * 60)
        for col, val in t.items():
            if col == "raw_payload":
                print(f"  raw_payload: [use get_transaction(id) to inspect]")
            else:
                print(f"  {col}: {val}")
    print("─" * 60)


def print_stats() -> None:
    from transaction_reads import get_stats  # lazy: that module imports this one
    s = get_stats()
    print(f"\n{'─' * 40}")
    print(f"  Total transactions : {s['total']}")
    print(f"  Total spend        : £{s['total_spend']:.2f}")
    print(f"  Total income       : £{s['total_income']:.2f}")
    print(f"  Unclassified       : {s['unclassified']}")
    print(f"  Skipped            : {s['skipped']}")
    if s["by_category"]:
        print(f"\n  By category:")
        for c in s["by_category"]:
            print(f"    {c['category']:<25} {c['count']:>4} txns   £{abs(c['total']):.2f}")
    print(f"{'─' * 40}\n")


# ── Helpers ───────────────────────────────────────────────────────────────────

def _rows(sql: str, params: list = []) -> list[dict]:
    result = get_con().execute(sql, params)
    cols = [c.name for c in result.description]
    return [dict(zip(cols, row)) for row in result.fetchall()]


# ── CLI ───────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    # Through the module by its name, so the modules this file lazily imports share its one connection.
    import database_functions as db
    db.init_db(read_only=True)
    db.print_stats()
    from transaction_reads import get_all_transactions
    db.print_transactions(get_all_transactions())
