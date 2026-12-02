"""Payment details: one payment in full -- every field Monzo sent, what it has
now, everything that's happened to it (arriving, questions, answers, labels,
reviews), and the raw payload. Answer, skip or delete it from here too.

The open payment is in the address (?id=tx_...), so a page can be bookmarked
or linked to."""
import logging

import split_store
import pandas as pd
import streamlit as st

import database_functions as dbf
import splits
from server_db import record_context
from payment_store import get_payment, get_payment_history, get_queue_transactions
from split_store import get_split, get_subcategory_options
from payment_actions import STATUS_LABELS, describe_event, payee, payment_actions, payment_label
from ui import _fmt
import refund_store

log = logging.getLogger(__name__)


@st.cache_data(ttl=30, show_spinner="Loading payments...")
def load_payments() -> list[dict]:
    return get_queue_transactions()


def _sync_address() -> None:
    chosen = st.session_state.payment_id
    if chosen:
        st.query_params["id"] = chosen
    elif "id" in st.query_params:
        del st.query_params["id"]


def _forget() -> None:
    st.session_state.payment_id = ""
    _sync_address()


def _split_editor(t: dict) -> None:
    """Split this payment into parts. Each part is described in a few words and given an amount, the same as the
    Telegram bot: the words are saved as the payment's context, then sorted into categories by the classifier."""
    st.markdown("**Split this payment**")
    if st.session_state.pop("split_saved", None) == t["id"]:
        st.success("Split saved. Each part has been sorted into a category where the classifier could place it.")
    if note := st.session_state.pop("split_note", None):
        st.warning(note)
    st.caption("For a payment that covers more than one thing, e.g. a supermarket trip with toiletries and coffee. "
               "Describe each part in a few words and give its amount. Leave one amount blank and that part takes "
               "whatever is left. Each part is sorted into a category after you save.")
    current = get_split(t["id"])
    if current:
        names = {(o["parent_id"], o["subcategory_id"]): o["label"] for o in get_subcategory_options()}
        st.dataframe(pd.DataFrame([{
            "Part": l.get("context") or "—",
            "Category": names.get((l.get("parent_id"), l.get("subcategory_id")), "Unclassified"),
            "Amount": f"£{l['pence'] / 100:,.2f}",
        } for l in current]), hide_index=True, width="stretch")
    with st.form(f"split_form_{t['id']}"):
        rows = []
        for i in range(4):
            words_col, amount_col = st.columns([3, 2])
            with words_col:
                words = st.text_input(f"Part {i + 1}", key=f"split_words_{i}", placeholder="e.g. toiletries")
            with amount_col:
                amount = st.text_input(f"Amount {i + 1}", key=f"split_amt_{i}", placeholder="£")
            rows.append((words, amount))
        save_col, clear_col = st.columns(2)
        save = save_col.form_submit_button("Save split", type="primary", key="split_save")
        clear = clear_col.form_submit_button("Clear split", disabled=not current, key="split_clear")
    total = round(abs(float(t["amount"])) * 100)
    if save:
        try:
            parts = splits.lines_from_words(rows, total)
        except ValueError as e:
            st.error(str(e))
        else:
            con = dbf.get_con()
            context = "Split: " + ", ".join(p.context for p in parts)
            try:
                # The split and its context are one save: if either fails, neither is kept, so a retry can't
                # leave a duplicate split behind.
                event_id = splits.save_context_split(
                    con, t["id"], parts, "dashboard",
                    record=lambda c: record_context(c, t["id"], context, source="dashboard"))
            except ValueError as e:
                st.error(f"Couldn't save the split: {e}")
            except Exception:
                log.exception("Failed to save a split of %s", t["id"])
                st.error("Something went wrong saving the split. Nothing was saved, so you can try again.")
            else:
                with st.spinner("Sorting the parts into categories..."):
                    note = _sort_parts(con, t["id"], parts, event_id)
                st.session_state["split_saved"] = t["id"]
                if note:
                    st.session_state["split_note"] = note
                st.rerun()
    if clear:
        split_store.set_split(t["id"], [], source="dashboard")
        st.rerun()


