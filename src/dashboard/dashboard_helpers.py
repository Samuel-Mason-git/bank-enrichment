"""Pure, Streamlit-free logic used by dashboard.py — kept separate so it can
be unit tested directly without spinning up a Streamlit app or a database."""

import re
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

# src/server: matching is the server's own check_rules, so the Rules page and the
# webhook can never disagree about what a rule catches.
from check_rules import conditions_match, payload_field
from outgoings import payee_matches, usual_latest
from budgets import add_months

FREQ_MONTHLY ={"weekly": 52 / 12, "fortnightly": 26 / 12, "monthly": 1, "annual": 1 / 12}

ROLE_METRICS = {
    "Spend": ("spend",),
    "Income": ("income",),
    "Invested": ("investment",),
    "Saved": ("saving",),
    "Transferred / Excluded": ("transfer", "excluded"),
}


def _split_backup_name(path: Path) -> tuple[str, str]:
    """Backup folders are named '<YYYYmmdd-HHMMSS>_<reason>'. Split on the FIRST
    underscore only -- a reason built from a category name can contain its own
    underscores, and the timestamp never does."""
    stamp, _, reason = path.name.partition("_")
    return stamp, reason


def backup_label(path: Path) -> str:
    """Human-readable time for a backup folder, falling back to the raw folder
    name if it doesn't parse -- a hand-made or renamed folder in backups/ should
    still be listed rather than crashing the Settings page."""
    stamp, _ = _split_backup_name(path)
    try:
        return datetime.strptime(stamp, "%Y%m%d-%H%M%S").strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return path.name


def backup_reason(path: Path) -> str:
    """What triggered the backup. The collision suffix ('-2' when two backups
    land in the same second) is an implementation detail, not something the
    reader needs, so it's trimmed off."""
    _, reason = _split_backup_name(path)
    if not reason:
        return "—"
    head, sep, tail = reason.rpartition("-")
    return head if sep and tail.isdigit() else reason


def format_bytes(size: int | None) -> str:
    """Backup sizes span kilobytes (an empty taxonomy) to hundreds of megabytes
    (years of transactions), so a fixed unit would be unreadable at one end or
    the other."""
    if not size:
        return "—"
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GB"


def backup_coverage(manifest: dict) -> str:
    """The date span the backup's transactions cover -- the quickest way to tell
    whether a given backup predates the data you're trying to get back."""
    earliest, latest = manifest.get("earliest"), manifest.get("latest")
    if not earliest or not latest:
        return "—"
    return earliest if earliest == latest else f"{earliest} → {latest}"


def role_breakdown(df: pd.DataFrame, roles: tuple, group_col: str, by_month: bool = False,
                    sign: str = "any") -> pd.DataFrame:
    """Rows whose role is in `roles`, grouped by group_col ('llm_category' or
    'llm_subcategory') and optionally also by month, summed as absolute £
    amounts. Missing group_col values become 'Unclassified'. Sorted highest
    total first unless grouped by month, where month order is kept instead.

    sign="negative"/"positive" restricts to outgoing/incoming transactions
    before summing -- roles like "transfer" are bidirectional (an Inbound and
    an Outbound Transfer subcategory can both carry that role), so summing
    every sign together would let them cancel out instead of reporting a
    clean, single-direction total."""
    label = "Subcategory" if group_col == "llm_subcategory" else "Category"
    subset = df[df["role"].isin(roles)]
    if sign == "negative":
        subset = subset[subset["amount"] < 0]
    elif sign == "positive":
        subset = subset[subset["amount"] > 0]
    subset = subset.copy()
    if subset.empty:
        return pd.DataFrame(columns=(["Month", label, "Amount"] if by_month else [label, "Amount"]))
    subset[group_col] = subset[group_col].fillna("Unclassified")
    group_cols = ["month", group_col] if by_month else [group_col]
    result = (
        subset.groupby(group_cols)["amount"]
        .sum().abs().reset_index()
        .rename(columns={group_col: label, "amount": "Amount", "month": "Month"})
    )
    if not by_month:
        result = result.sort_values("Amount", ascending=False).reset_index(drop=True)
    return result


