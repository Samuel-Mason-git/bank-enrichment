"""Backups: a copy of the whole database, as Parquet files and a manifest, kept in a folder you choose, plus the daily copy's source. Taken on demand, before risky changes, and by the pipeline's own runs."""
import io
import json
import logging
import os
import shutil
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from database_functions import get_con, get_setting, set_setting
log = logging.getLogger("database_functions")


# ── "Back up now" ─────────────────────────────────────────────────────────────
#
# Looking after the data is the database's job, not the app's (back it up
# however you run it). This is only a manual "save a copy of everything
# before I try something", from the Settings page: every table as a Parquet
# file in a folder of its own, under BACKUP_DIR. It is never run automatically.

BACKUPS_KEPT = 10
MANIFEST_NAME = "manifest.json"

# Every table there is, so a backup is the whole of it. The views are left out:
# they store nothing, and come back with sql/postgres/schema.sql.
BACKUP_TABLES = [
    "transactions_raw", "transaction_updates", "context_events", "label_events",
    "parent_categories", "subcategories", "category_roles",
    "rules", "rule_suggestions", "taxonomy_proposals", "category_proposals",
    "judge_reviews", "subscriptions", "summaries",
    "budgets", "budget_alerts", "subscription_alerts", "unusual_payment_alerts",
    "app_settings", "settings_changes", "prompt_versions",
    "runs", "log_events", "llm_calls", "split_events", "check_reports",
    "classification_flags", "taxonomy_changes",
]


BACKUP_DIR_SETTING = "backup_dir"


class BackupDirError(ValueError):
    """A backup folder that can't be used, with a message to show."""


def default_backup_dir() -> Path:
    return Path.home() / "bank-enrichment-backups"


def backup_dir() -> Path:
    """Where backups go: the folder chosen on the Settings page, else BACKUP_DIR,
    else ~/bank-enrichment-backups. A problem reading the choice never stops a backup."""
    try:
        chosen = get_setting(BACKUP_DIR_SETTING)
    except Exception:
        chosen = None
    if chosen:
        return Path(chosen)
    return Path(os.getenv("BACKUP_DIR") or default_backup_dir())


def set_backup_dir(path: str) -> Path:
    """Save the folder backups go to. It must be a full path on this machine
    (for WSL, /mnt/c/... or /home/...), and it's created if it's missing. Raises
    BackupDirError with a message to show if it can't be used."""
    text = (path or "").strip()
    if not text:
        raise BackupDirError("Type the folder's full path first.")
    folder = Path(text).expanduser()
    if not folder.is_absolute():
        raise BackupDirError(
            "That's not a full path. Start from the root, e.g. /mnt/c/Users/you/Backups for a folder on "
            "your Windows drive, or /home/you/backups inside WSL.")
    try:
        folder.mkdir(parents=True, exist_ok=True)
        probe = folder / ".bank-enrichment-write-test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError as e:
        raise BackupDirError(f"Can't write to {folder}: {e.strerror or e}") from e
    set_setting(BACKUP_DIR_SETTING, str(folder))
    return folder


def reset_backup_dir() -> None:
    """Back to BACKUP_DIR, or the default folder."""
    set_setting(BACKUP_DIR_SETTING, None)


def list_backups() -> list[Path]:
    """Newest first. Names sort chronologically, so no stat() call is needed."""
    root = backup_dir()
    if not root.is_dir():
        return []
    return sorted((p for p in root.iterdir() if p.is_dir()), reverse=True)


def backup_db(reason: str = "manual") -> Path:
    """Save every table to backups/<timestamp>_<reason>/ as Parquet, keeping
    the most recent BACKUPS_KEPT. Readable by DuckDB, pandas or anything else.
    JSON columns are saved as their JSON text."""
    import pandas as pd  # only the dashboard backs up; the pipeline never loads pandas
    con = get_con()
    # ':' is not a legal filename character on Windows, so this is a flattened
    # timestamp rather than an ISO one.
    stamp = time.strftime("%Y%m%d-%H%M%S")
    safe_reason = "".join(c if c.isalnum() or c in "-_" else "-" for c in reason)[:40]
    target = backup_dir() / f"{stamp}_{safe_reason}"
    suffix = 1
    while target.exists():
        suffix += 1
        target = backup_dir() / f"{stamp}_{safe_reason}-{suffix}"
    target.mkdir(parents=True)
    for table in BACKUP_TABLES:
        cur = con.execute(f"SELECT * FROM {table}")
        columns = [c.name for c in cur.description]
        rows = [[json.dumps(v) if isinstance(v, (dict, list)) else v for v in row] for row in cur.fetchall()]
        pd.DataFrame(rows, columns=columns, dtype=object).to_parquet(target / f"{table}.parquet", index=False)
    _write_manifest(target, reason)
    log.info(f"Backed up database to {target}")
    _prune_backups()
    return target


def _write_manifest(target: Path, reason: str) -> None:
    """Record what the backup actually contains, so the Settings page can say
    'this one holds 1,240 transactions covering 2025-01 to 2026-08' without
    opening every file to count. A manifest that fails to write must not fail
    the backup -- the data is the thing that matters."""
    con = get_con()
    try:
        row = con.execute(
            "SELECT COUNT(*), COUNT(llm_category), MIN(created_at), MAX(created_at) FROM transactions"
        ).fetchone()
        manifest = {
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "reason": reason,
            "transactions": row[0],
            "classified": row[1],
            "earliest": str(row[2])[:10] if row[2] else None,
            "latest": str(row[3])[:10] if row[3] else None,
            "parent_categories": con.execute(
                "SELECT COUNT(*) FROM parent_categories WHERE archived_at IS NULL").fetchone()[0],
            "subcategories": con.execute(
                "SELECT COUNT(*) FROM subcategories WHERE archived_at IS NULL").fetchone()[0],
            "subscriptions": con.execute("SELECT COUNT(*) FROM subscriptions").fetchone()[0],
        }
        (target / MANIFEST_NAME).write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    except Exception as e:
        log.warning(f"Could not write backup manifest for {target}: {e}")


def read_backup_manifest(path: Path) -> dict:
    """Empty dict for a backup without a manifest -- it should still list,
    just without the detail."""
    try:
        return json.loads((path / MANIFEST_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def backup_size_bytes(path: Path) -> int:
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


def delete_backup(path: Path | str) -> None:
    """Delete one backup folder.

    This ends in rmtree() on a path that arrives from a UI control, so the
    target is resolved and checked to be a direct child of backups/ first --
    anything else (a symlink out, a traversal, the backups directory itself)
    is refused rather than deleted."""
    target = Path(path).resolve()
    root = backup_dir().resolve()
    if not target.is_dir() or target.parent != root:
        raise ValueError(f"Refusing to delete {path}: not a backup folder inside {root}")
    shutil.rmtree(target)
    log.info(f"Deleted backup {target}")


def _prune_backups() -> None:
    """Keep only the newest BACKUPS_KEPT backups. Failing to delete an old one
    is logged, never raised: a stale backup left on disk is harmless."""
    for old in list_backups()[BACKUPS_KEPT:]:
        try:
            shutil.rmtree(old)
            log.info(f"Pruned old backup {old}")
        except OSError as e:
            log.warning(f"Could not prune old backup {old}: {e}")


# ── Download ──────────────────────────────────────────────────────

def backup_zip(path: Path) -> bytes:
    """One backup folder as a zip, its files at the top level."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(path.iterdir()):
            if f.is_file():
                z.write(f, arcname=f.name)
    return buf.getvalue()