def _sort_parts(con, transaction_id: str, parts: list, saved_event_id: int) -> str | None:
    """Run the classifier over a saved split's parts. Returns a note for the page if the parts stay unclassified
    (no Anthropic key, the sort failed, or the split was changed meanwhile). The split itself is already saved."""
    import app_config
    key = app_config.anthropic_key()
    if not key:
        return "No Anthropic key is set, so the parts are unclassified. Add one in Settings to sort them."
    try:
        import anthropic
        from split_classify import sort_saved_split
        placed = sort_saved_split(con, transaction_id, parts, "dashboard", anthropic.Anthropic(api_key=key),
                                  saved_event_id)
    except Exception:
        log.exception("Failed to sort the parts of %s", transaction_id)
        return "Saved, but sorting the parts failed. They're unclassified for now; check the log for why."
    if placed is None:
        return "The split was changed again while its parts were being sorted, so this sort wasn't kept."
    return None


def _refund_section(t: dict) -> None:
    """Refunds: a refund links to the payment it returns, and that nets the payment's spend. For money in, the
    likely payment is suggested to link to; for money out, the refunds already linked are listed."""
    con = dbf.get_con()
    tid = t["id"]
    st.markdown("**Refunds**")
    if t["amount"] > 0:
        link = refund_store.link_of(con, tid)
        if link:
            st.success(f"This is a refund of {_fmt(link['amount_pence'] / 100)} from "
                       f"“{link['description'] or 'an earlier payment'}”"
                       + (f" ({link['created_at']:%d %b %Y})" if link["created_at"] else "") + ".")
            if st.button("Unlink this refund", key=f"refund_unlink_{tid}"):
                refund_store.unlink(con, tid)
                st.rerun()
            return
        suggestion = refund_store.suggest(con, tid)
        if not suggestion:
            st.caption("Not linked to a payment. Refunds are matched to a payment from the same merchant "
                       f"within {refund_store.REFUND_WINDOW_DAYS} days.")
            return
        st.info(f"This may be a refund of {_fmt(suggestion['amount_pence'] / 100)} from "
                f"“{suggestion['description'] or 'an earlier payment'}” ({suggestion['created_at']:%d %b %Y}).")
        if st.button("Link to that payment", key=f"refund_link_{tid}", type="primary"):
            try:
                refund_store.link(con, tid, suggestion["original_txn_id"])
            except ValueError as e:
                st.error(str(e))
            else:
                st.rerun()
        return
    refunds = refund_store.refunds_of(con, tid)
    if not refunds:
        st.caption("No refunds linked to this payment.")
        return
    for r in refunds:
        st.write(f"Refunded {_fmt(r['amount_pence'] / 100)} on {r['created_at']:%d %b %Y} "
                 f"({r['description'] or 'refund'}).")


payments = load_payments()
by_id = {t["id"]: t for t in payments}
if st.session_state.get("payment_id") not in by_id:
    # Nothing picked yet (or it was deleted): open the one in the address, if any.
    wanted = st.query_params.get("id")
    st.session_state.payment_id = wanted if wanted in by_id else ""

st.selectbox("Payment", [""] + list(by_id), key="payment_id", on_change=_sync_address,
             format_func=lambda i: "Search your payments…" if not i else payment_label(by_id[i]))
_sync_address()

t = get_payment(st.session_state.payment_id) if st.session_state.payment_id else None
if not t:
    st.info("Pick a payment to see everything about it. The Queue page links here too.")
