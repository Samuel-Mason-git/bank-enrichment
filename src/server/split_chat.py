"""Splitting a payment in Telegram, one question at a time: pick a category, then say how much of the payment
it is, and repeat. Taps mostly; a typed amount or a typed search is the other way in.

The steps here work out what to say and which buttons to show. They don't send anything: split_flow.py sends
the messages, and the rules are the same ones the dashboard uses (src/pipeline/splits.py).

A draft lives in memory for SESSION_MINUTES. If the server restarts, an unfinished split just starts again.
"""
import splits
from splits import Line, SplitError

SESSION_MINUTES = 10
SEARCH_LIMIT = 8
QUICK_AMOUNTS = (500, 1000, 2000, 5000)   # pence: the one-tap amounts offered for a category


def money(pence: int) -> str:
    return f"£{pence / 100:,.2f}"


def summary_lines(draft) -> str:
    """Each part on its own line: its category and amount."""
    return "\n".join(f"{name}  {money(line.pence)}" for name, line in zip(draft.part_names, draft.parts))


class Draft:
    """One payment being split: its parts so far, and the step the chat is on."""

    def __init__(self, txn_id: str, total_pence: int, label: str):
        self.txn_id = txn_id
        self.total_pence = abs(total_pence)
        self.label = label
        self.parts: list[Line] = []
        self.part_names: list[str] = []
        self.step = "category"           # category -> amount -> (category or confirm)
        self.chosen: dict | None = None  # the category waiting for its amount
        self.rest_next = False           # the next category takes whatever is left
        self.query = ""                  # the last search, so "Show more" can carry on from it

    def left(self) -> int:
        return self.total_pence - sum(p.pence for p in self.parts)


def _button(text: str, data: str) -> dict:
    return {"text": text, "callback_data": data}


def status(draft: Draft) -> str:
    """The payment, the parts so far and what's left. Shown at the top of every step, so the question never
    needs the earlier messages to make sense."""
    head = f"<b>{_escape(draft.label)}</b> · {money(draft.total_pence)}"
    if not draft.parts:
        return f"{head}\n<i>{money(draft.left())} to split</i>"
    parts = "\n".join(f"✓ {name}  {money(line.pence)}" for name, line in zip(draft.part_names, draft.parts))
    return f"{head}\n{parts}\n<i>{money(draft.left())} left</i>"


def ask_category(draft: Draft, quick: list[dict]) -> tuple[str, dict]:
    """The question for the next category: the quick picks as buttons, and how to search for another."""
    what = "the rest of it" if draft.rest_next else "the next part"
    text = (f"{status(draft)}\n\n"
            f"Which category is {what}?\n"
            "Tap a button, or type part of a category's name (for example <i>groc</i>) and send it.")
    rows = [[_button(q["subcategory"], f"splitcat:{draft.txn_id}:{q['id']}")] for q in quick[:SEARCH_LIMIT]]
    return text, {"inline_keyboard": rows + _footer(draft)}


def search(draft: Draft, query: str, options: list[dict], offset: int = 0) -> tuple[str, dict]:
    """Categories whose name contains what was typed, as buttons, a page at a time. The query is kept on the
    draft, so "Show more" carries on from where the last page ended."""
    if offset == 0:
        draft.query = (query or "").strip()
    needle = draft.query.lower()
    matches = [o for o in options if needle and needle in o["label"].lower()]
    if not matches:
        return (f"Nothing matches “{_escape(draft.query)}”. Type different letters and send them, "
                f"or tap one of the buttons above.", {"inline_keyboard": _footer(draft)})
    page = matches[offset:offset + SEARCH_LIMIT]
    rows = [[_button(o["label"], f"splitcat:{draft.txn_id}:{o['subcategory_id']}")] for o in page]
    more = len(matches) - (offset + len(page))
    if more > 0:
        rows.append([_button(f"Show {min(more, SEARCH_LIMIT)} more ({more} left)",
                             f"splitmore:{draft.txn_id}:{offset + len(page)}")])
    return f"{status(draft)}\n\nWhich one?", {"inline_keyboard": rows + _footer(draft)}


