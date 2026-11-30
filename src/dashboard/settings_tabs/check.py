"""Setup check: whether each part of the app is working."""
import streamlit as st
from database_functions import get_con


def render(ctx: dict) -> dict:
    """Draw this tab. Returns what other tabs need from it."""
    import setup_check as sc
    st.caption("Whether each part of the app is working. The checks run when you press the button: two of them "
               "ask Telegram and Anthropic, so they don't run on every page load.")
    if st.button("Run the checks", key="setup_run_checks", type="primary"):
        st.session_state["setup_check_results"] = sc.run_all(get_con())
    for check in st.session_state.get("setup_check_results", []):
        text = f"**{check.name}:** {check.detail}"
        if check.result == sc.OK:
            st.success(text)
        elif check.result == sc.WARNING:
            st.warning(text)
        else:
            st.error(text)
    return {}
