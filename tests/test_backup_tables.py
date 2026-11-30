"""The bronze copy and backups write out every table in the schema. A table added to the schema but not
to BACKUP_TABLES would be silently left out of every copy, so this fails until it's listed."""
import re
from pathlib import Path

import backups

SCHEMA = Path(__file__).parent.parent / "sql" / "postgres" / "schema.sql"


def test_every_table_in_the_schema_is_backed_up():
    schema_tables = set(re.findall(r"^CREATE TABLE IF NOT EXISTS (\w+)", SCHEMA.read_text(encoding="utf-8"),
                                   re.MULTILINE))
    assert schema_tables, "found no tables in the schema"
    assert set(backups.BACKUP_TABLES) == schema_tables


def test_no_table_is_listed_twice():
    assert len(backups.BACKUP_TABLES) == len(set(backups.BACKUP_TABLES))
