"""The bot's side of splitting a payment: the in-progress split for each chat, the messages it sends, and
saving the result. What each step says and which buttons it shows is in split_chat; this module sends them.

main.py sets `bot` and `label_for` at start-up, and routes the split's buttons and typed replies here.
"""
import asyncio
import logging

import split_chat
from server_db import (get_con, get_quick_categories, payload, recent_split_subcategories, set_split, subcategory,
                       subcategory_options)

log = logging.getLogger(__name__)
PREFIXES = ("split:", "splitcat:", "splitadd:", "splitrest:", "splitok:", "splitno:", "splitamt:", "splitundo:",
            "splitmore:")
bot = None         # the TelegramBot, set by main at start-up
label_for = None   # main's one-line label for a payment, set by main at start-up
_drafts: dict = {}   # chat -> {draft, quick, task}: a split in progress, one per chat


async def _timeout(chat_id: int, transaction_id: str):
    await asyncio.sleep(split_chat.SESSION_MINUTES * 60)
    entry = _drafts.get(chat_id)
    if entry and entry["draft"].txn_id == transaction_id:
        del _drafts[chat_id]
        if bot:
            bot.send_message(chat_id, "⏱ Split session expired. Tap ✂️ Split on the payment to start again.")


def _send(chat_id: int, text: str, markup: dict | None = None) -> None:
    if bot:
        bot.send_message(chat_id, text, reply_markup=markup)


def _end(chat_id: int) -> None:
    entry = _drafts.pop(chat_id, None)
    if entry and entry.get("task"):
        entry["task"].cancel()


def _quick_for(con, merchant: str | None) -> list[dict]:
    """The first buttons: what this merchant has been split into or filed under, then the categories used in
    recent splits, without repeats."""
    seen: set[int] = set()
    out: list[dict] = []
    for q in list(get_quick_categories(merchant)) + list(recent_split_subcategories(con)):
        if q["id"] not in seen:
            seen.add(q["id"])
            out.append(q)
    return out[:split_chat.SEARCH_LIMIT]


def _start(chat_id: int, transaction_id: str) -> None:
    con = get_con()
    row = con.execute("SELECT (payload->'data'->>'amount')::BIGINT FROM transactions_raw WHERE id = %s",
                      [transaction_id]).fetchone()
    if not row or row[0] is None:
        _send(chat_id, "That payment isn't in the database any more.")
        return
    _end(chat_id)
    merchant = ((payload(con, transaction_id) or {}).get("data", {}).get("merchant") or {}).get("name")
    quick = _quick_for(con, merchant)
    draft = split_chat.Draft(transaction_id, int(row[0]), label_for(con, transaction_id))
    task = asyncio.create_task(_timeout(chat_id, transaction_id))
    _drafts[chat_id] = {"draft": draft, "quick": quick, "task": task}
    text, markup = split_chat.ask_category(draft, quick)
    _send(chat_id, text, markup)


def callback(chat_id: int, data: str) -> None:
    """The split's buttons: split:<payment> to start, then splitcat, splitadd, splitrest, splitok, splitno."""
    action, _, rest = data.partition(":")
    transaction_id, _, arg = rest.partition(":")
    if action == "split":
        _start(chat_id, transaction_id)
        return
    entry = _drafts.get(chat_id)
    if not entry or entry["draft"].txn_id != transaction_id:
        _send(chat_id, "That split has ended. Tap ✂️ Split on the payment to start again.")
        return
    draft = entry["draft"]
    if action == "splitno":
        _end(chat_id)
        _send(chat_id, "Split cancelled. Nothing was changed.")
    elif action == "splitcat":
        found = subcategory(get_con(), int(arg))
        if not found:
            _send(chat_id, "That category doesn't exist any more. Pick another.")
            return
        parent_id, category, name = found
        option = {"label": f"{category} › {name}", "parent_id": parent_id, "subcategory_id": int(arg)}
        text, markup = split_chat.choose(draft, option)
        _send(chat_id, text, markup)
    elif action == "splitamt":
        text, markup = split_chat.take_pence(draft, int(arg))
        _send(chat_id, text, markup)
    elif action == "splitundo":
        text, markup = split_chat.undo(draft, entry["quick"])
        _send(chat_id, text, markup)
    elif action == "splitmore":
        text, markup = split_chat.search(draft, draft.query, subcategory_options(get_con()), offset=int(arg))
        _send(chat_id, text, markup)
    elif action == "splitadd":
        text, markup = split_chat.ask_category(draft, entry["quick"])
        _send(chat_id, text, markup)
    elif action == "splitrest":
        draft.rest_next = True
        text, markup = split_chat.ask_category(draft, entry["quick"])
        _send(chat_id, text, markup)
    elif action == "splitok":
        try:
            set_split(get_con(), transaction_id, [line.as_json() for line in draft.parts], "telegram")
        except ValueError as e:
            _send(chat_id, f"Couldn't save the split: {e}")
            return
        except Exception as e:
            log.error(f"Failed to save a split of {transaction_id}: {e}", exc_info=True)
            _send(chat_id, "Something went wrong saving the split. Try again.")
            return
        _end(chat_id)
        lines = split_chat.summary_lines(draft)
        _send(chat_id, "✅ Split saved:\n" + lines)


def text(chat_id: int, text: str) -> None:
    """A typed message while a split is in progress: a search for a category, or an amount for one."""
    draft = _drafts[chat_id]["draft"]
    if draft.step == "category":
        reply, markup = split_chat.search(draft, text, subcategory_options(get_con()))
    elif draft.step == "amount":
        reply, markup = split_chat.take_amount(draft, text)
    else:
        reply, markup = "Tap ✅ Confirm or Cancel above.", None
    _send(chat_id, reply, markup)


def active(chat_id: int) -> bool:
    """Whether this chat has a split in progress."""
    return chat_id in _drafts
