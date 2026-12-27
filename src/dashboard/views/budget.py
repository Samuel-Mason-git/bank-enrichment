"""Budget: a monthly spending budget per parent category, and how each is
going -- worked out by budgets.py, the same code behind the Telegram messages
and the Ask agent, so every figure matches.

Spent counts as the Overview counts spend (outgoing spend-role money): pot
moves, transfers and refunds never use up a budget, and unclassified spending
counts once it's classified. A past month is shown against the budgets it had;
setting one changes this month and the ones after. Subscriptions are shown as fixed
costs: paid, and still due this month."""
from datetime import date, timedelta

import streamlit as st
from database_functions import with_retry_on_drop

import budgets as bg
import outgoings
from budget_charts import CARD, STATE_LABEL, fill_chart, history_chart
from ui import _card_rows, _fmt, row_colors, settings_link

# The budget maths reads the ledger, so the page reads it once for the sixteen months
# it can need (the selected month and its suggestion months, the six history months),
# and the figures are kept for a minute (cleared when a budget is saved), rather than
# redoing them on every click.
@st.cache_data(ttl=60, show_spinner=False)
@with_retry_on_drop
def _spend() -> dict:
    current = bg.month_start(bg.today_london())
    return bg.spend_by_month(bg.add_months(current, -15), bg.month_end(current))


@st.cache_data(ttl=60, show_spinner=False)
@with_retry_on_drop
def _fixed(today: date) -> tuple[list[dict], dict]:
    return bg.subscription_payments(today)


@st.cache_data(ttl=60, show_spinner=False)
@with_retry_on_drop
def _standing(month: date) -> bg.MonthBudgets:
    return bg.month_budgets(month=month, spend=_spend(), fixed=_fixed(bg.today_london()))


@st.cache_data(ttl=60, show_spinner=False)
@with_retry_on_drop
def _history() -> list[dict]:
    return bg.history(6, spend=_spend())


@st.cache_data(ttl=60, show_spinner=False)
@with_retry_on_drop
def _payday_forecast(today: date) -> outgoings.Forecast:
    income, spend = outgoings.read_money(today - timedelta(days=366))
    return outgoings.before_payday(income, spend, today)


def _before_payday(today: date) -> None:
    """What is expected to go out before the next payday, beside the pace line. Spend only. The dates are
    estimates: payday is found from regular income, the subscriptions from their last payment."""
    f = _payday_forecast(today)
    if f.status == "no_payday":
        st.info("No regular payday found yet.")
        return
    if f.status == "not_enough":
        st.info(f"{outgoings.NOT_ENOUGH_HISTORY}. {f.cycles_used} of {outgoings.CYCLES_NEEDED} complete "
                "pay cycles at your current pay.")
        return
    subs, claims = _fixed(today)
    last_paid, usual_days = outgoings.schedule(claims)
    due = outgoings.upcoming_charges(subs, last_paid, today, until=f.next_payday, usual_days=usual_days)
    days = (f.next_payday - today).days
    _card_rows([
        ("Still to go before payday", _fmt(f.still_to_go), CARD,
         f"The usual spend in a pay cycle ({_fmt(f.cycle_spend)}, the median of your last {f.cycles_used}) "
         f"minus the {_fmt(f.spent_so_far)} spent since {f.last_payday:%d %b}. Spend only.", ""),
        ("Next payday (estimate)", f"{f.next_payday:%d %b}", CARD,
         f"{days} day{'s' if days != 1 else ''} away, from the usual day your pay arrives.", ""),
        ("Subscriptions due", _fmt(due.total), CARD,
         "Active subscriptions expected before payday: last payment plus one period. Part of the amount "
         "still to go, not on top of it.", ""),
    ], per_row=3)
    st.caption(f"Last pay {_fmt(f.last_pay)} on {f.last_payday:%d %b}.")
    if due.charges:
        st.dataframe([{"Expected": f"~{c.date:%a %d %b} (estimate)", "Subscription": c.name,
                       "Amount": _fmt(c.amount)} for c in due.charges], hide_index=True, width="stretch")
    else:
        st.caption("No subscriptions expected before payday.")


# The kinds of alert as the Telegram messages name them.
ALERT_LABEL = {"early": "Halfway", "near": "Nearly used", "over": "Over budget", "pace": "Off pace"}


