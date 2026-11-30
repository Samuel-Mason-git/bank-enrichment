"""Recurring payments the user has confirmed: the list, adding, editing, switching on and off, and deleting."""

from database_functions import _now, _rows, get_con, insert_with_next_id


def get_subscriptions() -> list[dict]:
    return _rows("SELECT * FROM subscriptions ORDER BY active DESC, name ASC")


def upsert_subscription(name: str, amount: float, frequency: str, merchant_name: str | None = None) -> int:
    con = get_con()
    return insert_with_next_id(
        con,
        """INSERT INTO subscriptions (id, name, merchant_name, amount, frequency, active, created_at)
           VALUES ((SELECT COALESCE(MAX(id), 0) + 1 FROM subscriptions), %s, %s, %s, %s, TRUE, %s) RETURNING id""",
        [name, merchant_name, amount, frequency, _now()], "subscriptions",
    )


def update_subscription(sub_id: int, name: str, amount: float, frequency: str, merchant_name: str | None = None) -> None:
    get_con().execute(
        "UPDATE subscriptions SET name = %s, merchant_name = %s, amount = %s, frequency = %s WHERE id = %s",
        [name, merchant_name, amount, frequency, sub_id]
    )


def toggle_subscription(sub_id: int) -> None:
    get_con().execute("UPDATE subscriptions SET active = NOT active WHERE id = %s", [sub_id])


def delete_subscription(sub_id: int) -> None:
    get_con().execute("DELETE FROM subscriptions WHERE id = %s", [sub_id])
