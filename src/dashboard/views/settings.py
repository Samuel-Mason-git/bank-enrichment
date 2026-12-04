"""Settings, in tabs: categories and their roles, the unusual-payment alerts, the Ask page's
daily limit, backups, and the danger zone."""
import pandas as pd
import app_settings
import streamlit as st
from pathlib import Path
from database_functions import get_con
from subcategory_profiles import upsert_parent, upsert_subcategory
from transaction_reads import get_parents, get_subcategories
from period_totals import ROLES
from taxonomy_edit import delete_parent, delete_subcategory, edit_subcategory, move_all_transactions, rename_parent, set_parent_role, set_subcategory_role, wipe_parent_labels, wipe_taxonomy
from backups import BACKUPS_KEPT, BackupDirError, backup_db, backup_dir, backup_size_bytes, backup_zip, default_backup_dir, delete_backup, reset_backup_dir, set_backup_dir, list_backups, read_backup_manifest
from dashboard_helpers import (
    backup_coverage, backup_label, backup_reason, format_bytes, merchant_display_name,
)
from ui import _query, _card_rows, cached_read
import finance_agent as fa
import alert_settings as AS
import app_settings
import app_config
import ask_settings as ASK
import classifier_settings as CLS
import budget_messages
import budgets as bg
from page_context import shared
from settings_tabs import alerts as settings_alerts, ask as settings_ask, backups as settings_backups, budgets as settings_budgets, categories as settings_categories, check as settings_check, checks as settings_checks, classification as settings_classification, danger as settings_danger, shared as settings_shared, storage as settings_storage

df, = shared('df')


st.caption("Categories, alerts, the Ask limit, backups and the danger zone, each in its own tab.")

INHERIT = "(inherit)"
# Two queries for the whole tab: every count below comes from these,
# rather than one query per category (each of which used to rebuild every
# transaction, so this tab alone took most of a minute on every rerun).
# Cached for a minute (the Categories tab clears the caches when it changes anything).
_read_parents = cached_read(get_parents)
_read_subcategories = cached_read(get_subcategories)
_all_parents = _read_parents()
_all_subs = _read_subcategories()
role_by_parent_id = {p["id"]: p["role"] for p in _all_parents}
sub_role_info = {s["id"]: s for s in _all_subs}

# Session state for right-panel mode
for _k in ("tax_edit_sub", "tax_view_sub", "tax_edit_parent", "tax_del_parent", "tax_wipe_parent", "tax_del_sub"):
    if _k not in st.session_state:
        st.session_state[_k] = None

# Every live parent with its counts (used by both columns), busiest first.
subs_by_parent_id: dict[int, list[dict]] = {}
for s in _all_subs:  # already busiest-first within each parent
    subs_by_parent_id.setdefault(s["parent_id"], []).append(
        {"id": s["id"], "name": s["name"], "txn_count": s["transaction_count"]})
tax_parents = [
    {"id": p["id"], "name": p["name"], "txn_count": p["transaction_count"],
     "sub_count": len(subs_by_parent_id.get(p["id"], []))}
    for p in _all_parents
]
tax_parent_names = [p["name"] for p in tax_parents]





tab_check, tab_categories, tab_storage, tab_classification, tab_budgets, tab_alerts, tab_ask, tab_checks, tab_backups, tab_danger = st.tabs(
    ["Setup check", "Categories", "Storage", "Classification", "Budgets", "Alerts", "Ask", "Checks", "Backups", "⚠️ Danger zone"]
)

# What the tabs read: computed here, once per run, so a change shows on the next rerun.
ctx = {'df': df, 'INHERIT': INHERIT, '_all_parents': _all_parents, '_all_subs': _all_subs, 'role_by_parent_id': role_by_parent_id, 'sub_role_info': sub_role_info, 'subs_by_parent_id': subs_by_parent_id, 'tax_parents': tax_parents, 'tax_parent_names': tax_parent_names}

with tab_check:
    settings_check.render(ctx)

with tab_categories:
    handed_on = settings_categories.render(ctx)





with tab_storage:
    settings_storage.render(ctx)

with tab_classification:
    settings_classification.render(ctx)

with tab_budgets:
    settings_budgets.render(ctx)

with tab_alerts:
    settings_alerts.render(ctx)

with tab_ask:
    settings_ask.render(ctx)

with tab_checks:
    settings_checks.render(ctx)

with tab_backups:
    settings_backups.render(ctx)


with tab_danger:
    settings_danger.render(dict(ctx, **handed_on))
