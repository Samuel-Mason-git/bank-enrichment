"""Transactions: highlights and the editable table of every payment in the filters."""
import pandas as pd
import streamlit as st
from datetime import datetime
from dashboard_helpers import merchant_display_name, sanitize_classification_edit
from classification_flags import NotFlaggable, flag_classification
from payment_store import update_classification, update_transaction_details
from subcategory_profiles import upsert_parent, upsert_subcategory
from ui import _fmt, _card_rows
from page_context import shared

filtered, all_parents, subs_by_parent, parts, date_from, date_to = shared(
    'listed', 'all_parents', 'subs_by_parent', 'listed_lines', 'date_from', 'date_to')
# A split payment has one row per part here, not one row for the payment: its categories are its parts', so the
# payment row can't be edited. Split payments are listed read-only, part by part, above the editable table.
split_parts = parts[parts['line_no'] > 0].sort_values(['created_at', 'id', 'line_no'])
split_ids = set(split_parts['id'])
filtered_unsplit = filtered[~filtered['id'].isin(split_ids)]


if not filtered.empty:
    st.subheader("Highlights")
    st.caption("Just for fun — not part of your financial totals elsewhere in the app.")
    fun_color = "rgba(127, 140, 141, 0.16)"
    # merchant_name alone misses every direct debit/bank transfer (rent,
    # utility bills, HMRC-style payments), which populate counterparty_name
    # instead -- these cards would otherwise silently exclude them.
    fun_merchant = merchant_display_name(filtered)
    merchant_counts = fun_merchant.dropna().value_counts()
    biggest_idx = filtered["amount"].abs().idxmax()
    biggest_row = filtered.loc[biggest_idx]
    biggest_merchant = fun_merchant.loc[biggest_idx]
    # pd.notna(), not a plain truthiness check: a missing merchant/payee
    # here is NaN, not "" or None, and `nan or x` is True in Python (NaN
    # is truthy) -- the same trap that broke clearing a transaction's
    # category in the Reclassify editor.
    biggest_label = biggest_merchant if pd.notna(biggest_merchant) else (biggest_row["description"] or "Unknown")
    day_counts = filtered["created_at"].dt.day_name().value_counts()

    fun_cards = [
        ("Transactions", str(len(filtered)),
         "Total transactions in the selected range and filters."),
        ("Unique Merchants", str(fun_merchant.nunique()),
         "Distinct merchant/payee names seen in the selected range."),
        ("Most Frequent Merchant",
         merchant_counts.index[0] if not merchant_counts.empty else "—",
         f"Appears {merchant_counts.iloc[0]} times." if not merchant_counts.empty else "No merchant data."),
        ("Biggest Transaction", _fmt(abs(biggest_row["amount"])),
         f"{biggest_label} on {biggest_row['created_at'].date()}."),
        ("Avg Transaction Size", _fmt(filtered['amount'].abs().mean()),
         "Mean absolute amount across every transaction in range."),
        ("Busiest Day", day_counts.index[0] if not day_counts.empty else "—",
         f"{day_counts.iloc[0]} transactions fall on a {day_counts.index[0]}." if not day_counts.empty else ""),
    ]
    _card_rows([(label, value, fun_color, tooltip, "") for label, value, tooltip in fun_cards], per_row=3)

    st.divider()

