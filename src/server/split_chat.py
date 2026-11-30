"""Splitting a payment in Telegram, one question at a time: pick a category, then type how much of the
payment it is, and repeat. Taps and typed numbers only, so there's nothing to parse beyond an amount.

The steps here work out what to say and which buttons to show. They don't send anything: main.py sends
the messages, and the rules are the same ones the dashboard uses (src/pipeline/splits.py).

A draft lives in memory for SESSION_MINUTES. If the server restarts, an unfinished split just starts again.
"""
import splits
from splits import Line, SplitError

SESSION_MINUTES = 10
SEARCH_LIMIT = 8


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
        self.step = "category"          # category -> amount -> (category or confirm)
        self.chosen: dict | None = None  # the category waiting for its amount
        self.rest_next = False           # the next category takes whatever is left

    def left(self) -> int:
        return self.total_pence - sum(p.pence for p in self.parts)


def _button(text: str, data: str) -> dict:
    return {"text": text, "callback_data": data}


def ask_category(draft: Draft, quick: list[dict]) -> tuple[str, dict]:
    """The question for the next category: the quick picks as buttons, and a note about searching."""
    what = "the rest of it" if draft.rest_next else "the next part"
    text = (f"<b>{_escape(draft.label)}</b>: {money(draft.left())} left to split.\n"
            f"Which category is {what}?\n"
            "Tap one of the buttons below, or type part of the name (for example <i>groc</i>) and send it.")
    rows = [[_button(q["subcategory"], f"splitcat:{draft.txn_id}:{q['id']}")] for q in quick[:SEARCH_LIMIT]]
    return text, {"inline_keyboard": rows + [_cancel_row(draft)]}


def search(draft: Draft, query: str, options: list[dict]) -> tuple[str, dict]:
    """Categories whose name contains what was typed, as buttons."""
    needle = (query or "").strip().lower()
    matches = [o for o in options if needle and needle in o["label"].lower()][:SEARCH_LIMIT]
    if not matches:
        return (f"Nothing matches “{_escape(query.strip())}”. Type different letters and send them, or tap one of the buttons above.",
                {"inline_keyboard": [_cancel_row(draft)]})
    rows = [[_button(o["label"], f"splitcat:{draft.txn_id}:{o['subcategory_id']}")] for o in matches]
    return "Which one?", {"inline_keyboard": rows + [_cancel_row(draft)]}


def choose(draft: Draft, option: dict) -> tuple[str, dict | None]:
    """A category was picked. With 'the rest' chosen, it takes what's left and the split is ready to check.
    Otherwise the next message asks how much of the payment it is (a typed amount, so no buttons)."""
    draft.chosen = option
    if draft.rest_next:
        draft.rest_next = False
        draft.parts.append(Line(option["parent_id"], option["subcategory_id"], draft.left()))
        draft.part_names.append(option["label"])
        return after_part(draft)
    draft.step = "amount"
    return (f"How much of the {money(draft.left())} left is <b>{_escape(option['label'])}</b>? "
            f"Type an amount, e.g. 20 or 12.50.", None)


def take_amount(draft: Draft, text: str) -> tuple[str, dict | None]:
    """A typed amount for the chosen category. Refused, with the reason, if it isn't one."""
    try:
        pence = splits.parse_amount(text)
    except SplitError as e:
        return f"{e}", None
    if draft.chosen is None or draft.step != "amount":
        return "Pick a category first.", None
    if pence > draft.left():
        return f"That's more than the {money(draft.left())} left. Type a smaller amount.", None
    option = draft.chosen
    draft.parts.append(Line(option["parent_id"], option["subcategory_id"], pence))
    draft.part_names.append(option["label"])
    draft.chosen = None
    return after_part(draft)


def after_part(draft: Draft) -> tuple[str, dict | None]:
    """What to do after a part: with nothing left, check and confirm. Otherwise add another part, or
    give what's left to one category."""
    draft.step = "category"
    if draft.left() == 0:
        return confirm(draft)
    lines = [f"{name}  {money(line.pence)}" for name, line in zip(draft.part_names, draft.parts)]
    text = "\n".join(lines) + f"\n\n{money(draft.left())} left."
    rows = [[_button("Add another part", f"splitadd:{draft.txn_id}")],
            [_button("The rest goes to one category", f"splitrest:{draft.txn_id}")],
            _cancel_row(draft)]
    return text, {"inline_keyboard": rows}


def confirm(draft: Draft) -> tuple[str, dict | None]:
    """The whole split, to confirm. Refused, with the reason, if it isn't a valid split."""
    try:
        splits.check(draft.total_pence, draft.parts)
    except SplitError as e:
        draft.step = "category"
        return f"{e} Tap Add another part, or start again.", {"inline_keyboard": [
            [_button("Add another part", f"splitadd:{draft.txn_id}")], _cancel_row(draft)]}
    lines = [f"{name}  {money(line.pence)}" for name, line in zip(draft.part_names, draft.parts)]
    text = (f"Split <b>{_escape(draft.label)}</b> ({money(draft.total_pence)}) like this?\n\n"
            + "\n".join(lines))
    rows = [[_button("✅ Confirm", f"splitok:{draft.txn_id}"), _button("Cancel", f"splitno:{draft.txn_id}")]]
    draft.step = "confirm"
    return text, {"inline_keyboard": rows}


def _cancel_row(draft: Draft) -> list[dict]:
    return [_button("Cancel", f"splitno:{draft.txn_id}")]


def _escape(text: str) -> str:
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