else:
    data = (t["raw_payload"] or {}).get("data", {})
    merchant = data.get("merchant") if isinstance(data.get("merchant"), dict) else {}
    counterparty = data.get("counterparty") if isinstance(data.get("counterparty"), dict) else {}
    st.subheader(f"{payee(t)} · {_fmt(float(t['amount']))}")
    st.caption(f"{t['created_at']:%A %d %B %Y, %H:%M} · {STATUS_LABELS[t['status']]} · {t['id']}")

    _split_editor(t)
    _refund_section(t)

    left, right = st.columns(2)
    with left:
        st.markdown("**From Monzo**")
        monzo = {
            "Description": data.get("description"),
            "Merchant": merchant.get("name"),
            "Merchant category": merchant.get("category"),
            "Payee": counterparty.get("name"),
            "Payee account": " ".join(x for x in (counterparty.get("sort_code"),
                                                  counterparty.get("account_number")) if x) or None,
            "Monzo category": data.get("category"),
            "Payment scheme": data.get("scheme"),
            "Currency": data.get("currency"),
            "Local amount": (f"{abs(data['local_amount']) / 100:,.2f} {data.get('local_currency', '')}"
                             if data.get("local_currency") and data.get("local_currency") != data.get("currency")
                             else None),
            "Settled": f"{t['settled_at']:%d %b %Y, %H:%M}" if t["settled_at"] else "Not yet",
            "Top-up": "Yes" if t["is_load"] else None,
        }
        st.dataframe(pd.DataFrame([(k, str(v)) for k, v in monzo.items() if v not in (None, "")],
                                  columns=["Field", "Value"]), hide_index=True, width="stretch")
    with right:
        st.markdown("**What it has now**")
        category = " › ".join(c for c in (t["llm_category"], t["llm_subcategory"]) if c)
        ours = {
            "Context": t["user_context"],
            "Category": category or None,
            "Categorised by": t["llm_model"],
            "Confidence": f"{float(t['llm_confidence']) * 100:.0f}%" if t["llm_confidence"] is not None else None,
            "Skipped": "Yes" if t["skipped"] else "No",
            "Received": f"{t['received_at']:%d %b %Y, %H:%M}",
            "Answered": f"{t['enriched_at']:%d %b %Y, %H:%M}" if t["enriched_at"] else "Not yet",
            "Categorised": f"{t['classified_at']:%d %b %Y, %H:%M}" if t["classified_at"] else "Not yet",
            "Times asked": t["times_asked"],
        }
        st.dataframe(pd.DataFrame([(k, str(v)) for k, v in ours.items() if v not in (None, "")],
                                  columns=["Field", "Value"]), hide_index=True, width="stretch")

    with st.container(border=True):
        payment_actions(t, "payment", after_delete=_forget)

    st.subheader("History")
    history = get_payment_history(t["id"])
    rows = []
    for h in history:
        what, detail = describe_event(h)
        rows.append({"When": h["at"], "What": what, "Detail": detail})
    st.dataframe(
        pd.DataFrame(rows), hide_index=True, width="stretch",
        height=min(35 * (len(rows) + 1) + 2, 520),
        column_config={"When": st.column_config.DatetimeColumn("When", format="D MMM YYYY, HH:mm:ss",
                                                                width="medium")},
    )
    call_rows = [(h["call_id"], describe_event(h)[0], h["at"]) for h in history if h.get("call_id")]
    if call_rows:
        c1, c2 = st.columns([4, 1], vertical_alignment="bottom")
        picked = c1.selectbox("A call to Claude about this payment", [c[0] for c in call_rows],
                              format_func=lambda i: next(f"{at:%d %b %Y, %H:%M} · {what}"
                                                         for cid, what, at in call_rows if cid == i),
                              key=f"payment_call_{t['id']}")
        if c2.button("Open it", width="stretch", help="Everything that went in and came out, and what it cost."):
            st.session_state.ai_open_call = picked
            st.switch_page("views/ai.py")

    with st.expander("Raw payload from Monzo"):
        st.json(t["raw_payload"])