def choose(draft: Draft, option: dict) -> tuple[str, dict | None]:
    """A category was picked. With 'the rest' chosen, it takes what's left. Otherwise the next step asks how
    much of the payment it is, with one-tap amounts and a typed amount still open."""
    draft.chosen = option
    if draft.rest_next:
        draft.rest_next = False
        draft.parts.append(Line(option["parent_id"], option["subcategory_id"], draft.left()))
        draft.part_names.append(option["label"])
        return after_part(draft)
    draft.step = "amount"
    text = (f"{status(draft)}\n\nHow much of it is <b>{_escape(option['label'])}</b>?\n"
            "Tap an amount, or type one and send it (for example <i>12.50</i>).")
    amounts = [_button(f"£{p / 100:,.0f}", f"splitamt:{draft.txn_id}:{p}")
               for p in QUICK_AMOUNTS if p < draft.left()]
    rows = []
    if amounts:
        rows.append(amounts)
    rows.append([_button(f"All {money(draft.left())}", f"splitamt:{draft.txn_id}:{draft.left()}")])
    return text, {"inline_keyboard": rows + [_cancel_row(draft)]}


def take_amount(draft: Draft, text: str) -> tuple[str, dict | None]:
    """A typed amount for the chosen category. Refused, with the reason, if it isn't one."""
    try:
        pence = splits.parse_amount(text)
    except SplitError as e:
        return f"{e}", None
    return take_pence(draft, pence)


def take_pence(draft: Draft, pence: int) -> tuple[str, dict | None]:
    """The amount for the chosen category, from a typed amount or a button. Refused if there's no category
    waiting or it's more than what's left."""
    if draft.chosen is None or draft.step != "amount":
        return "Pick a category first.", None
    if pence <= 0 or pence > draft.left():
        return f"That's more than the {money(draft.left())} left. Type a smaller amount.", None
    option = draft.chosen
    draft.parts.append(Line(option["parent_id"], option["subcategory_id"], pence))
    draft.part_names.append(option["label"])
    draft.chosen = None
    return after_part(draft)


def undo(draft: Draft, quick: list[dict]) -> tuple[str, dict | None]:
    """Take the last part back off, and ask for its category again."""
    if not draft.parts:
        return ask_category(draft, quick)
    draft.parts.pop()
    draft.part_names.pop()
    draft.chosen = None
    draft.rest_next = False
    return ask_category(draft, quick)


def after_part(draft: Draft) -> tuple[str, dict | None]:
    """What to do after a part: with nothing left, check and confirm. Otherwise add another part, or give what's
    left to one category, or take the last part back."""
    draft.step = "category"
    if draft.left() == 0:
        return confirm(draft)
    rows = [[_button("Add another part", f"splitadd:{draft.txn_id}")],
            [_button("The rest goes to one category", f"splitrest:{draft.txn_id}")]]
    return f"{status(draft)}\n\nWhat next?", {"inline_keyboard": rows + _footer(draft)}


def confirm(draft: Draft) -> tuple[str, dict | None]:
    """The whole split, to confirm. Refused, with the reason, if it isn't a valid split."""
    try:
        splits.check(draft.total_pence, draft.parts)
    except SplitError as e:
        draft.step = "category"
        return f"{e} Tap Add another part, or start again.", {"inline_keyboard": [
            [_button("Add another part", f"splitadd:{draft.txn_id}")]] + _footer(draft)}
    draft.step = "confirm"
    text = f"{status(draft)}\n\nSave this split?"
    rows = [[_button("✅ Confirm", f"splitok:{draft.txn_id}"), _button("Cancel", f"splitno:{draft.txn_id}")],
            [_button("↩︎ Take the last part back", f"splitundo:{draft.txn_id}")]]
    return text, {"inline_keyboard": rows}


def _footer(draft: Draft) -> list[list[dict]]:
    """Cancel, and Undo once there's a part to take back."""
    rows = []
    if draft.parts:
        rows.append([_button("↩︎ Undo last part", f"splitundo:{draft.txn_id}")])
    rows.append(_cancel_row(draft))
    return rows


def _cancel_row(draft: Draft) -> list[dict]:
    return [_button("Cancel", f"splitno:{draft.txn_id}")]


def _escape(text: str) -> str:
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
