"""Queue: payments still waiting for something -- an answer from you, or a
category from the classifier -- with how long they've waited and how often
you've been asked. Pick one to answer, skip or delete it."""
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

import manual_run
import proposal_answers
from database_functions import get_con
from payment_list import load_payment_list
from payment_store import get_lifetime_stats
from payment_actions import STATUS_LABELS, payee, payment_actions, payment_label
from ui import _card_rows, md_text

QUEUE_COLOR = "rgba(127, 140, 141, 0.16)"


def _age(since: datetime, now: datetime) -> str:
    """'3 days', '5 hours', 'just now'."""
    hours = (now - since).total_seconds() / 3600
    if hours < 1:
        return "just now"
    if hours < 48:
        return f"{int(hours)} hour{'s' if int(hours) != 1 else ''}"
    return f"{int(hours // 24)} days"


def _new_selection() -> None:
    """The table's rows change after an action, so its selection would point
    at a different payment: a fresh key starts it unselected."""
    st.session_state.queue_version = st.session_state.get("queue_version", 0) + 1


APPLIED_NEXT_RUN = "It's applied on the next pipeline run, or now if you run it above."


def _answer_category(proposal_id: int, action: str, option: int | None = None) -> None:
    d = proposal_answers.answer_category(get_con(), proposal_id, action, option)
    st.session_state.queue_flash = {
        "selected": f"Picked {d.label}. {APPLIED_NEXT_RUN}",
        "regenerate": f"Fresh options will be asked for. {APPLIED_NEXT_RUN}",
        "denied": f"None of these: they're ruled out, and the payments are looked at again. {APPLIED_NEXT_RUN}",
        "already": f"That was already answered ({d.status}).",
        "missing": "That question no longer exists.",
    }[d.outcome]


def _answer_taxonomy(proposal_id: int, approve: bool) -> None:
    d = proposal_answers.answer_taxonomy(get_con(), proposal_id, approve)
    st.session_state.queue_flash = {
        "approved": f"Approved {d.label}. {APPLIED_NEXT_RUN}",
        "denied": f"Denied {d.label}. Nothing changes, and it won't be suggested again.",
        "already": f"{d.label} was already {d.status}.",
        "missing": "That suggestion has expired.",
    }[d.outcome]


def _category_question(p: dict) -> None:
    """A new-category card, or a second look at where something was going, as Telegram shows it."""
    options, n = p["options"], len(p["txn_ids"])
    second_look = any(o.get("judge") for o in options)
    with st.container(border=True):
        if second_look:
            st.markdown(f"🔍 **Second look**: {n} payment{'s' if n != 1 else ''} may be filed in the wrong place.")
        else:
            st.markdown(f"🗂 **New category needed** for {n} payment{'s' if n != 1 else ''}.")
        for e in (p["examples"] or [])[:4]:
            st.caption(f"• {md_text(e)}")
        current = next((o for o in options if o.get("is_original")), None)
        if second_look and current:
            st.caption(f"Filed under now: {md_text(proposal_answers.option_label(current))}")
        for i, o in enumerate(options):
            icon = "↩️" if o.get("is_original") else ("🆕" if o.get("parent_is_new") else "📁")
            label = proposal_answers.option_label(o)
            st.button(f"{icon} Keep in {label}" if o.get("is_original") else f"{icon} {label}",
                      key=f"catprop_{p['id']}_{i}", on_click=_answer_category, args=(p["id"], "select", i),
                      help=o.get("rationale") or None)
            if o.get("rationale"):
                st.caption(md_text(o["rationale"]))
        again, give_up, _ = st.columns([1.3, 1.3, 2])
        again.button("🔄 Neither: try again" if second_look else "🔄 None of these: try again",
                     key=f"catprop_{p['id']}_again", on_click=_answer_category, args=(p["id"], "regenerate"))
        give_up.button("❌ Skip: no change" if second_look else "❌ Give up: leave unclassified",
                       key=f"catprop_{p['id']}_none", on_click=_answer_category, args=(p["id"], "denyall"))


def _taxonomy_question(p: dict) -> None:
    """A category change from the monthly review: a new subcategory split out of one, or a move into another."""
    n = p["evidence_count"]
    with st.container(border=True):
        if p["action"] == "move":
            where = f" (in {md_text(p['target_parent'])})" if p["target_parent"] else ""
            st.markdown(f"↪️ **Move into {md_text(p['proposed_sub'])}**{where}: {n} payment{'s' if n != 1 else ''} "
                        f"from {md_text(p['source_sub'])}.")
        else:
            st.markdown(f"🏷 **New category: {md_text(p['proposed_sub'])}**: {n} payment{'s' if n != 1 else ''} split "
                        f"out of {md_text(p['source_sub'])} (in {md_text(p['parent_name'])}).")
        st.caption(md_text(p["rationale"]))
        for e in (p["examples"] or [])[:4]:
            st.caption(f"• {md_text(e)}")
        yes, no, _ = st.columns([1, 1, 3])
        yes.button("✅ Approve", key=f"taxprop_{p['id']}_yes", on_click=_answer_taxonomy, args=(p["id"], True),
                   type="primary")
        no.button("❌ Deny", key=f"taxprop_{p['id']}_no", on_click=_answer_taxonomy, args=(p["id"], False))


txns = load_payment_list()
stats = get_lifetime_stats()
now = datetime.now(ZoneInfo("Europe/London")).replace(tzinfo=None)

