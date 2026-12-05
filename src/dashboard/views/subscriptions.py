"""Subscriptions: what you pay for regularly, and suggestions from recurring payments."""
import html
import re

import pandas as pd
import streamlit as st
from dashboard_helpers import FREQ_MONTHLY, detect_subscriptions, latest_payment, merchant_display_name, should_deactivate_subscription
from subscriptions import delete_subscription, get_subscriptions, toggle_subscription, update_subscription, upsert_subscription
import alert_settings as AS
import budgets as bg
import outgoings
import app_settings
from subscription_alerts import price_changed
from ui import _fmt, _card_rows, row_colors, settings_link
from page_context import shared

df, = shared('df')


subs = get_subscriptions()
confirmed_names = {s["name"] for s in subs}

# Auto-inactive subscriptions with no matching transaction in last 2 months.
# Guard with session_state so this only fires once per browser session —
# running it on every rerun would immediately re-disable anything the user
# just manually enabled, and could cascade-disable on each button click.
if "subs_auto_deactivated" not in st.session_state:
    two_months_ago = (pd.Timestamp.now() - pd.DateOffset(months=2))
    switched_off = []
    for s in subs:
        if not s["active"]:
            continue
        if should_deactivate_subscription(s, df, two_months_ago):
            toggle_subscription(s["id"])
            switched_off.append(s["name"])
    st.session_state.subs_auto_deactivated = True
    st.session_state.subs_switched_off = (switched_off, two_months_ago.date())
    subs = get_subscriptions()
    confirmed_names = {s["name"] for s in subs}

# Say which subscriptions were switched off, and why, so the drop in the totals
# is not a surprise. Kept in session_state so it stays up for the whole session.
switched_off, switched_off_since = st.session_state.get("subs_switched_off", ([], None))
if switched_off:
    st.info(
        f"Switched off {len(switched_off)} subscription(s) because no matching payment "
        f"has been seen since {switched_off_since:%d %b %Y}: {', '.join(switched_off)}. "
        "They are left out of the totals below. Enable one to count it again. "
        "If a payment is there but under another name, set its Merchant Name to match."
    )

# ── Next 30 days ───────────────────────────────────────────────────────────
# Each active subscription's next charge: its last payment plus one period (outgoings.py). The dates are inferred, never
# read off a schedule, so every one is marked as an estimate. Annual ones show only if they fall inside.
st.subheader("Next 30 days")
_today = bg.today_london()
_claims = outgoings.read_subscription_payments(subs, _today)
_last_paid, _usual_days = outgoings.schedule(_claims)
_upcoming = outgoings.upcoming_charges(subs, _last_paid, _today, days=30, usual_days=_usual_days)
if _upcoming.charges:
    st.metric("Expected in the next 30 days", _fmt(_upcoming.total))
    st.dataframe(
        [{"Expected": f"~{c.date:%a %d %b} ({'not in yet, ' if c.date < _today else ''}estimate)", "Subscription": c.name, "Amount": _fmt(c.amount)}
         for c in _upcoming.charges],
        hide_index=True, width="stretch")
    st.caption("Dates are estimates: a week or fortnight after the last payment, the usual day of the next month, "
               "or a year on. A payment counts when it matches the subscription and its amount is close to the stored one.")
else:
    st.info("Nothing expected in the next 30 days.")
if _upcoming.undated:
    st.caption("No payment of about that amount found, so no date can be worked out for: "
               + ", ".join(_upcoming.undated) + ".")
if _upcoming.lapsed:
    st.caption("Nothing expected, as the last two payments never arrived: " + ", ".join(_upcoming.lapsed) + ".")

st.divider()

# ── KPI cards ──────────────────────────────────────────────────────────────
active_subs = [s for s in subs if s["active"]]
monthly_cost = sum(float(s["amount"]) * FREQ_MONTHLY[s["frequency"]] for s in active_subs)
annual_cost = monthly_cost * 12

kpi_color = "rgba(127, 140, 141, 0.16)"
_card_rows([
    ("Active Subscriptions", str(len(active_subs)), kpi_color,
     f"Subscriptions not marked Inactive ({len(subs) - len(active_subs)} inactive).", ""),
    ("Est. Monthly Cost", _fmt(monthly_cost), row_colors["Spend"],
     "Sum of every active subscription's amount, normalized to a monthly rate. Inactive subscriptions are excluded.", ""),
    ("Est. Annual Cost", _fmt(annual_cost), row_colors["Spend"],
     "Est. Monthly Cost x 12.", ""),
], per_row=3)

st.divider()

