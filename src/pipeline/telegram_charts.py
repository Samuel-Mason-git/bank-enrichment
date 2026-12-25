"""Charts drawn as PNG images for Telegram: the budget bars in the budget
messages and summaries, spending by category, and the last few months.

matplotlib, without a display (Agg), because the worker has no screen and
doesn't carry the dashboard's plotly. Each function returns the image's bytes,
for alerts.send_telegram_photo."""
import io

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.ticker import FuncFormatter  # noqa: E402

from budgets import bar_segments, over_label, pace_position  # noqa: E402

GREEN, AMBER, RED = "#2e9d5b", "#e0a526", "#d64545"
TRACK, INK, MUTED, PACE = "#e9ecef", "#222222", "#6c757d", "#1f3a5f"
WITHIN = "#5b7bb0"   # an over-budget bar fills up to the budget in this; only the overspend is red
FIXED, FIXED_DUE = "#64748b", "#d5dae2"   # fixed costs on a budget bar: paid, and still due
WIDTH = 7.2      # inches, at DPI: wide enough for a phone screen held upright
DPI = 160


def _png(fig) -> bytes:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=DPI, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return buf.getvalue()


def _money(v: float) -> str:
    return f"£{v:,.0f}" if abs(v) >= 100 else f"£{v:,.2f}"


def _colour(state: str) -> str:
    return {"over": RED, "near": AMBER, "pace": AMBER}.get(state, GREEN)




def budget_bars(mb, title: str | None = None) -> bytes | None:
    """One row per budgeted category on a fixed scale, 0 to the budget: every
    bar is comparable. Fixed costs come first, solid slate once paid and hatched
    while still due. Other spending follows in the status colour (green, amber
    when nearly used or off pace), red once the category is over. An over-budget
    bar gets a label past the line with how far over and by how much. The marker
    is where on-pace spending would be now, counted from the end of the fixed
    costs. None with no budgets."""
    statuses = mb.statuses
    if not statuses:
        return None
    rows = list(reversed(statuses))          # most used at the top
    height = 1.0 + 0.62 * len(rows)
    fig, ax = plt.subplots(figsize=(WIDTH, height))
    fixed = any(s.fixed_paid or s.due for s in rows)
    for i, s in enumerate(rows):
        ax.barh(i, 1.0, color=TRACK, height=0.62, zorder=1)
        for part in bar_segments(s):
            if part.kind == "due":
                ax.barh(i, part.width, left=part.start, color=FIXED_DUE, hatch="////", edgecolor=FIXED,
                        linewidth=0, height=0.62, zorder=2)
            else:
                colour = FIXED if part.kind == "paid" else RED if s.state == "over" else _colour(s.state)
                ax.barh(i, part.width, left=part.start, color=colour, height=0.62, zorder=2)
        over = over_label(s)
        if over:
            ax.text(1.03, i, "\n".join(over), va="center", ha="left", fontsize=8.5, color=RED, fontweight="bold")
        if mb.current:
            at = pace_position(s, mb.pace)
            ax.plot([at, at], [i - 0.45, i + 0.45], color=PACE, linewidth=2.6, zorder=3,
                    label=f"On pace: where spending would be by now (day {mb.day} of {mb.days})" if i == 0 else None)
    ax.axvline(1.0, color=MUTED, linewidth=1.0, linestyle="--", zorder=0, label="Budget (100%)")
    if fixed:   # empty bars, for the legend
        ax.barh(0, 0, color=FIXED, label="Fixed, paid")
        ax.barh(0, 0, color=FIXED_DUE, hatch="////", edgecolor=FIXED, linewidth=0, label="Fixed, still due")
    labels = [f"{s.category}\n{_money(s.spent)} of {_money(s.budget)} · {s.used:.0%}"
              + (f"\n+ {_money(s.due)} still due" if s.due else "") for s in rows]
    ax.set_yticks(range(len(rows)), labels, fontsize=9)
    ax.set_xlim(0, 1.0 + 0.42)
    ax.set_xticks([0, 0.25, 0.5, 0.75, 1.0], ["0%", "25%", "50%", "75%", "100%"])
    ax.tick_params(axis="x", labelsize=8, colors=MUTED)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    month = mb.month.strftime("%B %Y")
    sub = f"Day {mb.day} of {mb.days}" if mb.current else "The whole month"
    ax.set_title(f"{title or 'Budgets'}, {month}\n", loc="left", fontsize=12, fontweight="bold", color=INK)
    ax.text(0, 1.02, sub, transform=ax.transAxes, fontsize=8.5, color=MUTED)
    ax.legend(loc="upper left", bbox_to_anchor=(0.0, -0.09), ncol=2, frameon=False, fontsize=8.5)
    return _png(fig)


