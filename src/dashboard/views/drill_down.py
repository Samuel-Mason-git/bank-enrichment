"""Category Drill-Down: one category broken down into its subcategories. How much each is and its share, how each
has moved month by month, and inside any one of them, its merchants and payments.

Every figure is Actual, counted by role as the Overview's cards count it: Spend is money out, Income money in,
Invested and Saved are net of withdrawals, and Transferred / Excluded shows its two sides apart."""
import pandas as pd
import plotly.express as px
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

# ── The category in one line, and its figures ──────────────────────────────────
_subs = main_lines.assign(Subcategory=main_lines["llm_subcategory"].fillna("Unclassified"))
_n_subs = _subs["Subcategory"].nunique()
_summary = [f"**{_fmt(main['amount'])}** {main['label'].lower()}",
            f"{_n_subs} subcategor{'ies' if _n_subs != 1 else 'y'}", f"{lines['id'].nunique()} payments"]
if _income > 0:
    _summary.insert(1, f"{main['amount'] / _income * 100:.1f}% of income")
if _all_main:
    _summary.insert(2, f"{main['amount'] / _all_main * 100:.1f}% of all {main['label'].lower()}")
st.markdown(" · ".join(_summary))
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
if len(figures) > 1:
    st.caption(f"The breakdown below is the {main['label'].lower()}, the biggest of these.")

# ── Subcategories ──────────────────────────────────────────────────────────────
st.divider()
_section("Subcategories", f"Each subcategory's {main['label'].lower()} in this range: its share of {cat}, its share "
         "of income, and how it compares with the period before, of the same length.", f"how {cat} breaks down")
_sub_table = (_subs.groupby("Subcategory")
              .agg(Amount=("value", "sum"), Payments=("id", "nunique"), Last=("created_at", "max"))
              .sort_values("Amount", ascending=False).reset_index())
_prev_main = trends.figure_lines(before, main) if not before.empty else before
_prev_subs = (_prev_main.assign(Subcategory=_prev_main["llm_subcategory"].fillna("Unclassified"))
              .groupby("Subcategory")["value"].sum() if not _prev_main.empty else pd.Series(dtype=float))
_sub_table["% of category"] = _sub_table["Amount"] / main["amount"] * 100 if main["amount"] else None
_sub_table["% of income"] = _sub_table["Amount"] / _income * 100 if _income > 0 else None
_sub_table["Before"] = _sub_table["Subcategory"].map(_prev_subs)
_sub_table["vs before"] = [pct_delta(a, b) if pd.notna(b) and b else None
                           for a, b in zip(_sub_table["Amount"], _sub_table["Before"])]
_sub_table["Average payment"] = _sub_table["Amount"] / _sub_table["Payments"]

_bars = _sub_table.iloc[::-1]
_bar_text = [f"{p:.0f}%" + (f" · {d:+.0f}% on before" if pd.notna(d) else "")
             for p, d in zip(_bars["% of category"], _bars["vs before"])]
_lo, _hi = _colour_range(_bars["Amount"])
_sub_fig = go.Figure(go.Bar(
    x=_bars["Amount"], y=_bars["Subcategory"], orientation="h", text=_bar_text, textposition="outside",
    cliponaxis=False, marker=dict(color=_bars["Amount"], colorscale=SCALE[main["label"]], cmin=_lo, cmax=_hi),
    hovertemplate="%{y}: £%{x:,.2f}<extra></extra>"))
_sub_fig.update_layout(height=max(220, 40 * len(_bars) + 60), margin=dict(l=0, r=0, t=10, b=0),
                       xaxis=dict(tickprefix="£", tickformat=",.0f", showgrid=False), yaxis=dict(automargin=True))
