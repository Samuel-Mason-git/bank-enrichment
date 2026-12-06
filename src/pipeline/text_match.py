"""How a payment's text is matched, shared by everything that does it: the rules the server runs on each
payment (check_rules), rule suggestions and the monthly checks, and subscriptions (outgoings).

Standard library only: the server, the worker and the dashboard all import it."""
import re

# A payment's text fields, the most telling first: a merchant beats a payee, which beats the free-text description.
TEXT_FIELDS = ("merchant_name", "counterparty_name", "description")


def text_matches(value: str, match_type: str, pattern: str) -> bool:
    """Whether a text condition holds: "exact", "contains" or "regex", case ignored. Any other kind never
    matches. A broken regex raises re.error, for the caller to decide what that means."""
    if match_type == "exact":
        return value.lower() == pattern.lower()
    if match_type == "contains":
        return pattern.lower() in value.lower()
    if match_type == "regex":
        return bool(re.search(pattern, value, re.IGNORECASE))
    return False


def telling_field(merchant, counterparty, description) -> tuple[str, str] | None:
    """(field, text) to match a payment on when starting a rule or a subscription from it: the first of its
    text fields that has any. None when none does."""
    return next(((field, text) for field, text in zip(TEXT_FIELDS, (merchant, counterparty, description))
                 if isinstance(text, str) and text), None)
