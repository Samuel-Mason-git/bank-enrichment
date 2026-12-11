"""Editing the taxonomy from the dashboard's Settings page: renaming, moving, archiving and wiping categories, and their roles. Labels point at ids, so a change here is one row and every transaction follows."""

from psycopg.types.json import Jsonb

from database_functions import _now, get_con
from period_totals import _validate_role


def _clear_labels_where(condition: str, params: list, keep_parent: bool = False) -> int:
    """A cleared label (or, with keep_parent, a parent-only one) for every
    labelled transaction matching `condition` on the transactions view."""
    con = get_con()
    count = con.execute(f"SELECT COUNT(*) FROM transactions WHERE {condition}", params).fetchone()[0]
    con.execute(
        f"""INSERT INTO label_events (txn_id, parent_id, subcategory_id, source, set_at, by_owner)
            SELECT id, {'parent_id' if keep_parent else 'NULL'}, NULL, 'manual', %s, FALSE
            FROM transactions WHERE {condition} ORDER BY id""",
        [_now(), *params],
    )
    return count
def _log_change(kind: str, subcategory_id: int, old: dict, new: dict | None = None, merged_into_id: int | None = None) -> None:
    """Record one change to a subcategory in taxonomy_changes (append-only), with the payments labelled with it
    right now, so the labels it moved can be listed apart from the classifier's errors. Call before the change.
    Writes nothing to the categories, labels or payments themselves."""
    con = get_con()
    txn_ids = [r[0] for r in con.execute(
        "SELECT id FROM transactions WHERE subcategory_id = %s ORDER BY id", [subcategory_id]).fetchall()]
    new = new or {}
    con.execute(
        """INSERT INTO taxonomy_changes (changed_at, kind, subcategory_id, old_name, new_name, old_parent_id,
                                         new_parent_id, merged_into_id, txn_ids)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        [_now(), kind, subcategory_id, old.get("name"), new.get("name"), old.get("parent_id"),
         new.get("parent_id"), merged_into_id, Jsonb(txn_ids)],
    )


def _subcategory(subcategory_id: int) -> dict:
    row = get_con().execute("SELECT name, parent_id FROM subcategories WHERE id = %s", [subcategory_id]).fetchone()
    return {"name": row[0], "parent_id": row[1]} if row else {}


def rename_parent(parent_id: int, name: str) -> None:
    get_con().execute("UPDATE parent_categories SET name = %s WHERE id = %s", [name, parent_id])
def wipe_parent_labels(parent_id: int) -> int:
    """Clear the labels of every transaction under a parent, so they're
    classified again. The categories themselves stay."""
    return _clear_labels_where("parent_id = %s", [parent_id])
def delete_parent(parent_id: int) -> int:
    """Archive a parent and all its subcategories, and clear the labels of the
    transactions under them. Their role overrides go too. Returns how many
    transactions were cleared."""
    con = get_con()
    for (sid,) in con.execute("SELECT id FROM subcategories WHERE parent_id = %s AND archived_at IS NULL ORDER BY id",
                              [parent_id]).fetchall():
        _log_change("delete", sid, _subcategory(sid))
    cleared = _clear_labels_where("parent_id = %s", [parent_id])
    con.execute(
        "DELETE FROM category_roles WHERE parent_id = %s OR subcategory_id IN "
        "(SELECT id FROM subcategories WHERE parent_id = %s)", [parent_id, parent_id]
    )
    con.execute("UPDATE subcategories SET archived_at = %s WHERE parent_id = %s AND archived_at IS NULL",
                [_now(), parent_id])
    con.execute("UPDATE parent_categories SET archived_at = %s WHERE id = %s", [_now(), parent_id])
    return cleared
def delete_subcategory(subcategory_id: int) -> int:
    """Archive a subcategory. Its transactions keep their parent but lose the
    subcategory, as deleting one always has. Returns how many were affected."""
    con = get_con()
    _log_change("delete", subcategory_id, _subcategory(subcategory_id))
    cleared = _clear_labels_where("subcategory_id = %s", [subcategory_id], keep_parent=True)
    con.execute("DELETE FROM category_roles WHERE subcategory_id = %s", [subcategory_id])
    con.execute("UPDATE subcategories SET archived_at = %s WHERE id = %s", [_now(), subcategory_id])
    return cleared
def edit_subcategory(subcategory_id: int, name: str, parent_id: int) -> None:
    """Rename a subcategory and/or move it under another parent. Its
    transactions follow on their own (the view takes a label's parent from its
    subcategory), and so does any role override."""
    con = get_con()
    before = _subcategory(subcategory_id)
    if before and before["name"] != name:
        _log_change("rename", subcategory_id, before, {"name": name, "parent_id": parent_id})
    elif before and before["parent_id"] != parent_id:
        _log_change("move", subcategory_id, before, {"name": name, "parent_id": parent_id})
    con.execute("UPDATE subcategories SET name = %s, parent_id = %s WHERE id = %s", [name, parent_id, subcategory_id])
    con.execute("UPDATE category_roles SET parent_id = %s WHERE subcategory_id = %s", [parent_id, subcategory_id])
def move_all_transactions(from_subcategory_id: int, to_subcategory_id: int) -> int:
    """Relabel every transaction in one subcategory into another. Returns how many moved."""
    con = get_con()
    _log_change("merge", from_subcategory_id, _subcategory(from_subcategory_id), merged_into_id=to_subcategory_id)
    parent_id = con.execute("SELECT parent_id FROM subcategories WHERE id = %s", [to_subcategory_id]).fetchone()[0]
    count = con.execute("SELECT COUNT(*) FROM transactions WHERE subcategory_id = %s",
                        [from_subcategory_id]).fetchone()[0]
    con.execute(
        """INSERT INTO label_events (txn_id, parent_id, subcategory_id, source, model, set_at, by_owner)
           SELECT id, %s, %s, 'manual', 'manual', %s, FALSE FROM transactions WHERE subcategory_id = %s ORDER BY id""",
        [parent_id, to_subcategory_id, _now(), from_subcategory_id],
    )
    return count
def wipe_taxonomy() -> int:
    """Clear every label and archive every category, for starting the taxonomy
    again from scratch. The default one is seeded on the next start. Returns
    how many transactions were cleared."""
    con = get_con()
    cleared = _clear_labels_where("llm_category IS NOT NULL", [])
    con.execute("DELETE FROM category_roles")
    con.execute("UPDATE subcategories SET archived_at = %s WHERE archived_at IS NULL", [_now()])
    con.execute("UPDATE parent_categories SET archived_at = %s WHERE archived_at IS NULL", [_now()])
    return cleared
def set_parent_role(parent_id: int, role: str) -> None:
    """Set the role for an entire parent category (its subcategories inherit
    this unless they have their own override)."""
    _validate_role(role)
    con = get_con()
    con.execute("DELETE FROM category_roles WHERE parent_id = %s AND subcategory_id IS NULL", [parent_id])
    con.execute(
        "INSERT INTO category_roles (parent_id, subcategory_id, role) VALUES (%s, NULL, %s)",
        [parent_id, role]
    )
def set_subcategory_role(sub_id: int, role: str | None) -> None:
    """Set a role override for one subcategory, or clear it (role=None) to
    fall back to inheriting its parent's role."""
    con = get_con()
    con.execute("DELETE FROM category_roles WHERE subcategory_id = %s", [sub_id])
    if role is not None:
        _validate_role(role)
        parent_id = con.execute("SELECT parent_id FROM subcategories WHERE id = %s", [sub_id]).fetchone()[0]
        con.execute(
            "INSERT INTO category_roles (parent_id, subcategory_id, role) VALUES (%s, %s, %s)",
            [parent_id, sub_id, role]
        )
