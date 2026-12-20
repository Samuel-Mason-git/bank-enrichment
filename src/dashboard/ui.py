"""What every dashboard page draws with: money formatting, the coloured metric
cards, section headings, and a small query helper."""
import html
import re
from datetime import date
import pandas as pd
import streamlit as st
from database_functions import get_con, with_retry_on_drop


def cached_read(fn, ttl: int = 60):
    """A database read, cached for a minute. The pages rerun on every click, and what they read changes far more
    slowly than that, so the rerun shouldn't ask the database again. Arguments must be hashable (dates, numbers, strings)."""
    return st.cache_data(ttl=ttl, show_spinner=False)(with_retry_on_drop(fn))


MD_SPECIAL = re.compile(r"([\\`*_\[\]<>#~|$])")


def md_text(text) -> str:
    """Text shown as itself in Streamlit markdown: a * or $ in a payee, a reason or an error doesn't turn into
    formatting (or maths)."""
    return MD_SPECIAL.sub(lambda m: "\\" + m.group(1), str(text))


def _query(sql: str, params: list = []) -> list[dict]:
    """Run a query and return a list of dicts. get_con() each time, so a
    dropped connection is made again rather than failing every query."""
    result = get_con().execute(sql, params)
    cols = [c.name for c in result.description]
    return [dict(zip(cols, row)) for row in result.fetchall()]


def so_far_month(date_to, today=None):
    """The current month as "YYYY-MM" when the range runs up to today, so that
    month is still unfinished; None when the range ends before today."""
    today = today or date.today()
    if date_to is not None and date_to >= today:
        return today.strftime("%Y-%m")
    return None


def label_so_far(month, so_far):
    """A month key with " (so far)" added when it is the unfinished month."""
    return f"{month} (so far)" if so_far and month == so_far else month


def _fmt(v, is_pct=False):
    """£28,906.31 and −£4,710.64 (the minus before the £, as it's said),
    or 12.3% -- thousands separated so big figures read at a glance."""
    if v is None or pd.isna(v):
        return "—"
    if is_pct:
        return f"{v:.1f}%".replace("-", "−")
    return f"{'−' if v < 0 else ''}£{abs(v):,.2f}"


def _delta_badge(delta_value, suffix, direction: str) -> str:
    """A small colored pill for the vs-prev change -- a card within the
    card. direction picks which way is "good": "normal" = up is good
    (Income, Net, Net %, Invested), "inverse" = up is bad (Spend --
    spending more is a bad thing, unlike everything else going up),
    "neutral" = no good/bad direction at all (Transferred/Excluded is just
    money moving, not a gain or a loss)."""
    if delta_value is None:
        return ""
    arrow = "▲" if delta_value > 0 else "▼" if delta_value < 0 else "■"
    if direction == "neutral":
        verdict = "no direction"
    else:
        favorable = (delta_value >= 0) if direction == "normal" else (delta_value <= 0)
        verdict = "better" if favorable else "worse"
    text = f"{arrow} {abs(delta_value):.1f}{suffix} vs prev, {verdict}"
    if direction == "neutral":
        bg, fg = "rgba(149, 165, 166, 0.25)", "rgba(210, 214, 215, 0.95)"
    else:
        bg, fg = (
            ("rgba(46, 204, 113, 0.25)", "rgba(150, 232, 181, 0.95)") if favorable
            else ("rgba(231, 76, 60, 0.25)", "rgba(243, 158, 148, 0.95)")
        )
    return (
        f'<span style="display:inline-block;background:{bg};'
        f'color:{fg};border-radius:999px;padding:2px 9px;font-size:0.7rem;font-weight:600;'
        f'white-space:nowrap;">{html.escape(text)}</span>'
    )


def _colour_range(values) -> list[float]:
    """A bar chart's colour scale, started a little below zero so its
    smallest bar is a pale tint of the colour, not white on a dark page."""
    top = float(values.max()) if len(values) else 1.0
    return [-0.25 * top, top]


def _accent(color: str) -> str:
    """A row's tint at full strength, for the card's edge."""
    return color.rsplit(",", 1)[0] + ", 0.85)"


# The figure's size: 1.6rem, except where fit_width is set (all card rows). There the size follows the card's own inner width (container
# units, so the sidebar is respected). Inner width = card width minus 36px
# (padding, borders). A figure like "-£28,906.31" is about 5.6em wide, so the
# 0.8rem floor fits from a card about 108px wide, and 16cqw fits up to a card
# about 196px wide, where the 1.6rem cap takes over. Narrower cards still
# ellipsis. Estimate only; the owner checks it on screen.
FIGURE_SIZE = "font-size:1.6rem;"
FIT_WIDTH_FIGURE_SIZE = "font-size:clamp(0.8rem,16cqw,1.6rem);"


