"""Run one of the fixed read-only queries the UI review agents need, and print the rows.

The review login's password is kept in Windows Credential Manager (via the keyring package), not in
any file or environment variable, so the agents that call this script never see it. Agents may run
this script; they must not read config/.env, print the environment, or query the keyring themselves.

Usage:
    python scripts/review_query.py list                 # the named queries
    python scripts/review_query.py <name> [args...]     # run one, print its rows
    python scripts/review_query.py store                # the owner stores the password once (prompts)

Only the named queries below can run. There is no way to pass SQL in. Each session is read-only and
stops a query after 10 seconds.
"""
import getpass
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SERVICE = "local-agent-read"

# Each query is fixed text. Arguments are checked and passed as parameters, never pasted into the SQL.
# A month argument is YYYY-MM. Add a query here, in a reviewed change, when a lens needs one.
QUERIES = {
    "check_reports": (
        "Latest check reports, newest first.", [],
        "SELECT check_name, run_at, status, findings FROM check_reports ORDER BY run_at DESC LIMIT 20"),
    "problem_runs": (
        "Recent runs that ended with problems.", [],
        "SELECT started_at, status FROM runs WHERE status = 'problems' ORDER BY started_at DESC LIMIT 20"),
    "recent_runs": (
        "The last 15 runs: start, finish and status (is the worker running on schedule?).", [],
        "SELECT started_at, finished_at, status FROM runs ORDER BY started_at DESC LIMIT 15"),
    "data_freshness": (
        "The newest payment received and the newest payment's date, with the count of payments.", [],
        "SELECT MAX(received_at) AS newest_received, MAX(created_at) AS newest_payment_date, COUNT(*) AS payments "
        "FROM transaction_roles"),
    "month_by_role": (
        "Payments in one month (YYYY-MM), by role, the way the app totals them: outgoing side only for spend "
        "and transfers, income's incoming side, saving and investment netted, skipped rows left out.", ["month"],
        "SELECT role, ROUND(COALESCE(SUM(CASE WHEN role = 'income' THEN GREATEST(amount, 0) "
        "WHEN role IN ('saving', 'investment') THEN -amount ELSE GREATEST(-amount, 0) END), 0), 2) AS total, "
        "COUNT(*) AS lines FROM transaction_lines WHERE skipped = FALSE "
        "AND created_at >= to_date(%s, 'YYYY-MM') AND created_at < to_date(%s, 'YYYY-MM') + INTERVAL '1 month' "
        "GROUP BY role ORDER BY role"),
    "month_by_parent": (
        "Payments in one month (YYYY-MM), by parent category and role, totalled as in month_by_role.", ["month"],
        "SELECT p.name AS parent, l.role, ROUND(COALESCE(SUM(CASE WHEN l.role = 'income' THEN GREATEST(l.amount, 0) "
        "WHEN l.role IN ('saving', 'investment') THEN -l.amount ELSE GREATEST(-l.amount, 0) END), 0), 2) AS total, "
        "COUNT(*) AS lines FROM transaction_lines l LEFT JOIN parent_categories p ON p.id = l.parent_id "
        "WHERE l.skipped = FALSE AND l.created_at >= to_date(%s, 'YYYY-MM') "
        "AND l.created_at < to_date(%s, 'YYYY-MM') + INTERVAL '1 month' "
        "GROUP BY p.name, l.role ORDER BY p.name, l.role"),
    "summary_for_month": (
        "The monthly summary that was sent for one month (YYYY-MM), to compare with the dashboard.", ["month"],
        "SELECT period_key, total_spend, total_income, net, total_invested, total_saved, sent_at "
        "FROM summaries WHERE period = 'month' AND period_key = %s"),
    "budget_alerts_recent": (
        "The 30 most recent budget alerts sent: category, month, kind and when.", [],
        "SELECT a.parent_id, p.name AS parent, a.month, a.kind, a.sent_at FROM budget_alerts a "
        "LEFT JOIN parent_categories p ON p.id = a.parent_id ORDER BY a.sent_at DESC LIMIT 30"),
    "label_sources_by_month": (
        "How each classification was made, by month and source (llm, rule, manual, judge and so on).", [],
        "SELECT date_trunc('month', set_at) AS month, source, COUNT(*) AS labels FROM label_events "
        "GROUP BY 1, 2 ORDER BY 1 DESC, 2 LIMIT 80"),
    "flags_by_reason": (
        "Classification flags, counted by reason and by the source of the flagged label.", [],
        "SELECT f.reason, l.source, COUNT(*) AS flags FROM classification_flags f "
        "JOIN label_events l ON l.event_id = f.label_event_id GROUP BY f.reason, l.source ORDER BY 1, 2"),
    "taxonomy_use": (
        "Each active subcategory with how many payments it holds now (zero means nothing is filed there).", [],
        "SELECT p.name AS parent, s.name AS subcategory, COUNT(t.id) AS payments FROM subcategories s "
        "JOIN parent_categories p ON p.id = s.parent_id "
        "LEFT JOIN transaction_roles t ON t.subcategory_id = s.id "
        "WHERE s.archived_at IS NULL GROUP BY p.name, s.name ORDER BY payments, p.name, s.name"),
    "active_subscriptions": (
        "Active subscriptions with their amount and frequency.", [],
        "SELECT name, merchant_name, amount, frequency FROM subscriptions WHERE active ORDER BY name"),
}


