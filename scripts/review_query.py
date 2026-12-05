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
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SERVICE = "bank-enrichment-review"

# Each query is fixed text. Add a query here, in a reviewed change, when a lens needs one.
QUERIES = {
    "check_reports": (
        "Latest check reports, newest first.",
        "SELECT check_name, run_at, status, findings FROM check_reports ORDER BY run_at DESC LIMIT 20",
        [],
    ),
    "problem_runs": (
        "Recent runs that ended with problems.",
        "SELECT started_at, status FROM runs WHERE status = 'problems' ORDER BY started_at DESC LIMIT 20",
        [],
    ),
}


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
        for name, (description, _, _) in QUERIES.items():
            print(f"{name}: {description}")
        return 0
    if argv[0] == "store":
        store_password()
        return 0
    name = argv[0]
    if name not in QUERIES:
        print(f"Unknown query '{name}'. Run with 'list' to see the named queries.")
        return 2
    _, sql, _ = QUERIES[name]
    try:
        con = connect()
        with con.cursor() as cur:
            cur.execute(sql)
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
