"""Demo mode: the dashboard on invented payments, in one command.

    poetry run python demo/run.py          start the demo database, fill it the first time, open the dashboard
    poetry run python demo/run.py --stop   stop it; the next start begins from empty

Needs Docker. The demo database is its own throwaway Postgres on port 5433, and the dashboard opens
on port 8502, so neither gets in the way of a real setup on 5432 and 8501. It reads demo/demo.env
instead of config/.env and blanks every key and token (demo_env.py), so it can't reach a real
database, Claude, Telegram or Monzo. Pages that need a Claude key, such as Ask, say so instead.
"""
import os
import subprocess
import sys
import time
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "demo"))

from demo_env import DB, point_at_demo  # noqa: E402
import seed  # noqa: E402

COMPOSE = ["docker", "compose", "-f", str(ROOT / "demo" / "docker-compose.yml")]
PORT = "8502"


def _wait_for_postgres(seconds: int = 60) -> None:
    deadline = time.time() + seconds
    while True:
        try:
            psycopg.connect(host=DB["host"], port=DB["port"], user=DB["user"], password=DB["password"],
                            dbname="postgres", connect_timeout=3).close()
            return
        except psycopg.OperationalError:
            if time.time() > deadline:
                raise SystemExit(f"The demo database didn't start within {seconds}s. Is Docker running?")
            time.sleep(1)


def _seeded() -> bool:
    """Whether the demo database is filled. One the seed started but didn't finish is an error, not empty."""
    try:
        with psycopg.connect(host=DB["host"], port=DB["port"], user=DB["user"], password=DB["password"],
                             dbname=DB["dbname"], connect_timeout=3) as con:
            has_payments = bool(con.execute("SELECT 1 FROM transactions_raw LIMIT 1").fetchone())
            finished = bool(con.execute("SELECT to_regclass(%s)", [seed.FINISHED]).fetchone()[0])
    except (psycopg.OperationalError, psycopg.errors.UndefinedTable):
        return False
    if has_payments and not finished:
        raise SystemExit("The last fill of the demo database didn't finish, so it's only partly there. Run "
                         "`demo/run.py --stop` to remove it, then `demo/run.py` to start again.")
    return finished


def main(argv: list[str]) -> int:
    if "--stop" in argv:
        return subprocess.run([*COMPOSE, "down"]).returncode
    point_at_demo()
    subprocess.run([*COMPOSE, "up", "-d"], check=True)
    _wait_for_postgres()
    if not _seeded():
        if seed.main() != 0:
            return 1
    print(f"Demo dashboard on http://localhost:{PORT} (Ctrl+C to stop it; `--stop` to remove the database).")
    return subprocess.run([sys.executable, "-m", "streamlit", "run", str(ROOT / "src" / "dashboard" / "dashboard.py"),
                           "--server.port", PORT, "--server.address", "127.0.0.1",
                           "--client.toolbarMode", "viewer"], env=os.environ).returncode


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