st.plotly_chart(_sub_fig, width="stretch", key="drill_sub_chart")
st.dataframe(
    _sub_table[["Subcategory", "Amount", "% of category", "% of income", "Before", "vs before", "Payments",
                "Average payment", "Last"]],
    width="stretch", hide_index=True,
    column_config={
        "Amount": st.column_config.NumberColumn(main["label"], format="£%,.2f"),
        "% of category": st.column_config.ProgressColumn("% of category", format="%.1f%%", min_value=0, max_value=100),
        "% of income": st.column_config.NumberColumn("% of income", format="%.1f%%",
                                                     help="Its share of all Actual Income in this range."),
        "Before": st.column_config.NumberColumn("Period before", format="£%,.2f",
                                                help="The same length of time just before this range."),
        "vs before": st.column_config.NumberColumn("vs before", format="%+.0f%%"),
        "Average payment": st.column_config.NumberColumn("Average payment", format="£%,.2f"),
        "Last": st.column_config.DatetimeColumn("Last payment", format="D MMM YYYY"),
    })

# ── Subcategories over time ────────────────────────────────────────────────────
SMALL_PANEL_PX = 200   # each subcategory's panel
SMALL_LABELS_PX = 60   # its slanted month labels
SMALL_GAP_PX = SMALL_LABELS_PX + 40   # between rows: one row's month labels, then the next row's title
st.divider()
_section("Subcategories over time", f"Each subcategory's {main['label'].lower()} month by month, on its own scale so "
         "a small one's trend shows as clearly as a big one's. The dotted line is its average month.",
         "how each has moved")
_by_month = trends.grouped_by_month(main_lines, months, "llm_subcategory")
_done_months = [m for m in months if m != so_far]
if len(months) < 2:
    st.caption("Pick a range of two months or more to see the subcategories month by month.")
