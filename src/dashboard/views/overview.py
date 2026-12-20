"""Overview: this period's income, spending, saving and investing, against the period before."""
import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import psycopg
import streamlit as st
from dashboard_helpers import (FREQ_MONTHLY, OWNER_MODELS, PACE_MONTHS, ROLE_METRICS, actual_masks, actual_totals,
                               money_in_and_out, pct_delta, role_breakdown, spending_pace, summary_check,
                               unusual_payments_in, biggest_payments, new_payees, top_merchants, label_summary)
from ui import so_far_month, label_so_far, _fmt, _delta_badge, _colour_range, _section, _card_rows, md_text, row_colors, METRIC_SCALES, _query, cached_read
from page_context import shared
import budgets as bg
import budget_charts
import trends
import outgoings
from subscriptions import get_subscriptions
import backups
import alert_settings as AS
import app_settings

LONDON = ZoneInfo("Europe/London")

filtered, prev_filtered, all_lines, payments, date_from, date_to = shared(
    'filtered_lines', 'prev_filtered_lines', 'all_lines', 'df', 'date_from', 'date_to')




allio = money_in_and_out(filtered)
prev_allio = money_in_and_out(prev_filtered)
allio_d = {key: pct_delta(allio[key], prev_allio[key]) for key in ("money_in", "money_out", "net")}
allio_sr_d = (
    round(allio["savings_rate"] - prev_allio["savings_rate"], 1)
    if allio["savings_rate"] is not None and prev_allio["savings_rate"] is not None else None
)

def _categories_for(role_mask) -> str:
    """Parent category names by default (keeps 'Spend', which spans most
    of the taxonomy, to a short list) -- only drills into individual
    Parent:Subcategory names for a parent whose subcategories are split
    across roles (e.g. Income, where Refunds is Excluded but the rest
    counts as Income), so the mixed part is actually identifiable."""
    subset = filtered.loc[role_mask, ["llm_category", "llm_subcategory"]].dropna(subset=["llm_category"])
    if subset.empty:
        return "No categories set for this role yet"
    labels = []
    for parent, group in subset.groupby("llm_category"):
        subs_in_role = set(group["llm_subcategory"].dropna())
        all_subs_for_parent = set(
            filtered.loc[filtered["llm_category"] == parent, "llm_subcategory"].dropna()
        )
        if subs_in_role and subs_in_role < all_subs_for_parent:
            labels.extend(f"{parent}:{s}" for s in subs_in_role)
        else:
            labels.append(parent)
    labels = sorted(labels)
    if len(labels) > 10:
        labels = labels[:10] + [f"+{len(labels) - 10} more"]
    return ", ".join(labels)

# The Actual figures and their rows: the logic lives in dashboard_helpers (actual_totals, actual_masks), which the
# summary check reads too. The masks are only needed here, for the category tooltips.
actual = actual_totals(filtered)
prev_actual = actual_totals(prev_filtered)
masks = actual_masks(filtered)
income_mask = masks["income"]
spend_mask = masks["spend"]
invest_mask = masks["invested"]
saving_mask = masks["saved"]
excluded_mask = masks["excluded"]
excluded_in_mask = masks["excluded_in"]

actual_d = {key: pct_delta(actual[key], prev_actual[key])
            for key in ("income", "spend", "net", "invested", "saved", "excluded", "excluded_in")}
actual_sr_d = (
    round(actual["savings_rate"] - prev_actual["savings_rate"], 1)
    if actual["savings_rate"] is not None and prev_actual["savings_rate"] is not None else None
)

delta_direction = {
    "Income": "normal", "Spend": "inverse", "Net": "normal",
    "Net %": "normal", "Invested": "normal", "Saved": "normal",
    "Transferred / Excluded": "neutral",
}
all_tooltips = {
    "All money in": "Every payment with a positive amount, whatever its category or role. Savings, investments and transfers coming in are in it too.",
    "All money out": "Every payment with a negative amount, as a positive figure, whatever its category or role. Savings, investments and transfers going out are in it too.",
    "All net": "All money in minus all money out.",
    "All Net %": "All net as a percentage of all money in.",
}
actual_static_tooltips = {
    "Net": "Actual Income minus Actual Spend.",
    "Net %": "Actual Net as a percentage of Actual Income.",
}
# (card label, colour and direction key, value, change vs previous period, is a percentage)
all_metrics = [
    ("All money in", "Income", allio["money_in"], allio_d["money_in"], False),
    ("All money out", "Spend", allio["money_out"], allio_d["money_out"], False),
    ("All net", "Net", allio["net"], allio_d["net"], False),
    ("All Net %", "Net %", allio["savings_rate"], allio_sr_d, True),
]

# Transferred/Excluded only shows its outgoing side by default -- but it
# can also carry an incoming side under the same role (e.g. an inbound
# transfer or a refund), which may be unrelated money rather than the same
# pot/account cycling. Surface it as its own card whenever it's nonzero
# rather than letting it net invisibly against the outgoing figure or
# vanish from the Overview entirely. Invested/Saved don't need this split
# -- they're already netted above.
# The two labels are fixed and short, so the direction is never cut off on a narrow card
# and a card reads the same whether or not the other side is present.
excluded_label = "Excluded out"

# (display label, color/delta-direction key, actual value, actual delta,
#  categories-mask for the tooltip, is_pct)
actual_rows = [
    ("Income", "Income", actual["income"], actual_d["income"], income_mask, False),
    ("Spend", "Spend", actual["spend"], actual_d["spend"], spend_mask, False),
    ("Net", "Net", actual["net"], actual_d["net"], None, False),
    ("Net %", "Net %", actual["savings_rate"], actual_sr_d, None, True),
    ("Invested", "Invested", actual["invested"], actual_d["invested"], invest_mask, False),
    ("Saved", "Saved", actual["saved"], actual_d["saved"], saving_mask, False),
    (excluded_label, "Transferred / Excluded", actual["excluded"], actual_d["excluded"], excluded_mask, False),
]
if actual["excluded_in"] > 0:
    actual_rows.append(("Excluded in", "Transferred / Excluded", actual["excluded_in"],
                        actual_d["excluded_in"], excluded_in_mask, False))

# With nothing before the range (All time, say) there are no vs-prev
# pills at all, so the cards needn't keep room for one.
_prev_has_data = not prev_filtered.empty

# `filtered` has one row per part of a split payment, so count payments, not rows.
_range_empty = filtered.empty
if _range_empty:
    # Without this, an empty range shows £0.00 cards that read as a real result.
    st.info("No payments in this range.")
else:
    st.caption(f"{filtered['id'].nunique()} transactions")