def check_args(name, arg_names, argv, sql):
    """Check the arguments and return them in the order the SQL's %s placeholders take them."""
    if len(argv) != len(arg_names):
        sys.exit(f"'{name}' takes {len(arg_names)} argument(s): {', '.join(arg_names) or 'none'}.")
    for arg_name, value in zip(arg_names, argv):
        if arg_name == "month" and not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", value):
            sys.exit("The month must look like 2026-11.")
    # A month query that compares a range uses its month twice; a key lookup uses it once.
    if arg_names == ["month"] and sql.count("%s") == 2:
        return argv * 2
    return list(argv)


def read_settings():
    """Host, port, database and login name from config/.env. None of these is a secret."""
    values = {}
    env_file = ROOT / "config" / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                if key.strip() in {"DB_HOST", "DB_PORT", "DB_NAME", "REVIEW_DB_USER"}:
                    values[key.strip()] = value.strip().strip('"').strip("'")
    for key in ("DB_HOST", "DB_PORT", "DB_NAME", "REVIEW_DB_USER"):
        values.setdefault(key, os.environ.get(key, ""))
    return values


def store_password():
    import keyring
    settings = read_settings()
    login = settings.get("REVIEW_DB_USER")
    if not login:
        sys.exit("REVIEW_DB_USER is not set in config/.env.")
    keyring.set_password(SERVICE, login, getpass.getpass("Review login password: "))
    print("Stored.")


def connect():
    import keyring
    import psycopg
    settings = read_settings()
    login = settings.get("REVIEW_DB_USER")
    password = keyring.get_password(SERVICE, login) if login else None
    if not login or not password:
        sys.exit("The review login is not stored. The owner runs: python scripts/review_query.py store")
    # Errors are reported by class only, so nothing from the connection can echo the password.
    return psycopg.connect(
        host=settings["DB_HOST"], port=settings.get("DB_PORT") or "5432", dbname=settings["DB_NAME"],
        user=login, password=password, connect_timeout=10, autocommit=True,
        options="-c default_transaction_read_only=on -c statement_timeout=10000",
        application_name="review_query",
    )


def main(argv):
    if not argv or argv[0] == "list":
        for name, (description, arg_names, _) in QUERIES.items():
            args = (" " + " ".join(f"<{a}>" for a in arg_names)) if arg_names else ""
            print(f"{name}{args}: {description}")
        return 0
    if argv[0] == "store":
        store_password()
        return 0
    name = argv[0]
    if name not in QUERIES:
        print(f"Unknown query '{name}'. Run with 'list' to see the named queries.")
        return 2
    _, arg_names, sql = QUERIES[name]
    params = check_args(name, arg_names, argv[1:], sql)
    try:
        con = connect()
        with con.cursor() as cur:
            cur.execute(sql, params or None)
            cols = [c.name for c in cur.description]
            rows = cur.fetchall()
        con.close()
    except SystemExit:
        raise
    except Exception as e:  # report the class only
        print(f"Query failed: {type(e).__name__}")
        return 1
    print(" | ".join(cols))
    for row in rows:
        print(" | ".join(str(v) for v in row))
    print(f"({len(rows)} rows)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
