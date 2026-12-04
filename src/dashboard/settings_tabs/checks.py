"""Checks: the monthly checks' agents (the rules and taxonomy checks) -- whether they run, and which model they use."""
import app_settings
import streamlit as st
import checks_settings as CS
from settings_tabs.shared import read_setting


def render(ctx: dict) -> dict:
    """Draw this tab. Returns what other tabs need from it."""
    st.subheader("Checks")
    st.caption("The monthly checks look over your rules and categories. The rules and taxonomy checks also have an "
               "agent that reads the data further, with read-only tools. It runs once a month, from the worker.")
    on = st.toggle("Agents on", value=bool(read_setting(CS.AGENTS_ON)), key="checks_agents_on")
    models = list(CS.MODELS)
    model = st.selectbox("Model", models, index=models.index(read_setting(CS.MODEL)),
                         format_func=CS.MODELS.get, key="checks_model")
    st.caption("Haiku is enough for this: the agents read a few rows and answer briefly. A stronger model costs several "
               "times as much, once a month.")
    overview_on = st.toggle("Show the run and checks warning on the Overview",
                            value=bool(read_setting(CS.OVERVIEW_LINE_ON)), key="checks_overview_line_on")
    if st.button("Save Checks settings", key="checks_settings_save"):
        try:
            app_settings.save(CS.AGENTS_ON, bool(on))
            app_settings.save(CS.MODEL, model)
            app_settings.save(CS.OVERVIEW_LINE_ON, bool(overview_on))
        except ValueError as e:
            st.error(str(e))
        else:
            st.success("Saved. The next monthly run uses these settings.")
        st.cache_data.clear()
    return {}