# An empty range keeps the charts, tables and Monthly breakdown below (they
# show their own "none in range" messages); only the £0.00 cards are skipped.
if not _range_empty:
    # Actual is the headline: the spend, income and saving the owner means by "spending".
    _section(
        "Actual",
        "Each category has a role (set in the Settings page) that decides what "
        "it counts as — e.g. refunds and transfers don't count as Income here.",
        "counted by category role",
    )
    # Income/Spend/Net/Net % first; where the money went besides spending on the row below.
    _card_rows([
        (label, _fmt(act_val, is_pct), row_colors[color_key],
         _categories_for(mask) if mask is not None else actual_static_tooltips[color_key],
         _delta_badge(act_d, "pp" if is_pct else "%", delta_direction[color_key]))
        for label, color_key, act_val, act_d, mask, is_pct in actual_rows
    ], reserve_delta=_prev_has_data, fit_width=True)

    # Every payment, by sign alone, for the owner's money in and out. Its own section, with its own labels, so
    # no card here shares a name with an Actual card that shows a different figure.
    _section(
        "All money in and out",
        "Every payment, whatever its category or role. Savings, investments and transfers are counted too, by "
        "sign alone, so these totals are not the Actual spend and income above.",
        "counted by amount sign alone",
    )
    _card_rows([
        (label, _fmt(all_val, is_pct), row_colors["All money"], all_tooltips[label],
         _delta_badge(all_d, "pp" if is_pct else "%", delta_direction[color_key]))
        for label, color_key, all_val, all_d, is_pct in all_metrics
    ], reserve_delta=_prev_has_data, fit_width=True)

TOP_CATEGORIES = 8   # bars in "Where did it go?"; the rest share one "Everything else" bar


def _page_link(label: str, page_key: str, icon: str) -> None:
    """A line that goes to the page where the thing is sorted. The pages are registered by dashboard.py, which keeps
    them in session state; without one (a test, say) the line is plain text."""
    page = st.session_state.get(page_key)
    if page is None:
        st.caption(f"{icon} {label}")
    else:
        st.page_link(page, label=label, icon=icon)


def _budget_flags():
    """This month's budgets that are over, and those nearly used. Read only."""
    mb = bg.month_budgets()
    return ([s.category for s in mb.statuses if s.state == "over"],
            [s.category for s in mb.statuses if s.state == "near"])


_budget_flags = cached_read(_budget_flags)


def _due_soon():
    """Subscriptions expected in the next 7 days, soonest first, as (name, amount, date). Read only."""
    today = bg.today_london()
    subs = get_subscriptions()
    claims = outgoings.read_subscription_payments(subs, today)
    last_paid, usual_days = outgoings.schedule(claims)
    upcoming = outgoings.upcoming_charges(subs, last_paid, today, days=7, usual_days=usual_days)
    return [(c.name, float(c.amount), c.date) for c in upcoming.charges]


_due_soon = cached_read(_due_soon)


PROPOSAL_KINDS = (   # (table, one, many): what the worker has asked about on Telegram and is waiting to hear
    ("rule_suggestions", "rule suggestion", "rule suggestions"),
    ("category_proposals", "new category", "new categories"),
    ("taxonomy_proposals", "category change", "category changes"),
)


def _pending_proposals():
    """How many of each kind of proposal are still waiting for an answer, as (one, many, count). Read only."""
    out = []
    for table, one, many in PROPOSAL_KINDS:
        try:
            n = _query(f"SELECT COUNT(*) AS n FROM {table} WHERE status = 'pending'")[0]["n"]
        except psycopg.errors.UndefinedTable:   # an older database without this table yet
            continue
        if n:
            out.append((one, many, n))
    return out


_pending_proposals = cached_read(_pending_proposals)


def _monthly_frame():
    """Actual income, spend, invested and saved per month in the range, newest first, or None with no payments.
    The chart and the Monthly breakdown table both read this."""
    if filtered.empty or "created_at" not in filtered.columns:
        return None
    mdf = filtered.copy()
    mdf["_month"] = pd.to_datetime(mdf["created_at"]).dt.to_period("M").astype(str)
    spend_roles = ROLE_METRICS.get("Spend", [])
    income_roles = ROLE_METRICS.get("Income", [])
    invest_roles = ROLE_METRICS.get("Invested", [])
    saving_roles = ROLE_METRICS.get("Saved", [])
    mdf["_income"] = mdf.apply(lambda r: r["amount"] if r["role"] in income_roles and r["amount"] > 0 else 0, axis=1)
    mdf["_spend"] = mdf.apply(lambda r: abs(r["amount"]) if r["role"] in spend_roles and r["amount"] < 0 else 0, axis=1)
    mdf["_invested"] = mdf.apply(lambda r: -r["amount"] if r["role"] in invest_roles else 0, axis=1)
    mdf["_saved"] = mdf.apply(lambda r: -r["amount"] if r["role"] in saving_roles else 0, axis=1)
    monthly = (
        mdf.groupby("_month")
        .agg(_income=("_income", "sum"), _spend=("_spend", "sum"),
             _invested=("_invested", "sum"), _saved=("_saved", "sum"))
        .reset_index()
        .sort_values("_month", ascending=False)
    )
    monthly["Net"] = (monthly["_income"] - monthly["_spend"]).round(2)
    per_income = monthly["_income"].where(monthly["_income"] > 0)
    monthly["Net %"] = monthly["Net"] / per_income * 100
    monthly["Saved %"] = monthly["_saved"] / per_income * 100
    monthly["Investment Rate"] = monthly["_invested"] / per_income * 100
    monthly = monthly.rename(columns={"_month": "Month", "_income": "Income", "_spend": "Spend",
                                      "_invested": "Invested", "_saved": "Saved"})
    so_far = so_far_month(date_to)
    monthly["Label"] = monthly["Month"].map(lambda m: label_so_far(m, so_far))
    return monthly


def _payday_forecast(today):
    """What's expected to go out before the next payday (outgoings.before_payday), from a year of the ledger.
    The Budget page shows the same forecast in full. Read only."""
    income, spend = outgoings.read_money(today - timedelta(days=366))
    return outgoings.before_payday(income, spend, today)


_payday_forecast = cached_read(_payday_forecast)


def _budget_month(month):
    """One month's budgets (bg.month_budgets): each one's spend, what's due, and its pace. Read only."""
    return bg.month_budgets(month=month)


_budget_month = cached_read(_budget_month)


def _budget_history(months: int, month):
    """Spent in budgeted categories each month, the `months` up to `month`, against the budgets each had. Read only."""
    return bg.history(months, end=month)


_budget_history = cached_read(_budget_history)


# ── This month ─────────────────────────────────────────────────────────────────
# Where you stand now, whatever range the sidebar shows: the cards above look back, this looks ahead.
st.divider()
_section("This month", "Where you stand today, whatever range is picked in the sidebar. Spend only, as the Actual "
         "Spend card counts it. Payday is found from your regular income, so its date is an estimate.",
         "from today, whatever the range")
