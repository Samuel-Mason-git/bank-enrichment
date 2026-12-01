"""Splitting one payment across several categories: the rules, with no database and no Telegram.

A split is a list of lines. Each line is a category (a parent, and optionally a subcategory) and an
amount in pence, always positive; the payment's own sign is applied when the totals are worked out.
The lines of a split must add up to the payment's amount, to the penny. A split has at least two
lines: one line would just be a relabel, which the normal label already does.

Telegram and the dashboard both use these checks, so a split is judged the same way whichever
one it's entered in.
"""
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

MIN_LINES = 2
MAX_CONTEXT = 80   # characters: a part's words are a short note, not a sentence


@dataclass(frozen=True)
class Line:
    """One part of a split. `context` is what the user typed for it (the words the classifier reads). A part
    with no category yet has parent_id and subcategory_id of None until it's classified."""
    parent_id: int | None
    subcategory_id: int | None
    pence: int
    context: str = ""

    def as_json(self) -> dict:
        return {"parent_id": self.parent_id, "subcategory_id": self.subcategory_id, "pence": self.pence,
                "context": self.context}


def line_from_json(d: dict) -> Line:
    """A stored or submitted part, from its JSON form. Missing category and context are fine."""
    parent = d.get("parent_id")
    sub = d.get("subcategory_id")
    return Line(None if parent is None else int(parent), None if sub is None else int(sub),
                int(d["pence"]), str(d.get("context") or ""))


class SplitError(ValueError):
    """A split that doesn't add up or isn't complete. The message is for the user."""


def parse_amount(text: str) -> int:
    """A typed amount in pounds, as pence. Accepts "20", "20.5", "20.50", "£20", " 20.00 ".
    Rejects anything else, including zero, negatives, more than two decimal places and commas.
    Raises SplitError with the message to show."""
    cleaned = (text or "").strip()
    if cleaned.startswith("£"):
        cleaned = cleaned[1:].strip()
    if not cleaned:
        raise SplitError("Type an amount, e.g. 20 or 12.50.")
    try:
        value = Decimal(cleaned)
    except InvalidOperation:
        raise SplitError(f"'{text.strip()}' isn't an amount. Type a number, e.g. 20 or 12.50.")
    if value != value.quantize(Decimal("0.01")):
        raise SplitError("Use at most two decimal places, e.g. 12.50.")
    if value <= 0:
        raise SplitError("The amount has to be more than zero.")
    return int((value * 100).to_integral_value())


def left_over(total_pence: int, lines: list[Line]) -> int:
    """What's still to be given to a category. Zero when the lines add up."""
    return abs(total_pence) - sum(line.pence for line in lines)


def check(total_pence: int, lines: list[Line]) -> None:
    """Raise SplitError unless the lines are a valid split of this payment."""
    if len(lines) < MIN_LINES:
        raise SplitError(f"A split needs at least {MIN_LINES} parts. For one category, just set the category.")
    if any(line.pence <= 0 for line in lines):
        raise SplitError("Every part needs an amount above zero.")
    if total_pence == 0:
        raise SplitError("A payment of £0 can't be split.")
    remaining = left_over(total_pence, lines)
    if remaining > 0:
        raise SplitError(f"£{remaining / 100:,.2f} is still to be given to a category.")
    if remaining < 0:
        raise SplitError(f"The parts add up to £{-remaining / 100:,.2f} more than the payment.")


def lines_from_rows(rows: list[tuple[str, str]], total_pence: int, lookup: dict) -> list[Line]:
    """Lines from a form's rows: (category label, amount as typed). A blank label is an unused row.
    `lookup` maps each label to (parent_id, subcategory_id). A blank amount on one row means that
    row takes whatever is left. Raises SplitError with the message to show."""
    filled = [(label, (text or "").strip()) for label, text in rows if label]
    if not filled:
        raise SplitError("Pick a category for each part.")
    if sum(1 for _, text in filled if not text) > 1:
        raise SplitError("Only one part can take the rest. Type an amount for the others.")
    typed = sum(parse_amount(text) for _, text in filled if text)
    lines = []
    for label, text in filled:
        if label not in lookup:
            raise SplitError(f"'{label}' isn't a category.")
        parent_id, subcategory_id = lookup[label]
        if text:
            pence = parse_amount(text)
        else:
            pence = abs(total_pence) - typed
            if pence <= 0:
                raise SplitError("Nothing is left for the part that takes the rest.")
        lines.append(Line(parent_id, subcategory_id, pence))
    check(total_pence, lines)
    return lines


