"""Alerts: which messages arrive, and when."""
import app_settings
import streamlit as st
import alert_settings as AS
import app_settings
from settings_tabs.shared import read_setting


def render(ctx: dict) -> dict:
    """Draw this tab. Returns what other tabs need from it."""
    st.caption("The Telegram messages from the hourly checks. Each can be switched off, and tuned here.")

    st.subheader("Unusual payments")
    st.caption(
        "A payment far above what its merchant usually costs. Amounts are compared on a log scale against that "
        "merchant's past payments, so a £3 coffee and a £300 shop are judged by the same measure."
    )
    u_on = st.toggle("Send unusual-payment alerts", value=bool(read_setting(AS.UNUSUAL_ON)), key="unusual_on")
    levels = list(AS.LEVELS)
    saved_level = read_setting(AS.UNUSUAL_LEVEL)
    u_level = st.radio(
        "How far a payment has to stand out", levels, index=levels.index(saved_level),
        format_func=AS.LEVEL_LABELS.get, horizontal=True, key="unusual_level", disabled=not u_on,
    )
    u_history = st.number_input(
        "Earlier payments to a merchant needed before comparing", min_value=int(AS.UNUSUAL_MIN_HISTORY.low),
        max_value=int(AS.UNUSUAL_MIN_HISTORY.high), value=int(read_setting(AS.UNUSUAL_MIN_HISTORY)), step=1,
        key="unusual_history", disabled=not u_on,
    )
    u_gap = st.number_input(
        "And at least this far above the usual (£)", min_value=float(AS.UNUSUAL_MIN_GAP.low),
        max_value=float(AS.UNUSUAL_MIN_GAP.high), value=float(read_setting(AS.UNUSUAL_MIN_GAP)), step=1.0,
        format="%.2f", key="unusual_gap", disabled=not u_on,
    )

    st.subheader("Subscriptions")
    st.caption("Checked against the subscriptions on this page, using the payments that come in.")
    p_on = st.toggle("Tell me when a subscription's price changes", value=bool(read_setting(AS.SUB_PRICE_ON)),
                     key="sub_price_on")
    p_pounds = st.number_input(
        "A price change counts from (£)", min_value=float(AS.SUB_PRICE_POUNDS.low),
        max_value=float(AS.SUB_PRICE_POUNDS.high), value=float(read_setting(AS.SUB_PRICE_POUNDS)), step=0.10,
        format="%.2f", key="sub_price_pounds",
    )
    p_percent = st.number_input(
        "…and from (% of the amount)", min_value=float(AS.SUB_PRICE_PERCENT.low),
        max_value=float(AS.SUB_PRICE_PERCENT.high), value=float(read_setting(AS.SUB_PRICE_PERCENT)), step=1.0,
        format="%.1f", key="sub_price_percent",
    )
    r_on = st.toggle("Ask me to update a price that has repeated", value=bool(read_setting(AS.SUB_REPRICE_ON)),
                     key="sub_reprice_on",
                     help="A Telegram question with Update and Keep buttons. Nothing changes without a tap. It uses "
                          "the two price-change amounts above.")
    r_count = st.number_input(
        "Payments in a row at the new price before asking", min_value=int(AS.SUB_REPRICE_COUNT.low),
        max_value=int(AS.SUB_REPRICE_COUNT.high), value=int(read_setting(AS.SUB_REPRICE_COUNT)), step=1,
        key="sub_reprice_count", disabled=not r_on,
    )
    m_on = st.toggle("Tell me when a payment is missed", value=bool(read_setting(AS.SUB_MISSED_ON)), key="sub_missed_on")
    m_grace = st.number_input(
        "Days late before a missed-payment alert", min_value=int(AS.SUB_MISSED_GRACE.low),
        max_value=int(AS.SUB_MISSED_GRACE.high), value=int(read_setting(AS.SUB_MISSED_GRACE)), step=1,
        key="sub_grace", disabled=not m_on,
    )

    if st.button("Save alert settings", key="alerts_save"):
        try:
            app_settings.save(AS.UNUSUAL_ON, bool(u_on))
            app_settings.save(AS.UNUSUAL_LEVEL, u_level)
            app_settings.save(AS.UNUSUAL_MIN_HISTORY, int(u_history))
            app_settings.save(AS.UNUSUAL_MIN_GAP, float(u_gap))
            app_settings.save(AS.SUB_PRICE_ON, bool(p_on))
            app_settings.save(AS.SUB_PRICE_POUNDS, float(p_pounds))
            app_settings.save(AS.SUB_PRICE_PERCENT, float(p_percent))
            app_settings.save(AS.SUB_REPRICE_ON, bool(r_on))
            app_settings.save(AS.SUB_REPRICE_COUNT, int(r_count))
            app_settings.save(AS.SUB_MISSED_ON, bool(m_on))
            app_settings.save(AS.SUB_MISSED_GRACE, int(m_grace))
        except ValueError as e:
            st.error(str(e))
        else:
            st.success("Saved. Changes apply from the next hourly run.")
        st.cache_data.clear()
    return {}