# ── How a subscription finds its payments ──────────────────────────────────
def _known_text(field: str | None) -> list[str]:
    """What there is to pick from: the field's values, or for "any", every merchant and payee, and the
    description of payments that have neither."""
    if field:
        values = df[field]
    else:
        nameless = merchant_display_name(df).isna()
        values = pd.concat([df["merchant_name"], df["counterparty_name"], df.loc[nameless, "description"]])
    return sorted({v for v in values.dropna() if v}, key=str.lower)


def _matching_inputs(key: str, current: dict) -> tuple[str | None, str | None, str | None]:
    """Where to look, how, and for what. Returns (text, field, kind) as the store keeps them."""
    c1, c2, c3 = st.columns([2, 1.3, 3])
    fields, kinds = list(outgoings.MATCH_FIELDS), list(outgoings.MATCH_TYPES)
    field = c1.selectbox("Match on", fields, index=fields.index(current.get("match_field")),
                         format_func=outgoings.MATCH_FIELDS.get, key=f"{key}_field")
    kind = c2.selectbox("Match type", kinds, index=kinds.index(current.get("match_type")),
                        format_func=outgoings.MATCH_TYPES.get, key=f"{key}_type")
    options = _known_text(field)
    saved = current.get("merchant_name")
    if saved and saved not in options:
        options = [saved] + options
    text = c3.selectbox("Text to match (pick one, or type your own)", options,
                        index=options.index(saved) if saved else None, accept_new_options=True,
                        placeholder="Left empty: the display name", key=f"{key}_text")
    return (text or "").strip() or None, field, kind


def _match_preview(candidate: dict) -> bool:
    """The payments this would find, newest first, as the Rules page shows a rule's. False if it can't be saved."""
    if candidate["match_type"] == "regex":
        try:
            re.compile(candidate["merchant_name"] or candidate["name"])
        except re.error as e:
            st.error(f"That isn't a valid regex: {e}")
            return False
    if not (candidate["merchant_name"] or candidate["name"]):
        return True
    out = df[(df["amount"] < 0) & (df["skipped"] != True)]
    mine = [outgoings.payee_matches(candidate, m, c, d) for m, c, d in
            zip(out["merchant_name"], out["counterparty_name"], out["description"])]
    found = out[pd.Series(mine, index=out.index, dtype=bool)]
    if found.empty:
        st.caption("No payments match this yet.")
        return True
    fits = [outgoings.amount_fits(candidate["amount"], -a) for a in found["amount"]]
    st.caption(f"{len(found)} payment(s) match, {sum(fits)} of them close to {_fmt(candidate['amount'])}. "
               "Only those count. The latest:")
    st.dataframe([{"Date": f"{r.created_at:%d %b %Y}", "Merchant": r.merchant_name, "Payee": r.counterparty_name,
                   "Description": r.description, "Paid": _fmt(-r.amount), "Counts": "Yes" if fit else "No: amount"}
                  for r, fit in list(zip(found.itertuples(), fits))[:8]], hide_index=True, width="stretch")
    return True


FREQUENCIES = ["monthly", "weekly", "fortnightly", "annual"]
# Money out that could start a subscription, newest first (df's order).
_payments = df[(df["amount"] < 0) & (df["skipped"] != True)].set_index("id")


def _text_of(payment, column: str) -> str:
    value = payment[column]
    return value if isinstance(value, str) else ""


def _payment_label(txn_id: str) -> str:
    if not txn_id:
        return "Search your payments…"
    p = _payments.loc[txn_id]
    who = next((t for t in (_text_of(p, c) for c in ("merchant_name", "counterparty_name", "description")) if t), txn_id)
    return f"{p['created_at']:%d %b %Y} · {who} · {_fmt(-p['amount'])}"


def _fill_from_payment(key: str) -> None:
    """Start a subscription from a real payment, as a rule can: match exactly on its most telling field (a
    merchant beats a payee, which beats the description), at the amount paid. How often is left to choose."""
    txn_id = st.session_state[f"{key}_fill"]
    if not txn_id:
        return
    p = _payments.loc[txn_id]
    field = next((c for c in ("merchant_name", "counterparty_name", "description") if _text_of(p, c)), None)
    if field is None:
        return
    st.session_state[f"{key}_field"] = field
    st.session_state[f"{key}_type"] = None
    st.session_state[f"{key}_text"] = _text_of(p, field)
    st.session_state[f"{key}_amount"] = round(float(-p["amount"]), 2)
    if not st.session_state.get(f"{key}_name", "").strip():
        st.session_state[f"{key}_name"] = _text_of(p, field)