def lines_from_words(rows: list[tuple[str, str]], total_pence: int) -> list[Line]:
    """Context-first lines from a form's rows: (words for the part, amount as typed). A blank row is unused. A
    part with words but no amount takes the rest, and only one part can. The same rules as the Telegram bot, so
    a split is judged the same way whichever one it's entered in. Raises SplitError with the message to show."""
    lines: list[Line] = []
    rest_index = None
    for number, (words, text) in enumerate(rows, 1):
        words = " ".join((words or "").split())
        text = (text or "").strip()
        if not words and not text:
            continue
        if not words:
            raise SplitError(f"Say what part {number} was, in a few words.")
        if len(words) > MAX_CONTEXT:
            raise SplitError(f"Part {number}: keep the words to {MAX_CONTEXT} characters or fewer.")
        if text:
            lines.append(Line(None, None, parse_amount(text), words))
        else:
            if rest_index is not None:
                raise SplitError("Only one part can take the rest. Type an amount for the others.")
            rest_index = len(lines)
            lines.append(Line(None, None, 0, words))
    if not lines:
        raise SplitError("Describe each part, e.g. toiletries, and give its amount.")
    if rest_index is not None:
        typed = sum(line.pence for i, line in enumerate(lines) if i != rest_index)
        pence = abs(total_pence) - typed
        if pence <= 0:
            raise SplitError("Nothing is left for the part that takes the rest.")
        lines[rest_index] = Line(None, None, pence, lines[rest_index].context)
    check(total_pence, lines)
    return lines


def payment_pence(con, transaction_id: str) -> int:
    """A payment's amount in pence (negative for money out), from the payment as Monzo sent it."""
    row = con.execute("SELECT (payload->'data'->>'amount')::BIGINT FROM transactions_raw WHERE id = %s",
                      [transaction_id]).fetchone()
    if not row or row[0] is None:
        raise ValueError(f"No transaction {transaction_id}")
    return int(row[0])


def check_lines_belong(con, lines: list[Line]) -> None:
    """Each line's subcategory must be a live subcategory of its own category."""
    for line in lines:
        if line.subcategory_id is None:
            continue
        row = con.execute("SELECT parent_id FROM subcategories WHERE id = %s AND archived_at IS NULL",
                          [line.subcategory_id]).fetchone()
        if not row or row[0] != line.parent_id:
            raise SplitError("A split line's subcategory isn't in its category")


def validate(con, transaction_id: str, lines: list[Line]) -> None:
    """Everything a saved split must pass: it adds up to the payment, and every line's subcategory is in
    its category. Both the dashboard and the Telegram bot save through this, so they can't disagree."""
    check(payment_pence(con, transaction_id), lines)
    check_lines_belong(con, lines)


def save(con, transaction_id: str, lines: list[dict], source: str) -> None:
    """Record a split of a payment (or clear it with lines=[]). The one place a split is written: the dashboard
    and the Telegram bot both call this. `lines` are dicts of {"parent_id", "subcategory_id", "pence"}. A split
    is checked against its payment and its categories first, so one that doesn't add up is never stored. Each
    change is a new row, so the history of splits is kept."""
    import json
    if source not in ("telegram", "dashboard"):
        raise ValueError(f"unknown split source {source!r}")
    if lines:
        validate(con, transaction_id, [line_from_json(l) for l in lines])
    con.execute("INSERT INTO split_events (txn_id, lines, source) VALUES (%s, %s, %s)",
                [transaction_id, json.dumps(lines), source])


def save_context_split(con, transaction_id: str, lines: list[Line], source: str) -> None:
    """Save a split whose parts are described in words (their categories come later, from the classifier)."""
    save(con, transaction_id, [line.as_json() for line in lines], source)
