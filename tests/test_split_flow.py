"""A whole split, through the bot's side: tap Split, pick categories, type an amount, give the rest to the last
category, confirm. The messages are recorded instead of sent, and the saved split is checked in the database."""
import split_flow
from tests.local_helpers import ensure_category, insert_transaction

TXN = "tesco"


class Recorder:
    def __init__(self):
        self.sent = []

    def send_message(self, chat_id, text, reply_markup=None):
        self.sent.append((text, reply_markup))


def _setup(db, monkeypatch):
    rec = Recorder()
    monkeypatch.setattr(split_flow, "bot", rec)
    monkeypatch.setattr(split_flow, "label_for", lambda con, txn: "Tesco")
    monkeypatch.setattr(split_flow, "get_con", lambda: db)
    monkeypatch.setattr(split_flow, "get_quick_categories", lambda merchant: [{"id": 1, "subcategory": "Groceries"}])
    # The expiry timer needs a running event loop; the tests don't run one, so the timer is skipped here.
    monkeypatch.setattr(split_flow.asyncio, "create_task", lambda coro: coro.close())
    ensure_category(db, "Personal Care & Consumables", "Toiletries")
    parent, groceries = ensure_category(db, "Food & Drink", "Groceries")
    _, coffee = ensure_category(db, "Food & Drink", "Coffee Shops")
    insert_transaction(db, TXN, amount=-50.0, description="Tesco", merchant_name="Tesco",
                       created_at="2026-08-10 12:00:00")
    return rec, groceries, coffee


def test_a_split_from_tap_to_saved(db, monkeypatch):
    rec, groceries, coffee = _setup(db, monkeypatch)
    chat = 12345
    split_flow.callback(chat, f"split:{TXN}")
    assert split_flow.active(chat) and "to split" in rec.sent[-1][0]

    split_flow.callback(chat, f"splitcat:{TXN}:{groceries}")
    assert any(b["callback_data"].startswith("splitamt:") for row in rec.sent[-1][1]["inline_keyboard"] for b in row)

    split_flow.text(chat, "30")
    assert "£20.00 left" in rec.sent[-1][0]

    split_flow.callback(chat, f"splitrest:{TXN}")
    split_flow.callback(chat, f"splitcat:{TXN}:{coffee}")
    assert "Save this split?" in rec.sent[-1][0] and "Coffee" in rec.sent[-1][0]

    split_flow.callback(chat, f"splitok:{TXN}")
    assert rec.sent[-1][0].startswith("✅ Split saved")
    assert not split_flow.active(chat)
    rows = db.execute("SELECT source, lines FROM split_events WHERE txn_id = %s", [TXN]).fetchall()
    assert rows[0][0] == "telegram"
    assert sorted(line["pence"] for line in rows[0][1]) == [2000, 3000]


def test_cancel_saves_nothing(db, monkeypatch):
    rec, groceries, _ = _setup(db, monkeypatch)
    chat = 12345
    split_flow.callback(chat, f"split:{TXN}")
    split_flow.callback(chat, f"splitno:{TXN}")
    assert not split_flow.active(chat)
    assert db.execute("SELECT count(*) FROM split_events WHERE txn_id = %s", [TXN]).fetchone()[0] == 0


def test_a_button_from_an_old_split_is_told_it_has_ended(db, monkeypatch):
    rec, groceries, _ = _setup(db, monkeypatch)
    split_flow.callback(12345, f"splitcat:{TXN}:{groceries}")
    assert "has ended" in rec.sent[-1][0]
