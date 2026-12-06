"""The dashboard's entry point: `streamlit run src/dashboard/dashboard.py`.

Loads the transactions, draws the sidebar's filters (shared by every page),
then runs the page picked in the navigation. Each page is its own script in
views/ and gets the filtered data through page_context.shared(). Only the open
page runs on each click, rather than every tab's code as before."""
import os
import sys
import time
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).parent))
# The pipeline's database library: the dashboard reads the same database the same way.
sys.path.insert(0, str(Path(__file__).parent.parent / "pipeline"))
# The server's rule matching (check_rules), so the Rules page judges a match
# exactly as the webhook does. Last on the path: nothing there shadows ours.
sys.path.append(str(Path(__file__).parent.parent / "server"))
import split_store  # noqa: E402  (in src/pipeline, so it's imported after the path above is set)
import subscriptions  # noqa: E402  (in src/pipeline, so it's imported after the path above is set)
import app_config  # noqa: F401  (loads config/.env)
# Changes made here are recorded as the dashboard's (settings_changes).
os.environ.setdefault("DB_APP_NAME", "dashboard")

from database_functions import init_db, get_con, with_retry_on_drop
from dashboard_helpers import expand_split_rows, merchant_display_name, refresh_due
from page_context import share
from budgets import add_months

st.set_page_config(
    page_title="Bank Enrichment",
    page_icon="💳",
    layout="wide",
)


# ── Connection ─────────────────────────────────────────────────────────────────

init_db()

# ── Load data ──────────────────────────────────────────────────────────────────

@st.cache_data(ttl=60, show_spinner="Loading transactions...")
@with_retry_on_drop
def load_transactions():
    result = get_con().execute("""
        SELECT
            id, amount, description, monzo_category,
            merchant_name, counterparty_name,
            created_at, user_context, skipped,
            llm_category, llm_subcategory, role
        FROM transaction_roles
        ORDER BY created_at DESC
    """)
    cols = [c.name for c in result.description]
    df = pd.DataFrame(result.fetchall(), columns=cols)
    # Postgres NUMERIC arrives as Decimal, which pandas keeps as plain objects:
    # Plotly then reads amounts as labels, not numbers (a bar chart's colour
    # scale came out as one random colour per bar). Floats are plenty for £.
    df["amount"] = df["amount"].astype(float)
    df["created_at"] = pd.to_datetime(df["created_at"])
    df["month"] = df["created_at"].dt.to_period("M").astype(str)
    # When this read was made, so the keep-warm check below can tell how old the cached copy is.
    df.attrs["loaded_at"] = time.time()
    return df


@st.cache_data(ttl=60, show_spinner="Loading split payments...")
@with_retry_on_drop
def load_split_parts():
    """The lines of every split payment: the parts that the category pages count. Read from split_events by
    split_store.read_split_parts, which never reads the transaction_lines view."""
    cols, rows = split_store.read_split_parts()
    parts = pd.DataFrame(rows, columns=cols)
    parts["amount"] = parts["amount"].astype(float)
    return parts


@st.cache_data(ttl=60, show_spinner="Loading taxonomy...")
@with_retry_on_drop
def load_taxonomy():
    parents = get_con().execute("SELECT name FROM parent_categories WHERE archived_at IS NULL ORDER BY name").fetchall()
    subs = get_con().execute("""
        SELECT s.name, p.name AS parent_name
        FROM subcategories s
        JOIN parent_categories p ON p.id = s.parent_id
        WHERE s.archived_at IS NULL AND p.archived_at IS NULL
        ORDER BY s.name
    """).fetchall()
    all_parent_names = [r[0] for r in parents]
    # {parent_name: [sub_name, ...]}
    subs_by_parent = {}
    for sub_name, parent_name in subs:
        subs_by_parent.setdefault(parent_name, []).append(sub_name)
    all_sub_names = [r[0] for r in subs]
    return all_parent_names, all_sub_names, subs_by_parent


@st.fragment(run_every=10)
def _keep_transactions_warm():
    """Reloads the transactions before their cache's 60 s TTL runs out, from a fragment that reruns every 10 s
    while the page is open, so the next click reads the cache rather than waiting on the view. The cache is shared
    by every session, so one reload serves them all."""
    if refresh_due(load_transactions().attrs["loaded_at"], time.time()):
        load_transactions.clear()
        load_transactions()