_today = bg.today_london()
_month_cards = []
try:
    _f = _payday_forecast(_today)
except Exception:
    _f = None
    st.caption("💷 The payday forecast couldn't be worked out just now.")
if _f is not None and _f.status == "ok":
    _days_to_pay = (_f.next_payday - _today).days
    _month_cards += [
        ("Still to go before payday", _fmt(_f.still_to_go), row_colors["Spend"],
         f"Your usual spend in a pay cycle ({_fmt(_f.cycle_spend)}, the median of your last {_f.cycles_used}) minus "
         f"the {_fmt(_f.spent_so_far)} spent since payday on {_f.last_payday:%d %b}.", ""),
        ("Next payday", f"{_f.next_payday:%d %b}", row_colors["Income"],
         f"{_days_to_pay} day{'s' if _days_to_pay != 1 else ''} away (an estimate, from the usual day your pay "
         f"arrives). Last pay: {_fmt(_f.last_pay)}.", ""),
    ]
elif _f is not None and _f.status == "not_enough":
    st.caption(f"💷 Payday forecast: {outgoings.NOT_ENOUGH_HISTORY.lower()} ({_f.cycles_used} of "
               f"{outgoings.CYCLES_NEEDED} pay cycles at your current pay).")
elif _f is not None:
    st.caption("💷 No regular payday found yet, so there's no forecast to payday.")
if _month_cards:
    _card_rows(_month_cards, fit_width=True)

# Spending pace: this month's running total against a usual month's, so "am I on track?" has an answer mid-month.
_pace = spending_pace(all_lines, _today) if not all_lines.empty else None
if _pace is not None:
    _now_spent = float(_pace.loc[_pace["Day"] == _today.day, "This month"].iloc[0])
    _usual_now = float(_pace.loc[_pace["Day"] == _today.day, "Usual"].iloc[0])
    if _now_spent == 0 and _usual_now == 0:   # nothing spent yet, and a usual month hasn't either: nothing to say
        _pace = None
if _pace is not None:
    _gap = _now_spent - _usual_now
    _gap_text = ("right on your usual" if abs(_gap) < 1 else
                 f"{_fmt(abs(_gap))} {'more' if _gap > 0 else 'less'} than usual")
    st.markdown(f"**Spending pace** · day {_today.day}: {_fmt(_now_spent)} spent, usually {_fmt(_usual_now)} "
                f"by now, so {_gap_text}.")
    _pace_fig = go.Figure()
    _pace_fig.add_trace(go.Scatter(
        x=_pace["Day"], y=_pace["Usual"], name=f"Usual (last {PACE_MONTHS} months)", mode="lines",
        line=dict(color="rgba(160,160,160,0.9)", width=2, dash="dot"),
        hovertemplate="Usual: £%{y:,.0f}<extra></extra>"))
    _pace_fig.add_trace(go.Scatter(
        x=_pace["Day"], y=_pace["This month"], name="This month", mode="lines",
        line=dict(color="#3498db", width=2), hovertemplate="This month: £%{y:,.0f}<extra></extra>"))
    _pace_fig.add_trace(go.Scatter(   # the point for today, labelled, so the gap reads without hovering
        x=[_today.day], y=[_now_spent], mode="markers+text", showlegend=False, hoverinfo="skip",
        marker=dict(color="#3498db", size=9, line=dict(color="rgba(14,17,23,1)", width=2)),
        text=[_fmt(_now_spent)], textposition="top left"))
    _pace_fig.update_layout(
        height=260, margin=dict(l=0, r=0, t=10, b=0), hovermode="x unified",
        xaxis=dict(title="Day of the month", range=[0.5, len(_pace) + 0.5], dtick=7, showgrid=False),
        yaxis=dict(tickprefix="£", tickformat=",.0f", gridcolor="rgba(128,128,128,0.15)", rangemode="tozero",
                   automargin=True),
        legend=dict(orientation="h", y=1.08, x=0))
    st.plotly_chart(_pace_fig, width="stretch", key="overview_pace_chart")


_page_link("The forecast to payday, with the subscriptions due before it, is on Budget.", "budget_page", "🎯")

# ── Budgets ────────────────────────────────────────────────────────────────────
# Budgets are monthly, so this shows one month: the one the range ends in (this month, unless you've stepped back).
# A range over several months adds spent against budget for each of them.
BUDGET_MONTHS_MAX = 12   # months in the spent-against-budget chart
st.divider()
_range_end = min(max(date_from, date_to), _today)
_budget_for = bg.month_start(_range_end)
_range_months = trends.months_between(min(date_from, date_to), _range_end)
_section("Budgets", "Budgets are monthly, so this shows the month your range ends in. Spent counts as the Actual "
         "Spend card does; subscriptions are fixed costs, paid or still due. Over several months, the chart below "
         "has each month against the budgets it had.", f"{_budget_for:%B %Y}")
try:
    _mb = _budget_month(_budget_for)
except Exception:
    _mb = None
    st.caption("🎯 Budgets couldn't be read just now.")
if _mb is not None and not _mb.statuses and not _mb.current:
    st.caption(f"🎯 You had no budgets in {_mb.month:%B %Y}. Budgets count from the month they're set in.")
elif _mb is not None and not _mb.statuses:
    _page_link("No budgets yet. Set some on Budget, where there are suggestions to start from.", "budget_page", "🎯")
elif _mb is not None:
    _left = _mb.budgeted - _mb.spent - _mb.due
    _budget_cards = [
        ("Budgeted", _fmt(_mb.budgeted), row_colors["Saved"], "The monthly budgets added up.", ""),
        ("Spent", _fmt(_mb.spent), row_colors["Spend"], f"Spent in budgeted categories in {_mb.month:%B}.", ""),
        ("Budget left", _fmt(_left), row_colors["Saved"] if _left >= 0 else row_colors["Spend"],
         "Budgeted, less what's been spent" + (" and the subscriptions still due in them" if _mb.current else "")
         + ". Categories without a budget aren't counted.", ""),
    ]
    if _mb.current:
        _days_left = _mb.days - _mb.day + 1
        _budget_cards.append(
            ("A day, to stay in budget", _fmt(_left / _days_left) if _left > 0 else "—", row_colors["Saved"],
             f"Budget left over the {_days_left} day{'s' if _days_left != 1 else ''} left this month, today included."
             + ("" if _left > 0 else " Nothing is left, so there's no daily figure."), ""))
    else:
        _over = [b for b in _mb.statuses if b.state == "over"]
        _budget_cards.append(("Went over", f"{len(_over)} of {len(_mb.statuses)}",
                              row_colors["Spend"] if _over else row_colors["Saved"],
                              "Budgets that ended the month over.", ""))
    _card_rows(_budget_cards, fit_width=True)
    budget_charts.fill_chart(_mb, key="overview_budget_fill")
    if len(_range_months) > 1:
        st.markdown("**Spent against budget, month by month**")
        budget_charts.history_chart(_budget_history(min(len(_range_months), BUDGET_MONTHS_MAX), _budget_for),
                                    key="overview_budget_history")
    _page_link("Set budgets, see past months and the alerts sent, on Budget.", "budget_page", "🎯")