pending = [t for t in txns if t["status"] == "pending"]
enriched = [t for t in txns if t["status"] == "enriched"]
held = [t for t in txns if t["status"] == "held"]
waiting = sorted(pending + enriched + held, key=lambda t: t["created_at"], reverse=True)
skipped = [t for t in txns if t["status"] == "skipped"]
oldest = min((t["created_at"] for t in waiting), default=None)

st.caption(
    "Payments still waiting for something: an answer from you (Telegram asks about these), or a category "
    "from the classifier, which runs every hour from 08:00 to 22:00. Pick one to answer, skip or delete it."
)

# Run the pipeline now, rather than waiting for the next hourly run. The button is disabled while a run from
# here is still going. If the worker is running, the run says so in its output and stops.
run = st.session_state.get("queue_run")
running = run is not None and manual_run.status(run) == "running"
if st.button("Run the pipeline now", key="queue_run_now", type="secondary", disabled=running,
             help="Classify what's waiting, check the queue and send any Telegram cards now."):
    run = manual_run.start()
    st.session_state["queue_run"] = run
    running = True
if run is not None:
    state = manual_run.status(run)
    if state == "running":
        st.info("The pipeline is running. It can take a few minutes. Refresh the page to see the queue update.")
    elif state == "finished":
        st.success("The last run from here finished.")
    else:
        st.error("The last run from here failed. The end of its output is below.")
    if state != "running":
        st.code(manual_run.log_tail() or "(no output)")

# ── Questions waiting for you ──────────────────────────────────────────────
# The new-category cards, second looks and category changes also sent on Telegram: answer here or there.
if st.session_state.get("queue_flash"):
    st.success(st.session_state.pop("queue_flash"))
_con = get_con()
_category_questions = proposal_answers.pending_category_proposals(_con)
_taxonomy_questions = proposal_answers.pending_taxonomy_proposals(_con)
if _category_questions or _taxonomy_questions:
    st.subheader(f"Questions waiting for you ({len(_category_questions) + len(_taxonomy_questions)})")
    st.caption("Also sent on Telegram: answer here or there. Rule suggestions are on the Rules page.")
    for _p in _category_questions:
        _category_question(_p)
    for _p in _taxonomy_questions:
        _taxonomy_question(_p)

_card_rows([
    ("Needs your answer", str(len(pending)), QUEUE_COLOR, "No context yet.", ""),
    ("Waiting for the classifier", str(len(enriched)), QUEUE_COLOR,
     "Answered, but not categorised yet: done on the next hourly run.", ""),
    ("Held for a new category", str(len(held)), QUEUE_COLOR,
     "The classifier suggested new categories for these; a Telegram card is waiting for your pick.", ""),
    ("Oldest waiting", _age(oldest, now) if oldest else "—", QUEUE_COLOR,
     "How long ago the oldest waiting payment happened.", ""),
    ("Payments received, all time", f"{stats['received']:,}", QUEUE_COLOR, "Every payment Monzo has sent, ever.", ""),
    ("Questions sent", f"{stats['asked']:,}", QUEUE_COLOR, "Telegram cards and follow-up nudges.", ""),
    ("Answered", f"{stats['answered']:,}", QUEUE_COLOR, "Payments given context, by you or a rule.", ""),
    ("Categorised", f"{stats['classified']:,}", QUEUE_COLOR, "Payments with a category now.", ""),
])

views = {
    f"Waiting ({len(waiting)})": waiting,
    f"Needs your answer ({len(pending)})": pending,
    f"Waiting for the classifier ({len(enriched)})": enriched,
    f"Held for a new category ({len(held)})": held,
    f"Skipped ({len(skipped)})": skipped,
    f"Everything ({len(txns)})": txns,
}
choice = st.radio("Show", list(views), horizontal=True, key="queue_view", on_change=_new_selection,
                  label_visibility="collapsed")
shown = views[choice]

if not shown and choice.startswith("Waiting ("):
    st.success("Nothing waiting. Every payment has an answer and a category.")
elif not shown:
    st.info("Nothing here.")
else:
    table = pd.DataFrame([{
        "Date": t["created_at"], "Payee": payee(t), "Amount": float(t["amount"]),
        "Status": STATUS_LABELS[t["status"]], "Context": t["user_context"] or "",
        "Times asked": t["times_asked"], "Waiting": _age(t["created_at"], now),
    } for t in shown])
    event = st.dataframe(
        table, hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row",
        key=f"queue_table_{st.session_state.get('queue_version', 0)}",
        height=min(35 * (len(table) + 1) + 2, 460),
        column_config={
            "Date": st.column_config.DatetimeColumn("Date", format="D MMM YYYY, HH:mm", width="small"),
            "Amount": st.column_config.NumberColumn("Amount", format="£%,.2f", width="small"),
            "Times asked": st.column_config.NumberColumn("Times asked", width="small"),
        },
    )
    rows = event.selection.rows
    if not rows:
        st.caption("Select a row to answer, skip or delete that payment.")
    else:
        t = shown[rows[0]]
        with st.container(border=True):
            st.markdown(f"**{payment_label(t)}** · {STATUS_LABELS[t['status']]}")
            payment_actions(t, "queue", after=_new_selection, after_delete=_new_selection)
            if st.button("Full details and history", key="queue_open_details"):
                st.session_state.payment_id = t["id"]
                st.switch_page("views/payment.py")