def _fill_boxes(rows: list[dict]) -> None:
    """Put each category's stored amount in its box, and remember it: only a box that differs from what it was
    filled from is the user's edit. A box they haven't edited follows a budget changed elsewhere, e.g. on
    Telegram; one they have keeps their amount. Written only when the stored amount has changed: writing a box
    replaces what is in the browser, typed but not saved yet."""
    for r in rows:
        key, start, stored = f"budget_{r['parent_id']}", f"budget_from_{r['parent_id']}", float(r["budget"] or 0)
        if key not in st.session_state or (st.session_state.get(start) != stored and not _edited(r["parent_id"])):
            st.session_state[key] = st.session_state[start] = stored


def _edited(parent_id: int) -> bool:
    value, start = (st.session_state.get(f"{k}_{parent_id}") or 0 for k in ("budget", "budget_from"))
    return round(value, 2) != round(start, 2)


def _edit_budgets(mb: bg.MonthBudgets) -> None:
    rows = [{"parent_id": s.parent_id, "category": s.category, "spent": s.spent, "budget": s.budget,
             "suggested": None} for s in mb.statuses]
    rows += [{"parent_id": u["parent_id"], "category": u["category"], "spent": u["spent"], "budget": None,
              "suggested": u["suggested"]} for u in mb.unbudgeted]
    rows.sort(key=lambda r: r["category"])
    if not rows:
        st.info("There are no spending categories to budget yet.")
        return

    missing = [r for r in rows if not r["budget"] and r["suggested"]]
    if missing and st.button(f"Fill in suggestions for {len(missing)} categor{'y' if len(missing) == 1 else 'ies'} "
                             "without a budget", key="budget_fill_suggestions"):
        for r in missing:
            st.session_state[f"budget_{r['parent_id']}"] = float(r["suggested"])
        st.rerun()

    _fill_boxes(rows)
    with st.form("budget_form"):
        st.caption("A monthly amount per category; 0 for none. It counts from this month on: past months keep the "
                   "budgets they had. Suggestions are the average of your last three full months, rounded up to £10.")
        for r in rows:
            name, spent, box = st.columns([3, 2, 2])
            name.markdown(f"**{r['category']}**")
            spent.caption(f"{_fmt(r['spent'])} spent in {mb.month:%B}"
                          + (f" · suggested {_fmt(r['suggested'])}" if r["suggested"] and not r["budget"] else ""))
            box.number_input(f"Budget for {r['category']}", key=f"budget_{r['parent_id']}", min_value=0.0,
                             max_value=float(bg.MAX_BUDGET), step=10.0, format="%.0f", label_visibility="collapsed")
        if st.form_submit_button("Save budgets", type="primary"):
            changed, problems = 0, []
            for r in rows:
                if not _edited(r["parent_id"]):
                    continue
                value = float(st.session_state[f"budget_{r['parent_id']}"] or 0)
                had = bg.current_budget(r["parent_id"])     # read now: the page's figures can be a minute old
                try:
                    if value <= 0 and had:
                        bg.clear_budget(r["parent_id"])
                        changed += 1
                    elif value > 0 and (not had or round(value, 2) != round(had, 2)):
                        bg.set_budget(r["parent_id"], value)
                        changed += 1
                    st.session_state[f"budget_from_{r['parent_id']}"] = value
                except bg.BudgetError as e:
                    problems.append(f"{r['category']}: {e}")
            st.cache_data.clear()   # even with a problem: the others were saved, and old figures would refill them
            for p in problems:
                st.error(p)
            if not problems:
                st.session_state["budget_saved"] = changed
                st.rerun()
    if "budget_saved" in st.session_state:
        n = st.session_state.pop("budget_saved")
        st.success(f"Saved {n} change{'s' if n != 1 else ''}." if n else "Nothing had changed.")


