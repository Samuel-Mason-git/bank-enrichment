"""Over Time: how your money is changing, month by month. A typical month and where it's heading, what you kept
each month, where the money goes by category, the categories you choose to follow, saving and investing, and
income by source. Every figure is Actual, counted by category role as the Overview's cards are."""
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

import trends
from ui import _fmt, _card_rows, _delta_badge, _section, row_colors, so_far_month, label_so_far
from page_context import shared

filtered, date_from, date_to = shared('filtered_lines', 'date_from', 'date_to')

GREEN, RED, PURPLE, TEAL, BLUE, MUTED = "#2ecc71", "#e74c3c", "#9b59b6", "#2ab0a0", "#3498db", "rgba(170,170,170,0.9)"
TRACK_DEFAULT = 3   # categories followed when the page opens: the biggest spenders
TRACK_MAX = 5       # more lines than this on one chart can't be told apart


def _month_name(m: str) -> str:
    return pd.to_datetime(m, format="%Y-%m").strftime("%b %Y")


def _layout(fig, height: int = 320, **extra) -> None:
    """One look for every chart here: months as labels (a month's total, not a day), £ on one axis, hover per month."""
    fig.update_layout(height=height, margin=dict(l=0, r=0, t=30, b=0), hovermode="x unified",
                      xaxis=dict(type="category", tickangle=-45, showgrid=False),
                      yaxis=dict(automargin=True, gridcolor="rgba(128,128,128,0.15)"),
                      legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0), **extra)


st.caption("Every figure here is Actual: counted by each category's role, as the Overview's cards are.")

if filtered.empty:
    st.info("No transactions in the selected range.")
    st.stop()

so_far = so_far_month(date_to)
months = trends.months_between(min(date_from, date_to), max(date_from, date_to))
labels = [label_so_far(m, so_far) for m in months]
totals = trends.monthly_totals(filtered, months)
done = trends.complete(totals, so_far)
basis = done if not done.empty else totals   # a range of only this month has nothing finished to go on
done_months = list(done["Month"])

# ── A typical month ────────────────────────────────────────────────────────────
_section("A typical month",
         "The median month in range, so one unusual month doesn't move it. The badge compares your last "
         f"{trends.TREND_MONTHS} finished months with the {trends.TREND_MONTHS} before them.",
         "and where it's heading")
if len(basis) == 1:
    _span = _month_name(basis["Month"].iloc[0])
else:
    _span = f"{_month_name(basis['Month'].iloc[0])} to {_month_name(basis['Month'].iloc[-1])}"
_caption = f"From {len(basis)} month{'s' if len(basis) != 1 else ''}: {_span}."
if so_far in months:
    if done.empty:
        _caption += f" {_month_name(so_far)} (so far) is not finished, so it's counted as it stands."
    else:
        _caption += (f" {_month_name(so_far)} (so far) is not finished, so it's left out here; the charts show "
                     "it as it stands.")
st.caption(_caption)
_typical = trends.typical_month(basis)
_direction = {"Income": "normal", "Spend": "inverse", "Net": "normal", "Net %": "normal",
              "Invested": "normal", "Saved": "normal"}
_card_rows([
    (label, _fmt(value, label == "Net %"), row_colors[label],
     f"The median month's {label if label == 'Net %' else label.lower()} over the months above"
     + (". Months with no income are left out." if label == "Net %" else "."),
     _delta_badge(change, "pp" if label == "Net %" else "%", _direction[label]))
    for label, (value, change) in _typical.items()
], per_row=3, reserve_delta=True)

# ── Kept each month ────────────────────────────────────────────────────────────
st.divider()
_section("Kept each month", "Net is Actual Income minus Actual Spend. Net % is Net as a share of that month's income.",
         "income minus spend")
_net_col, _rate_col = st.columns(2)
with _net_col:
    _net = go.Figure(go.Bar(
        x=labels, y=totals["Net"], name="Net",
        marker_color=[GREEN if v >= 0 else RED for v in totals["Net"]],
        marker_opacity=[0.45 if m == so_far else 1.0 for m in months],
        hovertemplate="Net: £%{y:,.0f}<extra></extra>"))
    _rolling = done.set_index("Month")["Net"].rolling(3, min_periods=1).mean()
    if len(_rolling) > 1:
        _net.add_trace(go.Scatter(x=[label_so_far(m, so_far) for m in _rolling.index], y=_rolling.values,
                                  name="3-month average", mode="lines", line=dict(color=MUTED, width=2, dash="dot"),
                                  hovertemplate="3-month average: £%{y:,.0f}<extra></extra>"))
    _layout(_net, title=dict(text="Net (£)", font=dict(size=14)))
    _net.update_yaxes(tickprefix="£", tickformat=",.0f", zeroline=True, zerolinecolor="rgba(255,255,255,0.3)")
    st.plotly_chart(_net, width="stretch", key="over_time_net_chart")