# ── Add manually ───────────────────────────────────────────────────────────
st.subheader("Add Subscription")
# Cleared after an add: a new number gives the widgets new keys.
_new = f"new_sub_{st.session_state.get('new_sub_round', 0)}"
with st.container(border=True):
    st.selectbox("Start from a payment (optional)", [""] + _payments.index.tolist(), key=f"{_new}_fill",
                 format_func=_payment_label, on_change=_fill_from_payment, args=(_new,),
                 help="Fills in where to look, the text and the amount from that payment.")
    c1, c3, c4 = st.columns([2, 1, 1])
    sub_name = c1.text_input("Display Name", placeholder="e.g. Netflix", key=f"{_new}_name")
    sub_amount = c3.number_input("Amount (£)", min_value=0.01, step=0.01, format="%.2f", key=f"{_new}_amount")
    sub_freq = c4.selectbox("Frequency", FREQUENCIES, key=f"{_new}_freq")
    sub_text, sub_field, sub_kind = _matching_inputs(_new, {})
    usable = True
    if sub_text or sub_name.strip():
        usable = _match_preview({"name": sub_name.strip(), "merchant_name": sub_text, "match_field": sub_field,
                                 "match_type": sub_kind, "amount": sub_amount})
    if st.button("Add", type="primary", key=f"{_new}_add") and sub_name.strip() and usable:
        if sub_name.strip().lower() in {n.lower() for n in confirmed_names}:
            st.error(f'"{sub_name.strip()}" already exists — edit it below with ✏️ instead of adding a duplicate.')
        else:
            upsert_subscription(sub_name.strip(), sub_amount, sub_freq, sub_text, sub_field, sub_kind)
            st.session_state.new_sub_round = st.session_state.get("new_sub_round", 0) + 1
            st.cache_data.clear()
            st.rerun()

# ── Confirmed subscriptions ────────────────────────────────────────────────
if "edit_sub_id" not in st.session_state:
    st.session_state.edit_sub_id = None

_sub_widths = [3, 1.4, 1.2, 0.6, 1, 0.6]

def _sub_header(*labels):
    cols = st.columns(_sub_widths if len(labels) == 6 else [3, 1.4, 1.2, 2.2])
    for col, label in zip(cols, labels):
        col.caption(label)


def _latest_payment_line(sub: dict, latest, pounds: float, percent: float) -> str:
    """What the last payment to this subscription was, and a 'differs' badge when it is off the stored
    amount by the price alert's rule. Display only: the stored amount is never changed here."""
    if latest is None:
        return '<span style="opacity:0.55;font-size:0.8rem;">no payments found</span>'
    paid, when = latest
    text = f'<span style="opacity:0.55;font-size:0.8rem;">last paid {_fmt(paid)} on {when:%d %b %Y}</span>'
    if price_changed(float(sub["amount"]), paid, pounds, percent):
        text += ' <span style="color:#d64545;font-size:0.8rem;font-weight:600;">differs</span>'
    return text

def _budget_line(sub: dict) -> str:
    """Which budget this subscription's charges count in, or why none: the category is read off its payments."""
    category, why = bg.budget_place(_claims.get(sub["id"], []), _budgeted)
    if category is None:
        text = f"not in any budget: {why}"
    else:
        text = f"counts in <b>{html.escape(category)}</b>" + (f" ({why})" if why else "")
    return f'<span style="opacity:0.55;font-size:0.8rem;">{text}</span>'


