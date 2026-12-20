"""The bot's button handling, apart from splitting (split_flow.py): enrich, skip, and the quick categories.
main.py routes each button tap here; this module does the work and sends the replies.

main.py sets `bot` at start-up.
"""
import asyncio
import html
import logging

from server_db import get_con, insert_with_next_id, now, payload, record_context, subcategory, subcategory_id
import bot_commands
import split_flow
import subscription_alerts  # in src/pipeline

log = logging.getLogger("server")
_sessions: dict = {}       # chat -> the enrich session in progress
_pending_skips: dict = {}  # chat -> a skip waiting for confirmation
SESSION_TIMEOUT = 180  # seconds


async def _enrich_timeout(bot, chat_id: int, transaction_id: str):
    await asyncio.sleep(SESSION_TIMEOUT)
    session = _sessions.get(chat_id)
    if session and session.get("transaction_id") == transaction_id:
        del _sessions[chat_id]
        if bot:
            bot.send_message(chat_id, "⏱ Enrich session expired. Tap ✏️ Enrich again when ready.")


async def _skip_timeout(bot, chat_id: int, message_id: int):
    await asyncio.sleep(SESSION_TIMEOUT)
    _pending_skips.pop(chat_id, None)
    if bot and message_id:
        bot.delete_message(chat_id, message_id)


HEARTBEAT_EVERY = 15 * 60   # seconds between checks that the worker is still running


def _display(data: dict, fallback: str) -> str:
    merchant = (data.get("merchant") or {}).get("name") or ""
    counterparty = (data.get("counterparty") or {}).get("name") or ""
    return merchant or counterparty or data.get("description") or fallback


def _txn_short_label(con, transaction_id: str) -> str:
    """One line identifying a transaction in a chat message -- merchant (or
    counterparty, or description, whichever is actually populated) plus the
    signed amount, so "Enriching tx_0000..." doesn't leave the user guessing
    which of several pending transactions they just tapped."""
    stored = payload(con, transaction_id)
    if not stored:
        return transaction_id
    data = stored.get("data", {})
    amount_pence = data.get("amount", 0)
    sign = "-" if amount_pence < 0 else "+"
    return f"{_display(data, transaction_id)} · {sign}£{abs(amount_pence) / 100:.2f}"