df = load_transactions()
# One row per payment, and one per part of a split payment: the category pages count the parts.
df_parts = expand_split_rows(df, load_split_parts())
all_parents, all_subs, subs_by_parent = load_taxonomy()

# ── Pages (the open page is needed before the sidebar, which only some pages draw) ──

_views = Path(__file__).parent / "views"
# Grouped, so the top bar holds three menus rather than a dozen tabs -- with
# Ask and Budget as links of their own beside them (an unnamed section's pages
# sit in the top bar directly).
settings_page = st.Page(_views / "settings.py", title="Settings")
st.session_state["settings_page"] = settings_page
queue_page = st.Page(_views / "queue.py", title="Queue")
st.session_state["queue_page"] = queue_page
activity_page = st.Page(_views / "activity.py", title="Activity")
st.session_state["activity_page"] = activity_page
page = st.navigation({
    "": [
        st.Page(_views / "ask.py", title="Ask", icon="💬"),
        st.Page(_views / "budget.py", title="Budget", icon="🎯"),
    ],
    "Your money": [
        st.Page(_views / "overview.py", title="Overview", default=True),
        st.Page(_views / "over_time.py", title="Over Time"),
        st.Page(_views / "transactions.py", title="Transactions"),
        st.Page(_views / "drill_down.py", title="Category Drill-Down"),
        st.Page(_views / "merchants.py", title="Top Merchants"),
        st.Page(_views / "subscriptions.py", title="Subscriptions"),
    ],
    "Manage": [
        queue_page,
        st.Page(_views / "payment.py", title="Payment details"),
        st.Page(_views / "rules.py", title="Rules"),
        settings_page,
    ],
    "Behind the scenes": [
        activity_page,
        st.Page(_views / "ai.py", title="AI usage"),
    ],
}, position="top")


# ── Sidebar filters ────────────────────────────────────────────────────────────

# The pages that read the sidebar's filters. Every other page works on its own, so the sidebar is left out there
# and the page gets the width. The filters' values live in session state, so they are still there when you come back.
_PAGES_USING_FILTERS = {"Overview", "Over Time", "Transactions", "Category Drill-Down", "Top Merchants"}
_FILTER_KEYS = ("date_preset", "date_from", "date_to", "filter_parents", "filter_subs", "filter_search",
                "show_skipped", "show_unclassified", "exclude_merchants", "exclude_ids")

if not df.empty:
    min_date = df["created_at"].min().date()
    max_date = df["created_at"].max().date()
else:
    min_date = date.today() - timedelta(days=365)
    max_date = date.today()

today = date.today()
_last_month_end = today.replace(day=1) - timedelta(days=1)
_last_month_start = _last_month_end.replace(day=1)
presets = {
    "All time":   (min_date, max_date),
    "YTD":        (date(today.year, 1, 1), today),
    # Whole calendar months, the current one (so far) included: "3 months" is this month and the two before it.
    "12 months":  (add_months(today.replace(day=1), -11), today),
    "6 months":   (add_months(today.replace(day=1), -5), today),
    "3 months":   (add_months(today.replace(day=1), -2), today),
    "This month": (today.replace(day=1), today),
    "Last month": (_last_month_start, _last_month_end),
}


def _clamped(day):
    """A date moved into [min_date, max_date] on BOTH ends: "This month"/"YTD" come from today's real date, which
    drifts past max_date (the latest payment on record) whenever the calendar rolls into a new month or year before
    that month's first payment lands, and date_input rejects a value outside its own min/max."""
    return min(max(day, min_date), max_date)


def _step_month(delta):
    """◀ / ▶: the whole calendar month before or after the month the range ends in."""
    shown_to = max(st.session_state["date_from"], st.session_state["date_to"])
    first = add_months(shown_to.replace(day=1), delta)
    st.session_state["date_from"] = _clamped(first)
    st.session_state["date_to"] = _clamped(add_months(first, 1) - timedelta(days=1))


def _reset_dates(first, last):
    st.session_state["date_from"] = first
    st.session_state["date_to"] = last