elif not _by_month.empty:
    _long = _by_month.reset_index(names="Subcategory").melt(id_vars="Subcategory", var_name="Month", value_name="Amount")
    _long["Month"] = _long["Month"].map(lambda m: label_so_far(m, so_far))
    _wrap = min(3, len(_by_month))
    _rows = -(-len(_by_month) // _wrap)
    # The gap between rows in pixels, not as a share of the height: room for a row's slanted month labels and
    # the next row's title, however many rows there are.
    _plot_h = SMALL_PANEL_PX * _rows + SMALL_GAP_PX * (_rows - 1)
    _small = px.bar(_long, x="Month", y="Amount", facet_col="Subcategory", facet_col_wrap=_wrap,
                    facet_row_spacing=SMALL_GAP_PX / _plot_h if _rows > 1 else 0, category_orders={"Subcategory": list(_by_month.index), "Month": labels},
                    labels={"Amount": "", "Month": ""},
                    color_discrete_sequence=[row_colors[COLOUR[main["label"]]].rsplit(",", 1)[0] + ", 0.9)"])
    _small.for_each_annotation(lambda a: a.update(text=f"<b>{a.text.split('=', 1)[-1]}</b>"))
    _small.update_traces(hovertemplate="%{x}: £%{y:,.0f}<extra></extra>")
    # Each panel's average month (finished months only), as a dotted line across it
    _order = list(_by_month.index)
    for _i, _sub in enumerate(_order):
        _avg = float(_by_month.loc[_sub, _done_months or months].mean())
        _row = len(_order) // _wrap + (1 if len(_order) % _wrap else 0) - _i // _wrap
        _small.add_hline(y=_avg, line_dash="dot", line_color="rgba(200,200,200,0.7)", row=_row, col=_i % _wrap + 1)
    _small.update_layout(height=_plot_h + 30 + SMALL_LABELS_PX, margin=dict(l=0, r=0, t=30, b=SMALL_LABELS_PX),
                         showlegend=False, bargap=0.25)
    _small.update_xaxes(type="category", tickangle=-45, showticklabels=True)
    _small.update_yaxes(tickprefix="£", tickformat=",.0f", matches=None, showticklabels=True, automargin=True,
                        gridcolor="rgba(128,128,128,0.15)")
    st.plotly_chart(_small, width="stretch", key="drill_sub_months")
    if so_far in months:
        st.caption(f"{label_so_far(so_far, so_far)} is not finished, so its bars are as they stand and it's left "
                   "out of the averages and the movers.")
    _moved = trends.movers(_by_month, _done_months)
    if not _moved.empty:
        _k = min(trends.TREND_MONTHS, len(_done_months) // 2)
        st.markdown(f"**Biggest movers** · your last {_k} finished month{'s' if _k != 1 else ''} against the {_k} "
                    "before, a month on average")
        _moves = []
        for _, r in _moved.iterrows():
            arrow, word = ("▲", "up") if r["Change"] > 0 else ("▼", "down")
            pct = f" ({r['Change %']:+.0f}%)" if pd.notna(r["Change %"]) else " (new)"
            _moves.append(f"- {arrow} **{r['Category']}**: {_fmt(r['Lately'])} a month, {word} "
                          f"{_fmt(abs(r['Change']))}{pct}")
        st.markdown("\n".join(_moves))

# ── Inside a subcategory ───────────────────────────────────────────────────────
st.divider()
_section("Inside a subcategory", "Pick a subcategory to see who it went to and every payment in it. Pick a payment "
         "to open it.", "its merchants and payments")
_names = list(_sub_table["Subcategory"])
_others = sorted(set(lines["llm_subcategory"].fillna("Unclassified")) - set(_names))
_sub = st.selectbox("Subcategory", _names + _others + ["All of " + cat], key="drill_payment_sub",
                    label_visibility="collapsed")
_inside = lines if _sub == "All of " + cat else lines[lines["llm_subcategory"].fillna("Unclassified") == _sub]
_inside_main = trends.figure_lines(_inside, main)
_merch_col, _pay_col = st.columns([2, 3])
with _merch_col:
    st.markdown("**Who it went to**")
    _who = _inside_main.assign(Merchant=merchant_display_name(_inside_main).fillna("Unknown"))
    _merchants = (_who.groupby("Merchant").agg(Amount=("value", "sum"), Payments=("id", "nunique"))
                  .sort_values("Amount", ascending=False).reset_index())
    _total_inside = float(_merchants["Amount"].sum())
    _merchants["Share"] = _merchants["Amount"] / _total_inside * 100 if _total_inside else None
    st.dataframe(
        _merchants.head(TOP_MERCHANTS), width="stretch", hide_index=True,
        column_config={
            "Merchant": st.column_config.Column("Merchant / payee"),
            "Amount": st.column_config.NumberColumn(main["label"], format="£%,.2f"),
            "Share": st.column_config.ProgressColumn("Share", format="%.0f%%", min_value=0, max_value=100),
        })
    if len(_merchants) > TOP_MERCHANTS:
        st.caption(f"The top {TOP_MERCHANTS} of {len(_merchants)}.")
with _pay_col:
    st.markdown("**Payments**")
    _shown = _inside.sort_values("created_at", ascending=False).reset_index(drop=True)
    _table = pd.DataFrame({
        "Date": _shown["created_at"], "Amount": _shown["amount"], "Merchant / payee": merchant_display_name(_shown),
        "Subcategory": _shown["llm_subcategory"], "Context": _shown["user_context"],
    })
    _event = st.dataframe(
        _table, width="stretch", hide_index=True, height=min(35 * (len(_table) + 1) + 2, PAYMENT_ROWS),
        key="drill_payments", on_select="rerun", selection_mode="single-row",
        column_config={
            "Date": st.column_config.DatetimeColumn("Date", format="D MMM YYYY"),
            "Amount": st.column_config.NumberColumn("Amount", format="£%,.2f", help="Money out is negative."),
        })
    st.caption(f"{len(_table)} payment line{'s' if len(_table) != 1 else ''}, newest first. Pick one to open it.")
    _picked = _event.selection.rows if _event is not None and hasattr(_event, "selection") else []
    if _picked:
        st.session_state.payment_id = _shown.loc[_picked[0], "id"]
        st.switch_page("views/payment.py")
