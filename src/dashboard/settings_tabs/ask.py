"""Ask: the limits on questions to the finance agent."""
import app_settings
import streamlit as st
import finance_agent as fa
import app_settings
import ask_settings as ASK
from settings_tabs.shared import read_setting


def render(ctx: dict) -> dict:
    """Draw this tab. Returns what other tabs need from it."""
    st.subheader("Ask")
    st.caption("The agent that answers questions about your money, on the Ask page and on Telegram with /ask.")
    a_page = st.toggle("Ask page on", value=bool(read_setting(ASK.PAGE_ON)), key="ask_page_on")
    a_tg = st.toggle("Ask on Telegram (/ask)", value=bool(read_setting(ASK.TELEGRAM_ON)), key="ask_tg_on")
    a_models = list(ASK.MODELS)
    a_model = st.selectbox("Model", a_models, index=a_models.index(read_setting(ASK.MODEL)),
                           format_func=ASK.MODELS.get, key="ask_model")
    st.caption("A stronger model costs more per question. The daily limit below still applies to either.")
    a_efforts = list(ASK.EFFORTS)
    a_effort = st.radio("How hard it thinks", a_efforts, index=a_efforts.index(read_setting(ASK.EFFORT)),
                        format_func=ASK.EFFORTS.get, horizontal=True, key="ask_effort")
    a_chat = st.number_input("Minutes after a question before a Telegram chat starts afresh",
                             min_value=int(ASK.CHAT_MINUTES.low), max_value=int(ASK.CHAT_MINUTES.high),
                             value=int(read_setting(ASK.CHAT_MINUTES)), step=5, key="ask_chat_minutes")
    a_prop = st.number_input("Minutes a budget suggestion on Telegram stays open",
                             min_value=int(ASK.PROPOSAL_MINUTES.low), max_value=int(ASK.PROPOSAL_MINUTES.high),
                             value=int(read_setting(ASK.PROPOSAL_MINUTES)), step=5, key="ask_proposal_minutes")
    if st.button("Save Ask settings", key="ask_settings_save"):
        try:
            app_settings.save(ASK.PAGE_ON, bool(a_page))
            app_settings.save(ASK.TELEGRAM_ON, bool(a_tg))
            app_settings.save(ASK.MODEL, a_model)
            app_settings.save(ASK.EFFORT, a_effort)
            app_settings.save(ASK.CHAT_MINUTES, int(a_chat))
            app_settings.save(ASK.PROPOSAL_MINUTES, int(a_prop))
        except ValueError as e:
            st.error(str(e))
        else:
            st.success("Saved. A new Telegram chat or question uses the new model; a chat already open keeps its model until it starts afresh.")
        st.cache_data.clear()
    st.divider()

    # ── Ask: the agent's daily limit ───────────────────────────────────────────
    _limit = fa.daily_limit()
    _spent = fa.spent_today()
    with st.expander(f"🤖 Ask — daily limit ${_limit:.2f} (${_spent:.4f} used today)"):
        st.caption(
            "Most the Ask page may spend on Claude in one day (London time), in US dollars as Anthropic "
            "bills. Once today's questions reach it, new ones are refused until midnight. A typical "
            "question costs well under $0.01. Changes apply straight away, even to a chat that's open."
        )
        new_limit = st.number_input("Daily limit (USD)", min_value=0.0, max_value=20.0, step=0.10,
                                    value=float(_limit), format="%.2f", key="ask_daily_limit")
        if st.button("Save limit", key="ask_daily_limit_save"):
            app_settings.save(ASK.DAILY_LIMIT, round(float(new_limit), 2))
            st.cache_data.clear()
            st.success(f"Daily limit set to ${new_limit:.2f}.")
            st.rerun()
    return {}