def _month_stepper(date_from, date_to):
    """The month picker: ‹ December 2026 ›. The middle names the month when the range is one calendar month."""
    earlier, middle, later = st.columns([1, 3, 1], vertical_alignment="center")
    one_month = date_from.replace(day=1) == date_to.replace(day=1)
    label = f"{date_to:%B %Y}" if one_month else f"{date_from:%d %b} – {date_to:%d %b %Y}"
    middle.markdown(f"<div class='month-label'>{label}</div>", unsafe_allow_html=True)
    earlier.button("‹", key="month_earlier", on_click=_step_month, args=(-1,), use_container_width=True,
                   disabled=date_to.replace(day=1) <= min_date.replace(day=1),
                   help="The month before the one shown.")
    later.button("›", key="month_later", on_click=_step_month, args=(1,), use_container_width=True,
                 disabled=date_to.replace(day=1) >= max_date.replace(day=1),
                 help="The month after the one shown.")


# The month label and the section titles; the rest is Streamlit's own look.
_SIDEBAR_STYLE = """<style>
.month-label { text-align: center; font-size: 1.1rem; font-weight: 600; }
section[data-testid="stSidebar"] .filter-title { font-size: 0.72rem; letter-spacing: 0.08em;
    text-transform: uppercase; opacity: 0.6; margin: 0.9rem 0 0.2rem; }
</style>"""


def _title(text):
    st.sidebar.markdown(f"<div class='filter-title'>{text}</div>", unsafe_allow_html=True)


if page.title in _PAGES_USING_FILTERS:
    st.sidebar.markdown(_SIDEBAR_STYLE, unsafe_allow_html=True)
    st.sidebar.subheader("Filters")

    _title("Period")
    preset = st.sidebar.radio("Quick date filter", list(presets.keys()), horizontal=True, key="date_preset",
                              label_visibility="collapsed")
    # When the preset changes, push its dates into the date inputs' session state keys so they actually update
    # (date_input ignores value= after first render).
    preset_from, preset_to = _clamped(presets[preset][0]), _clamped(presets[preset][1])
    if st.session_state.get("_last_preset") != preset:
        st.session_state["_last_preset"] = preset
        st.session_state["date_from"] = preset_from
        st.session_state["date_to"] = preset_to
    # Default for a first visit; a widget key set before its widget draws is how the stepper's callback works too.
    st.session_state.setdefault("date_from", preset_from)
    st.session_state.setdefault("date_to", preset_to)

    with st.sidebar:
        _month_stepper(min(st.session_state["date_from"], st.session_state["date_to"]),
                       max(st.session_state["date_from"], st.session_state["date_to"]))

    # Two separate boxes rather than one combined-range date_input: Streamlit's range picker can visually close or
    # reset after the first click, before a second date is chosen, which looks exactly like the whole filter
    # breaking. Plain date_input doesn't have that failure mode, at the cost of not enforcing start <= end itself
    # -- handled below by sorting rather than fighting the widget over it.
    with st.sidebar.expander("Custom dates"):
        picked_from = st.date_input("Start date", key="date_from", min_value=min_date, max_value=max_date)
        picked_to = st.date_input("End date", key="date_to", min_value=min_date, max_value=max_date)
        if (min(picked_from, picked_to), max(picked_from, picked_to)) != (preset_from, preset_to):
            st.button("Reset date range", help=f"Back to {preset}.", on_click=_reset_dates,
                      args=(preset_from, preset_to))

    _title("Find")
    st.sidebar.text_input("Search", placeholder="merchant, description, context...", key="filter_search",
                          label_visibility="collapsed")
    _all_display_names = sorted(merchant_display_name(df).dropna().unique().tolist())
    st.sidebar.multiselect(
        "Exclude merchant / counterparty",
        options=_all_display_names,
        key="exclude_merchants",
        help="Hide all transactions from these merchants or counterparties in every view.",
    )

    with st.sidebar.expander("More filters"):
        st.multiselect("Parent category", all_parents, key="filter_parents")
        # If parent(s) are selected, only show the subcategories that belong to them.
        _parents = st.session_state.get("filter_parents", [])
        available_subs = sorted({sub for p in _parents for sub in subs_by_parent.get(p, [])}) if _parents else all_subs
        # A subcategory picked under a parent that is no longer selected would be rejected as an option.
        st.session_state["filter_subs"] = [s for s in st.session_state.get("filter_subs", []) if s in available_subs]
        st.multiselect("Subcategory", available_subs, key="filter_subs")
        st.text_area(
            "Exclude by transaction ID",
            placeholder="Paste IDs here — one per line or comma-separated",
            key="exclude_ids",
            help="Hide specific transactions by ID. Useful when there's no merchant or counterparty name to select.",
        )
        st.session_state.setdefault("show_unclassified", True)
        st.checkbox("Show skipped", key="show_skipped")
        st.checkbox(
            "Show unclassified", key="show_unclassified",
            help="Hides payments with no category from the transaction lists and the CSV only. "
                 "Every total counts them either way, as the sent summaries do.")

    if st.sidebar.button("Refresh data", use_container_width=True):
        st.cache_data.clear()
        st.rerun()
