"""The /help message: what the bot understands, sent to you on Telegram."""
import re

HELP = (
    "<b>Your money</b>\n"
    "/budget — this month's budgets and income, as text and a chart\n"
    "/spent &lt;what&gt; — a category or merchant this month against last, e.g. <code>/spent takeaway</code>\n"
    "/week — this week so far; <code>/week last</code> for last week\n"
    "/month — this month so far, with budgets; <code>/month last</code> for last month\n"
    "/year — the year in review so far; <code>/year last</code> for last year\n"
    "/payday — the next payday, and what usually goes out before it\n"
    "/upcoming — subscriptions and bills due in the next 30 days; <code>/upcoming 7</code> for a week\n"
    "/subs — your subscriptions and what they cost, with a tap to switch off one you've cancelled\n"
    "/unusual — payments in the last 30 days well above what that merchant usually costs\n\n"
    "<b>Doing things</b>\n"
    "/review — the oldest payment still waiting for your answer\n"
    "/setbudget &lt;category&gt; &lt;amount&gt; — set a monthly budget, e.g. <code>/setbudget groceries 300</code>; "
    "<code>off</code> removes it. You confirm with a tap.\n"
    "/ask &lt;question&gt; — ask about your money, e.g. <code>/ask how much did I spend this week?</code>\n"
    "/ask on its own — start a fresh chat\n\n"
    "<b>The app</b>\n"
    "/health — is the app working: server, database, last payment and last run\n"
    "/help — this message\n\n"
    "<b>Anything else</b>\n"
    "A plain message answers the payment I've just asked you about: a sentence of context, "
    "or Skip. If you tap a category button, that's the context instead.\n\n"
    "Budget messages and alerts, and the Ask settings, are on the dashboard's Settings page."
)

HELP_COMMAND = re.compile(r"^/help(?:@\w+)?\s*$", re.IGNORECASE)


def is_help(text: str | None) -> bool:
    return bool(HELP_COMMAND.match((text or "").strip()))
