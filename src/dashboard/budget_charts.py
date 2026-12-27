"""The budget charts, shared by the Budget page and the Overview so both draw the same thing: how full each budget is
this month (the same design as the Telegram chart), and spent against budget month by month."""
import html

import plotly.graph_objects as go
import streamlit as st

import budgets as bg
from ui import _fmt

GREEN, AMBER, RED, TRACK, PACE = "#2e9d5b", "#e0a526", "#d64545", "rgba(128,128,128,0.18)", "#3498db"
FIXED, FIXED_DUE = "#64748b", "rgba(100,116,139,0.28)"
STATE_COLOUR = {"over": RED, "near": AMBER, "pace": AMBER, "ok": GREEN}
STATE_LABEL = {"over": "🔴 Over", "near": "🟠 Nearly used", "pace": "🟠 Off pace", "ok": "🟢 On track"}
CARD = "rgba(31, 58, 95, 0.12)"
MUTED = "#8a94a0"


def hover_text(s: bg.BudgetStatus) -> str:
    lines = [s.note]
    if s.fixed_paid:
        lines.append(f"Fixed costs paid: {_fmt(s.fixed_paid)}")
    lines += [f"Due: {c.name} {_fmt(c.amount)}, expected ~{c.date:%d %b}" for c in s.due_charges]
    return "<br>".join(html.escape(line, quote=False) for line in lines)


def fill_chart(mb: bg.MonthBudgets, key: str = "budget_fill") -> None:
    """A fixed 0-100% scale, so every bar is comparable. Fixed costs come first (solid once paid, hatched
    while due), then other spending in the status colour; an over-budget bar is labelled past the line with
    how far over and by how much. Same design as the Telegram chart."""
    rows = list(reversed(mb.statuses))
    labels = [f"{s.category}  ·  {STATE_LABEL[s.state]}  ·  {_fmt(s.spent)} of {_fmt(s.budget)} ({s.used:.0%})"
              + (f"  ·  {_fmt(s.due)} due" if s.due else "") for s in rows]
    hover = [hover_text(s) for s in rows]
    fig = go.Figure()
    fig.add_bar(y=labels, x=[1.0] * len(rows), orientation="h", marker_color=TRACK, hoverinfo="skip",
                showlegend=False)
    segments = [{p.kind: p for p in bg.bar_segments(s)} for s in rows]
    for kind, name in (("paid", "Fixed, paid"), ("due", "Fixed, still due"), ("other", "Spending")):
        found = [(i, parts[kind]) for i, parts in enumerate(segments) if kind in parts]
        if not found:
            continue
        if kind == "other":
            marker = {"color": [RED if rows[i].state == "over" else STATE_COLOUR[rows[i].state] for i, _ in found]}
        elif kind == "due":
            marker = {"color": FIXED_DUE, "pattern": {"shape": "/", "fgcolor": FIXED, "fillmode": "overlay"}}
        else:
            marker = {"color": FIXED}
        fig.add_bar(y=[labels[i] for i, _ in found], x=[p.width for _, p in found],
                    base=[p.start for _, p in found], orientation="h", marker=marker, name=name,
                    showlegend=kind != "other", customdata=[hover[i] for i, _ in found],
                    hovertemplate="%{y}<br>%{customdata}<extra></extra>")
    for label, s in zip(labels, rows):
        over = bg.over_label(s)
        if over:
            fig.add_annotation(x=1.03, y=label, text=f"<b>{over[0]}</b><br>{over[1]}",
                               showarrow=False, xanchor="left", align="left", font={"color": RED})
    fig.add_shape(type="line", x0=1.0, x1=1.0, y0=-0.6, y1=len(rows) - 0.4,
                  line={"color": MUTED, "width": 1, "dash": "dash"})
    if mb.current:
        for i, s in enumerate(rows):
            at = bg.pace_position(s, mb.pace)
            fig.add_shape(type="line", x0=at, x1=at, y0=i - 0.45, y1=i + 0.45,
                          line={"color": PACE, "width": 3})
    # Legend entries, drawn as empty traces so the lines above get a key.
    fig.add_scatter(x=[None], y=[None], mode="lines", line={"color": PACE, "width": 3},
                    name=f"On pace: where spending would be by now (day {mb.day} of {mb.days})" if mb.current else "",
                    showlegend=mb.current, hoverinfo="skip")
    fig.add_scatter(x=[None], y=[None], mode="lines", line={"color": MUTED, "width": 1, "dash": "dash"},
                    name="Budget (100%)", hoverinfo="skip")
    fig.update_layout(barmode="overlay", height=150 + 52 * len(rows),
                      margin={"t": 24, "b": 70, "l": 10, "r": 150},
                      legend={"orientation": "h", "yanchor": "top", "y": -0.12, "xanchor": "left", "x": 0},
                      xaxis={"range": [0, 1.42], "tickvals": [0, 0.25, 0.5, 0.75, 1.0],
                             "ticktext": ["0%", "25%", "50%", "75%", "100%"], "showgrid": False},
                      yaxis={"showgrid": False, "automargin": True})
    # Added, not set through update_layout, which would replace the over-budget labels.
    fig.add_annotation(x=1.0, y=1.0, xref="x", yref="paper", text="budget", showarrow=False, yanchor="bottom",
                       font={"color": MUTED})
    st.plotly_chart(fig, width="stretch", key=key)


def history_chart(points: list[dict], key: str = "budget_history") -> None:
    """Spent in budgeted categories each month (bg.history), against the budgets each month had: a month without
    any leaves a gap in the line."""
    if not any(p["spent"] for p in points):
        return
    this_month = bg.month_start(bg.today_london())
    labels = [p["month"].strftime("%b %Y") + (" (so far)" if p["month"] == this_month else "") for p in points]
    fig = go.Figure()
    fig.add_bar(x=labels, y=[p["spent"] for p in points], name="Spent", marker_color=PACE,
                hovertemplate="%{x}<br>£%{y:,.2f}<extra></extra>")
    fig.add_scatter(x=labels, y=[p["budget"] for p in points], name="Budget", mode="lines+markers",
                    line={"color": RED, "dash": "dash"}, connectgaps=False,
                    hovertemplate="%{x}<br>Budget £%{y:,.2f}<extra></extra>")
    fig.update_layout(height=320, margin={"t": 30, "b": 10, "l": 10, "r": 10}, yaxis_tickprefix="£",
                      legend={"orientation": "h", "y": 1.12})
    st.plotly_chart(fig, width="stretch", key=key)
