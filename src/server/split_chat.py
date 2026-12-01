"""Splitting a payment in Telegram, the context-first way: for each part, type what it was (in a few words) and how
much of the payment it is. The words are classified into a category afterwards, the same way a payment's context is,
so there's no category list to pick from.

The steps here work out what to say and which buttons to show. They don't send anything: split_flow.py sends the
messages. The checks are the ones the dashboard uses (src/pipeline/splits.py).

A draft lives in memory for SESSION_MINUTES. If the server restarts, an unfinished split just starts again.
"""
import splits
from splits import Line, SplitError

SESSION_MINUTES = 10
QUICK_AMOUNTS = (500, 1000, 2000, 5000)   # pence: the one-tap amounts offered once a part's words are in
MAX_CONTEXT = splits.MAX_CONTEXT          # characters: a part's words are a short note, not a sentence


def money(pence: int) -> str:
    return f"£{pence / 100:,.2f}"


def summary_lines(draft) -> str:
    """Each part on its own line: its words and amount."""
    return "\n".join(f"{line.context or 'part'}  {money(line.pence)}" for line in draft.parts)


class Draft:
    """One payment being split: its parts so far, the words of the part being added, and the step."""

    def __init__(self, txn_id: str, total_pence: int, label: str):
        self.txn_id = txn_id
        self.total_pence = abs(total_pence)
        self.label = label
        self.parts: list[Line] = []
        self.step = "context"          # context -> amount -> (context again, or confirm)
        self.pending: str | None = None  # the words of the part waiting for its amount
        self.rest_next = False           # the next part takes whatever is left

    def left(self) -> int:
        return self.total_pence - sum(p.pence for p in self.parts)


def _button(text: str, data: str) -> dict:
    return {"text": text, "callback_data": data}


def status(draft: Draft) -> str:
    """The payment, the parts so far and what's left. Shown at every step."""
    head = f"<b>{_escape(draft.label)}</b> · {money(draft.total_pence)}"
    if not draft.parts:
        return f"{head}\n<i>{money(draft.left())} to split</i>"
    parts = "\n".join(f"✓ {_escape(line.context)}  {money(line.pence)}" for line in draft.parts)
    return f"{head}\n{parts}\n<i>{money(draft.left())} left</i>"


def ask_context(draft: Draft) -> tuple[str, dict]:
    """The question for the next part: what it was, in words."""
    what = "the rest of it" if draft.rest_next else "the next part"
    text = (f"{status(draft)}\n\n"
            f"What was {what}? Type a few words, for example <i>toiletries</i>, and send it.")
    return text, {"inline_keyboard": _footer(draft)}


def take_context(draft: Draft, text: str) -> tuple[str, dict | None]:
    """The words for the next part. With 'the rest' chosen, the part is the remainder and the amount isn't asked."""
    words = " ".join((text or "").split())
    if not words:
        return "Type a few words for this part, for example <i>toiletries</i>.", None
    if len(words) > MAX_CONTEXT:
        return f"Keep it short: {MAX_CONTEXT} characters or fewer.", None
    if draft.rest_next:
        draft.rest_next = False
        draft.parts.append(Line(None, None, draft.left(), words))
        return after_part(draft)
    draft.pending = words
    draft.step = "amount"
    text = (f"{status(draft)}\n\nHow much of it was <b>{_escape(words)}</b>?\n"
            "Tap an amount, or type one and send it (for example <i>12.50</i>).")
    amounts = [_button(f"£{p / 100:,.0f}", f"splitamt:{draft.txn_id}:{p}")
               for p in QUICK_AMOUNTS if p < draft.left()]
    rows = [amounts] if amounts else []
    rows.append([_button(f"All {money(draft.left())}", f"splitamt:{draft.txn_id}:{draft.left()}")])
    return text, {"inline_keyboard": rows + _footer(draft)}


def take_amount(draft: Draft, text: str) -> tuple[str, dict | None]:
    """A typed amount for the part waiting for one. Refused, with the reason, if it isn't one."""
    try:
        pence = splits.parse_amount(text)
    except SplitError as e:
        return f"{e}", None
    return take_pence(draft, pence)


def take_pence(draft: Draft, pence: int) -> tuple[str, dict | None]:
    """The amount for the part waiting for one, from a typed amount or a button."""
    if draft.pending is None or draft.step != "amount":
        return "Tell me what the part was first.", None
    if pence <= 0 or pence > draft.left():
        return f"That's more than the {money(draft.left())} left. Type a smaller amount.", None
    draft.parts.append(Line(None, None, pence, draft.pending))
    draft.pending = None
    return after_part(draft)


def undo(draft: Draft) -> tuple[str, dict | None]:
    """Take the last part back, and ask for its words again."""
    if draft.parts:
        draft.parts.pop()
    draft.pending = None
    draft.rest_next = False
    draft.step = "context"
    return ask_context(draft)


def after_part(draft: Draft) -> tuple[str, dict | None]:
    """With nothing left, confirm. Otherwise add another part, or give what's left to one part, or undo."""
    draft.step = "context"
    if draft.left() == 0:
        return confirm(draft)
    rows = [[_button("Add another part", f"splitadd:{draft.txn_id}")],
            [_button("The rest goes to one part", f"splitrest:{draft.txn_id}")]]
    return f"{status(draft)}\n\nWhat next?", {"inline_keyboard": rows + _footer(draft)}


def confirm(draft: Draft) -> tuple[str, dict | None]:
    """The whole split, to save. Refused, with the reason, if it isn't a valid split."""
    try:
        splits.check(draft.total_pence, draft.parts)
    except SplitError as e:
        draft.step = "context"
        return f"{e} Tap Add another part, or start again.", {"inline_keyboard": [
            [_button("Add another part", f"splitadd:{draft.txn_id}")]] + _footer(draft)}
    draft.step = "confirm"
    text = (f"{status(draft)}\n\nSave this split? Each part's words are sorted into a category after you save.")
    rows = [[_button("✅ Save", f"splitok:{draft.txn_id}"), _button("Cancel", f"splitno:{draft.txn_id}")],
            [_button("↩︎ Take the last part back", f"splitundo:{draft.txn_id}")]]
    return text, {"inline_keyboard": rows}


def _footer(draft: Draft) -> list[list[dict]]:
    rows = []
    if draft.parts:
        rows.append([_button("↩︎ Undo last part", f"splitundo:{draft.txn_id}")])
    rows.append([_button("Cancel", f"splitno:{draft.txn_id}")])
    return rows


def _escape(text: str) -> str:
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
