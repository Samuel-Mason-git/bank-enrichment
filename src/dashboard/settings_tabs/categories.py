"""Categories: the taxonomy, its roles and what's in each category."""
import pandas as pd
import streamlit as st
from subcategory_profiles import upsert_parent, upsert_subcategory
from period_totals import ROLES
from taxonomy_edit import delete_parent, delete_subcategory, edit_subcategory, move_all_transactions, rename_parent, set_parent_role, set_subcategory_role, wipe_parent_labels, wipe_taxonomy
from dashboard_helpers import (
    backup_coverage, backup_label, backup_reason, format_bytes, merchant_display_name,
)
from ui import _query, _card_rows


def render(ctx: dict) -> dict:
    """Draw this tab. Returns what other tabs need from it."""
    INHERIT = ctx['INHERIT']
    _all_subs = ctx['_all_subs']
    df = ctx['df']
    role_by_parent_id = ctx['role_by_parent_id']
    sub_role_info = ctx['sub_role_info']
    subs_by_parent_id = ctx['subs_by_parent_id']
    tax_parent_names = ctx['tax_parent_names']
    tax_parents = ctx['tax_parents']
    settings_stat_color = "rgba(127, 140, 141, 0.16)"
    # Skipped transactions are never classified, so they're counted apart:
    # "Unclassified" is what's still waiting, the same as Overview's count.
    _not_skipped = df[df["skipped"] != True] if not df.empty else df
    total_txns = len(_not_skipped)
    total_classified = int(_not_skipped["llm_category"].notna().sum()) if total_txns else 0
    total_subs_all = sum(p["sub_count"] for p in tax_parents)
    classified_pct = (total_classified / total_txns * 100) if total_txns else 0.0

    _card_rows([
        ("Parent Categories", str(len(tax_parents)), settings_stat_color,
         "Total parent categories in your taxonomy.", ""),
        ("Subcategories", str(total_subs_all), settings_stat_color,
         "Total subcategories across all parent categories.", ""),
        # One decimal: 793 of 794 is 99.9%, not a "100%" beside "1 unclassified".
        ("Classified", f"{classified_pct:.1f}%", settings_stat_color,
         f"{total_classified} of {total_txns} transactions (not counting skipped ones) have a category.", ""),
        ("Unclassified", str(total_txns - total_classified), settings_stat_color,
         "Transactions not skipped and with no category yet.", ""),
    ])


    # Only split into two columns when there's actually something to show on
    # the right -- otherwise the tree gets squeezed into 2/5 of the page width
    # for no reason while an idle "click something" message sits in the rest.
    has_active_panel = any([
        st.session_state.tax_edit_parent, st.session_state.tax_del_parent,
        st.session_state.tax_wipe_parent, st.session_state.tax_del_sub,
        st.session_state.tax_edit_sub, st.session_state.tax_view_sub,
    ])
    if has_active_panel:
        tax_left, tax_right = st.columns([2, 3])
    else:
        tax_left, tax_right = st.container(), st.container()

    # ── Left: tree of parents + subcategories ──────────────────────────────────
    with tax_left:
        st.subheader("Categories")

        with st.form("tax_add_parent"):
            c1, c2 = st.columns([3, 1])
            with c1:
                new_pname_input = st.text_input("new_parent", placeholder="New parent category", label_visibility="collapsed")
            with c2:
                add_p_btn = st.form_submit_button("+ Add", use_container_width=True)
            if add_p_btn and new_pname_input.strip():
                upsert_parent(new_pname_input.strip())
                st.cache_data.clear()
                st.rerun()

        st.divider()

        for parent in tax_parents:
            pid = parent["id"]
            pname = parent["name"]

            subs_for_parent = subs_by_parent_id.get(pid, [])

            active_sub_ids = [
                s["id"] for s in subs_for_parent
                if s["id"] in (st.session_state.tax_edit_sub, st.session_state.tax_view_sub, st.session_state.tax_del_sub)
            ]
            is_active_parent = pid in (st.session_state.tax_edit_parent, st.session_state.tax_del_parent, st.session_state.tax_wipe_parent)

            current_role = role_by_parent_id.get(pid, "spend")
            label = (f"**{pname}** · {parent['txn_count']} transactions · "
                     f"{parent['sub_count']} subcategories · counts as {current_role}")
            with st.expander(label, expanded=bool(active_sub_ids or is_active_parent)):

                new_role = st.selectbox(
                    "Role", ROLES, index=ROLES.index(current_role), key=f"role_{pid}",
                    help="What this category counts as for Income/Spend/Investment totals "
                         "on the Overview page and in the weekly/monthly Telegram summaries."
                )
                if new_role != current_role:
                    set_parent_role(pid, new_role)
                    st.cache_data.clear()
                    st.rerun()

                # Parent action buttons
                pb1, pb2, pb3 = st.columns(3)
                with pb1:
                    if st.button("✏️ Rename", key=f"ep_{pid}", use_container_width=True):
                        st.session_state.tax_edit_parent = pid
                        st.session_state.tax_del_parent = None
                        st.session_state.tax_wipe_parent = None
                        st.session_state.tax_edit_sub = None
                        st.session_state.tax_view_sub = None
                with pb2:
                    if st.button("🧹 Wipe labels", key=f"wp_{pid}", use_container_width=True):
                        st.session_state.tax_wipe_parent = pid
                        st.session_state.tax_edit_parent = None
                        st.session_state.tax_del_parent = None
                        st.session_state.tax_edit_sub = None
                        st.session_state.tax_view_sub = None
                with pb3:
                    if st.button("🗑️ Delete", key=f"dp_{pid}", use_container_width=True):
                        st.session_state.tax_del_parent = pid
                        st.session_state.tax_edit_parent = None
                        st.session_state.tax_wipe_parent = None
                        st.session_state.tax_edit_sub = None
                        st.session_state.tax_view_sub = None

                if subs_for_parent:
                    st.caption(f"Subcategories — role defaults to {current_role} unless overridden")
                    role_options = [INHERIT, *ROLES]
                    for sub in subs_for_parent:
                        sid = sub["id"]
                        is_sel = sid in (st.session_state.tax_edit_sub, st.session_state.tax_view_sub)
                        sc1, sc_role, sc2, sc3, sc4 = st.columns([3, 2, 1, 1, 1], vertical_alignment="center")
                        with sc1:
                            label_text = f"**{sub['name']}**" if is_sel else sub["name"]
                            st.markdown(f"{label_text} *({sub['txn_count']})*")
                        with sc_role:
                            current_override = (sub_role_info.get(sid) or {}).get("role_override") or INHERIT
                            new_override = st.selectbox(
                                "Role override", role_options, index=role_options.index(current_override),
                                key=f"role_sub_{sid}", label_visibility="collapsed"
                            )
                            if new_override != current_override:
                                set_subcategory_role(sid, None if new_override == INHERIT else new_override)
                                st.cache_data.clear()
                                st.rerun()
                        with sc2:
                            if st.button("✏️", key=f"es_{sid}", help="Edit name/parent"):
                                st.session_state.tax_edit_sub = sid
                                st.session_state.tax_view_sub = None
                                st.session_state.tax_edit_parent = None
                                st.session_state.tax_del_parent = None
                        with sc3:
                            if st.button("🔗", key=f"vs_{sid}", help="View transactions"):
                                st.session_state.tax_view_sub = sid
                                st.session_state.tax_edit_sub = None
                                st.session_state.tax_edit_parent = None
                                st.session_state.tax_del_parent = None
                        with sc4:
                            if st.button("🗑️", key=f"ds_{sid}", help="Delete subcategory"):
                                st.session_state.tax_del_sub = sid
                                st.session_state.tax_edit_sub = None
                                st.session_state.tax_view_sub = None
                                st.session_state.tax_edit_parent = None
                                st.session_state.tax_del_parent = None
                                st.session_state.tax_wipe_parent = None

                # Add subcategory form inside this parent
                with st.form(f"add_sub_{pid}"):
                    new_sub_input = st.text_input(
                        "new_sub", placeholder="New subcategory name",
                        label_visibility="collapsed", key=f"nsi_{pid}"
                    )
                    if st.form_submit_button("+ Add subcategory", use_container_width=True):
                        if new_sub_input.strip():
                            upsert_subcategory(new_sub_input.strip(), pid)
                            st.cache_data.clear()
                            st.rerun()

    # ── Right: action panel ────────────────────────────────────────────────────
    with tax_right:

        # Rename parent
        if st.session_state.tax_edit_parent:
            pid = st.session_state.tax_edit_parent
            parent_row = next((p for p in tax_parents if p["id"] == pid), None)
            if parent_row:
                st.subheader(f"Rename: {parent_row['name']}")
                with st.form("edit_parent_form"):
                    new_pname = st.text_input("New name", value=parent_row["name"])
                    c1, c2 = st.columns(2)
                    with c1:
                        save = st.form_submit_button("Save", type="primary")
                    with c2:
                        cancel = st.form_submit_button("Cancel")
                    if save and new_pname.strip():
                        stripped = new_pname.strip()
                        # upsert_parent() below is a get-or-create -- renaming to a name
                        # that already belongs to a DIFFERENT parent would silently merge
                        # the two categories together with no warning at all. Block it
                        # instead, same as duplicate-name adds are already blocked elsewhere.
                        name_collision = stripped != parent_row["name"] and stripped.lower() in {
                            p["name"].lower() for p in tax_parents if p["id"] != pid
                        }
                        if name_collision:
                            st.error(f'"{stripped}" already exists as a category — rename to a unique name, or delete one of them first.')
                        else:
                            if stripped != parent_row["name"]:
                                # Transactions point at the id, so they follow on their own.
                                rename_parent(pid, stripped)
                            st.session_state.tax_edit_parent = None
                            st.cache_data.clear()
                            st.rerun()
                    if cancel:
                        st.session_state.tax_edit_parent = None
                        st.rerun()

        # Delete parent confirmation
        elif st.session_state.tax_del_parent:
            pid = st.session_state.tax_del_parent
            parent_row = next((p for p in tax_parents if p["id"] == pid), None)
            if parent_row:
                st.subheader(f"Delete: {parent_row['name']}")
                st.warning(
                    f"This will permanently delete **{parent_row['name']}**, all its subcategories, "
                    f"and clear labels from **{parent_row['txn_count']} transaction(s)**."
                )
                c1, c2 = st.columns(2)
                with c1:
                    if st.button("Confirm delete", type="primary"):
                        delete_parent(pid)
                        st.session_state.tax_del_parent = None
                        st.cache_data.clear()
                        st.rerun()
                with c2:
                    if st.button("Cancel"):
                        st.session_state.tax_del_parent = None
                        st.rerun()

        # Wipe labels confirmation
        elif st.session_state.tax_wipe_parent:
            pid = st.session_state.tax_wipe_parent
            parent_row = next((p for p in tax_parents if p["id"] == pid), None)
            if parent_row:
                st.subheader(f"Wipe labels: {parent_row['name']}")
                st.warning(
                    f"This will clear the LLM labels from **{parent_row['txn_count']} transaction(s)** "
                    f"under **{parent_row['name']}**. The transactions and taxonomy structure are kept — "
                    f"only the category assignments are removed so they can be re-classified."
                )
                c1, c2 = st.columns(2)
                with c1:
                    if st.button("Confirm wipe", type="primary"):
                        wipe_parent_labels(pid)
                        st.session_state.tax_wipe_parent = None
                        st.cache_data.clear()
                        st.rerun()
                with c2:
                    if st.button("Cancel"):
                        st.session_state.tax_wipe_parent = None
                        st.rerun()

        # Delete subcategory confirmation
        elif st.session_state.tax_del_sub:
            sid = st.session_state.tax_del_sub
            sub_rows = [s for s in _all_subs if s["id"] == sid]
            if sub_rows:
                sub = {**sub_rows[0], "txn_count": sub_rows[0]["transaction_count"]}
                st.subheader(f"Delete: {sub['name']}")
                st.warning(
                    f"This will permanently delete **{sub['name']}** (under {sub['parent_name']}) "
                    f"and clear labels from **{sub['txn_count']} transaction(s)**."
                )
                c1, c2 = st.columns(2)
                with c1:
                    if st.button("Confirm delete", type="primary", key="confirm_del_sub"):
                        delete_subcategory(sid)
                        st.session_state.tax_del_sub = None
                        st.cache_data.clear()
                        st.rerun()
                with c2:
                    if st.button("Cancel", key="cancel_del_sub"):
                        st.session_state.tax_del_sub = None
                        st.rerun()

        # Edit subcategory
        elif st.session_state.tax_edit_sub:
            sid = st.session_state.tax_edit_sub
            sub_rows = _query("""
                SELECT s.id, s.name, s.parent_id, p.name AS parent_name
                FROM subcategories s
                JOIN parent_categories p ON p.id = s.parent_id
                WHERE s.id = %s
            """, [sid])
            if sub_rows:
                sub = sub_rows[0]
                st.subheader(f"Edit: {sub['name']}")
                with st.form("edit_sub_form"):
                    new_sname = st.text_input("Name", value=sub["name"])
                    cur_idx = tax_parent_names.index(sub["parent_name"]) if sub["parent_name"] in tax_parent_names else 0
                    new_sparent = st.selectbox("Parent category", tax_parent_names, index=cur_idx)
                    c1, c2 = st.columns(2)
                    with c1:
                        save = st.form_submit_button("Save", type="primary")
                    with c2:
                        cancel = st.form_submit_button("Cancel")
                    if save:
                        effective_name = new_sname.strip() or sub["name"]
                        name_changed = effective_name != sub["name"]
                        parent_changed = new_sparent != sub["parent_name"]
                        target_parent_id = upsert_parent(new_sparent) if parent_changed else sub["parent_id"]

                        # subcategories has a UNIQUE(name, parent_id) constraint --
                        # saving into a (name, parent) combo that's already taken by
                        # another subcategory would otherwise crash with an uncaught
                        # constraint violation instead of a friendly message.
                        collision = (name_changed or parent_changed) and _query(
                            "SELECT 1 AS x FROM subcategories WHERE name = %s AND parent_id = %s AND id != %s AND archived_at IS NULL",
                            [effective_name, target_parent_id, sid],
                        )
                        if collision:
                            st.error(
                                f'"{effective_name}" already exists under {new_sparent} — '
                                f"choose a different name, or delete/merge the existing one first."
                            )
                        else:
                            if name_changed or parent_changed:
                                # Its transactions follow on their own: they point at the id.
                                edit_subcategory(sid, effective_name, target_parent_id)
                            st.session_state.tax_edit_sub = None
                            st.cache_data.clear()
                            st.rerun()
                    if cancel:
                        st.session_state.tax_edit_sub = None
                        st.rerun()

        # View + reassign transactions
        elif st.session_state.tax_view_sub:
            sid = st.session_state.tax_view_sub
            sub_rows = _query("""
                SELECT s.id, s.name, s.parent_id, p.name AS parent_name
                FROM subcategories s
                JOIN parent_categories p ON p.id = s.parent_id
                WHERE s.id = %s
            """, [sid])
            if sub_rows:
                sub = sub_rows[0]
                st.subheader(f"Transactions: {sub['name']}")
                st.caption(f"Under {sub['parent_name']}")

                reassign_raw = _query("""
                    SELECT s.id, s.name, p.name AS parent_name
                    FROM subcategories s
                    JOIN parent_categories p ON p.id = s.parent_id
                    WHERE s.id != %s AND s.archived_at IS NULL AND p.archived_at IS NULL
                    ORDER BY p.name, s.name
                """, [sid])
                reassign_map = {f"{s['name']} ({s['parent_name']})": s for s in reassign_raw}

                if reassign_map:
                    with st.form("reassign_all_form"):
                        target_key = st.selectbox("Move all transactions to:", list(reassign_map.keys()))
                        if st.form_submit_button("Move all", type="secondary"):
                            move_all_transactions(sid, reassign_map[target_key]["id"])
                            st.session_state.tax_view_sub = None
                            st.cache_data.clear()
                            st.rerun()

                st.divider()

                txns = _query("""
                    SELECT id, description, merchant_name, counterparty_name, amount, created_at, user_context
                    FROM transactions
                    WHERE subcategory_id = %s
                    ORDER BY created_at DESC
                """, [sid])

                if txns:
                    txns_df = pd.DataFrame(txns)
                    txns_df["amount"] = txns_df["amount"].astype(float)
                    txns_df["created_at"] = pd.to_datetime(txns_df["created_at"])
                    # merchant_name is blank for direct debits/bank transfers,
                    # which populate counterparty_name instead -- a subcategory
                    # dominated by bills would otherwise show an empty Merchant
                    # column for nearly every row here.
                    txns_df["merchant_name"] = merchant_display_name(txns_df)
                    txns_df = txns_df.rename(columns={
                        "created_at": "Date", "merchant_name": "Merchant / payee",
                        "description": "Description", "amount": "Amount", "user_context": "Context",
                    })
                    st.dataframe(
                        txns_df[["Date", "Merchant / payee", "Description", "Amount", "Context"]],
                        width="stretch",
                        hide_index=True,
                        column_config={
                            "Date": st.column_config.DateColumn("Date", format="YYYY-MM-DD"),
                            "Amount": st.column_config.NumberColumn("Amount", format="£%,.2f"),
                        },
                    )
                    st.caption(f"{len(txns)} transaction(s)")
                else:
                    st.info("No transactions assigned to this subcategory.")
    return {'total_classified': total_classified, 'total_subs_all': total_subs_all, 'total_txns': total_txns}