if not split_parts.empty:
    from split_store import get_subcategory_options
    from splits import SplitError
    import splits as split_rules
    import database_functions as dbf
    st.subheader(f"Split payments, by part ({split_parts['id'].nunique()})")
    st.caption("Each part of a split payment has its own category. Change a part's category here and save; the rest of "
               "the split stays as it is.")
    options = get_subcategory_options()
    labels = [o["label"] for o in options]
    lookup = {o["label"]: (o["parent_id"], o["subcategory_id"]) for o in options}
    part_df = pd.DataFrame({
        "Date": split_parts["created_at"].dt.date.values,
        "Amount": split_parts["amount"].values,
        "Merchant": merchant_display_name(split_parts).values,
        "Part category": (split_parts["llm_category"].fillna("") + " › "
                          + split_parts["llm_subcategory"].fillna("")).str.replace(r"^ › | › $", "", regex=True).values,
        "Role": split_parts["role"].values,
        "Payment ID": split_parts["id"].values,
        "Part": (split_parts["line_no"] - 1).values,
    }).reset_index(drop=True)
    edited_parts = st.data_editor(
        part_df,
        column_config={
            "Date": st.column_config.DateColumn("Date", format="YYYY-MM-DD", disabled=True, width="small"),
            "Amount": st.column_config.NumberColumn("Amount", disabled=True, format="£%,.2f", width="small"),
            "Merchant": st.column_config.Column("Merchant / payee", disabled=True),
            "Part category": st.column_config.SelectboxColumn("Part category", options=[""] + labels, width="large"),
            "Role": st.column_config.Column("Role", disabled=True),
            "Payment ID": st.column_config.Column("Payment ID", disabled=True, width="small"),
            "Part": None,
        },
        hide_index=True, width="stretch", num_rows="fixed", key="split_parts_editor",
    )
    if st.button("Save part categories", key="save_part_categories"):
        con = dbf.get_con()
        saved, failed = 0, []
        for i in range(len(part_df)):
            new_label = edited_parts.loc[i, "Part category"]
            if new_label == part_df.loc[i, "Part category"] or new_label not in lookup:
                continue
            parent_id, sub_id = lookup[new_label]
            try:
                split_rules.set_part_category(con, part_df.loc[i, "Payment ID"], int(part_df.loc[i, "Part"]),
                                              parent_id, sub_id)
                saved += 1
            except (SplitError, ValueError) as e:
                failed.append(f"{part_df.loc[i, 'Payment ID']}: {e}")
        st.cache_data.clear()
        if failed:
            st.error("Some parts weren't saved:" + chr(10) + chr(10) + (chr(10) + chr(10)).join(failed))
        elif saved:
            st.success(f"Saved {saved} part categor{'y' if saved == 1 else 'ies'}.")
            st.rerun()

_export_cols = ["created_at", "merchant_name", "counterparty_name", "description",
                "amount", "llm_category", "llm_subcategory", "user_context"]
_export = filtered[[c for c in _export_cols if c in filtered.columns]].copy()
_export["created_at"] = _export["created_at"].dt.strftime("%Y-%m-%d %H:%M")
_title, _download = st.columns([4, 1], vertical_alignment="bottom")
_title.subheader(f"Edit transactions ({len(filtered_unsplit)})")
_download.download_button(
    "Export CSV", data=_export.to_csv(index=False), file_name=f"transactions_{date_from}_{date_to}.csv",
    mime="text/csv", use_container_width=True,
    help="Download the payments listed here, with the sidebar's filters applied, as a CSV.")
st.caption(
    "Pick Category/Subcategory from your existing taxonomy to fix a misclassification. "
    "To add a brand-new category or subcategory, use the Settings page first."
)

edit_df = filtered_unsplit[["created_at", "amount", "merchant_name", "description",
                     "user_context", "llm_category", "llm_subcategory", "id"]].copy()
# Direct debits and transfers name a payee, not a merchant: shown here the
# same way as every other tab, rather than as a blank.
edit_df["merchant_name"] = merchant_display_name(filtered_unsplit)
edit_df["llm_category"] = edit_df["llm_category"].fillna("")
edit_df["llm_subcategory"] = edit_df["llm_subcategory"].fillna("")
edit_df["user_context"] = edit_df["user_context"].fillna("")
edit_df = edit_df.rename(columns={
    "created_at": "Date", "amount": "Amount", "merchant_name": "Merchant",
    "description": "Description", "user_context": "Context",
    "llm_category": "Category", "llm_subcategory": "Subcategory",
}).reset_index(drop=True)

# "Focus category" narrows the editor to one category at a time so the
# Subcategory dropdown only shows that category's options (SelectboxColumn
# cannot vary options per-row, so this is the practical workaround).
_cats_in_table = sorted(set(edit_df["Category"]) - {""})
focus_cat = st.selectbox(
    "Focus category for editing subcategories",
    options=["All categories"] + _cats_in_table,
    key="txn_focus_cat",
    help="Narrows the table to one category so the Subcategory dropdown only shows relevant options.",
)
if focus_cat != "All categories":
    edit_df = edit_df[edit_df["Category"] == focus_cat].reset_index(drop=True)

# A row's current label might not be in the taxonomy anymore (renamed/
# removed elsewhere) -- include it anyway so the dropdown can still show
# the row's actual value instead of silently blanking it.
category_options = sorted(set(all_parents) | set(edit_df["Category"]) - {""})
_focused_cats = set(edit_df["Category"]) - {""}
subcategory_options = sorted(
    {sub for cat in _focused_cats for sub in subs_by_parent.get(cat, [])}
    | (set(edit_df["Subcategory"]) - {""})
)

