"""Category Drill-Down: what's going on in one category. Its figures against the period before and as a share of
income, month by month by subcategory, its subcategories and merchants, and every payment in it.

Every figure is Actual, counted by role as the Overview's cards count it: Spend is money out, Income money in,
Invested and Saved are net of withdrawals, and Transferred / Excluded shows its two sides apart."""
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import trends
from dashboard_helpers import merchant_display_name, pct_delta
from ui import _fmt, _card_rows, _colour_range, _delta_badge, _section, row_colors, so_far_month, label_so_far
from page_context import shared

filtered, prev_filtered, date_from, date_to = shared('filtered_lines', 'prev_filtered_lines', 'date_from', 'date_to')

COLOUR = {"Spend": "Spend", "Income": "Income", "Invested": "Invested", "Saved": "Saved",
          "Excluded out": "Transferred / Excluded", "Excluded in": "Transferred / Excluded"}
GOOD_WAY = {"Spend": "inverse", "Income": "normal", "Invested": "normal", "Saved": "normal",
            "Excluded out": "neutral", "Excluded in": "neutral"}
SCALE = {"Spend": "Reds", "Income": "Greens", "Invested": "Purples", "Saved": "Teal",
         "Excluded out": "Greys", "Excluded in": "Greys"}
TOP_MERCHANTS = 10
PAYMENT_ROWS = 640   # px: the payments table scrolls past this

classified = filtered[filtered["llm_category"].notna()]
if classified.empty:
    st.info("No classified transactions in the selected range.")
    st.stop()

st.caption("Every figure here is Actual: counted by each category's role, as the Overview's cards are.")


def _headline(cat: str) -> float:
    figures = trends.category_figures(classified[classified["llm_category"] == cat])
    return figures[0]["amount"] if figures else 0.0


_cats = sorted(classified["llm_category"].unique(), key=lambda c: -abs(_headline(c)))
_sizes = {c: _headline(c) for c in _cats}
cat = st.selectbox("Category", _cats, key="drill_selected_category",
                   format_func=lambda c: f"{c} · {_fmt(_sizes[c])}")
lines = classified[classified["llm_category"] == cat]
before = prev_filtered[prev_filtered["llm_category"] == cat] if not prev_filtered.empty else prev_filtered
figures = trends.category_figures(lines)
if not figures:
    st.info(f"Nothing in {cat} in this range adds up to a figure: its payments cancel out.")
    st.stop()
main = figures[0]
main_lines = trends.figure_lines(lines, main)
before_figures = {f["label"]: f["amount"] for f in trends.category_figures(before)} if not before.empty else {}

so_far = so_far_month(date_to)
months = trends.months_between(min(date_from, date_to), max(date_from, date_to))
labels = [label_so_far(m, so_far) for m in months]
_income = float(filtered.loc[(filtered["role"] == "income") & (filtered["amount"] > 0), "amount"].sum())
_all_main = float(trends.figure_lines(filtered, main)["value"].sum())

# ── The figures ────────────────────────────────────────────────────────────────
_section(cat, f"{cat}'s figures for this range. The badge compares each with the period before, of the same length.",
         "against the period before")
_card_rows([
    (f["label"], _fmt(f["amount"]), row_colors[COLOUR[f["label"]]],
     {"Spend": "Money out of this category's Spend-role subcategories.",
      "Income": "Money into this category's Income-role subcategories.",
      "Invested": "Net money moved into investment subcategories here (contributions minus withdrawals).",
      "Saved": "Net money moved into savings subcategories here (deposits minus withdrawals).",
      "Excluded out": "Money out through transfer or excluded subcategories here.",
      "Excluded in": "Money in through transfer or excluded subcategories here (a refund or an inbound transfer, "
                     "say), kept apart so it can't cancel out the money going out."}[f["label"]],
     _delta_badge(pct_delta(f["amount"], before_figures[f["label"]]) if before_figures.get(f["label"]) else None,
                  "%", GOOD_WAY[f["label"]]))
    for f in figures
], per_row=4, reserve_delta=bool(before_figures))