def pct_delta(current: float, previous: float) -> float | None:
    if previous == 0:
        return None
    return round((current - previous) / abs(previous) * 100, 1)


def money_in_and_out(df: pd.DataFrame) -> dict:
    """Every payment's money, whatever its category or role: money in is every positive amount, money out is
    every negative one (as a positive figure). Savings, investments and transfers are in it too, because it
    counts by sign alone. Overview's "All money in and out" section reads it; nothing else should work it out."""
    money_in = float(df.loc[df["amount"] > 0, "amount"].sum())
    money_out = float(abs(df.loc[df["amount"] < 0, "amount"].sum()))
    net = money_in - money_out
    return {
        "money_in": money_in,
        "money_out": money_out,
        "net": net,
        "savings_rate": net / money_in * 100 if money_in > 0 else None,
    }


def actual_masks(df: pd.DataFrame) -> dict:
    """The rows behind each Actual figure. Actual counts by category role, not by sign alone.

    "saving"/"investment" net their two sides together (a deposit and a later withdrawal are the same pot or
    account, so summing them gives a true "how much extra is tucked away" figure). "transfer"/"excluded" stay
    direction-restricted (outgoing only, with the incoming side kept apart) because that bucket can mix
    genuinely unrelated inbound and outbound movements, which would cancel into a misleading number."""
    role, amount = df["role"], df["amount"]
    return {
        "income": (role == "income") & (amount > 0),
        "spend": (role == "spend") & (amount < 0),
        "invested": role == "investment",
        "saved": role == "saving",
        "excluded": role.isin(["transfer", "excluded"]) & (amount < 0),
        "excluded_in": role.isin(["transfer", "excluded"]) & (amount > 0),
    }


def actual_totals(df: pd.DataFrame) -> dict:
    """The Actual figures for the rows in df: income, spend, net, Net %, invested, saved, and the
    outgoing and incoming sides of transfers/excluded. Overview's Actual cards and its summary check both read it."""
    masks = actual_masks(df)
    amount = df["amount"]
    income = float(amount[masks["income"]].sum())
    spend = float(abs(amount[masks["spend"]].sum()))
    net = income - spend
    return {
        "income": income,
        "spend": spend,
        "net": net,
        "savings_rate": net / income * 100 if income > 0 else None,
        "invested": float(-amount[masks["invested"]].sum()),
        "saved": float(-amount[masks["saved"]].sum()),
        "excluded": float(abs(amount[masks["excluded"]].sum())),
        "excluded_in": float(amount[masks["excluded_in"]].sum()),
    }


