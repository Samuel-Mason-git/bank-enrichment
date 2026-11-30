"""Backups: copies of the whole database, and where they're kept."""
import pandas as pd
import streamlit as st
from pathlib import Path
from backups import BACKUPS_KEPT, BackupDirError, backup_db, backup_dir, backup_size_bytes, backup_zip, default_backup_dir, delete_backup, reset_backup_dir, set_backup_dir, list_backups, read_backup_manifest
from dashboard_helpers import (
    backup_coverage, backup_label, backup_reason, format_bytes, merchant_display_name,
)
from settings_tabs.shared import _backup_zip_cached, _folder_browser


def render(ctx: dict) -> dict:
    """Draw this tab. Returns what other tabs need from it."""
    _backups = list_backups()
    with st.expander(
        f"💾 Backups ({len(_backups)})"
        + (f" — last {backup_label(_backups[0])}" if _backups else " — none yet")
    ):
        st.markdown("**Where backups are saved**")
        st.caption(
            "A folder on the machine running the dashboard. On Windows with WSL, a folder on your Windows "
            "drive is /mnt/c/... (for example /mnt/c/Users/you/Backups), and it shows up in Explorer."
        )
        st.write(f"Saving to `{backup_dir()}`")
        _folder_browser(backup_dir())
        if st.button("Use the default folder", key="backup_dir_default"):
            reset_backup_dir()
            st.rerun()
        st.caption(
            "Back up the database however you run it; this project doesn't include backups. "
            "This is only a copy you take yourself before trying something: every "
            f"table saved as a Parquet file in the folder above. The most recent {BACKUPS_KEPT} are kept, "
            "and any can be deleted below. "
            "Nothing here is ever taken automatically — and every change to a transaction is "
            "kept in its history anyway."
        )
        if st.button("Back up now"):
            path = backup_db("manual")
            st.success(f"Backed up to {path}")
            st.rerun()

        if _backups:
            _manifests = [(p, read_backup_manifest(p)) for p in _backups]
            # Headline the newest backup's contents -- the question this section
            # exists to answer is "if I restore, what do I get back?", and that
            # is almost always about the most recent one.
            _newest_path, _newest = _manifests[0]
            if _newest:
                st.markdown(
                    f"**Latest backup** holds **{_newest.get('transactions', 0):,} transactions** "
                    f"({_newest.get('classified', 0):,} classified) across "
                    f"**{_newest.get('parent_categories', 0)} categories** / "
                    f"{_newest.get('subcategories', 0)} subcategories, plus "
                    f"{_newest.get('subscriptions', 0)} subscription(s) — "
                    f"covering {backup_coverage(_newest)}, "
                    f"{format_bytes(backup_size_bytes(_newest_path))} on disk."
                )

            st.dataframe(
                pd.DataFrame([
                    {
                        "When": backup_label(p),
                        "Reason": backup_reason(p),
                        "Transactions": m.get("transactions"),
                        "Classified": m.get("classified"),
                        "Categories": m.get("parent_categories"),
                        "Subcats": m.get("subcategories"),
                        "Covers": backup_coverage(m),
                        "Size": format_bytes(backup_size_bytes(p)),
                        "Folder": str(p),
                    }
                    for p, m in _manifests
                ]),
                hide_index=True, width="stretch",
                column_config={
                    "When": st.column_config.Column("When", help="When this backup was taken."),
                    "Reason": st.column_config.Column(
                        "Reason", help="'manual' for the button above; older copies may name "
                                       "the action they were taken before."),
                    "Transactions": st.column_config.NumberColumn(
                        "Transactions", format="%d",
                        help="Transactions captured in this backup. Blank for a backup taken "
                             "before manifests existed, or a folder added here by hand."),
                    "Classified": st.column_config.NumberColumn(
                        "Classified", format="%d",
                        help="How many of those transactions had a category assigned at the time."),
                    "Categories": st.column_config.NumberColumn(
                        "Categories", format="%d", help="Parent categories in the taxonomy."),
                    "Subcats": st.column_config.NumberColumn(
                        "Subcats", format="%d", help="Subcategories in the taxonomy."),
                    "Covers": st.column_config.Column(
                        "Covers", help="Date range of the transactions inside this backup."),
                    "Size": st.column_config.Column("Size", help="Total size of the copy on disk."),
                    "Folder": st.column_config.Column(
                        "Folder", help="One Parquet file per table, readable by DuckDB or pandas."),
                },
            )

            # Deleting a backup throws away a safety net, so it gets the same
            # two-step confirm the rest of the app uses for destructive actions
            # rather than a single click next to a table.
            st.markdown("**Download a backup** as a zip, to keep it somewhere else.")
            for _p in _backups:
                _c1, _c2 = st.columns([5, 1])
                _c1.write(f"{backup_label(_p)} · {backup_reason(_p)}")
                _c2.download_button("Download", data=_backup_zip_cached(str(_p), _p.stat().st_mtime),
                                    file_name=f"{_p.name}.zip", mime="application/zip",
                                    key=f"dl_{_p.name}")

            st.divider()
            if "confirm_del_backup" not in st.session_state:
                st.session_state.confirm_del_backup = None

            _chosen = st.selectbox(
                "Delete a backup",
                options=_backups,
                format_func=lambda p: f"{backup_label(p)} · {backup_reason(p)}",
                key="backup_to_delete",
                help="Backups are pruned automatically once there are more than "
                     f"{BACKUPS_KEPT}. Delete one by hand to reclaim space sooner.",
            )
            if st.button("Delete backup", key="del_backup"):
                st.session_state.confirm_del_backup = str(_chosen)

            if st.session_state.confirm_del_backup:
                _pending = Path(st.session_state.confirm_del_backup)
                _pending_manifest = read_backup_manifest(_pending)
                st.warning(
                    f"Delete the backup from **{backup_label(_pending)}** "
                    f"({backup_reason(_pending)})? It holds "
                    f"**{_pending_manifest.get('transactions', 'an unknown number of')} "
                    f"transactions** and cannot be recovered."
                    + ("\n\nThis is your only backup." if len(_backups) == 1 else "")
                )
                _dc1, _dc2 = st.columns(2)
                with _dc1:
                    if st.button("Yes, delete it", type="primary", key="confirm_del_backup_yes"):
                        delete_backup(_pending)
                        st.session_state.confirm_del_backup = None
                        st.rerun()
                with _dc2:
                    if st.button("Cancel", key="confirm_del_backup_no"):
                        st.session_state.confirm_del_backup = None
                        st.rerun()
    return {}