def spend_by_category(rows: list[dict], title: str, limit: int = 10, subtitle: str | None = None) -> bytes | None:
    """Spend by category, biggest at the top: one bar each, its amount in whole pounds and its share of the
    total in a column at the right. The smallest categories past the limit are folded into 'Everything else'.
    rows: [{"category", "amount"}]."""
    rows = sorted((r for r in rows if r["amount"] > 0.005), key=lambda r: -r["amount"])
    if not rows:
        return None
    if len(rows) > limit:
        rest = rows[limit - 1:]
        rows = rows[:limit - 1] + [{"category": f"Everything else ({len(rest)})",
                                    "amount": sum(r["amount"] for r in rest)}]
    total = sum(r["amount"] for r in rows)
    top = max(r["amount"] for r in rows)
    rows = list(reversed(rows))
    fig, ax = plt.subplots(figsize=(WIDTH, 1.2 + 0.58 * len(rows)))
    ax.barh(range(len(rows)), [r["amount"] for r in rows], color=PACE, height=0.56)
    ax.set_xlim(0, top * 1.55)
    ax.set_ylim(-0.6, len(rows) - 0.4)
    ax.set_yticks(range(len(rows)), [r["category"] for r in rows], fontsize=10.5, color=INK)
    ax.tick_params(axis="y", length=0, pad=10)
    ax.set_xticks([])
    for side in ("top", "right", "left", "bottom"):
        ax.spines[side].set_visible(False)
    column = ax.get_yaxis_transform()
    ax.text(0.98, len(rows) - 0.4, "Amount", transform=column, ha="right", va="bottom", fontsize=8.5, color=MUTED)
    ax.text(0.83, len(rows) - 0.4, "Share", transform=column, ha="right", va="bottom", fontsize=8.5, color=MUTED)
    for i, r in enumerate(rows):
        share = r["amount"] / total
        ax.text(0.83, i, f"{share:.0%}", transform=column, ha="right", va="center", fontsize=10.5, color=MUTED)
        ax.text(0.98, i, f"£{r['amount']:,.0f}", transform=column, ha="right", va="center", fontsize=10.5,
                color=INK, fontweight="bold")
    ax.set_title(title, loc="left", fontsize=13, fontweight="bold", color=INK, pad=30)
    if subtitle:
        ax.text(0, 1.035, subtitle, transform=ax.transAxes, fontsize=9.5, color=MUTED)
    return _png(fig)


def months_trend(points: list[dict], title: str) -> bytes | None:
    """Spend per month as bars, with each month's budget as a line; a month without one leaves a gap,
    as does one whose spend is None (nothing to show). points: [{"month": date, "spent", "budget"}]."""
    if not points or not any(p["spent"] for p in points):
        return None
    labels = [p["month"].strftime("%b") for p in points]
    fig, ax = plt.subplots(figsize=(WIDTH, 3.2))
    bars = ax.bar(labels, [p["spent"] or 0 for p in points], color=PACE, width=0.6)
    budget = [p.get("budget") or float("nan") for p in points]
    if any(p.get("budget") for p in points):
        ax.plot(labels, budget, color=RED, linewidth=1.6, linestyle="--", marker="o", markersize=3, label="Budget")
        ax.legend(frameon=False, fontsize=8, loc="upper left")
    for b, p in zip(bars, points):
        if p["spent"] is None:
            continue
        ax.text(b.get_x() + b.get_width() / 2, b.get_height(), _money(p["spent"]),
                ha="center", va="bottom", fontsize=8, color=INK)
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"£{v:,.0f}"))
    ax.tick_params(labelsize=8, colors=MUTED)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.set_title(title, loc="left", fontsize=12, fontweight="bold", color=INK)
    return _png(fig)
