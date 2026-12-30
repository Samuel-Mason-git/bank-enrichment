"""Fill the demo database with invented payments, using the app's own setup and classification.

    poetry run python demo/seed.py        (demo/run.py does this for you the first time)

It refuses to run on anything but the demo_ database, and on one that already has payments: to
start again, `docker compose -f demo/docker-compose.yml down` and run demo/run.py.

In order: makes the schema with the server's own setup (sql/postgres/schema.sql), seeds the default
categories with the app's own function, adds the two loan subcategories, and stores each payment as a
raw row the way the server's webhook does. Then the history (demo/history.py): each payment answered
on Telegram, sorted by a rule or timed out, and filed, with the hourly runs, Claude calls, cards,
summaries, alerts and checks that would have gone with it. Last, a few budgets (from the first month,
so past months have them too) and subscriptions. Nothing is sent anywhere.
"""
import json
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src" / "pipeline"), str(ROOT / "src" / "server"), str(ROOT / "demo")]

from demo_env import DB, point_at_demo  # noqa: E402

BUDGETS = {"Food & Drink": 1200, "Entertainment": 275, "Shopping": 400, "Transport": 650,
           "Personal Care & Consumables": 90}
# Made as the seed's last step, so a database with payments but without it is one whose fill didn't finish.
FINISHED = "demo_seed_finished"
SUBSCRIPTIONS = [("Rent", "Juniper Lettings", 950), ("Broadband", "Fibrelane", 40), ("Mobile", "Pocket Mobile", 15),
                 ("Streambox", "Streambox", 10.99), ("Melody Stream", "Melody Stream", 7.99),
                 ("Assistant Tools", "Assistant Tools Co", 18), ("Cloudstore", "Cloudstore", 2.99),
                 ("News Digest", "News Digest", 4.50), ("Course Platform", "Course Platform", 13)]


def _create_database() -> None:
    """Make the demo database inside the container, if it isn't there yet."""
    with psycopg.connect(host=DB["host"], port=DB["port"], user=DB["user"], password=DB["password"],
                         dbname="postgres", autocommit=True) as con:
        if not con.execute("SELECT 1 FROM pg_database WHERE datname = %s", [DB["dbname"]]).fetchone():
            con.execute(f'CREATE DATABASE "{DB["dbname"]}"')


def main(today: date | None = None) -> int:
    point_at_demo()
    _create_database()

    import server_db                      # the server's own schema setup
    import database_functions as db      # the app's taxonomy and classification

    server_db.init_db()                  # applies sql/postgres/schema.sql, as the server does on start
    db.init_db()
    con = server_db.get_con()
    if con.execute("SELECT 1 FROM transactions_raw LIMIT 1").fetchone():
        print(f"{DB['dbname']} already has payments (from a fill that may not have finished). To start again: "
              "docker compose -f demo/docker-compose.yml down, then run demo/run.py.")
        return 1
    count = fill(con, today)
    con.execute(f"CREATE TABLE {FINISHED} (finished_at timestamptz NOT NULL DEFAULT now())")
    print(f"Seeded {count} payments, {len(BUDGETS)} budgets and {len(SUBSCRIPTIONS)} subscriptions, with their "
          f"history, into {DB['dbname']} on {DB['host']}:{DB['port']}.")
    return 0


def fill(con, today: date | None = None) -> int:
    """Everything in the demo, into an empty database with the schema: returns how many payments."""
    import database_functions as db
    import budgets as bg
    import subscriptions
    import history
    from subcategory_profiles import upsert_parent, upsert_subcategory
    from taxonomy_edit import set_parent_role, set_subcategory_role
    from generate_payments import build_payments

    db._seed_taxonomy()                  # the default categories, when there are none yet

    # The two generic loan subcategories, under a Loans parent. Loans Received is income, and
    # Loan Repayments is spending by the parent's role.
    loans = upsert_parent("Loans")
    set_parent_role(loans, "spend")
    received = upsert_subcategory("Loans Received", loans)
    set_subcategory_role(received, "income")
    upsert_subcategory("Loan Repayments", loans)

    now = datetime.now(timezone.utc) if today is None else datetime(today.year, today.month, today.day, 18,
                                                                     tzinfo=timezone.utc)
    payments = build_payments(today=now.date(), until=now)
    for item in payments:
        data = item["payload"]["data"]
        # The same insert the server's webhook makes, so the rows look like real ones
        con.execute(
            "INSERT INTO transactions_raw (id, payload, received_at) VALUES (%s, %s, %s) ON CONFLICT (id) DO NOTHING",
            [data["id"], json.dumps(item["payload"]), data["created"]],
        )
    first = datetime.fromisoformat(min(p["payload"]["data"]["created"] for p in payments).replace("Z", "+00:00"))
    ids = {(p, s): (pid, sid) for p, s, pid, sid in con.execute(
        """SELECT p.name, s.name, p.id, s.id FROM subcategories s JOIN parent_categories p ON p.id = s.parent_id
           WHERE s.archived_at IS NULL AND p.archived_at IS NULL""").fetchall()}

    trail = history.answer_and_file(con, payments, now, {k: v[1] for k, v in ids.items()})
    history.runs(con, now, trail["by_run"])
    history.held_card(con, trail["held"], now)
    history.split_shop(con, ids)
    history.rule_suggestion(con, now)

    # Budgets as if set when the history starts, so past months are judged against them too.
    parents = dict(con.execute("SELECT name, id FROM parent_categories WHERE archived_at IS NULL").fetchall())
    for name, amount in BUDGETS.items():
        bg.set_budget(parents[name], amount, con)
    for name, merchant, amount in SUBSCRIPTIONS:
        subscriptions.upsert_subscription(name, amount, "monthly", merchant_name=merchant)
    history.backdate_settings(con, first)

    history.summaries(con, now.date())
    history.budget_alerts(con, now, BUDGETS)
    history.checks(con, now)
    return len(payments)


if __name__ == "__main__":
    raise SystemExit(main())