_monthly = main_lines.groupby("month")["value"].sum().reindex(months, fill_value=0.0)
_done = _monthly[[m for m in months if m != so_far]] if so_far in months and len(months) > 1 else _monthly
_payments = lines["id"].nunique()
_avg_payment = float(main_lines.groupby("id")["value"].sum().mean()) if not main_lines.empty else None
_stat = "rgba(127, 140, 141, 0.16)"
_card_rows([
    ("% of income", _fmt(main["amount"] / _income * 100, True) if _income > 0 else "—", row_colors["Income"],
     f"{main['label']} here as a share of all Actual Income in this range ({_fmt(_income)}).", ""),
    (f"% of all {main['label'].lower()}", _fmt(main["amount"] / _all_main * 100, True) if _all_main else "—",
     row_colors[COLOUR[main["label"]]],
     f"This category's share of all {main['label'].lower()} in this range ({_fmt(_all_main)}).", ""),
    ("A month, typically", _fmt(float(_done.median())), _stat,
     f"The median month's {main['label'].lower()} here, over the {len(_done)} "
     f"{'finished ' if so_far in months and len(months) > 1 else ''}month{'s' if len(_done) != 1 else ''} in range.",
     ""),
    ("Payments", str(_payments), _stat, "Payments in this category in the selected range. A split payment counts once.",
     ""),
    ("Average payment", _fmt(_avg_payment), _stat, f"The average payment's {main['label'].lower()} here.", ""),
], per_row=5)

# ── Month by month ─────────────────────────────────────────────────────────────
st.divider()
_section("Month by month", f"{main['label']} here each month, split by subcategory.", "by subcategory")
_by_month = trends.grouped_by_month(main_lines, months, "llm_subcategory")
if len(months) < 2:
    st.caption("Pick a range of two months or more to see it month by month.")
elif not _by_month.empty:
    _fig = go.Figure()
    for _sub in _by_month.index:
        _fig.add_trace(go.Bar(x=labels, y=_by_month.loc[_sub].values, name=_sub,
                              hovertemplate=f"{_sub}: £%{{y:,.0f}}<extra></extra>"))
    _fig.add_trace(go.Scatter(x=labels, y=_by_month.sum().values, mode="text", showlegend=False, hoverinfo="skip",
                              text=[f"£{v:,.0f}" if v else "" for v in _by_month.sum().values],
                              textposition="top center"))
    _fig.update_layout(barmode="stack", height=340, margin=dict(l=0, r=0, t=30, b=0), hovermode="x unified",
                       xaxis=dict(type="category", tickangle=-45), legend=dict(orientation="h", y=1.08, x=0),
                       yaxis=dict(tickprefix="£", tickformat=",.0f", automargin=True,
                                  gridcolor="rgba(128,128,128,0.15)"))
    st.plotly_chart(_fig, width="stretch", key="drill_month_chart")
    if so_far in months:
        st.caption(f"{label_so_far(so_far, so_far)} is not finished, so it's counted as it stands.")

# ── Subcategories ──────────────────────────────────────────────────────────────
st.divider()
_section("Subcategories", f"Each subcategory's {main['label'].lower()} in this range, its share of the category and "
         "of income, and how it compares with the period before.", "where it goes inside")
_subs = main_lines.assign(Subcategory=main_lines["llm_subcategory"].fillna("Unclassified"))
_sub_table = (_subs.groupby("Subcategory")
              .agg(Amount=("value", "sum"), Payments=("id", "nunique"), Last=("created_at", "max"))
              .sort_values("Amount", ascending=False).reset_index())
_prev_main = trends.figure_lines(before, main) if not before.empty else before
_prev_subs = (_prev_main.assign(Subcategory=_prev_main["llm_subcategory"].fillna("Unclassified"))
              .groupby("Subcategory")["value"].sum() if not _prev_main.empty else pd.Series(dtype=float))
_sub_table["% of category"] = _sub_table["Amount"] / main["amount"] * 100 if main["amount"] else None
_sub_table["% of income"] = _sub_table["Amount"] / _income * 100 if _income > 0 else None
_sub_table["vs before"] = [pct_delta(a, _prev_subs.get(s)) if _prev_subs.get(s) else None
                           for s, a in zip(_sub_table["Subcategory"], _sub_table["Amount"])]
_sub_table["Average payment"] = _sub_table["Amount"] / _sub_table["Payments"]

if not _sub_table.empty:
    _bars = _sub_table.iloc[::-1]
    _bar_text = [f"{p:.0f}%" + (f" · {d:+.0f}% on before" if pd.notna(d) else "")
                 for p, d in zip(_bars["% of category"], _bars["vs before"])]
    _sub_fig = go.Figure(go.Bar(
        x=_bars["Amount"], y=_bars["Subcategory"], orientation="h", text=_bar_text, textposition="outside",
        cliponaxis=False, marker=dict(color=_bars["Amount"], colorscale=SCALE[main["label"]],
                                      cmin=_colour_range(_bars["Amount"])[0], cmax=_colour_range(_bars["Amount"])[1]),
        hovertemplate="%{y}: £%{x:,.2f}<extra></extra>"))
    _sub_fig.update_layout(height=max(220, 38 * len(_bars) + 60), margin=dict(l=0, r=0, t=10, b=0),
                           xaxis=dict(tickprefix="£", tickformat=",.0f", showgrid=False),
                           yaxis=dict(automargin=True))
    st.plotly_chart(_sub_fig, width="stretch", key="drill_sub_chart")