with _rate_col:
    _rates = totals[totals["Income"] > 0]
    if len(_rates) < 2:
        st.info("Net % needs at least two months with income.")
    else:
        _rate = go.Figure(go.Scatter(
            x=[label_so_far(m, so_far) for m in _rates["Month"]], y=_rates["Net %"], name="Net %",
            mode="lines+markers", line=dict(color=BLUE, width=2), marker=dict(size=8),
            hovertemplate="Net %: %{y:.1f}%<extra></extra>"))
        _rate.add_hline(y=0, line_color="rgba(231,76,60,0.6)", line_dash="dash",
                        annotation_text="0%", annotation_position="bottom right")
        _avg_rate = done["Net %"].mean()
        if pd.notna(_avg_rate):
            _rate.add_hline(y=_avg_rate, line_color=MUTED, line_dash="dot",
                            annotation_text=f"typical {_avg_rate:.0f}%", annotation_position="top left")
        _layout(_rate, title=dict(text="Net % of income", font=dict(size=14)))
        _rate.update_yaxes(ticksuffix="%")
        st.plotly_chart(_rate, width="stretch", key="over_time_rate_chart")

# ── Where the money goes ───────────────────────────────────────────────────────
st.divider()
_section("Where the money goes", "Actual Spend by category, every month in range: darker is more. Switch to "
         "% of income to see each category as a share of that month's income.", "spend by category, month by month")
_spend = trends.by_category(filtered, months)
if _spend.empty:
    st.info("No spending in this range.")