def handle(cq, bot, con, ask_chats) -> None:
    """One button tap, from the webhook. The bot, the database connection and the Ask chats are main's, passed in."""
    chat_id = cq.from_user.id
    bot.ack_callback(cq.id)

    if cq.data and cq.data.startswith("enrich:"):
        transaction_id = cq.data.split(":", 1)[1]
        if chat_id in _sessions:
            _sessions[chat_id].get("timeout_task") and _sessions[chat_id]["timeout_task"].cancel()
        task = asyncio.create_task(_enrich_timeout(bot, chat_id, transaction_id))
        _sessions[chat_id] = {"transaction_id": transaction_id, "timeout_task": task}
        label = _txn_short_label(con, transaction_id)
        bot.send_message(chat_id, f"Enriching <b>{html.escape(label)}</b>\n\nWhat was this transaction? Send a one-line description.")

    elif cq.data and cq.data.startswith("skip_confirm:"):
        transaction_id = cq.data.split(":", 1)[1]
        if chat_id in _pending_skips:
            _pending_skips[chat_id].get("timeout_task") and _pending_skips[chat_id]["timeout_task"].cancel()
        message_id = bot.send_skip_confirm(chat_id, transaction_id)
        task = asyncio.create_task(_skip_timeout(bot, chat_id, message_id))
        _pending_skips[chat_id] = {"message_id": message_id, "timeout_task": task}

    elif cq.data and cq.data.startswith("skip_do:"):
        transaction_id = cq.data.split(":", 1)[1]
        if chat_id in _pending_skips:
            _pending_skips[chat_id].get("timeout_task") and _pending_skips[chat_id]["timeout_task"].cancel()
            del _pending_skips[chat_id]
        try:
            record_context(con, transaction_id, "Skipped", skipped=True, source="telegram")
            log.info(f"Transaction skipped via Telegram: {transaction_id}")
        except Exception as e:
            log.error(f"Failed to skip transaction {transaction_id}: {e}", exc_info=True)
            bot.send_message(chat_id, "Something went wrong. Try again.")
            return
        bot.send_message(chat_id, "⏭ Skipped.")

    elif cq.data and cq.data.startswith("taxprop:"):
        # Only the decision is recorded here. Creating the category and
        # moving the transactions happens on the next pipeline run.
        _, decision, proposal_id = cq.data.split(":", 2)
        try:
            con = con
            row = con.execute(
                "SELECT proposed_sub, status FROM taxonomy_proposals WHERE id = %s", [int(proposal_id)]
            ).fetchone()
            if not row:
                bot.send_message(chat_id, "That suggestion has expired.")
                return
            proposed_sub, current = row
            if current != "pending":
                bot.send_message(chat_id, f"Already {current}: <b>{proposed_sub}</b>")
                return
            con.execute(
                "UPDATE taxonomy_proposals SET status = %s, decided_at = %s WHERE id = %s",
                ["approved" if decision == "approve" else "denied", now(), int(proposal_id)]
            )
        except Exception as e:
            log.error(f"Failed to record taxonomy decision {proposal_id}: {e}", exc_info=True)
            bot.send_message(chat_id, "Something went wrong. Try again.")
            return
        if decision == "approve":
            bot.send_message(
                chat_id,
                f"✅ Approved <b>{proposed_sub}</b>.\n\n"
                "It'll be created and the listed transactions moved on the next run, within the hour."
            )
        else:
            bot.send_message(
                chat_id,
                f"❌ Denied <b>{proposed_sub}</b>. Nothing changed, and it won't be suggested again."
            )
        log.info(f"Taxonomy proposal {proposal_id} ({proposed_sub}) {decision}d via Telegram")

    elif cq.data and cq.data.startswith("catprop:"):
        # catprop:select:<id>:<option_index>, catprop:regenerate:<id>, or
        # catprop:denyall:<id>. Only the decision is recorded here --
        # creating a category or asking Claude for fresh options happens on
        # the next pipeline run.
        parts = cq.data.split(":")
        action = parts[1]
        proposal_id = int(parts[2])
        option_index = int(parts[3]) if action == "select" else None
        try:
            con = con
            row = con.execute(
                "SELECT options, status FROM category_proposals WHERE id = %s", [proposal_id]
            ).fetchone()
            if not row:
                bot.send_message(chat_id, "That suggestion has expired.")
                return
            options, current = row
            if current != "pending":
                bot.send_message(chat_id, f"Already {current}.")
                return
            if action == "select":
                con.execute(
                    "UPDATE category_proposals SET status = 'selected', selected_option = %s, decided_at = %s WHERE id = %s",
                    [option_index, now(), proposal_id]
                )
            elif action == "regenerate":
                # Recorded as "denied", but regenerate_requested keeps these
                # options off the permanent denied-name blocklist, since
                # asking for something different isn't a verdict that these
                # were wrong -- and it keeps the hold on the transactions
                # until the fresh proposal takes them over.
                con.execute(
                    "UPDATE category_proposals SET status = 'denied', regenerate_requested = TRUE, decided_at = %s WHERE id = %s",
                    [now(), proposal_id]
                )
            else:
                con.execute(
                    "UPDATE category_proposals SET status = 'denied', decided_at = %s WHERE id = %s",
                    [now(), proposal_id]
                )
        except Exception as e:
            log.error(f"Failed to record category decision {proposal_id}: {e}", exc_info=True)
            bot.send_message(chat_id, "Something went wrong. Try again.")
            return
        if action == "select":
            chosen = options[option_index]
            bot.send_message(
                chat_id,
                f"✅ Selected <b>{chosen['parent_name']} › {chosen['subcategory_name']}</b>.\n\n"
                "It'll be created and the waiting transaction(s) classified on the next run."
            )
        elif action == "regenerate":
            bot.send_message(chat_id, "🔄 Got it — you'll get a fresh set of options on the next run.")
        else:
            bot.send_message(
                chat_id,
                "❌ None of these. Those transaction(s) will be reconsidered on the next run with "
                "these ideas ruled out."
            )
        log.info(
            f"Category proposal {proposal_id} {action}"
            + (f" (option {option_index})" if action == "select" else "") + " via Telegram"
        )

    elif cq.data and cq.data.startswith("rulesug:"):
        _, action, sid = cq.data.split(":", 2)
        suggestion_id = int(sid)
        try:
            con = con
            row = con.execute(
                "SELECT match_field, match_value, auto_context, status, category, subcategory FROM rule_suggestions WHERE id = %s",
                [suggestion_id]
            ).fetchone()
            if not row:
                bot.send_message(chat_id, "That suggestion no longer exists.")
                return
            match_field, match_value, auto_context, current, category, subcategory_name = row
            if current != "pending":
                bot.send_message(chat_id, f"Already {current}.")
                return
            if action == "approve":
                # The placement is fixed, not left to the classifier: the
                # pattern was never once categorized differently, and was
                # judged single-purpose before being suggested at all.
                sub_id = subcategory_id(con, category, subcategory_name)
                if sub_id is None:
                    bot.send_message(
                        chat_id,
                        f"<b>{html.escape(category)} › {html.escape(subcategory_name)}</b> doesn't exist any "
                        "more, so no rule was made. It'll be suggested again if it still fits."
                    )
                    con.execute("DELETE FROM rule_suggestions WHERE id = %s", [suggestion_id])
                    return
                insert_with_next_id(
                    con,
                    """INSERT INTO rules (id, name, match_field, match_type, match_value, auto_context, subcategory_id)
                       VALUES ((SELECT COALESCE(MAX(id), 0) + 1 FROM rules), %s, %s, 'exact', %s, %s, %s) RETURNING id""",
                    [f"Suggested: {match_value}", match_field, match_value, auto_context, sub_id], "rules",
                )
                con.execute(
                    "UPDATE rule_suggestions SET status = 'approved', decided_at = %s WHERE id = %s",
                    [now(), suggestion_id]
                )
            else:
                con.execute(
                    "UPDATE rule_suggestions SET status = 'denied', decided_at = %s WHERE id = %s",
                    [now(), suggestion_id]
                )
        except Exception as e:
            log.error(f"Failed to record rule suggestion decision {suggestion_id}: {e}", exc_info=True)
            bot.send_message(chat_id, "Something went wrong. Try again.")
            return
        if action == "approve":
            bot.send_message(
                chat_id,
                f"✅ Rule created — <b>{html.escape(match_value)}</b> will go straight to "
                f"<b>{html.escape(category)} › {html.escape(subcategory_name)}</b> from now on."
            )
        else:
            bot.send_message(chat_id, "👍 Won't suggest that one again.")
        log.info(f"Rule suggestion {suggestion_id} {action}d via Telegram")

    elif cq.data and cq.data.startswith(split_flow.PREFIXES):
        split_flow.callback(chat_id, cq.data)

    elif cq.data and cq.data.startswith("qcat:"):
        # qcat:<transaction>:<subcategory id>. The id rather than a position
        # in a list, so a tap files exactly what the button said even if the
        # quick categories have changed since the card was sent.
        _, transaction_id, sub = cq.data.split(":", 2)
        if chat_id in _sessions:
            _sessions[chat_id].get("timeout_task") and _sessions[chat_id]["timeout_task"].cancel()
            del _sessions[chat_id]
        try:
            con = con
            found = subcategory(con, int(sub))
            if not found:
                bot.send_message(chat_id, "That category doesn't exist any more. Tap ✏️ Enrich instead.")
                return
            _, category, subcategory_name = found
            # The same "Category - Subcategory" a quick-tap has always
            # written; the pipeline files it from that, after the placement
            # judge has had its look.
            context = f"{category} - {subcategory_name}"
            record_context(con, transaction_id, context, source="telegram")
            log.info(f"Transaction quick-categorized via Telegram: {transaction_id} -> {context}")
        except Exception as e:
            log.error(f"Failed to quick-categorize transaction {transaction_id}: {e}", exc_info=True)
            bot.send_message(chat_id, "Something went wrong. Try again.")
            return
        bot.send_message(chat_id, f"✅ Saved as {category} → {subcategory_name}")

    elif cq.data and cq.data.startswith("budgetprop:"):
        # budgetprop:set|no:<token> -- a budget the /ask agent proposed (ask_tg.py).
        _, action, token = cq.data.split(":", 2)
        bot.send_message(chat_id, ask_chats.resolve(chat_id, token, action))

    elif cq.data and cq.data.startswith("subprice:"):
        # subprice:set|keep:<sub id>:<old pence>:<new pence> -- a price that has repeated (subscription_alerts.py).
        _, action, sub_id, old, new = cq.data.split(":")
        try:
            reply = subscription_alerts.answer_price(con, int(sub_id), action, int(old), int(new))
        except Exception as e:
            log.error(f"Failed to answer a subscription price question: {e}", exc_info=True)
            reply = "Something went wrong. Try again."
        bot.send_message(chat_id, reply)

    elif cq.data and cq.data.startswith(bot_commands.CALLBACK_PREFIXES):
        # subend:<sub id> from /subs, setbudget:... from /setbudget (bot_commands.py).
        bot.send_message(chat_id, bot_commands.callback(cq.data))

    elif cq.data == "skip_cancel":
        if chat_id in _pending_skips:
            _pending_skips[chat_id].get("timeout_task") and _pending_skips[chat_id]["timeout_task"].cancel()
            del _pending_skips[chat_id]
        bot.send_message(chat_id, "Cancelled.")