# ── Needs you ──────────────────────────────────────────────────────────────────
# Only what's waiting on the owner, each line going to where it's sorted. "All clear" when nothing is.
st.divider()
_section("Needs you", "Only what's waiting on you, across the app. Each line goes to the page where you sort it.",
         "across the app")
_needs = 0
_n_uncl = filtered.loc[filtered["llm_category"].isna(), "id"].nunique() if not filtered.empty else 0
if _n_uncl:
    _page_link(f"{_n_uncl} payment{'s' if _n_uncl != 1 else ''} in this range without a category. "
               "Sort them on Queue.", "queue_page", "🗂️")
    _needs += 1
_unsorted = (all_lines.loc[(all_lines["line_no"] > 0) & all_lines["llm_subcategory"].isna(), "id"].nunique()
             if not all_lines.empty and "line_no" in all_lines.columns else 0)
if _unsorted:
    st.caption(f"✂️ {_unsorted} split payment{'s have' if _unsorted != 1 else ' has'} a part without a category. "
               "Change it on Transactions, or reword it on its Payment page.")
    _needs += 1
try:
    _over, _near = _budget_flags()
except Exception:
    _over, _near = [], []
    st.caption("🎯 Budgets couldn't be read just now.")
if _over or _near:
    _parts = []
    if _over:
        _parts.append("over budget: " + ", ".join(_over))
    if _near:
        _parts.append("nearly used: " + ", ".join(_near))
    _page_link("This month, " + "; ".join(_parts) + ".", "budget_page", "🎯")
    _needs += 1
try:
    _due = _due_soon()
except Exception:
    _due = []
    st.caption("🔁 Subscriptions couldn't be read just now.")
if _due:
    _due_total = sum(amount for _, amount, _ in _due)
    _names = ", ".join(f"{name} ({when:%a %d %b})" for name, _, when in _due[:4])
    if len(_due) > 4:
        _names += f" and {len(_due) - 4} more"
    _page_link(f"{len(_due)} subscription{'s' if len(_due) != 1 else ''} due in the next 7 days, about "
               f"{_fmt(_due_total)}: {_names}.", "subscriptions_page", "🔁")
    _needs += 1
_proposals = _pending_proposals()
_rule_suggestions = [n for one, _, n in _proposals if one == "rule suggestion"]
if _rule_suggestions:
    _n = _rule_suggestions[0]
    _page_link(f"{_n} rule suggestion{'s' if _n != 1 else ''} waiting: answer on Rules, or on Telegram.",
               "rules_page", "💡")
    _needs += 1
_proposals = [p for p in _proposals if p[0] != "rule suggestion"]
if _proposals:
    _what = [f"{n} {one if n == 1 else many}" for one, many, n in _proposals]
    _what = ", ".join(_what[:-1]) + " and " + _what[-1] if len(_what) > 1 else _what[0]
    _page_link(f"{_what} waiting: answer on Queue, or on Telegram.", "queue_page", "📨")
    _needs += 1
if not _needs:
    st.caption("✅ All clear: nothing is waiting on you.")


def _bills(today):
    """Active subscriptions: (how many, their cost a month, the charges expected in the next 30 days as (name,
    amount, date), those charges' total). Read only."""
    subs = get_subscriptions()
    active = [s for s in subs if s["active"]]
    claims = outgoings.read_subscription_payments(subs, today)
    last_paid, usual_days = outgoings.schedule(claims)
    upcoming = outgoings.upcoming_charges(subs, last_paid, today, days=30, usual_days=usual_days)
    monthly = sum(float(s["amount"]) * FREQ_MONTHLY[s["frequency"]] for s in active)
    return (len(active), monthly, [(c.name, float(c.amount), c.date) for c in upcoming.charges],
            float(upcoming.total))


_bills = cached_read(_bills)
BILLS_LISTED = 5   # upcoming charges named under the cards

# ── Regular bills ──────────────────────────────────────────────────────────────
# What's committed every month before any choice is made, whatever the range.
st.divider()
_section("Regular bills", "Your active subscriptions, at a monthly rate, against a usual month's Actual Income "
         f"(the median of your last {trends.RECENT_MONTHS} finished months). Due dates are estimates.",
         "committed every month")
try:
    _n_subs, _bills_monthly, _bills_next, _bills_next_total = _bills(_today)
except Exception:
    _n_subs = None
    st.caption("🔁 Subscriptions couldn't be read just now.")
if _n_subs == 0:
    _page_link("No subscriptions set up yet. Add them, or pick from the suggestions, on Subscriptions.",
               "subscriptions_page", "🔁")
elif _n_subs:
    _usual_income = trends.recent_typical(all_lines, _today, "Income")
    _bill_cards = [
        ("A month", _fmt(_bills_monthly), row_colors["Spend"],
         f"{_n_subs} active subscription{'s' if _n_subs != 1 else ''}, each at a monthly rate (an annual one is a "
         "twelfth, a weekly one 52 ÷ 12).", ""),
        ("Of a usual month's income",
         _fmt(_bills_monthly / _usual_income * 100, True) if _usual_income else "—", row_colors["Spend"],
         "Regular bills a month as a share of a usual month's Actual Income."
         + ("" if _usual_income else " There's no finished month with income yet."), ""),
        ("Due in the next 30 days", _fmt(_bills_next_total), row_colors["Spend"],
         f"{len(_bills_next)} charge{'s' if len(_bills_next) != 1 else ''} expected, from when each was last paid.",
         ""),
    ]
    _card_rows(_bill_cards, per_row=3, fit_width=True)
    if _bills_next:
        _soonest = ", ".join(f"{name} {_fmt(amount)} ({when:%a %d %b})" for name, amount, when in _bills_next[:BILLS_LISTED])
        if len(_bills_next) > BILLS_LISTED:
            _soonest += f" and {len(_bills_next) - BILLS_LISTED} more"
        st.caption(("Next: " + _soonest + ".").replace("$", r"\$"))
    _page_link("Every subscription, and the ones suggested, on Subscriptions.", "subscriptions_page", "🔁")

# ── Versus a usual month ───────────────────────────────────────────────────────
# Which way your spending is moving, category by category, whatever the range.
st.divider()
_section("Lately, against before",
         f"Actual Spend a month in your last {trends.TREND_MONTHS} finished months, against the "
         f"{trends.TREND_MONTHS} before them, over all your payments whatever the range.",
         "which categories are moving")
