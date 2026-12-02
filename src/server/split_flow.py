"""The bot's side of splitting a payment, the context-first way: the in-progress split for each chat, the messages it
sends, saving the parts, and sorting each part's words into a category afterwards. split_chat says what each step
says; this module sends it.

main.py sets `bot` and `label_for` at start-up, and routes the split's buttons and typed replies here.
"""
import asyncio
import logging
import threading

import split_chat
from server_db import get_con, record_context, subcategory

log = logging.getLogger(__name__)
PREFIXES = ("split:", "splitadd:", "splitrest:", "splitok:", "splitno:", "splitamt:", "splitundo:")
bot = None         # the TelegramBot, set by main at start-up
label_for = None   # main's one-line label for a payment, set by main at start-up
_drafts: dict = {}   # chat -> {draft, task}: a split in progress, one per chat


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


def _start(chat_id: int, transaction_id: str) -> None:
    con = get_con()
    row = con.execute("SELECT (payload->'data'->>'amount')::BIGINT FROM transactions_raw WHERE id = %s",
                      [transaction_id]).fetchone()
    if not row or row[0] is None:
        _send(chat_id, "That payment isn't in the database any more.")
        return
    _end(chat_id)
    draft = split_chat.Draft(transaction_id, int(row[0]), label_for(con, transaction_id))
    task = asyncio.create_task(_timeout(chat_id, transaction_id))
    _drafts[chat_id] = {"draft": draft, "task": task}
    text, markup = split_chat.ask_context(draft)
    _send(chat_id, text, markup)


def callback(chat_id: int, data: str) -> None:
    """The split's buttons: split:<payment> to start, then splitadd, splitrest, splitamt, splitundo, splitok, splitno."""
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
    elif action == "splitamt":
        text, markup = split_chat.take_pence(draft, int(arg))
        _send(chat_id, text, markup)
    elif action == "splitundo":
        text, markup = split_chat.undo(draft)
        _send(chat_id, text, markup)
    elif action == "splitadd":
        text, markup = split_chat.ask_context(draft)
        _send(chat_id, text, markup)
    elif action == "splitrest":
        draft.rest_next = True
        text, markup = split_chat.ask_context(draft)
        _send(chat_id, text, markup)
    elif action == "splitok":
        _save(chat_id, transaction_id, draft)


def _save(chat_id: int, transaction_id: str, draft) -> None:
    """Save the parts as typed, then sort their words into categories in the background, so the reply isn't
    held up by the classifier."""
    from splits import save_context_split
    con = get_con()
    context = "Split: " + ", ".join(p.context for p in draft.parts)
    try:
        # One save: the split and its context go in together, or not at all, so a retry can't duplicate it.
        event_id = save_context_split(con, transaction_id, draft.parts, "telegram",
                                      record=lambda c: record_context(c, transaction_id, context, source="telegram"))
    except ValueError as e:
        _send(chat_id, f"Couldn't save the split: {e}")
        return
    except Exception as e:
        log.error(f"Failed to save a split of {transaction_id}: {e}", exc_info=True)
        _send(chat_id, "Something went wrong saving the split. Nothing was saved, so you can try again.")
        return
    _end(chat_id)
    _send(chat_id, "✅ Saved. Sorting each part into a category…")
    threading.Thread(target=_classify_later, args=(chat_id, transaction_id, list(draft.parts), event_id),
                     daemon=True).start()


def _classify_later(chat_id: int, transaction_id: str, parts: list, saved_event_id: int) -> None:
    """Sort the saved parts' words into categories, save the result, and say where each part went. If the
    payment was split again while this ran, the sort isn't saved (see split_classify.sort_saved_split)."""
    import app_config
    import anthropic
    from split_classify import sort_saved_split
    con = get_con()
    try:
        key = app_config.anthropic_key()
        if not key:
            _send(chat_id, "I can't sort the parts into categories without an Anthropic key, so they're in "
                           "Unclassified for now.")
            return
        placed = sort_saved_split(con, transaction_id, parts, "telegram", anthropic.Anthropic(api_key=key),
                                  saved_event_id)
        if placed is None:
            _send(chat_id, "The split was changed again while its parts were being sorted, so this sort wasn't "
                           "kept. The newer split is the one saved.")
            return
        lines = []
        for line in placed:
            if line.subcategory_id is None:
                where = "Unclassified (reword it on the dashboard to sort it again)"
            else:
                _, category, name = subcategory(con, line.subcategory_id) or (None, "?", "?")
                where = f"{category} › {name}"
            lines.append(f"{split_chat._escape(line.context)}  {split_chat.money(line.pence)} → {split_chat._escape(where)}")
        _send(chat_id, "Sorted:\n" + "\n".join(lines))
    except Exception as e:
        log.error(f"Failed to sort the parts of {transaction_id}: {e}", exc_info=True)
        _send(chat_id, "Saved, but sorting the parts failed. They're in Unclassified; try again from the dashboard.")


def text(chat_id: int, message: str) -> None:
    """A typed message while a split is in progress: the words for a part, or its amount."""
    draft = _drafts[chat_id]["draft"]
    if draft.step == "context":
        reply, markup = split_chat.take_context(draft, message)
    elif draft.step == "amount":
        reply, markup = split_chat.take_amount(draft, message)
    else:
        reply, markup = "Tap ✅ Save or Cancel above.", None
    _send(chat_id, reply, markup)


def active(chat_id: int) -> bool:
    """Whether this chat has a split in progress."""
    return chat_id in _drafts
