"""Classification: how Claude places each payment."""
import app_settings
import streamlit as st
import app_settings
import classifier_settings as CLS
from settings_tabs.shared import read_setting


def render(ctx: dict) -> dict:
    """Draw this tab. Returns what other tabs need from it."""
    st.subheader("Classification")
    st.caption(
        "The model that places each payment in a category (passes 1 to 3). The match against existing "
        "categories and the placement judge always use Haiku. Check a different model against your own "
        "history before you rely on it: model_eval.py compares them."
    )
    c_models = list(CLS.MODELS)
    c_saved = read_setting(CLS.MODEL)
    c_model = st.selectbox("Model for placing payments", c_models, index=c_models.index(c_saved),
                           format_func=CLS.MODELS.get, key="classifier_model")
    if st.button("Save classification settings", key="classifier_save"):
        try:
            app_settings.save(CLS.MODEL, c_model)
        except ValueError as e:
            st.error(str(e))
        else:
            st.success("Saved. The next classification run uses it.")
        st.cache_data.clear()
    return {}
