"""Recurring payments the user has confirmed: the list, adding, editing, switching on and off, and deleting."""

from database_functions import _now, _rows, get_con, insert_with_next_id


def get_subscriptions() -> list[dict]:
    return _rows("SELECT * FROM subscriptions ORDER BY active DESC, name ASC")


def upsert_subscription(name: str, amount: float, frequency: str, merchant_name: str | None = None,
                        match_field: str | None = None, match_type: str | None = None) -> int:
    """`merchant_name` is the text its payments are found by (the name, if none); `match_field` and
    `match_type` say where and how to look (outgoings.MATCH_FIELDS, MATCH_TYPES; None is the default)."""
    con = get_con()
    return insert_with_next_id(
        con,
        """INSERT INTO subscriptions (id, name, merchant_name, amount, frequency, active, created_at,
                                      match_field, match_type)
           VALUES ((SELECT COALESCE(MAX(id), 0) + 1 FROM subscriptions), %s, %s, %s, %s, TRUE, %s, %s, %s)
           RETURNING id""",
        [name, merchant_name, amount, frequency, _now(), match_field, match_type], "subscriptions",
    )


def update_subscription(sub_id: int, name: str, amount: float, frequency: str, merchant_name: str | None = None,
                        match_field: str | None = None, match_type: str | None = None) -> None:
    get_con().execute(
        """UPDATE subscriptions SET name = %s, merchant_name = %s, amount = %s, frequency = %s,
                                    match_field = %s, match_type = %s WHERE id = %s""",
        [name, merchant_name, amount, frequency, match_field, match_type, sub_id]
    )


def toggle_subscription(sub_id: int) -> None:
    get_con().execute("UPDATE subscriptions SET active = NOT active WHERE id = %s", [sub_id])


def delete_subscription(sub_id: int) -> None:
    get_con().execute("DELETE FROM subscriptions WHERE id = %s", [sub_id])
