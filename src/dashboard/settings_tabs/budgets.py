"""Budgets: the monthly limits and the messages about them."""
import streamlit as st
import budgets as bg
from settings_tabs.shared import _budget_telegram_settings


def render(ctx: dict) -> dict:
    """Draw this tab. Returns what other tabs need from it."""
    st.caption("When you get budget messages and alerts on Telegram. The budgets themselves are set on the Budget page.")
    st.subheader("Telegram messages and alerts")
    _budget_telegram_settings(bg.month_budgets())
    return {}
