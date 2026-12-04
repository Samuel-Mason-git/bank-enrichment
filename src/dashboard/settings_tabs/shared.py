"""Helpers the Settings tabs share: the alert labels, the budget message settings and the folder browser."""
import app_settings
import streamlit as st
from pathlib import Path
from backups import BACKUPS_KEPT, BackupDirError, backup_db, backup_dir, backup_size_bytes, backup_zip, default_backup_dir, delete_backup, reset_backup_dir, set_backup_dir, list_backups, read_backup_manifest
import app_settings
import budget_messages
import budgets as bg
from ui import cached_read

# The Settings tabs run on every click, and these are read on every run. They're cached for a minute and
# cleared when a setting is saved (each tab's save calls st.cache_data.clear()).
read_setting = cached_read(app_settings.get)
_digest_settings = cached_read(bg.digest_settings)
_thresholds = cached_read(bg.thresholds)
_alerts_wanted = cached_read(bg.alerts_wanted)
_muted_parents = cached_read(bg.muted_parents)


def _alert_labels(th: dict) -> dict:
    """The instant alerts, named with the thresholds in use."""
    return {
        "early": f"Halfway ({round(th['early'] * 100)}% used)",
        "near": f"Nearly used up ({round(th['near'] * 100)}% used)",
        "over": "Over budget",
        "pace": f"Off pace (from day {th['pace_from']}, heading for {round(th['pace_over'] * 100)}% of the budget)",
        "week": (f"This week over £{th['week_limit']:,.0f}" if th["week_limit"] else "This week over a limit (set below)"),
    }
def _budget_telegram_settings(mb_now: bg.MonthBudgets) -> None:
    st.caption("Sent by the worker after its runs. Its first run each day is at 08:00, so a morning message is "
               "there when you wake up. Each alert comes at most once per category per month. Nothing is sent "
               "while there are no budgets.")
    current = _digest_settings()
    with st.form("budget_telegram_form"):
        mode = st.selectbox("How often to get the budget message (text and a chart of bars)",
                            list(bg.DIGEST_MODES), format_func=bg.DIGEST_MODES.get,
                            index=list(bg.DIGEST_MODES).index(current["mode"]), key="budget_mode")
        days, monthday = [], current["monthday"]
        if mode == "days":
            day_names = st.multiselect("On these days", bg.WEEKDAYS,
                                       default=[bg.WEEKDAYS[d] for d in current["days"]] or [bg.WEEKDAYS[0]],
                                       key="budget_days")
            days = [bg.WEEKDAYS.index(n) for n in day_names]
        elif mode == "monthly":
            monthday = st.number_input("On this day of the month (1 to 28, e.g. your payday)", min_value=1,
                                       max_value=28, value=int(current["monthday"]), step=1, key="budget_monthday")
        th = _thresholds()
        labels = _alert_labels(th)
        wanted = st.multiselect("Instant alerts", list(labels), default=sorted(_alerts_wanted()),
                                format_func=labels.get, key="budget_alert_kinds")
        c1, c2, c3 = st.columns(3)
        early_pct = c1.number_input("Halfway warning at (%)", min_value=10, max_value=90,
                                    value=round(th["early"] * 100), step=5, key="budget_early")
        near_pct = c2.number_input("Nearly used up at (%)", min_value=50, max_value=100,
                                   value=round(th["near"] * 100), step=5, key="budget_near")
        pace_over = c3.number_input("Off pace when heading for (% of budget)", min_value=100, max_value=200,
                                    value=round(th["pace_over"] * 100), step=5, key="budget_pace_over")
        c4, c5 = st.columns(2)
        pace_from = c4.number_input("Pace alerts start on day", min_value=1, max_value=28,
                                    value=int(th["pace_from"]), step=1, key="budget_pace_from")
        week_limit = c5.number_input("Weekly limit across the budgets (£, 0 = off)", min_value=0,
                                     max_value=100_000, value=int(th["week_limit"]), step=10, key="budget_week_limit")
        q1, q2 = st.columns(2)
        quiet_from = q1.selectbox("Quiet from", list(range(24)), index=int(th["quiet_from"]),
                                  format_func=lambda h: f"{h:02d}:00", key="budget_quiet_from")
        quiet_to = q2.selectbox("Until", list(range(24)), index=int(th["quiet_to"]),
                                format_func=lambda h: f"{h:02d}:00", key="budget_quiet_to")
        st.caption("Alerts wait during quiet hours and go out at the first run after them. The worker runs "
                   "08:00 to 22:00, so a 22:00 to 08:00 window holds them until morning. The same hour for both "
                   "means no quiet hours.")
        budgeted = {s_.parent_id: s_.category for s_ in mb_now.statuses}
        muted_now = _muted_parents()
        muted_names = st.multiselect("Categories with no alerts", list(budgeted.values()),
                                     default=[budgeted[p] for p in budgeted if p in muted_now],
                                     key="budget_muted")
        if st.form_submit_button("Save", type="primary"):
            try:
                bg.set_digest(mode, days=days, monthday=int(monthday))
                bg.set_alerts_wanted(wanted)
                bg.set_muted_parents([p for p, name in budgeted.items() if name in muted_names])
                for setting, value in [(bg.EARLY_PCT, early_pct), (bg.NEAR_PCT, near_pct),
                                       (bg.PACE_OVER_PCT, pace_over), (bg.PACE_FROM, pace_from),
                                       (bg.WEEK_LIMIT, week_limit), (bg.QUIET_FROM, quiet_from),
                                       (bg.QUIET_TO, quiet_to)]:
                    app_settings.save(setting, int(value))
                st.success("Saved: " + bg.DIGEST_MODES[mode].lower()
                           + (f" ({', '.join(bg.WEEKDAYS[d] for d in sorted(days))})" if mode == "days" else "")
                           + (f" on day {int(monthday)}" if mode == "monthly" else "")
                           + ". Alerts: " + (", ".join(labels[k].lower() for k in wanted) or "none") + ".")
            except (bg.BudgetError, ValueError) as e:
                st.error(str(e))
            st.cache_data.clear()
    if st.button("Send me the budget message now", key="budget_send_now", disabled=not mb_now.statuses):
        if budget_messages.send_digest(mb_now):
            st.success("Sent to Telegram. It doesn't count as today's message, so the usual one still comes.")
        else:
            st.error("Telegram didn't take it: check TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in config/.env.")