if subs:
    _budgeted = bg.budgeted_categories()
    st.subheader("Your Subscriptions")
    if "sub_toggled" in st.session_state:
        st.success(st.session_state.pop("sub_toggled"))
    _sub_header("Name", "Amount", "Per month", "", "", "")
    # The price alert's rule, read from the same settings the alert reads.
    price_pounds = float(app_settings.get(AS.SUB_PRICE_POUNDS))
    price_percent = float(app_settings.get(AS.SUB_PRICE_PERCENT))
    # Active first, so what you're paying for is at the top.
    for s in sorted(subs, key=lambda s: (not s["active"], s["name"].lower())):
        mc = float(s["amount"]) * FREQ_MONTHLY[s["frequency"]]
        confirm_key = f"confirm_del_sub_{s['id']}"
        if confirm_key not in st.session_state:
            st.session_state[confirm_key] = False

        with st.container(border=True):
            col1, col2, col3, col4, col5, col6 = st.columns(_sub_widths, vertical_alignment="center")
            status = "" if s["active"] else ' <span style="opacity:0.55;font-size:0.8rem;">⏸ inactive</span>'
            col1.markdown(f"**{html.escape(s['name'])}**{status}", unsafe_allow_html=True)
            col1.markdown(_latest_payment_line(s, latest_payment(df, s), price_pounds, price_percent),
                          unsafe_allow_html=True)
            if s.get("match_field") or s.get("match_type"):
                col1.caption(f"Matches: {outgoings.MATCH_FIELDS[s.get('match_field')].lower()} "
                             f"{outgoings.MATCH_TYPES[s.get('match_type')]} \"{s['merchant_name'] or s['name']}\"")
            if s["active"]:
                col1.markdown(_budget_line(s), unsafe_allow_html=True)
            col2.markdown(f"{_fmt(float(s['amount']))} / {s['frequency']}")
            col3.markdown(f"~{_fmt(float(mc))}")
            if col4.button("✏️", key=f"edit_{s['id']}", help="Edit"):
                st.session_state.edit_sub_id = None if st.session_state.edit_sub_id == s["id"] else s["id"]
            label = "Disable" if s["active"] else "Enable"
            if col5.button(label, key=f"toggle_{s['id']}", use_container_width=True):
                toggle_subscription(s["id"])
                st.session_state.sub_toggled = (
                    f"{s['name']} is now {'off' if s['active'] else 'on'}. It has moved: active ones are listed first.")
                st.cache_data.clear()
                st.rerun()
            if col6.button("✕", key=f"del_{s['id']}", help="Delete"):
                st.session_state[confirm_key] = True

        if st.session_state.edit_sub_id == s["id"]:
            with st.container(border=True):
                key = f"edit_sub_{s['id']}"
                ec1, ec3, ec4 = st.columns([2, 1, 1])
                edit_name = ec1.text_input("Display Name", value=s["name"], key=f"{key}_name")
                edit_amount = ec3.number_input("Amount (£)", min_value=0.01, step=0.01, format="%.2f",
                                               value=float(s["amount"]), key=f"{key}_amount")
                edit_freq = ec4.selectbox("Frequency", FREQUENCIES, index=FREQUENCIES.index(s["frequency"]),
                                          key=f"{key}_freq")
                edit_text, edit_field, edit_kind = _matching_inputs(key, s)
                usable = _match_preview({"name": edit_name.strip(), "merchant_name": edit_text,
                                         "match_field": edit_field, "match_type": edit_kind, "amount": edit_amount})
                ec5, ec6 = st.columns(2)
                if ec5.button("Save", type="primary", key=f"{key}_save") and edit_name.strip() and usable:
                    update_subscription(s["id"], edit_name.strip(), edit_amount, edit_freq, edit_text,
                                        edit_field, edit_kind)
                    st.session_state.edit_sub_id = None
                    st.cache_data.clear()
                    st.rerun()
                if ec6.button("Cancel", key=f"{key}_cancel"):
                    st.session_state.edit_sub_id = None
                    st.rerun()

        if st.session_state[confirm_key]:
            wc1, wc2, wc3 = st.columns([3, 1, 1])
            wc1.warning(f"Delete **{s['name']}**? This cannot be undone.")
            if wc2.button("Confirm", key=f"confirm_yes_{s['id']}", type="primary"):
                delete_subscription(s["id"])
                st.session_state[confirm_key] = False
                st.cache_data.clear()
                st.rerun()
            if wc3.button("Cancel", key=f"confirm_no_{s['id']}"):
                st.session_state[confirm_key] = False
                st.rerun()

st.divider()

# ── Detected candidates ────────────────────────────────────────────────────
st.subheader("Suggested Subscriptions")
st.caption("Detected from recurring transactions — click Add to confirm.")
settings_link("Alerts")
# A subscription you've named yourself ("WIFI Subscription") still covers
# its merchant ("EE LTD"), so that merchant isn't suggested again.
candidates = [c for c in detect_subscriptions(
    df, confirmed_names | {s["merchant_name"] for s in subs if s["merchant_name"]})
    if not any(outgoings.payee_matches(s, c["name"], None, None) for s in subs)]
if candidates:
    _sub_header("Merchant", "Typical amount", "Per month", "")
    for c in candidates:
        with st.container(border=True):
            col1, col2, col3, col4 = st.columns([3, 1.4, 1.2, 2.2], vertical_alignment="center")
            col1.markdown(f"**{html.escape(c['name'])}** "
                          f'<span style="opacity:0.55;font-size:0.8rem;">{c["occurrences"]} payments</span>',
                          unsafe_allow_html=True)
            col2.markdown(f"{_fmt(float(c['amount']))} / {c['frequency']}")
            col3.markdown(f"~{_fmt(float(c['monthly_cost']))}")
            add_clicked = col4.button("+ Add", key=f"add_{c['name']}")
        if add_clicked:
            upsert_subscription(c["name"], c["amount"], c["frequency"], c["name"])
            st.cache_data.clear()
            st.rerun()
else:
    st.info("No recurring patterns detected yet — more transaction history will improve detection.")