_up, _down = trends.usual_movers(all_lines, _today)
if _up.empty and _down.empty:
    st.caption(f"Not enough finished months yet: this needs {trends.TREND_MONTHS * 2} to compare.")
else:
    _mover_columns = {
        "Lately": st.column_config.NumberColumn("A month lately", format="£%,.0f"),
        "Before": st.column_config.NumberColumn("A month before", format="£%,.0f"),
        "Change": st.column_config.NumberColumn("Change", format="£%+,.0f"),
        "Change %": st.column_config.NumberColumn("Change %", format="%+.0f%%",
                                                  help="Blank for a category that's new."),
    }
    _left_col, _right_col = st.columns(2)
    for _col, _title, _rows_moved, _none in ((_left_col, "Up most", _up, "Nothing has gone up."),
                                              (_right_col, "Down most", _down, "Nothing has gone down.")):
        with _col:
            st.markdown(f"**{_title}**")
            if _rows_moved.empty:
                st.caption(_none)
            else:
                st.dataframe(_rows_moved[["Category", "Lately", "Before", "Change", "Change %"]],
                             hide_index=True, width="stretch", column_config=_mover_columns)
_page_link("Every category, month by month, on Over Time.", "over_time_page", "📈")

WORTH_A_LOOK_ROWS = 5   # rows in each "Worth a look" list


def _payment_table(rows: pd.DataFrame, key: str, columns: dict) -> None:
    """A short list of payments; picking one opens its Payment details page, as the Queue does."""
    shown = rows.head(WORTH_A_LOOK_ROWS).reset_index(drop=True)
    table = shown.drop(columns=["id"]).rename(columns={"created_at": "Date"})
    table["Date"] = pd.to_datetime(table["Date"]).dt.strftime("%a %d %b")
    event = st.dataframe(table, hide_index=True, width="stretch", key=key, on_select="rerun",
                         selection_mode="single-row",
                         column_config={"Date": st.column_config.TextColumn("Date"), **columns})
    picked = event.selection.rows if event is not None and hasattr(event, "selection") else []
    if picked:
        st.session_state.payment_id = shown.loc[picked[0], "id"]
        st.switch_page("views/payment.py")
    if len(rows) > WORTH_A_LOOK_ROWS:
        st.caption(f"and {len(rows) - WORTH_A_LOOK_ROWS} more in this range. Pick a row to open the payment.")
    else:
        st.caption("Pick a row to open the payment.")


def _unusual(ids: frozenset):
    """The payments in range far above their payee's usual, by the unusual-payment alert's own settings."""
    return unusual_payments_in(payments, set(ids), AS.LEVELS[app_settings.get(AS.UNUSUAL_LEVEL)],
                               app_settings.get(AS.UNUSUAL_MIN_HISTORY), float(app_settings.get(AS.UNUSUAL_MIN_GAP)))


_unusual = st.cache_data(ttl=60, show_spinner=False)(_unusual)

# ── Worth a look ───────────────────────────────────────────────────────────────
# Payments in the range that stand out, each opening its Payment details page.
if not filtered.empty:
    st.divider()
    _section("Worth a look", "Payments in this range that stand out. Pick one to open it.", "payments that stand out")
    st.markdown("**Unusual payments**")
    _odd = _unusual(frozenset(filtered["id"]))
    if _odd.empty:
        st.caption("None: every payment is within its usual range for that payee.")
    else:
        _payment_table(_odd, "overview_unusual", {
            "Amount": st.column_config.NumberColumn("Amount", format="£%,.2f"),
            "Usual": st.column_config.NumberColumn("Usually", format="£%,.2f",
                                                   help="The usual amount to this payee over the year before."),
            "Times usual": st.column_config.NumberColumn("× usual", format="%.1f×"),
        })
    _big = biggest_payments(filtered)
    if not _big.empty:
        st.markdown("**Biggest payments**")
        _big_total = float(_big["Amount"].sum())
        _top = float(_big.head(WORTH_A_LOOK_ROWS)["Amount"].sum())
        st.caption(f"The top {min(WORTH_A_LOOK_ROWS, len(_big))} are {_top / _big_total * 100:.0f}% of this range's "
                   "spending.")
        _payment_table(_big, "overview_biggest", {
            "Amount": st.column_config.NumberColumn("Amount", format="£%,.2f"),
        })
    st.markdown("**New places**")
    _range_start = min(date_from, date_to)
    if payments.empty or payments["created_at"].min().date() >= _range_start:
        st.caption("This range starts with your history, so every payee in it is new. Pick a later range to see "
                   "who you paid for the first time.")
    else:
        _new = new_payees(payments, set(filtered["id"]), _range_start)
        if _new.empty:
            st.caption("No one new: everyone you paid in this range, you'd paid before.")
        else:
            _payment_table(_new, "overview_new_payees", {
                "Amount": st.column_config.NumberColumn("First payment", format="£%,.2f"),
                "Times": st.column_config.NumberColumn("Payments", help="Payments to them since, in this range or after."),
            })

# ── Where did it go? ───────────────────────────────────────────────────────────
# One question, one chart: the biggest categories of spending, each with its share and its change on the period
# before. Then every category in a table, with its share of spending and of income.
st.divider()
_section("Where did it go?",
         "Actual spend by category for this range, counted by category role as the cards above are. The bars are the "
         f"{TOP_CATEGORIES} biggest categories, with the rest together; the table lists every one.",
         "spend by category")
# Total actual income for the range, for each category's "% of income" (e.g. rent is 28% of income).
_income_total = role_breakdown(filtered, ROLE_METRICS["Income"], "llm_category", sign="positive")["Amount"].sum()
_spend_cat = role_breakdown(filtered, ROLE_METRICS["Spend"], "llm_category", sign="negative")
if _spend_cat.empty:
    st.info("No spending in this range.")