edited = st.data_editor(
    edit_df,
    column_config={
        "id": st.column_config.Column("ID", disabled=True, width="small",
                                      help="Monzo's id, for the sidebar's Exclude by transaction ID."),
        "Date": st.column_config.DateColumn(
            "Date", format="YYYY-MM-DD", width="small",
            help="The time-of-day from the original transaction is kept as-is -- only the date changes."),
        "Amount": st.column_config.NumberColumn("Amount", disabled=True, format="£%,.2f", width="small"),
        "Merchant": st.column_config.Column("Merchant / payee", disabled=True),
        "Description": st.column_config.Column(disabled=True),
        "Context": st.column_config.TextColumn("Context", width="medium"),
        "Category": st.column_config.SelectboxColumn(
            "Category", options=[""] + category_options, width="medium"),
        "Subcategory": st.column_config.SelectboxColumn(
            "Subcategory", options=[""] + subcategory_options, width="medium"),
    },
    width="stretch",
    hide_index=True,
    num_rows="fixed",
    height=min(35 * (len(edit_df) + 1) + 2, 640),
)

if st.button("Save changes", type="primary"):
    changes = 0
    for i in range(len(edit_df)):
        txn_id = edit_df.at[i, "id"]

        orig_cat = edit_df.at[i, "Category"]
        orig_sub = edit_df.at[i, "Subcategory"]
        new_cat, new_sub = sanitize_classification_edit(
            edited.at[i, "Category"], edited.at[i, "Subcategory"])
        # Clear subcategory if it doesn't belong to the newly chosen category
        if new_cat and new_sub and new_sub not in subs_by_parent.get(new_cat, []):
            new_sub = None
        if orig_cat != (new_cat or "") or orig_sub != (new_sub or ""):
            if new_cat:
                parent_id = upsert_parent(new_cat)
                if new_sub:
                    upsert_subcategory(new_sub, parent_id)
            update_classification(
                transaction_id=txn_id,
                category=new_cat or None,
                subcategory=new_sub or None,
                confidence=None,
                model="manual",
            )
            changes += 1

        # Date only edits the calendar date -- the original time-of-day
        # (e.g. the actual moment Monzo recorded the purchase) is kept,
        # since the date picker has no way to set a time.
        orig_datetime = edit_df.at[i, "Date"]
        new_date = edited.at[i, "Date"]
        new_date = new_date.date() if hasattr(new_date, "date") else new_date
        orig_context = edit_df.at[i, "Context"]
        new_context = edited.at[i, "Context"] or ""
        date_changed = orig_datetime.date() != new_date
        context_changed = orig_context != new_context
        if date_changed or context_changed:
            new_datetime = datetime.combine(new_date, orig_datetime.time()) if date_changed else orig_datetime
            update_transaction_details(
                transaction_id=txn_id,
                created_at=new_datetime.strftime("%Y-%m-%d %H:%M:%S"),
                user_context=new_context or None,
            )
            changes += 1

    if changes:
        st.success(f"Saved {changes} change(s).")
        st.cache_data.clear()
        st.rerun()
    else:
        st.info("No changes detected.")


with st.expander("Flag a classification as wrong"):
    st.caption("Records that the classifier got this one wrong. Only a flag counts as an error on AI usage, "
               "a correction on its own does not. It changes nothing about the payment or its category.")
    _flaggable = edit_df[edit_df["Category"] != ""].reset_index(drop=True)
    if _flaggable.empty:
        st.caption("No classified payments in this table.")
    else:
        _pick = st.selectbox(
            "Payment", options=list(_flaggable.index), key="txn_flag_pick",
            format_func=lambda i: f"{_flaggable.at[i, 'Date']:%Y-%m-%d}  {_flaggable.at[i, 'Merchant']}  "
                                  f"£{abs(_flaggable.at[i, 'Amount']):,.2f}  "
                                  f"{_flaggable.at[i, 'Category']} / {_flaggable.at[i, 'Subcategory']}")
        _note = st.text_input("Note (optional)", key="txn_flag_note")
        if st.button("This classification is wrong", key="txn_flag_button"):
            try:
                flag_classification(_flaggable.at[_pick, "id"], _note)
                st.success("Flagged.")
                st.cache_data.clear()
            except NotFlaggable as e:
                st.warning(str(e))
