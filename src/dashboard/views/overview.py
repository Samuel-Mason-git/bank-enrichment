"""Overview: this period's income, spending, saving and investing, against the period before."""
import pandas as pd
import plotly.express as px
import psycopg
import streamlit as st
from dashboard_helpers import (ROLE_METRICS, actual_masks, actual_totals, money_in_and_out, pct_delta,
                               role_breakdown, summary_check)
from ui import so_far_month, label_so_far, _fmt, _delta_badge, _colour_range, _section, _card_rows, row_colors, METRIC_SCALES, _query, cached_read, queue_link
from page_context import shared

filtered, prev_filtered, all_lines, date_to = shared('filtered_lines', 'prev_filtered_lines', 'all_lines', 'date_to')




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
    "Savings Rate": "normal", "Invested": "normal", "Saved": "normal",
    "Transferred / Excluded": "neutral",
}
all_tooltips = {
    "All money in": "Every payment with a positive amount, whatever its category or role. Savings, investments and transfers coming in are in it too.",
    "All money out": "Every payment with a negative amount, as a positive figure, whatever its category or role. Savings, investments and transfers going out are in it too.",
    "All net": "All money in minus all money out.",
    "All savings rate": "All net as a percentage of all money in.",
}
actual_static_tooltips = {
    "Net": "Actual Income minus Actual Spend.",
    "Savings Rate": "Actual Net as a percentage of Actual Income.",
}
# (card label, colour and direction key, value, change vs previous period, is a percentage)
all_metrics = [
    ("All money in", "Income", allio["money_in"], allio_d["money_in"], False),
    ("All money out", "Spend", allio["money_out"], allio_d["money_out"], False),
    ("All net", "Net", allio["net"], allio_d["net"], False),
    ("All savings rate", "Savings Rate", allio["savings_rate"], allio_sr_d, True),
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
    ("Savings Rate", "Savings Rate", actual["savings_rate"], actual_sr_d, None, True),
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
    _n_unclassified = filtered.loc[filtered["llm_category"].isna(), "id"].nunique()
    if _n_unclassified:
        st.caption(f"{filtered['id'].nunique()} transactions")
        queue_link(_n_unclassified)
    else:
        st.caption(f"{filtered['id'].nunique()} transactions · 0 unclassified.")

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
    # Income/Spend/Net/Savings Rate first; where the money went besides spending on the row below.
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

st.divider()

# Total actual income for the filtered period — used to compute "% of Income"
# on outgoing breakdowns so you can see e.g. rent is 28% of income.
_income_total = role_breakdown(filtered, ROLE_METRICS["Income"], "llm_category", sign="positive")["Amount"].sum()

def _breakdown_chart(col, key_prefix: str, title: str, metric: str, color_scale: str, sign: str):
    with col:
        # A choice of grouping only when there's a choice: with one
        # category (Income is all "Income") grouping by category is a
        # single bar, so it goes straight to the subcategories.
        by_category = role_breakdown(filtered, ROLE_METRICS[metric], "llm_category", sign=sign)
        if len(by_category) > 1:
            group_by = st.radio(
                "Group by", ["Category", "Subcategory"],
                key=f"{key_prefix}_group_by", horizontal=True,
            )
        else:
            group_by = "Subcategory"
        if group_by == "Category":
            breakdown = by_category
        else:
            breakdown = role_breakdown(filtered, ROLE_METRICS[metric], "llm_subcategory", sign=sign)
        breakdown = breakdown.sort_values("Amount", ascending=True)
        if not breakdown.empty:
            fig = px.bar(breakdown, x="Amount", y=group_by, orientation="h",
                         title=f"{title} by {group_by}", labels={"Amount": f"{title} (£)", group_by: ""},
                         color="Amount", color_continuous_scale=color_scale,
                         range_color=_colour_range(breakdown["Amount"]))
            fig.update_traces(hovertemplate="%{y}: £%{x:,.2f}<extra></extra>")
            fig.update_layout(showlegend=False, coloraxis_showscale=False,
                              height=max(300, len(breakdown) * 34 + 80),
                              xaxis_tickprefix="£", xaxis_tickformat=",.0f",
                              margin=dict(l=0, r=0, t=40, b=0), yaxis_automargin=True)
            st.plotly_chart(fig, width="stretch", key=f"{key_prefix}_chart")
            total = breakdown["Amount"].sum()
            if total > 0:
                pct_table = breakdown.sort_values("Amount", ascending=False).copy()
                pct_table["% of total"] = pct_table["Amount"] / total * 100
                columns = {
                    "Amount": st.column_config.NumberColumn("Amount", format="£%,.2f"),
                    "% of total": st.column_config.NumberColumn("% of total", format="%.1f%%"),
                }
                if sign == "negative" and _income_total > 0:
                    pct_table["% of income"] = pct_table["Amount"] / _income_total * 100
                    columns["% of income"] = st.column_config.NumberColumn(
                        "% of income", format="%.1f%%",
                        help="This much of the period's Actual Income.")
                st.dataframe(pct_table, hide_index=True, width="stretch", column_config=columns,
                             height=min(35 * (len(pct_table) + 1) + 2, 600))
        else:
            st.info(f"No {title.lower()} in range.")

# Two charts, split by direction of money flow. Spend/Invested/Transferred
# are bidirectional roles under the hood (e.g. Transfers has both an
# Inbound and an Outbound subcategory) -- Outgoings restricts to the
# negative (money-out) side of each, Incomings to the positive side, so
# neither chart can blend an inflow and an outflow into one misleading bar.
outgoing_metrics = [m for m in ROLE_METRICS if m != "Income"]
incoming_metrics = [m for m in ROLE_METRICS if m != "Spend"]
chart_col1, chart_col2 = st.columns(2)
with chart_col1:
    outgoing_metric = st.selectbox("Outgoings metric", outgoing_metrics, key="overview_outgoing_metric")
with chart_col2:
    incoming_metric = st.selectbox("Incomings metric", incoming_metrics, key="overview_incoming_metric")
_breakdown_chart(chart_col1, "overview_outgoing", outgoing_metric, outgoing_metric,
                 METRIC_SCALES[outgoing_metric], sign="negative")
_breakdown_chart(chart_col2, "overview_incoming", incoming_metric, incoming_metric,
                 METRIC_SCALES[incoming_metric], sign="positive")

st.divider()
with st.expander("Monthly breakdown (Actual)", expanded=False):
    if not filtered.empty and "created_at" in filtered.columns:
        _mdf = filtered.copy()
        _mdf["_month"] = pd.to_datetime(_mdf["created_at"]).dt.to_period("M").astype(str)
        _spend_roles = ROLE_METRICS.get("Spend", [])
        _income_roles = ROLE_METRICS.get("Income", [])
        _invest_roles = ROLE_METRICS.get("Invested", [])
        _saving_roles = ROLE_METRICS.get("Saved", [])
        _mdf["_income"] = _mdf.apply(
            lambda r: r["amount"] if r["role"] in _income_roles and r["amount"] > 0 else 0, axis=1)
        _mdf["_spend"] = _mdf.apply(
            lambda r: abs(r["amount"]) if r["role"] in _spend_roles and r["amount"] < 0 else 0, axis=1)
        _mdf["_invested"] = _mdf.apply(
            lambda r: -r["amount"] if r["role"] in _invest_roles else 0, axis=1)
        _mdf["_saved"] = _mdf.apply(
            lambda r: -r["amount"] if r["role"] in _saving_roles else 0, axis=1)
        _monthly = (
            _mdf.groupby("_month")
            .agg(_income=("_income", "sum"), _spend=("_spend", "sum"),
                 _invested=("_invested", "sum"), _saved=("_saved", "sum"))
            .reset_index()
            .sort_values("_month", ascending=False)
        )
        _monthly["Net"] = (_monthly["_income"] - _monthly["_spend"]).round(2)
        _per_income = _monthly["_income"].where(_monthly["_income"] > 0)
        _monthly["Savings Rate"] = _monthly["Net"] / _per_income * 100
        _monthly["Put aside"] = _monthly["_saved"] / _per_income * 100
        _monthly["Investment Rate"] = _monthly["_invested"] / _per_income * 100
        _monthly = _monthly.rename(columns={
            "_month": "Month", "_income": "Income",
            "_spend": "Spend", "_invested": "Invested", "_saved": "Saved",
        })
        _so_far = so_far_month(date_to)
        if _so_far in set(_monthly["Month"]):
            st.caption(f"{_so_far} (so far) is the current month and is not finished.")
        _monthly["Month"] = _monthly["Month"].map(lambda m: label_so_far(m, _so_far))
        _money = lambda label, help=None: st.column_config.NumberColumn(label, format="£%,.2f", help=help)
        st.caption("Actual basis: Income and Spend count by category role, as the Actual cards do. "
                   "Net and Savings Rate follow from them.")
        st.dataframe(
            _monthly[["Month", "Income", "Spend", "Invested", "Saved",
                      "Net", "Savings Rate", "Put aside", "Investment Rate"]],
            hide_index=True, width="stretch",
            column_config={
                "Income": _money("Income"), "Spend": _money("Spend"),
                "Invested": _money("Invested", "Net into investments; negative = taken back out."),
                "Saved": _money("Saved", "Net into savings pots; negative = taken back out."),
                "Net": _money("Net", "Income minus Spend."),
                "Savings Rate": st.column_config.NumberColumn(
                    "Savings Rate", format="%.1f%%", help="Net as a share of Income."),
                "Put aside": st.column_config.NumberColumn(
                    "Put aside", format="%.1f%%",
                    help="Saved into savings pots, as a share of Income. Blank when there was no income that month."),
                "Investment Rate": st.column_config.NumberColumn(
                    "Investment Rate", format="%.1f%%", help="Invested as a share of Income."),
            },
        )
    else:
        st.info("No data in current filter range.")

def _read_summaries():
    """The weekly and monthly summaries, as they were sent. Read only."""
    return _query("SELECT period, period_key, sent_at, total_spend, total_income, net, total_invested, total_saved "
                  "FROM summaries")


_read_summaries = cached_read(_read_summaries)

st.divider()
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


def _read_problems():
    """Runs with a failed step in the last 7 days, and the latest monthly check that is not ok. Read only."""
    try:
        runs = _query("SELECT COUNT(*) AS n FROM runs WHERE status = 'problems' "
                      "AND started_at >= now() - INTERVAL '7 days'")[0]["n"]
        checks = _query("SELECT check_name, status FROM (SELECT DISTINCT ON (check_name) check_name, status "
                        "FROM check_reports ORDER BY check_name, run_at DESC) latest WHERE status IN ('warn', 'fail') "
                        "ORDER BY check_name")
    except psycopg.errors.UndefinedTable:  # an older database without these tables yet
        return 0, []
    return runs, [c["check_name"] for c in checks]


_read_problems = cached_read(_read_problems)

_failed_runs, _bad_checks = _read_problems()
if _failed_runs or _bad_checks:
    st.divider()
    _parts = []
    if _failed_runs:
        _parts.append(f"{_failed_runs} run{'s' if _failed_runs != 1 else ''} in the last 7 days had a failed step")
    if _bad_checks:
        _names = " and ".join([", ".join(_bad_checks[:-1]), _bad_checks[-1]] if len(_bad_checks) > 1 else _bad_checks)
        _parts.append(f"the {_names} check{'s' if len(_bad_checks) != 1 else ''} "
                      f"need{'' if len(_bad_checks) != 1 else 's'} a look")
    st.warning("Needs a look: " + "; ".join(_parts) + ".")
    # The two links sit together under the message, not at opposite ends of the page.
    _links = st.columns([1.4, 1, 6])
    for _col, _key, _label in ((_links[0], "settings_page", "Settings → Checks"), (_links[1], "activity_page", "Activity →")):
        _target = st.session_state.get(_key)
        if _target is None:
            _col.caption(_label)
        else:
            _col.page_link(_target, label=_label)
