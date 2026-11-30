"""The danger zone: wiping the taxonomy."""
import streamlit as st
from taxonomy_edit import delete_parent, delete_subcategory, edit_subcategory, move_all_transactions, rename_parent, set_parent_role, set_subcategory_role, wipe_parent_labels, wipe_taxonomy


def render(ctx: dict) -> dict:
    """Draw this tab. Returns what other tabs need from it."""
    tax_parents = ctx['tax_parents']
    total_classified = ctx['total_classified']
    total_subs_all = ctx['total_subs_all']
    total_txns = ctx['total_txns']
    with st.expander("⚠️ Danger zone: the actions below can't be undone"):
        st.error("**Danger zone.** What's below can't be undone. Read each warning before you confirm.")
        st.markdown("**Wipe entire taxonomy**")

        st.warning(
            f"This removes all **{len(tax_parents)} parent categories** and "
            f"**{total_subs_all} subcategories**, and clears the LLM category/subcategory "
            f"labels from **{total_classified} of {total_txns}** transactions.\n\n"
            f"Your raw transactions and context sentences are **never touched** — only the "
            f"category structure and label assignments are removed (both stay in the "
            f"history). The default taxonomy is seeded the next time the pipeline or dashboard "
            f"starts, and transactions will need to be re-classified from scratch.\n\n"
            f"Take a copy first with **Back up now** above if you might want this back."
        )

        wipe_ack = st.checkbox("I understand this cannot be undone", key="wipe_taxonomy_ack")
        wipe_text = st.text_input(
            'Type "WIPE TAXONOMY" (exact, case-sensitive) to confirm',
            key="wipe_taxonomy_text",
            disabled=not wipe_ack,
        )
        wipe_ready = wipe_ack and wipe_text.strip() == "WIPE TAXONOMY"

        def _clear_wipe_confirmation():
            # A click callback runs before the widgets are drawn again, so the fields can be reset here.
            st.session_state.wipe_taxonomy_ack = False
            st.session_state.wipe_taxonomy_text = ""

        if st.button("Permanently wipe entire taxonomy", type="primary", disabled=not wipe_ready,
                     on_click=_clear_wipe_confirmation):
            wipe_taxonomy()
            st.cache_data.clear()
            st.success("Taxonomy wiped. Re-run the pipeline to re-seed the default taxonomy and re-classify.")
            st.rerun()
    return {}