else:
    _spend_cat = _spend_cat.sort_values("Amount", ascending=False).reset_index(drop=True)
    _total_spend = float(_spend_cat["Amount"].sum())
    _prev_cat = role_breakdown(prev_filtered, ROLE_METRICS["Spend"], "llm_category", sign="negative")
    _prev_by_cat = dict(zip(_prev_cat["Category"], _prev_cat["Amount"])) if not _prev_cat.empty else {}
    _bars = _spend_cat.head(TOP_CATEGORIES).copy()
    _rest = _spend_cat.iloc[TOP_CATEGORIES:]
    if not _rest.empty:
        _bars = pd.concat([_bars, pd.DataFrame([{"Category": f"Everything else ({len(_rest)})",
                                                  "Amount": float(_rest["Amount"].sum())}])], ignore_index=True)

    def _bar_label(row) -> str:
        share = row["Amount"] / _total_spend * 100
        before = _prev_by_cat.get(row["Category"])
        change = pct_delta(row["Amount"], before) if before else None
        return f"{share:.0f}%" + (f" · {change:+.0f}% on before" if change is not None else "")

    _bars["Label"] = _bars.apply(_bar_label, axis=1)
    _bars = _bars.iloc[::-1]   # a horizontal bar chart draws the first row at the bottom
    _fig = px.bar(_bars, x="Amount", y="Category", orientation="h", text="Label",
                  labels={"Amount": "Spent (£)", "Category": ""},
                  color="Amount", color_continuous_scale=METRIC_SCALES["Spend"],
                  range_color=_colour_range(_bars["Amount"]))
    _fig.update_traces(textposition="outside", cliponaxis=False, hovertemplate="%{y}: £%{x:,.2f}<extra></extra>")
    _fig.update_layout(showlegend=False, coloraxis_showscale=False, height=max(280, len(_bars) * 38 + 60),
                       xaxis_tickprefix="£", xaxis_tickformat=",.0f", margin=dict(l=0, r=0, t=10, b=0),
                       yaxis_automargin=True)
    st.plotly_chart(_fig, width="stretch", key="overview_where_chart")

    _table = _spend_cat.copy()
    _table["% of total"] = _table["Amount"] / _total_spend * 100
    _columns = {
        "Amount": st.column_config.NumberColumn("Amount", format="£%,.2f"),
        "% of total": st.column_config.NumberColumn("% of total", format="%.1f%%",
                                                    help="This much of the range's Actual Spend."),
    }
    if _income_total > 0:
        _table["% of income"] = _table["Amount"] / _income_total * 100
        _columns["% of income"] = st.column_config.NumberColumn("% of income", format="%.1f%%",
                                                                help="This much of the range's Actual Income.")
    st.dataframe(_table, hide_index=True, width="stretch", column_config=_columns,
                 height=min(35 * (len(_table) + 1) + 2, 600))

    st.markdown("**And by place**")
    st.dataframe(top_merchants(filtered), hide_index=True, width="stretch", column_config={
        "Amount": st.column_config.NumberColumn("Amount", format="£%,.2f"),
        "Payments": st.column_config.NumberColumn("Payments"),
        "% of spend": st.column_config.NumberColumn("% of spend", format="%.1f%%",
                                                    help="This much of the range's Actual Spend."),
    })
    _page_link("Every place you've paid, on Top Merchants.", "merchants_page", "🏪")

# ── Saving and investing ───────────────────────────────────────────────────────
# What the range put away, its share of income, and the running total since your first payment.
_all_actual = actual_totals(all_lines) if not all_lines.empty else None
if _all_actual is not None and (_all_actual["saved"] or _all_actual["invested"]):
    st.divider()
    _section("Saving and investing", "Net money into savings and investment categories: what you put in, less "
             "what you took back out.", "put away")
    _put_away = actual["saved"] + actual["invested"]
    _since = pd.to_datetime(all_lines["created_at"]).min()
    _all_put_away = _all_actual["saved"] + _all_actual["invested"]
    _put_cards = [
        ("Put away in this range", _fmt(_put_away), row_colors["Saved"],
         f"{_fmt(actual['saved'])} saved and {_fmt(actual['invested'])} invested.", ""),
        ("Of this range's income", _fmt(_put_away / actual["income"] * 100, True) if actual["income"] > 0 else "—",
         row_colors["Saved"], "Put away as a share of the range's Actual Income.", ""),
    ]
    if min(date_from, date_to) > _since.date():   # a range that starts with your history: the same figure again
        _put_cards.append((f"Put away since {_since:%b %Y}", _fmt(_all_put_away), row_colors["Saved"],
                           f"Every payment since your first: {_fmt(_all_actual['saved'])} saved and "
                           f"{_fmt(_all_actual['invested'])} invested.", ""))
    _card_rows(_put_cards, per_row=3, fit_width=True)
    _page_link("Saved and invested each month, with the running total, on Over Time.", "over_time_page", "📈")

# ── Income by source ───────────────────────────────────────────────────────────
_sources = role_breakdown(filtered, ROLE_METRICS["Income"], "llm_subcategory", sign="positive")
if not _sources.empty:
    st.divider()
    _section("Income by source", "Actual Income in this range, by its subcategory.", "where it came from")
    _sources = _sources.sort_values("Amount", ascending=False).reset_index(drop=True)
    _sources_total = float(_sources["Amount"].sum())
    if len(_sources) == 1:
        st.caption(f"All of it, {_fmt(_sources_total)}, from {_sources.loc[0, 'Subcategory']}.")
    else:
        _src = _sources.iloc[::-1].copy()
        _src["Label"] = (_src["Amount"] / _sources_total * 100).map(lambda v: f"{v:.0f}%")
        _src_fig = px.bar(_src, x="Amount", y="Subcategory", orientation="h", text="Label",
                          labels={"Amount": "Income (£)", "Subcategory": ""})
        _src_fig.update_traces(marker_color="#2ecc71", textposition="outside", cliponaxis=False,
                               hovertemplate="%{y}: £%{x:,.2f}<extra></extra>")
        _src_fig.update_layout(height=max(200, len(_src) * 38 + 60), margin=dict(l=0, r=0, t=10, b=0),
                               xaxis_tickprefix="£", xaxis_tickformat=",.0f", yaxis_automargin=True)
        st.plotly_chart(_src_fig, width="stretch", key="overview_income_chart")

# ── Month by month ─────────────────────────────────────────────────────────────
st.divider()
_section("Month by month",
         "Actual Income and Actual Spend each month in this range, with Net (what you kept) as a line.",
         "money in, money out, and kept")
_monthly = _monthly_frame()
if _monthly is None:
    st.info("No payments in this range.")
else:
    _m = _monthly.sort_values("Month")
    _mfig = go.Figure()
    _mfig.add_bar(x=_m["Label"], y=_m["Income"], name="Money in", marker_color="#2ecc71",
                  hovertemplate="%{x}: £%{y:,.2f} in<extra></extra>")
    _mfig.add_bar(x=_m["Label"], y=_m["Spend"], name="Money out", marker_color="#e74c3c",
                  hovertemplate="%{x}: £%{y:,.2f} out<extra></extra>")
    _mfig.add_scatter(x=_m["Label"], y=_m["Net"], name="Kept (Net)", mode="lines+markers",
                      line=dict(color="#3498db", width=3),
                      hovertemplate="%{x}: £%{y:,.2f} kept<extra></extra>")
    _mfig.update_layout(barmode="group", height=340, margin=dict(l=0, r=0, t=10, b=0),
                        yaxis_tickprefix="£", yaxis_tickformat=",.0f", yaxis_automargin=True,
                        legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0))
    st.plotly_chart(_mfig, width="stretch", key="overview_month_chart")