def summary_period_bounds(period: str, period_key: str) -> tuple[date, date]:
    """First and last day of a sent summary's period: 'month' keys are '2026-10', 'week' keys ISO weeks
    like '2026-W43' (Monday to Sunday)."""
    if period == "month":
        start = date.fromisoformat(f"{period_key}-01")
        return start, (start + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    year, week = int(period_key[:4]), int(period_key[6:])
    return date.fromisocalendar(year, week, 1), date.fromisocalendar(year, week, 7)


# (the summaries' column, the Actual key it is checked against, its label)
SUMMARY_FIGURES = (
    ("total_spend", "spend", "Spend"),
    ("total_income", "income", "Income"),
    ("net", "net", "Net"),
    ("total_invested", "invested", "Invested"),
    ("total_saved", "saved", "Saved"),
)


def summary_check(summaries: list[dict], lines: pd.DataFrame) -> pd.DataFrame:
    """One row per sent summary: its figures as they were sent, beside the Actual figures the Overview gives for
    the same period now. `lines` is every payment part, with no sidebar filter; skipped payments are left out,
    as the Overview leaves them out by default. A figure that does not match is named in Check, never hidden:
    usually it is a payment recategorised after the message went out."""
    rows = []
    days = lines["created_at"].dt.date
    for s in sorted(summaries, key=lambda s: (s["sent_at"], s["period_key"]), reverse=True):
        start, end = summary_period_bounds(s["period"], s["period_key"])
        now = actual_totals(lines[(days >= start) & (days <= end) & (lines["skipped"] != True)])
        row = {
            "Period": "Month" if s["period"] == "month" else "Week",
            "Key": s["period_key"],
            "Covers": f"{start:%d %b %Y} to {end:%d %b %Y}",
            "Sent": s["sent_at"].strftime("%Y-%m-%d"),
        }
        differs = []
        for column, key, label in SUMMARY_FIGURES:
            sent = None if s[column] is None else round(float(s[column]), 2)
            shown = round(now[key], 2) if now[key] is not None else None
            row[f"{label} sent"] = sent
            row[f"{label} now"] = shown
            if sent is not None and shown is not None and sent != shown:
                differs.append(label)
        row["Check"] = "Matches" if not differs else "Differs: " + ", ".join(differs)
        rows.append(row)
    columns = ["Period", "Key", "Covers", "Sent"] + [
        f"{label} {when}" for _, _, label in SUMMARY_FIGURES for when in ("sent", "now")] + ["Check"]
    return pd.DataFrame(rows, columns=columns)
def refresh_due(loaded_at: float, now: float, refresh_after: float = 45.0) -> bool:
    """Whether a cached read loaded at `loaded_at` (seconds) should be reloaded by `now`, before its cache TTL
    (60 s in dashboard.py) runs out, so a click after the expiry does not wait on the database."""
    return now - loaded_at >= refresh_after


def merchant_display_name(df: pd.DataFrame) -> pd.Series:
    """The best available payee identifier for each transaction --
    merchant_name first, falling back to counterparty_name. Many direct
    debits and bank transfers never populate merchant_name at all (e.g. a
    subscription paid by direct debit rather than card), so relying on
    merchant_name alone silently drops those transactions from any
    merchant-based grouping or matching. Empty strings are treated as null
    so a Monzo transaction with merchant_name='' still falls back correctly."""
    merchant = df["merchant_name"].replace("", None)
    if "counterparty_name" in df.columns:
        return merchant.fillna(df["counterparty_name"])
    return merchant


def detect_subscriptions(
    df: pd.DataFrame, confirmed_names: set, reference_date: pd.Timestamp | None = None
) -> list[dict]:
    """reference_date defaults to now. Two occurrences spaced ~7 days apart is
    weak evidence of a real weekly habit -- it's just as consistent with two
    coincidental one-off visits -- so faster cadences require more supporting
    occurrences before being suggested. A candidate is also only suggested if
    its most recent transaction is recent enough for its detected cadence: a
    "weekly" pattern whose last hit was months ago is a lapsed one-off, not
    something to suggest adding as an active subscription right now."""
    if reference_date is None:
        reference_date = pd.Timestamp.now()
    min_occurrences = {"weekly": 4, "fortnightly": 4, "monthly": 3, "annual": 2}
    candidates = []
    spend = df[(df["amount"] < 0) & (df["skipped"] != True)].copy()
    spend["merchant_display"] = merchant_display_name(spend)
    spend = spend[spend["merchant_display"].notna()]
    for merchant, group in spend.groupby("merchant_display"):
        if merchant in confirmed_names:
            continue
        dates = group["created_at"].sort_values()
        if len(dates) < 2:
            continue
        gaps = dates.diff().dropna().dt.days.tolist()
        if not gaps:
            continue
        mean_gap = sum(gaps) / len(gaps)
        std_gap = pd.Series(gaps).std()
        cv = std_gap / mean_gap if mean_gap > 0 else 999
        last_seen_days = (reference_date - dates.max()).days
        for freq, target, tolerance in [
            ("weekly", 7, 2), ("fortnightly", 14, 3),
            ("monthly", 30, 6), ("annual", 365, 30),
        ]:
            if len(dates) < min_occurrences[freq]:
                continue
            if abs(mean_gap - target) <= tolerance and cv < 0.4 and last_seen_days <= target * 2:
                median_amount = abs(group["amount"].median())
                candidates.append({
                    "name": merchant,
                    "amount": round(median_amount, 2),
                    "frequency": freq,
                    "occurrences": len(group),
                    "monthly_cost": round(median_amount * FREQ_MONTHLY[freq], 2),
                })
                break
    return sorted(candidates, key=lambda x: x["monthly_cost"], reverse=True)


def sanitize_classification_edit(new_category: str | None, new_subcategory: str | None) -> tuple[str | None, str | None]:
    """A subcategory can't exist without a parent category — if the category
    is cleared, the subcategory must be cleared too, otherwise the saved
    label would be invisible to every category-based view (Overview,
    Category Drill-Down), which all group/filter by category first.

    A blanked SelectboxColumn cell round-trips through st.data_editor as a
    float NaN, not "" or None -- and `not float('nan')` is False in Python
    (NaN is truthy), so a plain falsiness check lets it straight through to
    upsert_parent(nan), which the database rejects when it tries to compare that
    float-typed parameter against the VARCHAR name column. pd.isna() catches
    NaN and None alike; the truthiness check still catches "" alongside it."""
    if pd.isna(new_category) or not new_category:
        return None, None
    subcategory = None if pd.isna(new_subcategory) or not new_subcategory else new_subcategory
    return new_category, subcategory


def _payments_of(sub: dict, df: pd.DataFrame, loose: bool = False) -> pd.DataFrame:
    """The money-out rows whose text is this subscription's (outgoings.payee_matches)."""
    out = df[df["amount"] < 0]
    blank = [None] * len(out)
    columns = [out[c] if c in out.columns else blank for c in ("merchant_name", "counterparty_name", "description")]
    mine = [payee_matches(sub, m, c, d, loose=loose) for m, c, d in zip(*columns)]
    return out[pd.Series(mine, index=out.index, dtype=bool)]   # a bare empty list would pick no columns


def should_deactivate_subscription(sub: dict, df: pd.DataFrame, cutoff: pd.Timestamp) -> bool:
    """A subscription auto-deactivates if no matching spend transaction has landed since `cutoff`. Matched as
    its payments are (merchant, payee or description, or what was chosen for it), but loosely when no kind of
    match was chosen: text containing it is enough to keep it on. Never regex unless that was chosen, as
    names are free text."""
    last_txn = _payments_of(sub, df, loose=True)["created_at"].max()
    return pd.isna(last_txn) or last_txn < cutoff


def latest_payment(df: pd.DataFrame, sub: dict) -> tuple[float, pd.Timestamp] | None:
    """The latest payment to a subscription, found as the price alert finds it (outgoings.payee_matches and
    usual_latest). Skipped payments and money in are left out. Returns (amount paid, when), or None when no
    payment has been seen."""
    paid = _payments_of(sub, df[df["skipped"] != True])
    found = [(when, -float(amount)) for when, amount in zip(paid["created_at"], paid["amount"])]
    at = usual_latest(sub, found)
    return None if at is None else (found[at][1], found[at][0])


# ── Rules ─────────────────────────────────────────────────────────────────────
#
# Matching itself is check_rules.conditions_match -- the very function the
# server runs on each arriving payment -- so what the Rules page says a rule
# would catch is exactly what it does catch.


RULE_FIELDS = {
    "merchant_name": "Merchant",
    "counterparty_name": "Payee",
    "description": "Description",
    "category": "Monzo category",
    "scheme": "Payment scheme",
    "amount": "Amount",
}
TEXT_MATCH_TYPES = {"contains": "contains", "exact": "is exactly", "regex": "matches regex"}
AMOUNT_MATCH_TYPES = {
    "amount_range": "is between (£)",
    "amount_exact": "is exactly (£)",
    "amount_negative": "is money out",
    "amount_positive": "is money in",
}
# These look only at the sign. match_value is a required column, so they
# store this placeholder rather than nothing (nothing means "no condition").
DIRECTION_TYPES = ("amount_negative", "amount_positive")
DIRECTION_VALUE = "any"


def match_types_for(field: str) -> dict[str, str]:
    return AMOUNT_MATCH_TYPES if field == "amount" else TEXT_MATCH_TYPES


def describe_condition(field: str, match_type: str, value: str) -> str:
    """'Merchant contains "tesco"', 'Amount is between £5–£20', 'Amount is money out'."""
    name = RULE_FIELDS.get(field, field)
    if match_type in DIRECTION_TYPES:
        return f"{name} {AMOUNT_MATCH_TYPES[match_type]}"
    if match_type == "amount_range":
        low, _, high = str(value).partition("-")
        return f"{name} is between £{low}–£{high}"
    if match_type == "amount_exact":
        return f"{name} is exactly £{value}"
    return f'{name} {TEXT_MATCH_TYPES.get(match_type, match_type)} "{value}"'


def describe_conditions(rule: dict) -> str:
    text = describe_condition(rule["match_field"], rule["match_type"], rule["match_value"])
    if rule.get("match_field_2") and rule.get("match_type_2") and rule.get("match_value_2"):
        text += " and " + describe_condition(rule["match_field_2"], rule["match_type_2"], rule["match_value_2"])
    return text


def describe_action(rule: dict) -> str:
    """What a match does: 'Skip · → Bills › Phone · context "Monthly phone"'."""
    parts = []
    if rule.get("auto_skip"):
        parts.append("Skip")
    if rule.get("category") and rule.get("subcategory"):
        archived = "" if rule.get("placement_live", True) else " (archived, ignored)"
        parts.append(f"→ {rule['category']} › {rule['subcategory']}{archived}")
    if rule.get("auto_context"):
        parts.append(f'context "{rule["auto_context"]}"')
    return " · ".join(parts) or "Nothing"


def _condition_problems(field, match_type, value, label: str) -> list[str]:
    if match_type in DIRECTION_TYPES:
        return []
    value = (value or "").strip()
    if not value:
        return [f"{label} needs a value."]
    if match_type == "amount_range":
        low, sep, high = value.partition("-")
        try:
            if not sep or float(low) > float(high):
                raise ValueError
        except ValueError:
            return [f"{label}: write a range as low-high in pounds, e.g. 5-20."]
    if match_type == "amount_exact":
        try:
            float(value)
        except ValueError:
            return [f"{label}: write an amount in pounds, e.g. 9.99."]
    if match_type == "regex":
        try:
            re.compile(value)
        except re.error as e:
            return [f"{label}: that regex doesn't work ({e})."]
    return []


def rule_problems(rule: dict) -> list[str]:
    """Why a rule can't be saved yet -- empty when it can. It needs a name, a
    usable first condition, a usable second one if there is one, and has to do
    something: give context, skip, or file into a category."""
    problems = []
    if not (rule.get("name") or "").strip():
        problems.append("Give it a name.")
    problems += _condition_problems(rule["match_field"], rule["match_type"], rule["match_value"], "The condition")
    if rule.get("match_field_2"):
        problems += _condition_problems(rule["match_field_2"], rule["match_type_2"], rule["match_value_2"],
                                        "The second condition")
    if not ((rule.get("auto_context") or "").strip() or rule.get("auto_skip") or rule.get("subcategory_id")):
        problems.append("It has to do something: add context, skip, or pick a category.")
    return problems


def rule_matches(rule: dict, data: dict) -> bool:
    """Whether a rule's conditions hold for one stored Monzo payload. A broken
    rule matches nothing, as on the server."""
    try:
        return conditions_match(
            lambda field: payload_field(data or {}, field),
            rule["match_field"], rule["match_type"], rule["match_value"],
            rule.get("match_field_2"), rule.get("match_type_2"), rule.get("match_value_2"),
        )
    except Exception:
        return False


def first_rule_for(rules: list[dict], data: dict, before_id: int | None = None) -> dict | None:
    """The rule the server would apply: the first enabled one, by id, that
    matches -- only among those tried before before_id, if given."""
    for rule in rules:
        if before_id is not None and rule["id"] >= before_id:
            break
        if rule["enabled"] and rule_matches(rule, data):
            return rule
    return None


def expand_split_rows(payments: pd.DataFrame, parts: pd.DataFrame) -> pd.DataFrame:
    """One row per part of each payment. A split payment's own row is replaced by one row per line of
    its split, with that line's amount, category and role; every other payment keeps its one row.
    The category pages read this, so a split counts by its parts. `parts` has the split lines:
    id, line_no, amount, llm_category, llm_subcategory, role, and optionally part_context, which becomes the line's
    user_context where it's set. Unsplit rows get line_no 0."""
    payments = payments.assign(line_no=0)
    if parts.empty:
        return payments
    split_ids = set(parts["id"])
    unsplit = payments[~payments["id"].isin(split_ids)]
    base = payments[payments["id"].isin(split_ids)].drop(
        columns=["amount", "llm_category", "llm_subcategory", "role", "line_no"])
    expanded = base.merge(parts, on="id", how="inner")
    if "part_context" in expanded.columns:
        # Each line's own note ("Kombucha", "Tissues and lemsip"), or the payment's where a line has none.
        own = expanded.pop("part_context")
        if "user_context" in expanded.columns:
            own = own.where(own.notna(), expanded["user_context"])
        expanded["user_context"] = own
    return pd.concat([unsplit, expanded], ignore_index=True)


def clamp_date(day: date, low: date, high: date) -> date:
    """`day` moved into [low, high] on BOTH ends: "This month"/"YTD" come from today's real date, which drifts past the
    latest payment on record whenever the calendar rolls into a new month or year before that month's first payment
    lands, and a date_input rejects a value outside its own min/max."""
    return min(max(day, low), high)


def date_presets(today: date, first_payment: date, last_payment: date) -> dict[str, tuple[date, date]]:
    """The sidebar's quick periods, as (start, end) before clamping. "3 months" is whole calendar months: this month
    (so far) and the two before it, so it starts on the 1st."""
    this_month = today.replace(day=1)
    last_month_end = this_month - timedelta(days=1)
    return {
        "All time":   (first_payment, last_payment),
        "YTD":        (date(today.year, 1, 1), today),
        "12 months":  (add_months(this_month, -11), today),
        "6 months":   (add_months(this_month, -5), today),
        "3 months":   (add_months(this_month, -2), today),
        "This month": (this_month, today),
        "Last month": (last_month_end.replace(day=1), last_month_end),
    }


def step_month(range_end: date, delta: int, first_payment: date, last_payment: date) -> tuple[date, date]:
    """The whole calendar month `delta` months from the month the range ends in, clamped to the payments on record."""
    first = add_months(range_end.replace(day=1), delta)
    return (clamp_date(first, first_payment, last_payment),
            clamp_date(add_months(first, 1) - timedelta(days=1), first_payment, last_payment))


EXPORT_COLUMNS = ["created_at", "merchant_name", "counterparty_name", "description",
                  "amount", "llm_category", "llm_subcategory", "user_context"]


def export_csv(rows: pd.DataFrame) -> str:
    """The Transactions page's CSV. `rows` is what the page lists: one row per payment, and one per part of a split
    payment (each with its own amount and category), as expand_split_rows gives them."""
    out = rows[[c for c in EXPORT_COLUMNS if c in rows.columns]].copy()
    out["created_at"] = out["created_at"].dt.strftime("%Y-%m-%d %H:%M")
    return out.to_csv(index=False)


def period_label(first: date, last: date, today: date) -> tuple[str, bool]:
    """The stepper's middle text, and whether it is long. One calendar month: "December 2026". Any other range stays
    short enough for the narrow sidebar: "21 May – 6 Dec" inside this year, with two-digit years once it spans more."""
    if first.replace(day=1) == last.replace(day=1):
        return f"{last:%B %Y}", False
    if first.year == last.year == today.year:
        return f"{first.day} {first:%b} – {last.day} {last:%b}", False
    return f"{first.day} {first:%b %y} – {last.day} {last:%b %y}", True


PACE_MONTHS = 3   # the complete months before this one that "usual" is the average of


def spending_pace(lines: pd.DataFrame, today: date, months: int = PACE_MONTHS) -> pd.DataFrame | None:
    """Spend so far this month against a usual month, day by day: one row per day of this month with "This month"
    (the running total, blank after today) and "Usual" (the running total by that day of the month, averaged over
    the last `months` complete months with any spend). Spend only, skipped payments left out. None with no
    earlier month to compare with."""
    spend_roles = ROLE_METRICS.get("Spend", [])
    out = lines[lines["role"].isin(spend_roles) & (lines["amount"] < 0) & (lines["skipped"] != True)]
    out = pd.DataFrame({"date": out["created_at"].dt.date, "spend": -out["amount"]})
    first = today.replace(day=1)
    days = (add_months(first, 1) - first).days
    day_index = range(1, days + 1)

    def running(start: date) -> pd.Series:
        end = add_months(start, 1)
        month = out[(out["date"] >= start) & (out["date"] < end)]
        by_day = month.groupby(month["date"].map(lambda d: d.day))["spend"].sum()
        return by_day.reindex(day_index, fill_value=0.0).cumsum()   # a shorter month carries its total on

    earlier = []
    for k in range(1, 13):   # look back up to a year for the complete months that had any spend
        start = add_months(first, -k)
        if ((out["date"] >= start) & (out["date"] < add_months(start, 1))).any():
            earlier.append(running(start))
        if len(earlier) == months:
            break
    if not earlier:
        return None
    this = running(first)
    this[this.index > today.day] = float("nan")
    return pd.DataFrame({"Day": list(day_index), "This month": this.values,
                         "Usual": pd.concat(earlier, axis=1).mean(axis=1).values})


def payee(df: pd.DataFrame) -> pd.Series:
    """Who a payment went to, as the unusual-payment alert names it: the merchant, else the payee."""
    return df["merchant_name"].where(df["merchant_name"].notna() & (df["merchant_name"] != ""), df["counterparty_name"])


def unusual_payments_in(payments: pd.DataFrame, ids: set, z: float, min_history: int, min_gap: float,
                        history_days: int = 365) -> pd.DataFrame:
    """The payments among `ids` far above what that payee usually costs, judged as the Telegram alert judges them
    (unusual_payments.unusual) against the payee's payments in the year before each one. Biggest jump first:
    id, created_at, Payee, Amount, Usual, Times usual. `payments` has one row per payment (not per split part)."""
    from unusual_payments import unusual
    out = payments[(payments["amount"] < 0) & (payments["skipped"] != True)].copy()
    out["Payee"] = payee(out)
    out = out[out["Payee"].notna()]
    found = []
    for name, group in out.groupby("Payee"):
        if not group["id"].isin(ids).any() or len(group) <= min_history:
            continue
        for row in group[group["id"].isin(ids)].itertuples():
            since = row.created_at - pd.Timedelta(days=history_days)
            history = group[(group["id"] != row.id) & (group["created_at"] >= since)
                            & (group["created_at"] <= row.created_at)]
            spend = -row.amount
            usual = unusual(spend, [-a for a in history["amount"]], z, min_history, min_gap)
            if usual is not None:
                found.append({"id": row.id, "created_at": row.created_at, "Payee": name, "Amount": spend,
                              "Usual": round(usual, 2), "Times usual": round(spend / usual, 1)})
    cols = ["id", "created_at", "Payee", "Amount", "Usual", "Times usual"]
    return pd.DataFrame(found, columns=cols).sort_values("Times usual", ascending=False).reset_index(drop=True)


def biggest_payments(lines: pd.DataFrame) -> pd.DataFrame:
    """The range's spending payments, biggest first: id, created_at, Payee, Category, Amount. A split payment
    counts its Spend parts only, as the Actual Spend card does, and is named by its biggest part's category."""
    spend = lines[lines["role"].isin(ROLE_METRICS.get("Spend", [])) & (lines["amount"] < 0)].copy()
    cols = ["id", "created_at", "Payee", "Category", "Amount"]
    if spend.empty:
        return pd.DataFrame(columns=cols)
    spend["Payee"] = payee(spend)
    spend["Amount"] = -spend["amount"]
    spend = spend.sort_values("Amount", ascending=False)
    out = spend.groupby("id", sort=False).agg(created_at=("created_at", "first"), Payee=("Payee", "first"),
                                              Category=("llm_category", "first"), Amount=("Amount", "sum"))
    return out.reset_index().sort_values("Amount", ascending=False).reset_index(drop=True)[cols]


def new_payees(payments: pd.DataFrame, ids: set, since: date) -> pd.DataFrame:
    """Payees paid for the first time on or after `since`, with that first payment among `ids`: often a new
    subscription or a one-off worth checking. Newest first: id, created_at, Payee, Amount (the first payment),
    Times (payments to them since). Money out only, skipped payments left out."""
    out = payments[(payments["amount"] < 0) & (payments["skipped"] != True)].copy()
    out["Payee"] = payee(out)
    out = out[out["Payee"].notna()].sort_values("created_at")
    cols = ["id", "created_at", "Payee", "Amount", "Times"]
    first = out.groupby("Payee").head(1)
    first = first[(first["created_at"].dt.date >= since) & first["id"].isin(ids)].copy()
    if first.empty:
        return pd.DataFrame(columns=cols)
    first["Amount"] = -first["amount"]
    times = out[out["created_at"].dt.date >= since].groupby("Payee").size()
    first["Times"] = first["Payee"].map(times).astype(int)
    return first.sort_values("created_at", ascending=False).reset_index(drop=True)[cols]


TOP_MERCHANTS = 5   # rows in the Overview's "Where it went, by place"


def top_merchants(lines: pd.DataFrame, count: int = TOP_MERCHANTS) -> pd.DataFrame:
    """Who the range's Actual Spend went to, biggest first: Place (the merchant, else the payee, else the
    description), Amount, Payments and % of spend. Counted as the Top Merchants page counts it."""
    cols = ["Place", "Amount", "Payments", "% of spend"]
    spend = lines[lines["role"].isin(ROLE_METRICS["Spend"]) & (lines["amount"] < 0)].copy()
    if spend.empty:
        return pd.DataFrame(columns=cols)
    spend["Place"] = merchant_display_name(spend).fillna(spend["description"]).fillna("Unknown")
    out = (spend.groupby("Place").agg(Amount=("amount", lambda a: -a.sum()), Payments=("id", "nunique"))
           .reset_index().sort_values(["Amount", "Place"], ascending=[False, True]))
    out["% of spend"] = out["Amount"] / out["Amount"].sum() * 100
    return out.head(count).reset_index(drop=True)[cols]


# Label models that mean you chose the category for that payment yourself: a quick tap, a dashboard edit, a pick on
# a new-category card. Everything else is the classifier (a claude-* model), a rule, or an approved restructure.
OWNER_MODELS = ("quick-tap", "manual", "category-proposal")


def label_summary(rows: pd.DataFrame, ids: set) -> dict:
    """How well sorted the payments in `ids` are, from one row per payment (id, has_context, model: the latest
    label's, ai_labelled: the classifier labelled it at some point, corrected: and it was later moved). The
    correction counts are over every payment, whatever the range: the classifier's record so far."""
    shown = rows[rows["id"].isin(ids)]
    labelled = shown[shown["model"].notna()]
    n = len(shown)

    def share(count):
        return count / n * 100 if n else None

    model = labelled["model"].fillna("")
    return {
        "payments": n,
        "with_context": share(int(shown["has_context"].sum())),
        "by_you": share(int(model.isin(OWNER_MODELS).sum())),
        "by_classifier": share(int(model.str.startswith("claude").sum())),
        "by_rules": share(int((model == "rule").sum())),
        "uncategorised": share(n - len(labelled)),
        "ai_labelled": int(rows["ai_labelled"].sum()),
        "corrected": int(rows["corrected"].sum()),
    }