def _folder_browser(current) -> None:
    """Pick a backup folder by clicking through the folders on this machine. Starts at the
    current folder, goes up or into a sub-folder, can make a new one, and saves the one you're in."""
    key = "backup_browse"
    if key not in st.session_state:
        st.session_state[key] = str(current)
    here = Path(st.session_state[key])
    st.caption(f"Browsing `{here}`. Click a folder to open it, then press **Use this folder**.")
    up_col, use_col = st.columns(2)
    if up_col.button("⬆ Up one folder", key="backup_browse_up", disabled=here.parent == here):
        st.session_state[key] = str(here.parent)
        st.rerun()
    try:
        subfolders = sorted(p for p in here.iterdir() if p.is_dir() and not p.name.startswith("."))[:200]
    except OSError:
        subfolders = []
        st.warning("This folder can't be read.")
    cols = st.columns(3)
    for i, sub in enumerate(subfolders):
        if cols[i % 3].button(f"📁 {sub.name}", key=f"backup_browse_into_{sub}"):
            st.session_state[key] = str(sub)
            st.rerun()
    new_col, make_col = st.columns([4, 1])
    new_name = new_col.text_input("New folder name", key="backup_browse_new", label_visibility="collapsed",
                                  placeholder="New folder name")
    if make_col.button("Create", key="backup_browse_create", disabled=not new_name.strip()):
        try:
            (here / new_name.strip()).mkdir(parents=True, exist_ok=False)
        except OSError as e:
            st.error(f"Couldn't create it: {e.strerror or e}")
        else:
            st.session_state[key] = str(here / new_name.strip())
            st.rerun()
    if use_col.button("Use this folder", type="primary", key="backup_browse_use"):
        try:
            saved = set_backup_dir(str(here))
        except BackupDirError as e:
            st.error(str(e))
        else:
            st.success(f"Backups will be saved to {saved}.")
            st.rerun()
def _backup_zip_cached(path: str, modified: float) -> bytes:
    """A backup as a zip, built once per backup. The modification time is in the key,
    so a backup that changes is zipped again; a rerun of the page doesn't zip it."""
    return backup_zip(Path(path))