def _card(label, value, color, delta_html="", reserve_delta=False, fit_width=False):
    """A colored div standing in for a metric card -- st.metric can't take
    a background color, and st.dataframe can't do a real per-cell hover,
    so this is plain HTML: a faint tint and a solid edge in the row's color.
    reserve_delta keeps room for a vs-prev pill even when there isn't one, so
    a row's cards all come out the same height. A card's definition is not
    drawn here; _card_rows puts it in a tap-to-open popover under the card.
    fit_width scales the figure down with the card's width (every page's
    cards, via _card_rows); without it the figure stays 1.6rem."""
    delta_row = (
        f'<div style="margin-top:8px;height:20px;">{delta_html}</div>'
        if delta_html or reserve_delta else ""
    )
    container = "container-type:inline-size;" if fit_width else ""
    figure_size = FIT_WIDTH_FIGURE_SIZE if fit_width else FIGURE_SIZE
    return (
        f'<div style="background:{color};border:1px solid rgba(255,255,255,0.06);'
        f'border-left:3px solid {_accent(color)};border-radius:10px;'
        f'padding:12px 16px;margin-bottom:12px;{container}">'
        f'<div style="font-size:0.7rem;letter-spacing:0.05em;text-transform:uppercase;'
        f'color:rgba(255,255,255,0.6);font-weight:600;white-space:nowrap;overflow:hidden;'
        f'text-overflow:ellipsis;">{html.escape(label)}</div>'
        f'<div style="{figure_size}font-weight:700;margin-top:6px;line-height:1.2;'
        f'white-space:nowrap;overflow:hidden;text-overflow:ellipsis;'
        f'font-variant-numeric:tabular-nums;">{html.escape(value)}</div>'
        f'{delta_row}</div>'
    )


def _section(title: str, tooltip: str, subtitle: str) -> None:
    """A section heading whose definition opens on tap (st.popover, like a card's)."""
    head, info = st.columns([12, 1], vertical_alignment="center")
    head.markdown(
        f'<div style="margin:6px 0 10px;"><span style="font-size:1rem;font-weight:700;">'
        f'{html.escape(title)}</span>'
        f'<span style="margin-left:10px;font-size:0.7rem;color:rgba(255,255,255,0.75);">'
        f'{html.escape(subtitle)}</span></div>',
        unsafe_allow_html=True,
    )
    with info.popover("ⓘ"):
        st.markdown(tooltip)


def _card_rows(cards: list[tuple], per_row: int = 4, reserve_delta=False, fit_width=True) -> None:
    """Cards in rows of per_row, so a long row never squeezes its numbers
    onto two lines, and the same position lines up from row to row."""
    for start in range(0, len(cards), per_row):
        cols = st.columns(per_row)
        for col, (label, value, color, tooltip, delta_html) in zip(cols, cards[start:start + per_row]):
            with col:
                st.markdown(_card(label, value, color, delta_html=delta_html,
                                  reserve_delta=reserve_delta, fit_width=fit_width),
                            unsafe_allow_html=True)
                if tooltip:
                    # The definition opens on tap (st.popover works on touch, no hover needed).
                    with st.popover("ⓘ"):
                        st.markdown(tooltip)


row_colors = {
    "Income": "rgba(46, 204, 113, 0.14)",
    "Spend": "rgba(231, 76, 60, 0.14)",
    "Net": "rgba(52, 152, 219, 0.16)",
    "Net %": "rgba(52, 152, 219, 0.16)",
    "Invested": "rgba(155, 89, 182, 0.14)",
    "Saved": "rgba(52, 219, 193, 0.14)",
    "Transferred / Excluded": "rgba(149, 165, 166, 0.14)",
    # Overview's "All money" cards: their own colour, so they are not read as Actual Income or Spend.
    "All money": "rgba(241, 196, 15, 0.13)",
}

# The colour scale of a metric's bars, matching its card colour above. Red is for Spend only.
METRIC_SCALES = {
    "Income": "Greens", "Spend": "Reds", "Invested": "Purples", "Saved": "Teal",
    "Transferred / Excluded": "Greys",
}


def settings_link(tab: str) -> None:
    """A link to the Settings page, where this is set up: the tab named. The page
    is registered by dashboard.py, which stores it in session state."""
    import streamlit as st
    label = f"Set this up in Settings → {tab}"
    page = st.session_state.get("settings_page")
    if page is None:
        st.caption(label)
    else:
        st.page_link(page, label=label, icon="⚙️")


def queue_link(n: int) -> None:
    """A link to the Queue page, where the n unclassified payments are sorted. The page
    is registered by dashboard.py, which stores it in session state."""
    label = f"{n} unclassified. Sort them on Queue."
    page = st.session_state.get("queue_page")
    if page is None:
        st.caption(label)
    else:
        st.page_link(page, label=label, icon="🗂️")