st.dataframe(
    _sub_table[["Subcategory", "Amount", "% of category", "% of income", "vs before", "Payments", "Average payment",
                "Last"]],
    width="stretch", hide_index=True,
    column_config={
        "Amount": st.column_config.NumberColumn(main["label"], format="£%,.2f"),
        "% of category": st.column_config.NumberColumn("% of category", format="%.1f%%"),
        "% of income": st.column_config.NumberColumn("% of income", format="%.1f%%",
                                                     help="Its share of all Actual Income in this range."),
        "vs before": st.column_config.NumberColumn("vs before", format="%+.0f%%",
                                                   help="Against the period before, of the same length."),
        "Average payment": st.column_config.NumberColumn("Average payment", format="£%,.2f"),
        "Last": st.column_config.DatetimeColumn("Last payment", format="D MMM YYYY"),
    })
if len(figures) > 1:
    st.caption("Also in this category: " + ", ".join(f"{f['label']} {_fmt(f['amount'])}" for f in figures[1:])
               + ". The subcategories and charts above show its " + main["label"].lower() + ".")

# ── Top merchants ──────────────────────────────────────────────────────────────
st.divider()
_section("Top merchants", f"Who this category's {main['label'].lower()} went to: the merchant, or the payee for a "
         "bank transfer or direct debit.", "who it goes to")
_who = main_lines.assign(Merchant=merchant_display_name(main_lines).fillna("Unknown"))
_merchants = (_who.groupby("Merchant").agg(Amount=("value", "sum"), Payments=("id", "nunique"),
                                           Last=("created_at", "max"))
              .sort_values("Amount", ascending=False).reset_index())
_merchants["% of category"] = _merchants["Amount"] / main["amount"] * 100 if main["amount"] else None
st.dataframe(
    _merchants.head(TOP_MERCHANTS)[["Merchant", "Amount", "% of category", "Payments", "Last"]],
    width="stretch", hide_index=True,
    column_config={
        "Merchant": st.column_config.Column("Merchant / payee"),
        "Amount": st.column_config.NumberColumn(main["label"], format="£%,.2f"),
        "% of category": st.column_config.ProgressColumn("% of category", format="%.0f%%", min_value=0, max_value=100),
        "Last": st.column_config.DatetimeColumn("Last payment", format="D MMM YYYY"),
    })
if len(_merchants) > TOP_MERCHANTS:
    st.caption(f"The top {TOP_MERCHANTS} of {len(_merchants)}. Top Merchants has them all.")

# ── Payments ───────────────────────────────────────────────────────────────────
st.divider()
_section("Payments", "Every payment in this category in the range, newest first. Pick one to open it.",
         "pick one to open it")
_sub_names = ["All subcategories"] + sorted(lines["llm_subcategory"].fillna("Unclassified").unique())
_only = st.selectbox("Subcategory", _sub_names, key="drill_payment_sub", label_visibility="collapsed")
_shown = lines if _only == "All subcategories" else lines[lines["llm_subcategory"].fillna("Unclassified") == _only]
_shown = _shown.sort_values("created_at", ascending=False).reset_index(drop=True)
_table = pd.DataFrame({
    "Date": _shown["created_at"], "Amount": _shown["amount"], "Merchant / payee": merchant_display_name(_shown),
    "Subcategory": _shown["llm_subcategory"], "Context": _shown["user_context"], "Description": _shown["description"],
})
_event = st.dataframe(
    _table, width="stretch", hide_index=True, height=min(35 * (len(_table) + 1) + 2, PAYMENT_ROWS),
    key="drill_payments", on_select="rerun", selection_mode="single-row",
    column_config={
        "Date": st.column_config.DatetimeColumn("Date", format="ddd D MMM YYYY"),
        "Amount": st.column_config.NumberColumn("Amount", format="£%,.2f", help="Money out is negative."),
    })
st.caption(f"{len(_table)} payment line{'s' if len(_table) != 1 else ''}. A split payment shows each of its parts "
           "in this category.")
_picked = _event.selection.rows if _event is not None and hasattr(_event, "selection") else []
if _picked:
    st.session_state.payment_id = _shown.loc[_picked[0], "id"]
    st.switch_page("views/payment.py")