with st.expander("Monthly breakdown (Actual)", expanded=False):
    if _monthly is None:
        st.info("No data in current filter range.")
    else:
        _so_far = so_far_month(date_to)
        if _so_far in set(_monthly["Month"]):
            st.caption(f"{_so_far} (so far) is the current month and is not finished.")
        _money = lambda label, help=None: st.column_config.NumberColumn(label, format="£%,.2f", help=help)
        st.caption("Actual basis: Income and Spend count by category role, as the Actual cards do. "
                   "Net and Net % follow from them.")
        _shown = _monthly.drop(columns=["Month"]).rename(columns={"Label": "Month"})
        st.dataframe(
            _shown[["Month", "Income", "Spend", "Invested", "Saved", "Net", "Net %", "Saved %", "Investment Rate"]],
            hide_index=True, width="stretch",
            column_config={
                "Income": _money("Income"), "Spend": _money("Spend"),
                "Invested": _money("Invested", "Net into investments; negative = taken back out."),
                "Saved": _money("Saved", "Net into savings pots; negative = taken back out."),
                "Net": _money("Net", "Income minus Spend."),
                "Net %": st.column_config.NumberColumn("Net %", format="%.1f%%", help="Net as a share of Income."),
                "Saved %": st.column_config.NumberColumn(
                    "Saved %", format="%.1f%%",
                    help="Saved into savings pots, as a share of Income. Blank when there was no income that month."),
                "Investment Rate": st.column_config.NumberColumn(
                    "Investment Rate", format="%.1f%%", help="Invested as a share of Income."),
            },
        )


def _read_summaries():
    """The weekly and monthly summaries, as they were sent. Read only."""
    return _query("SELECT period, period_key, sent_at, total_spend, total_income, net, total_invested, total_saved "
                  "FROM summaries")


_read_summaries = cached_read(_read_summaries)

with st.expander("Sent summaries, checked against this page", expanded=False):
    _sent = _read_summaries()
    if not _sent:
        st.info("No weekly or monthly summaries have been sent yet.")
    else:
        st.caption("Each Telegram summary as it was sent, beside the Actual figure this page gives for the same "
                   "period now, over all payments (the sidebar filters do not apply here). Differs means the page "
                   "gives a different figure from the one sent, usually because a payment was recategorised after "
                   "the message went out.")
        _sent_table = summary_check(_sent, all_lines)
        st.dataframe(
            _sent_table, hide_index=True, width="stretch",
            column_config={col: st.column_config.NumberColumn(col, format="£%,.2f")
                           for col in _sent_table.columns if col.endswith((" sent", " now"))},
        )


def _read_health():
    """What the health card shows, in one read: failed runs in the last 7 days and the error behind the latest, the
    latest monthly checks that aren't ok, when a payment last arrived, and this month's Claude calls. Read only."""
    def rows(sql):
        try:
            return _query(sql)
        except psycopg.errors.UndefinedTable:  # an older database without this table yet
            return []

    failed = rows("SELECT COUNT(*) AS n, MAX(started_at) AS last FROM runs WHERE status = 'problems' "
                  "AND started_at >= now() - INTERVAL '7 days'")
    error = rows("""SELECT e.message FROM log_events e,
                        (SELECT started_at, COALESCE(finished_at, started_at + INTERVAL '1 hour') AS finished_at
                         FROM runs WHERE status = 'problems' AND started_at >= now() - INTERVAL '7 days'
                         ORDER BY started_at DESC LIMIT 1) r
                    WHERE e.level IN ('ERROR', 'CRITICAL') AND e.logged_at BETWEEN r.started_at AND r.finished_at
                    ORDER BY e.logged_at DESC LIMIT 1""")
    checks = rows("SELECT check_name, run_at, status, findings FROM (SELECT DISTINCT ON (check_name) * "
                  "FROM check_reports ORDER BY check_name, run_at DESC) latest WHERE status IN ('warn', 'fail') "
                  "ORDER BY check_name")
    arrived = rows("SELECT MAX(received_at) AS last FROM transactions_raw")
    claude = rows("SELECT COUNT(*) AS calls, COUNT(error) AS failed, COALESCE(SUM(cost_usd), 0) AS cost "
                  "FROM llm_calls WHERE started_at >= date_trunc('month', now())")
    return {
        "failed_runs": failed[0]["n"] if failed else 0,
        "last_failed_run": failed[0]["last"] if failed else None,
        "failed_step": error[0]["message"] if error else None,
        "checks": checks,
        "last_arrival": arrived[0]["last"] if arrived else None,
        "claude": claude[0] if claude else {"calls": 0, "failed": 0, "cost": 0},
    }


_read_health = cached_read(_read_health)


def _last_backup():
    """When the newest backup was made, from its folder name (YYYYMMDD_HHMMSS_reason), or None if there's none."""
    try:
        newest = backups.list_backups()
    except OSError:
        return None
    for folder in newest:
        try:
            return datetime.strptime(folder.name[:15], "%Y%m%d_%H%M%S").replace(tzinfo=LONDON)
        except ValueError:
            continue
    return None


