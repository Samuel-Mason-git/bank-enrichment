"""Point this process at the demo database and nothing else, before any of the app is imported.

The app reads config/.env, but a value already in the environment wins, and anything not in
demo.env would otherwise still come from it. So demo mode names demo.env as the file to read
instead (app_config's BANK_ENRICHMENT_ENV_FILE) and also blanks everything that could reach the
outside world, in case it's set in the shell.
"""
import os
import tempfile
from pathlib import Path

DEMO_DIR = Path(__file__).resolve().parent
ENV_FILE = DEMO_DIR / "demo.env"
DB = dict(host="127.0.0.1", port="5433", user="postgres", password="demo", dbname="demo_bank_enrichment")

# Every setting that reaches Claude, Telegram, Monzo, another database login or storage elsewhere.
BLANKED = ("ANTHROPIC_API_KEY", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "TELEGRAM_WEBHOOK_SECRET",
           "MONZO_CLIENT_ID", "MONZO_CLIENT_SECRET", "MONZO_WEBHOOK_SECRET", "MONZO_LOGIN_USER",
           "MONZO_LOGIN_PASSWORD", "AGENT_DB_USER", "AGENT_DB_PASSWORD", "BRONZE_DESTINATION",
           "BRONZE_FOLDER", "BRONZE_KEEP", "BRONZE_S3_ENDPOINT", "BRONZE_S3_BUCKET", "BRONZE_S3_PREFIX",
           "BRONZE_S3_KEY_ID", "BRONZE_S3_SECRET", "BACKUP_DIR")
# Log files go here rather than to LOG_DIR or the repo's logs/, which a real setup uses.
LOG_DIR = Path(tempfile.gettempdir()) / "bank-enrichment-demo-logs"


def point_at_demo() -> None:
    assert DB["dbname"].startswith("demo_"), "demo mode only ever uses a demo_ database"
    os.environ["BANK_ENRICHMENT_ENV_FILE"] = str(ENV_FILE)
    os.environ.update({"DB_HOST": DB["host"], "DB_PORT": DB["port"], "DB_USER": DB["user"],
                       "DB_PASSWORD": DB["password"], "DB_NAME": DB["dbname"]})
    for name in BLANKED:
        os.environ[name] = ""
    os.environ["LOG_DIR"] = str(LOG_DIR)
