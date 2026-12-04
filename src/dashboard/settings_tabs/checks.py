"""Checks: the monthly checks' agents (the rules and taxonomy checks) -- whether they run, and which model they use."""
import app_settings
import psycopg
import streamlit as st
import checks_settings as CS
from ui import _query

_ICON = {"ok": "✅", "warn": "⚠️", "fail": "❌"}


def _latest_reports():
    """The latest report of each monthly check, and the runs with a failed step in the last 7 days. Read only."""
    try:
        reports = _query("SELECT DISTINCT ON (check_name) check_name, run_at, status, findings FROM check_reports "
                         "ORDER BY check_name, run_at DESC")
        runs = _query("SELECT COUNT(*) AS n FROM runs WHERE status = 'problems' "
                      "AND started_at >= now() - INTERVAL '7 days'")
    except psycopg.errors.UndefinedTable:  # an older database without these tables yet
        return [], 0
    return reports, runs[0]["n"]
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
    st.divider()
    st.subheader("Latest checks")
    reports, n_runs = _latest_reports()
    if n_runs:
        st.warning(f"{n_runs} run{'s' if n_runs != 1 else ''} in the last 7 days had a failed step. See Activity.")
    if not reports:
        st.caption("No monthly check has run yet.")
    for report in reports:
        findings = report["findings"] or []
        problems = [f for f in findings if f["severity"] != "ok"]
        st.markdown(f"**{_ICON.get(report['status'], '')} {report['check_name'].title()}** · "
                    f"checked {report['run_at']:%d %b %Y %H:%M}")
        if not problems:
            st.caption("Nothing to look at.")
        for f in problems:
            detail = f" — {f['detail']}" if f.get("detail") else ""
            st.write(f"{_ICON.get(f['severity'], '')} {f['title']}{detail}")
    overview_on = st.toggle("Show the run and checks warning on the Overview",
                            value=bool(read_setting(CS.OVERVIEW_LINE_ON)), key="checks_overview_line_on")
    if st.button("Save Checks settings", key="checks_settings_save"):
        try:
            app_settings.save(CS.AGENTS_ON, bool(on))
            app_settings.save(CS.MODEL, model)
        except ValueError as e:
            st.error(str(e))
        else:
            st.success("Saved. The next monthly run uses these settings.")
        st.cache_data.clear()
    return {}