else:
    _mode = st.radio("Show", ["£", "% of income"], horizontal=True, key="over_time_heat_mode",
                     label_visibility="collapsed")
    if _mode == "£":
        _z = _spend
        _text = _z.map(lambda v: f"£{v:,.0f}" if v else "")
        _hover = "%{y}, %{x}: £%{z:,.2f}<extra></extra>"
    else:
        _income = totals.set_index("Month")["Income"].reindex(months)
        _z = _spend.div(_income.where(_income > 0), axis=1) * 100
        _text = _z.map(lambda v: f"{v:.0f}%" if pd.notna(v) and v else "")
        _hover = "%{y}, %{x}: %{z:.1f}% of income<extra></extra>"
        st.caption("A month with no income is blank.")
    _rows = _z.iloc[::-1]   # a heatmap draws its first row at the bottom; the biggest category goes on top
    _heat = go.Figure(go.Heatmap(
        z=_rows.values, x=labels, y=list(_rows.index), text=_text.iloc[::-1].values, texttemplate="%{text}",
        colorscale=[[0, "rgba(231,76,60,0.04)"], [1, "rgba(231,76,60,1)"]], showscale=False,
        hovertemplate=_hover, xgap=2, ygap=2))
    _heat.update_layout(height=max(220, 30 * len(_rows) + 90), margin=dict(l=0, r=0, t=10, b=0),
                        xaxis=dict(type="category", side="top", showgrid=False),
                        yaxis=dict(automargin=True, showgrid=False))
    st.plotly_chart(_heat, width="stretch", key="over_time_heatmap")

    _moved = trends.movers(_spend, done_months)
    if not _moved.empty:
        _k = min(trends.TREND_MONTHS, len(done_months) // 2)
        st.markdown(f"**Biggest movers** · your last {_k} finished month{'s' if _k != 1 else ''} against the "
                    f"{_k} before, a month on average")
        _lines = []
        for _, r in _moved.iterrows():
            arrow, word = ("▲", "up") if r["Change"] > 0 else ("▼", "down")
            pct = f" ({r['Change %']:+.0f}%)" if pd.notna(r["Change %"]) else " (new)"
            _lines.append(f"- {arrow} **{r['Category']}**: {_fmt(r['Lately'])} a month, {word} "
                          f"{_fmt(abs(r['Change']))}{pct}")
        st.markdown("\n".join(_lines))

# ── Track categories ───────────────────────────────────────────────────────────
st.divider()
_section("Track categories", f"Pick up to {TRACK_MAX} spending categories to follow. One shows its monthly spend "
         "with a 3-month average and its subcategories; several are drawn as lines to compare.", "follow what matters")
if not _spend.empty:
    _options = list(_spend.index)
    _picked = st.multiselect("Categories", _options, default=_options[:TRACK_DEFAULT], max_selections=TRACK_MAX,
                             key="over_time_track", label_visibility="collapsed",
                             placeholder="Choose categories to follow")
    if not _picked:
        st.caption("Choose a category above to see it over time.")
    elif len(_picked) == 1:
        _cat = _picked[0]
        _series = _spend.loc[_cat]
        _one = go.Figure(go.Bar(x=labels, y=_series.values, name=_cat, marker_color=RED,
                                marker_opacity=[0.45 if m == so_far else 1.0 for m in months],
                                hovertemplate=f"{_cat}: £%{{y:,.0f}}<extra></extra>"))
        _avg = _series[[m for m in months if m in set(done_months)]].rolling(3, min_periods=1).mean()
        if len(_avg) > 1:
            _one.add_trace(go.Scatter(x=[label_so_far(m, so_far) for m in _avg.index], y=_avg.values,
                                      name="3-month average", mode="lines", line=dict(color=MUTED, width=2, dash="dot"),
                                      hovertemplate="3-month average: £%{y:,.0f}<extra></extra>"))
        _layout(_one, title=dict(text=f"{_cat} each month", font=dict(size=14)))
        _one.update_yaxes(tickprefix="£", tickformat=",.0f")
        st.plotly_chart(_one, width="stretch", key="over_time_track_one")
        _subs = trends.by_category(filtered[filtered["llm_category"] == _cat], months, group="llm_subcategory")
        if len(_subs) > 1:
            _long = (_subs.reset_index(names="Subcategory").melt(id_vars="Subcategory", var_name="Month",
                                                                 value_name="Amount"))
            _long["Month"] = _long["Month"].map(lambda m: label_so_far(m, so_far))
            _wrap = 3
            _small = px.bar(_long, x="Month", y="Amount", facet_col="Subcategory", facet_col_wrap=_wrap,
                            category_orders={"Subcategory": list(_subs.index), "Month": labels},
                            labels={"Amount": "", "Month": ""}, color_discrete_sequence=[RED])
            _small.for_each_annotation(lambda a: a.update(text=a.text.split("=", 1)[-1]))
            _small.update_traces(hovertemplate="%{x}: £%{y:,.0f}<extra></extra>")
            _small.update_layout(height=200 * -(-len(_subs) // _wrap) + 40, margin=dict(l=0, r=0, t=30, b=0),
                                 showlegend=False)
            _small.update_xaxes(type="category", showticklabels=False)
            _small.update_yaxes(tickprefix="£", tickformat=",.0f", matches=None, automargin=True)
            st.caption(f"{_cat} by subcategory, each on its own scale. Hover for the month.")
            st.plotly_chart(_small, width="stretch", key="over_time_track_subs")
    else:
        _many = go.Figure()
        for _cat in _picked:
            _many.add_trace(go.Scatter(x=labels, y=_spend.loc[_cat].values, name=_cat, mode="lines+markers",
                                       line=dict(width=2), marker=dict(size=7),
                                       hovertemplate=f"{_cat}: £%{{y:,.0f}}<extra></extra>"))
        _layout(_many, height=360)
        _many.update_yaxes(tickprefix="£", tickformat=",.0f", rangemode="tozero")
        st.plotly_chart(_many, width="stretch", key="over_time_track_many")
else:
    st.caption("No spending in this range to follow.")

# ── Saving and investing ───────────────────────────────────────────────────────
if totals["Saved"].any() or totals["Invested"].any():
    st.divider()
    _section("Saving and investing", "Net money into savings and investment categories each month: below zero is a "
             "month you took more out than you put in. The line is the running total over the range.",
             "put away, month by month")
    _put_away = (totals["Saved"] + totals["Invested"]).cumsum()
    _total = float(_put_away.iloc[-1])
    st.caption(f"{_fmt(abs(_total))} {'put away' if _total >= 0 else 'taken out'} over the range: "
               f"{_fmt(totals['Saved'].sum())} saved and {_fmt(totals['Invested'].sum())} invested.")
    _pot = go.Figure()
    _pot.add_trace(go.Bar(x=labels, y=totals["Saved"], name="Saved", marker_color=TEAL,
                          hovertemplate="Saved: £%{y:,.0f}<extra></extra>"))
    _pot.add_trace(go.Bar(x=labels, y=totals["Invested"], name="Invested", marker_color=PURPLE,
                          hovertemplate="Invested: £%{y:,.0f}<extra></extra>"))
    _pot.add_trace(go.Scatter(x=labels, y=_put_away, name="Put away in total", mode="lines+markers",
                              line=dict(color=MUTED, width=2), hovertemplate="In total: £%{y:,.0f}<extra></extra>"))
    _layout(_pot, height=340, barmode="group", title=dict(text="Saved and invested each month", font=dict(size=14)))
    _pot.update_yaxes(tickprefix="£", tickformat=",.0f", zeroline=True, zerolinecolor="rgba(255,255,255,0.3)")
    st.plotly_chart(_pot, width="stretch", key="over_time_saving_chart")

# ── Income by source ───────────────────────────────────────────────────────────
_sources = trends.by_category(filtered, months, metric="Income", group="llm_subcategory")
if len(_sources) > 1:
    st.divider()
    _section("Income by source", "Actual Income each month, split by its subcategory.", "where it comes from")
    _src = go.Figure()
    for _name in _sources.index:
        _src.add_trace(go.Bar(x=labels, y=_sources.loc[_name].values, name=_name,
                              hovertemplate=f"{_name}: £%{{y:,.0f}}<extra></extra>"))
    _layout(_src, height=320, barmode="stack")
    _src.update_yaxes(tickprefix="£", tickformat=",.0f")
    st.plotly_chart(_src, width="stretch", key="over_time_income_chart")

# ── Monthly totals ─────────────────────────────────────────────────────────────
st.divider()
with st.expander("Monthly Totals (Actual)"):
    _table = totals.sort_values("Month", ascending=False).copy()
    _table["Month"] = _table["Month"].map(lambda m: label_so_far(m, so_far))
    st.dataframe(
        _table[["Month", "Income", "Spend", "Net", "Net %", "Invested", "Investment Rate", "Saved", "Saved %",
                "Transferred", "Income MoM", "Spend MoM"]],
        width="stretch", hide_index=True,
        column_config={
            "Month": st.column_config.Column(
                "Month", help="Calendar month, based on the selected date range. (so far) marks the current month, "
                              "which is not finished."),
            "Income": st.column_config.NumberColumn(
                "Income", format="£%,.2f", help="Actual Income: the money in of every Income-role category."),
            "Spend": st.column_config.NumberColumn(
                "Spend", format="£%,.2f", help="Actual Spend: the money out of every Spend-role category."),
            "Net": st.column_config.NumberColumn("Net", format="£%,.2f", help="Income minus Spend for the month."),
            "Net %": st.column_config.NumberColumn(
                "Net %", format="%.1f%%", help="Net as a percentage of Income. Blank when there was no income that month."),
            "Invested": st.column_config.NumberColumn(
                "Invested", format="£%,.2f",
                help="Net money moved into investment categories (contributions minus withdrawals)."),
            "Investment Rate": st.column_config.NumberColumn(
                "Investment Rate", format="%.1f%%",
                help="Invested as a percentage of Income. Blank when there was no income that month."),
            "Saved": st.column_config.NumberColumn(
                "Saved", format="£%,.2f",
                help="Net money moved into savings categories (deposits minus withdrawals) -- "
                     "mechanically identical to Invested, kept separate so it isn't mixed with "
                     "genuine investing."),
            "Saved %": st.column_config.NumberColumn(
                "Saved %", format="%.1f%%",
                help="Saved into savings pots, as a share of Income. Blank when there was no income that month."),
            "Transferred": st.column_config.NumberColumn(
                "Transferred / Excluded", format="£%,.2f",
                help="Money moved to transfer or excluded categories (outgoing side only)."),
            "Income MoM": st.column_config.NumberColumn(
                "Income MoM", format="%+.1f%%", help="Change in Income vs the previous month."),
            "Spend MoM": st.column_config.NumberColumn(
                "Spend MoM", format="%+.1f%%", help="Change in Spend vs the previous month."),
        },
    )