else:
    # A widget that isn't drawn on a run loses its state; writing the value back keeps it for the way back.
    for _key in _FILTER_KEYS:
        if _key in st.session_state:
            st.session_state[_key] = st.session_state[_key]

_dates = [st.session_state.get("date_from", min_date), st.session_state.get("date_to", max_date)]
date_from, date_to = _clamped(min(_dates)), _clamped(max(_dates))
selected_parents = st.session_state.get("filter_parents", [])
selected_subs = st.session_state.get("filter_subs", [])
search = st.session_state.get("filter_search", "")
show_skipped = st.session_state.get("show_skipped", False)
show_unclassified = st.session_state.get("show_unclassified", True)
exclude_merchants = st.session_state.get("exclude_merchants", [])
_exclude_ids_raw = st.session_state.get("exclude_ids", "")
exclude_ids = (
    {s.strip() for s in _exclude_ids_raw.replace(",", "\n").split("\n") if s.strip()}
    if _exclude_ids_raw else set()
)

# ── Apply filters ──────────────────────────────────────────────────────────────

def _apply_filters(frame, start, end):
    """The sidebar's filters, for one period. Run on payments for the pages that list them, and on
    the parts of split payments for the category pages."""
    out = frame[(frame["created_at"].dt.date >= start) & (frame["created_at"].dt.date <= end)].copy()
    if not show_skipped:
        out = out[out["skipped"] != True]
    if selected_parents:
        out = out[out["llm_category"].isin(selected_parents)]
    if selected_subs:
        out = out[out["llm_subcategory"].isin(selected_subs)]
    if search:
        mask = (
            out["description"].str.contains(search, case=False, na=False, regex=False)
            | out["merchant_name"].str.contains(search, case=False, na=False, regex=False)
            # Direct debits and bank transfers -- rent, utility bills, HMRC-style
            # payments -- populate counterparty_name instead of merchant_name, so
            # without this a search for "Octopus Energy" or "HMRC" finds nothing.
            | out["counterparty_name"].str.contains(search, case=False, na=False, regex=False)
            | out["user_context"].str.contains(search, case=False, na=False, regex=False)
        )
        out = out[mask]
    if exclude_merchants:
        out = out[~merchant_display_name(out).isin(exclude_merchants)]
    if exclude_ids:
        out = out[~out["id"].isin(exclude_ids)]
    return out


filtered = _apply_filters(df, date_from, date_to)


def _listed(frame):
    """What the lists and the CSV show: the toggle hides unclassified rows here only. Totals use `frame`."""
    return frame if show_unclassified else frame[frame["llm_category"].notna()]


listed = _listed(filtered)

# ── Previous period (same duration, immediately before) ────────────────────────

_period_days = (date_to - date_from).days
_prev_to = date_from - timedelta(days=1)
_prev_from = _prev_to - timedelta(days=_period_days)

prev_filtered = _apply_filters(df, _prev_from, _prev_to)
filtered_lines = _apply_filters(df_parts, date_from, date_to)
prev_filtered_lines = _apply_filters(df_parts, _prev_from, _prev_to)


# ── Hand the filtered data to the page and run it ──────────────────────────────

share(df=df, filtered=filtered, prev_filtered=prev_filtered, filtered_lines=filtered_lines,
      listed=listed, listed_lines=_listed(filtered_lines),
      prev_filtered_lines=prev_filtered_lines, all_lines=df_parts, all_parents=all_parents, all_subs=all_subs,
      subs_by_parent=subs_by_parent, date_from=date_from, date_to=date_to)

st.title("💳 Bank Enrichment")
_keep_transactions_warm()
page.run()