def _ago(when, now) -> str:
    """12 min ago, 3 hours ago, 2 days ago."""
    seconds = max(0, (now - when).total_seconds())
    if seconds < 3600:
        return f"{max(1, int(seconds // 60))} min ago"
    if seconds < 86400:
        hours = int(seconds // 3600)
        return f"{hours} hour{'s' if hours != 1 else ''} ago"
    days = int(seconds // 86400)
    return f"{days} day{'s' if days != 1 else ''} ago"


TITLE_CHARS = 70


def _short_error(message: str) -> str:
    """An error logged by a run, cut to what it's about: its first line, up to the first ": " (the cause and any raw
    reply are on Activity), and never more than TITLE_CHARS."""
    first = message.strip().splitlines()[0] if message.strip() else "A step failed"
    subject = first.split(": ", 1)[0]
    return subject if len(subject) <= TITLE_CHARS else subject[:TITLE_CHARS - 1].rstrip() + "…"


# A check finding the card already counts live from the runs table, so it isn't repeated under the check's row
DUPLICATED_FINDING = re.compile(r"had a failed step$")

STALE_ARRIVALS = timedelta(days=3)    # no payment in this long and the Monzo feed has probably stopped
STALE_BACKUP = timedelta(days=30)


def health_rows(health: dict, last_backup, now) -> list[dict]:
    """The card's rows, worst first: each a status (fail, warn, ok or info), what it's about, the detail, the page
    that has more (a session-state key and label, or None), and for the healthy rows a short form for the all-fine line."""
    out = []
    if health["failed_runs"]:
        n, last = health["failed_runs"], health["last_failed_run"].astimezone(LONDON)
        out.append({"status": "fail", "title": _short_error(health["failed_step"] or ""),
                    "detail": f"{n} run{'s' if n != 1 else ''} this week · last {last:%a} {last.day} {last:%b, %H:%M}",
                    "link": ("activity_page", "Activity →")})
    for check in health["checks"]:
        problems = [f["title"] for f in (check["findings"] or []) if f.get("severity") != "ok"]
        shown = [t for t in problems if not DUPLICATED_FINDING.search(t)]
        if problems and not shown:
            continue
        problems = shown
        detail = problems[0] if problems else "needs a look"
        if len(problems) > 1:
            detail += f" (+{len(problems) - 1} more)"
        out.append({"status": check["status"], "title": f"{check['check_name'].capitalize()} check",
                    "detail": detail, "link": ("settings_page", "Checks →")})
    arrived = health["last_arrival"]
    if arrived is None:
        out.append({"status": "warn", "title": "Monzo feed", "detail": "no payments have arrived yet", "link": None})
    else:
        out.append({"status": "warn" if now - arrived > STALE_ARRIVALS else "ok", "title": "Monzo feed",
                    "detail": f"last payment arrived {_ago(arrived, now)}", "short": f"synced {_ago(arrived, now)}",
                    "link": None})
    if last_backup is None:
        out.append({"status": "warn", "title": "Backups", "detail": "none yet",
                    "link": ("settings_page", "Settings →")})
    else:
        out.append({"status": "warn" if now - last_backup > STALE_BACKUP else "ok", "title": "Backups",
                    "detail": f"last one {_ago(last_backup, now)}", "short": f"backed up {_ago(last_backup, now)}",
                    "link": ("settings_page", "Settings →")})
    claude = health["claude"]
    detail = f"${float(claude['cost']):,.2f} this month · {claude['calls']} call{'s' if claude['calls'] != 1 else ''}"
    if claude["failed"]:
        detail += f", {claude['failed']} failed"
    out.append({"status": "info", "title": "Claude spend", "detail": detail,
                "short": f"${float(claude['cost']):,.2f} on Claude this month", "link": None})
    order = {"fail": 0, "warn": 1, "ok": 2, "info": 3}
    return sorted(out, key=lambda r: order[r["status"]])


HEALTH_DOT = {"fail": "🔴", "warn": "🟡", "ok": "🟢", "info": "⚪"}

def _read_labels():
    """One row per payment not skipped: whether it has context, its current label's model (None without a category),
    whether the classifier labelled it at some point, and whether you then moved it. Read only."""
    return pd.DataFrame(_query("""
        WITH latest AS (SELECT DISTINCT ON (txn_id) txn_id, event_id, model, parent_id, subcategory_id
                        FROM label_events ORDER BY txn_id, event_id DESC),
             first_ai AS (SELECT DISTINCT ON (txn_id) txn_id, event_id, subcategory_id FROM label_events
                          WHERE left(model, 6) = 'claude' AND subcategory_id IS NOT NULL ORDER BY txn_id, event_id)
        SELECT t.id, COALESCE(t.user_context, '') <> '' AS has_context,
               CASE WHEN l.parent_id IS NOT NULL THEN COALESCE(l.model, '') END AS model,
               f.txn_id IS NOT NULL AS ai_labelled,
               COALESCE(l.event_id > f.event_id AND l.subcategory_id IS DISTINCT FROM f.subcategory_id
                        AND l.model = ANY(%s), FALSE) AS corrected
        FROM transactions t
        LEFT JOIN latest l ON l.txn_id = t.id
        LEFT JOIN first_ai f ON f.txn_id = t.id
        WHERE NOT t.skipped""", [list(OWNER_MODELS)]),
        columns=["id", "has_context", "model", "ai_labelled", "corrected"])


_read_labels = cached_read(_read_labels)

# ── Your data ──────────────────────────────────────────────────────────────────
# How well sorted the payments are: context is what lets the categories be rebuilt, and who placed each one.
if not filtered.empty:
    st.divider()
    _section("Your data", "How the payments in this range were sorted. Context is what you said each one was; it "
             "stays whatever happens to the categories. Skipped payments aren't counted.", "how it was sorted")
    _ls = label_summary(_read_labels(), set(filtered["id"]))
    _pct = lambda v: _fmt(v, True) if v is not None else "—"
    _card_rows([
        ("Payments", f"{_ls['payments']:,}", row_colors["All money"], "Payments in this range, not skipped.", ""),
        ("With context", _pct(_ls["with_context"]), row_colors["All money"],
         "Have context: your words, or the category you tapped on Telegram.", ""),
        ("Placed by you", _pct(_ls["by_you"]), row_colors["All money"],
         "Their category is one you chose: a quick tap, a dashboard edit or a pick on a new-category card.", ""),
        ("By the classifier", _pct(_ls["by_classifier"]), row_colors["All money"],
         "Their category is Claude's, and you haven't changed it.", ""),
    ], per_row=4, fit_width=True)
    _other = [f"{_pct(_ls['by_rules'])} by rules"] if _ls["by_rules"] else []
    if _ls["uncategorised"]:
        _other.append(f"{_pct(_ls['uncategorised'])} without a category yet")
    _record = (f"Over all your payments, the classifier has labelled {_ls['ai_labelled']:,} and you've moved "
               f"{_ls['corrected']:,} of them ({_ls['corrected'] / _ls['ai_labelled'] * 100:.0f}%)."
               if _ls["ai_labelled"] else "")
    st.caption(" ".join(x for x in ((("Also " + ", ".join(_other) + ".") if _other else ""), _record) if x))
    _page_link("What the classifier and the judge did, and what they cost, on AI usage.", "ai_page", "🤖")

# ── System health: a small card at the foot ────────────────────────────────────
# One row per thing that keeps the figures above true. When all is well it shrinks to one line; the details live on
# Settings → Checks and Activity.
st.divider()
_now = datetime.now(timezone.utc)
_rows = health_rows(_read_health(), _last_backup(), _now)
if all(r["status"] in ("ok", "info") for r in _rows):
    # A lone $ is safe in Streamlit markdown, but two on a line read as maths, so they're escaped
    st.caption(("✅ All fine · " + " · ".join(r["short"] for r in _rows)).replace("$", r"\$"))
else:
    with st.container(border=True):
        st.markdown("**System health**")
        for _r in _rows:
            _dot, _title, _detail, _link = st.columns([0.3, 2.2, 5, 1.3], vertical_alignment="center")
            _dot.markdown(HEALTH_DOT[_r["status"]])
            _title.markdown(f"**{md_text(_r['title'])}**")
            _detail.markdown(md_text(_r["detail"]))
            if _r["link"]:
                _target = st.session_state.get(_r["link"][0])
                if _target is None:
                    _link.caption(_r["link"][1])
                else:
                    _link.page_link(_target, label=_r["link"][1])
