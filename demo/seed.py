"""Fill the demo database with invented payments, using the app's own setup and classification.

    poetry run python demo/seed.py        (demo/run.py does this for you the first time)

It refuses to run on anything but the demo_ database, and on one that already has payments: to
start again, `docker compose -f demo/docker-compose.yml down` and run demo/run.py.

In order: makes the schema with the server's own setup (sql/postgres/schema.sql), seeds the default
categories with the app's own function, adds the two loan subcategories, stores each payment as a
raw row the way the server's webhook does, then gives each one context, as a quick tap or a note,
and files it. Last, a few budgets (from the first month, so past months have them too),
subscriptions and a rule, so every page has something to show. Nothing is sent anywhere.
"""
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src" / "pipeline"), str(ROOT / "src" / "server"), str(ROOT / "demo")]

from demo_env import DB, point_at_demo  # noqa: E402

# Notes written for some payments instead of a quick tap's "Category - Subcategory".
NOTES = {
    ("Food & Drink", "Groceries"): ["weekly shop", "top-up shop", "big shop for the week"],
    ("Food & Drink", "Restaurants"): ["dinner with friends", "birthday meal"],
    ("Food & Drink", "Takeaway"): ["Friday takeaway", "too tired to cook"],
    ("Shopping", "Gifts"): ["present for Mum", "wedding gift"],
    ("Entertainment", "Events"): ["gig tickets", "festival day ticket"],
    ("Health", "Dental"): ["check-up"],
    ("Transport", "Car Maintenance"): ["MOT and service"],
}
BUDGETS = {"Food & Drink": 650, "Entertainment": 150, "Shopping": 250, "Transport": 400,
           "Personal Care & Consumables": 60}
SUBSCRIPTIONS = [("Rent", "Demo Lettings", 950), ("Broadband", "Demo Broadband", 40), ("Mobile", "Demo Mobile", 15),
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
    import budgets as bg
    import rule_store
    import subscriptions
    from payment_store import update_classification
    from subcategory_profiles import upsert_parent, upsert_subcategory
    from taxonomy_edit import set_parent_role, set_subcategory_role
    from generate_payments import build_payments

    server_db.init_db()                  # applies sql/postgres/schema.sql, as the server does on start
    db.init_db()
    con = server_db.get_con()
    if con.execute("SELECT 1 FROM transactions_raw LIMIT 1").fetchone():
        print(f"{DB['dbname']} already has payments. To start again: "
              "docker compose -f demo/docker-compose.yml down, then run demo/run.py.")
        return 1
    db._seed_taxonomy()                  # the default categories, when there are none yet

    # The two generic loan subcategories, under a Loans parent. Loans Received is income, and
    # Loan Repayments is spending by the parent's role.
    loans = upsert_parent("Loans")
    set_parent_role(loans, "spend")
    received = upsert_subcategory("Loans Received", loans)
    set_subcategory_role(received, "income")
    upsert_subcategory("Loan Repayments", loans)

    payments = build_payments(today=today)
    seen: dict[tuple[str, str], int] = {}
    for item in payments:
        data = item["payload"]["data"]
        # The same insert the server's webhook makes, so the rows look like real ones
        con.execute(
            "INSERT INTO transactions_raw (id, payload, received_at) VALUES (%s, %s, %s) ON CONFLICT (id) DO NOTHING",
            [data["id"], json.dumps(item["payload"]), data["created"]],
        )
        # Answered a few minutes after it arrived: every few of a kind with a note, the rest a quick tap.
        pair = (item["parent"], item["subcategory"])
        seen[pair] = seen.get(pair, 0) + 1
        notes = NOTES.get(pair)
        context = notes[seen[pair] % len(notes)] if notes and seen[pair] % 3 else f"{pair[0]} - {pair[1]}"
        answered = datetime.fromisoformat(data["created"].replace("Z", "+00:00")) + timedelta(minutes=12)
        con.execute("INSERT INTO context_events (txn_id, user_context, source, set_at) VALUES (%s, %s, 'telegram', %s)",
                    [data["id"], context, answered])
    for item in payments:
        update_classification(item["payload"]["data"]["id"], item["parent"], item["subcategory"],
                              None, "demo-seed", source="manual")

    # Budgets as if set when the history starts, so past months are judged against them too.
    parents = dict(con.execute("SELECT name, id FROM parent_categories WHERE archived_at IS NULL").fetchall())
    for name, amount in BUDGETS.items():
        bg.set_budget(parents[name], amount, con)
    first = payments[0]["payload"]["data"]["created"][:10]
    con.execute("UPDATE settings_changes SET changed_at = %s WHERE table_name = 'budgets'", [f"{first} 09:00:00+00"])

    for name, merchant, amount in SUBSCRIPTIONS:
        subscriptions.upsert_subscription(name, amount, "monthly", merchant_name=merchant)
    coffee = con.execute("""SELECT s.id FROM subcategories s JOIN parent_categories p ON p.id = s.parent_id
                            WHERE p.name = 'Food & Drink' AND s.name = 'Coffee Shops'""").fetchone()[0]
    rule_store.add_rule({"name": "Morning coffee", "match_field": "merchant_name", "match_type": "exact",
                         "match_value": "Morning Brew Co", "auto_context": "", "auto_skip": False,
                         "subcategory_id": coffee})

    print(f"Seeded {len(payments)} payments, {len(BUDGETS)} budgets and {len(SUBSCRIPTIONS)} subscriptions "
          f"into {DB['dbname']} on localhost:{DB['port']}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