def _alert_history() -> None:
    """Every budget alert sent, by month, newest first. Nothing is left out."""
    rows = bg.alert_history()
    if not rows:
        st.info("No budget alerts have been sent yet.")
        return
    by_month: dict[date, list[dict]] = {}
    for r in rows:
        by_month.setdefault(r["month"], []).append(r)
    for i, (month, alerts) in enumerate(by_month.items()):
        n = len(alerts)
        with st.expander(f"{month:%B %Y}: {n} alert{'s' if n != 1 else ''}", expanded=i == 0):
            st.dataframe(
                [{"Category": a["category"], "Alert": ALERT_LABEL.get(a["kind"], a["kind"]),
                  "Sent": f"{a['sent_at']:%d %b %Y, %H:%M}"} for a in alerts],
                hide_index=True, width="stretch")


st.header("Budget")
st.caption("A monthly spending budget per category. Spent counts as the Overview counts spend, so pot moves, "
           "transfers and refunds never use one up. Unclassified spending is counted too, as on the Overview.")

today = bg.today_london()
months = [bg.add_months(bg.month_start(today), -i) for i in range(12)]
month = st.selectbox("Month", months, format_func=lambda d: d.strftime("%B %Y"), key="budget_month")
mb = _standing(month)
mb_now = mb if mb.current else _standing(bg.month_start(today))

if mb.statuses:
    left = mb.budgeted - mb.spent
    cards = [("Budgeted", _fmt(mb.budgeted), CARD, "The monthly budgets added up.", ""),
             ("Spent", _fmt(mb.spent), CARD, f"Spent in budgeted categories in {mb.month:%B}.", ""),
             ("Left" if left >= 0 else "Over", _fmt(abs(left)),
              row_colors["Income"] if left >= 0 else row_colors["Spend"], "Budgeted minus spent.", "")]
    if mb.current:
        cards.append(("Heading for", _fmt(mb.projected), CARD,
                      f"Where {mb.month:%B} ends: fixed costs paid and due, plus other spending carrying on at its "
                      f"rate so far (day {mb.day} of {mb.days}).", ""))
        if mb.due:
            cards.append(("Still due", _fmt(mb.due), CARD,
                          "Subscriptions still expected in budgeted categories this month. Free to spend after them: "
                          f"{_fmt(mb.free)}.", ""))
    else:
        over = [s for s in mb.statuses if s.state == "over"]
        cards.append(("Over budget", f"{len(over)} of {len(mb.statuses)}",
                      row_colors["Spend"] if over else CARD, "Categories that went over.", ""))
    _card_rows(cards)
    fill_chart(mb)
    with st.expander("Each category"):
        st.dataframe(
            [{"Category": s.category, "Budget": _fmt(s.budget), "Spent": _fmt(s.spent), "Left": _fmt(s.left),
              **({"Still due": _fmt(s.due), "Free": _fmt(s.free)} if mb.due else {}),
              "Used": f"{s.used:.0%}", "Status": STATE_LABEL[s.state], "": s.note} for s in mb.statuses],
            hide_index=True, width="stretch")
st.caption(f"All spend in {mb.month:%B}: {_fmt(mb.all_spend)}, the same as the Overview's Spend for this whole month "
           f"when its sidebar filters are not narrowing it, of which unclassified {_fmt(mb.unclassified)}. "
           f"{_fmt(mb.outside_budgets)} of it is outside the budgeted categories "
           "(categories without a budget, unclassified payments, or spend filed under a non-spending category).")
if not mb.statuses and mb_now.statuses:
    st.info(f"You had no budgets in {mb.month:%B %Y}.")
elif not mb.statuses:
    st.info("No budgets yet. Set some below: the suggestions are a good start. You can also ask on the Ask page or "
            "with /ask on Telegram, and confirm what the agent proposes.")

st.subheader("Before payday")
_before_payday(today)

st.subheader("Telegram messages and alerts")
st.caption("The budget message and the alerts are set in Settings. The budgets themselves are set here.")
settings_link("Budgets")

st.subheader("Set budgets")
_edit_budgets(mb_now)   # always this month's, whichever month is being looked at

st.subheader("The last six months")
st.caption("Spending in the categories that had a budget, against what the budgets were in each month. A month "
           "without any shows today's budgeted categories, with no line, or nothing if there are none today either. "
           "A bar marked \"(so far)\" is the current month, which is not finished, so it is partial.")
history_chart(_history())
st.subheader("Alerts sent")
st.caption("Every budget alert sent, by month. A stronger alert also records the weaker ones it covers, "
           "sent at the same time, so one message can account for several rows.")
_alert_history()

