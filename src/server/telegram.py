import html
import app_config
import os
import re
import logging
import time

from zoneinfo import ZoneInfo

import requests

log = logging.getLogger(__name__)

# Times on a card are shown as you lived them.
LONDON = ZoneInfo("Europe/London")

# Waits between retries -- a name of its own, so tests can skip them.
_sleep = time.sleep

# Waits between attempts when Telegram can't be reached or is having a moment.
RETRY_WAITS = (1, 3)
# The longest Telegram's own "retry after" is honoured for; past that, give up.
MAX_RETRY_AFTER = 30


class TelegramSendError(Exception):
    """A card that didn't go out. Raised (rather than logged and dropped) by the
    sends whose callers record that a card was sent, so they don't record it
    and send it again later."""


class TelegramBot:
    def __init__(self):
        self.api_key = app_config.telegram_token()
        self.chat_id = os.getenv("TELEGRAM_CHAT_ID")

        if not self.api_key:
            raise ValueError("Missing TELEGRAM_BOT_TOKEN env variable")

        if not self.chat_id:
            raise ValueError("Missing TELEGRAM_CHAT_ID env variable")

    def _post(self, endpoint: str, payload: dict, attempts: int = 1 + len(RETRY_WAITS)) -> dict | None:
        """POST to the Telegram Bot API. Never raises — logs and returns None on
        any transport failure, non-200 response, or unparseable body.

        A failure that might pass (no connection, a timeout, Telegram's own 5xx,
        or a 429 asking to slow down) is tried again, up to `attempts` times. One
        that won't (a 4xx: the message itself is wrong) isn't."""
        url = f"https://api.telegram.org/bot{self.api_key}/{endpoint}"
        for attempt in range(attempts):
            last = attempt == attempts - 1
            try:
                response = requests.post(url, json=payload, timeout=10)
            except requests.RequestException as e:
                # requests puts the URL in its message, and the URL holds the bot token.
                reason = str(e).replace(self.api_key, "<token>")
                log.error(f"Telegram API request to {endpoint} failed (attempt {attempt + 1}/{attempts}): {reason}")
                if last:
                    return None
                _sleep(RETRY_WAITS[min(attempt, len(RETRY_WAITS) - 1)])
                continue
            try:
                data = response.json()
            except ValueError as e:
                data = None
                log.error(f"Telegram API {endpoint} returned unparseable response: {e}")
            if response.status_code == 429 and not last:
                wait = ((data or {}).get("parameters") or {}).get("retry_after", RETRY_WAITS[-1])
                if wait <= MAX_RETRY_AFTER:
                    log.warning(f"Telegram asked to slow down; retrying {endpoint} in {wait}s")
                    _sleep(wait)
                    continue
            if response.status_code >= 500 and not last:
                log.warning(f"Telegram API {endpoint} returned {response.status_code}; retrying")
                _sleep(RETRY_WAITS[min(attempt, len(RETRY_WAITS) - 1)])
                continue
            if response.status_code != 200:
                log.error(f"Telegram API {endpoint} returned {response.status_code}: {response.text}")
            if isinstance(data, dict) and not data.get("ok"):
                log.error(f"Telegram API {endpoint} rejected payload: {data}")
            return data
        return None

    def _send_tracked(self, payload: dict) -> dict:
        """sendMessage for a card whose sending is recorded: raises
        TelegramSendError if it didn't go out, after the retries."""
        data = self._post("sendMessage", payload)
        if not (isinstance(data, dict) and data.get("ok")):
            raise TelegramSendError(f"Telegram didn't take the message: {(data or {}).get('description', 'no answer')}")
        return data

    def send_message(self, chat_id: int, text: str, reply_markup: dict | None = None):
        payload = {"chat_id": chat_id, "text": text, "parse_mode": "HTML"}
        if reply_markup:
            payload["reply_markup"] = reply_markup
        self._post("sendMessage", payload)

    def send_chat_action(self, chat_id: int, action: str = "typing"):
        """The "typing…" indicator: lasts about five seconds, or until a message
        is sent. One attempt only -- a missed indicator doesn't matter."""
        self._post("sendChatAction", {"chat_id": chat_id, "action": action}, attempts=1)

    def send_alert(self, chat_id: int, title: str, message: str):
        """A "the pipeline can't do its job" notice from the local side -- out of
        Anthropic credit, a rejected key, a check that couldn't run. Escaped
        because the text comes from the caller, and Telegram rejects the whole
        message over a stray '<' in HTML mode."""
        self.send_message(chat_id, f"⚠️ <b>{html.escape(title)}</b>\n\n{html.escape(message)}")

    def send_skip_confirm(self, chat_id: int, transaction_id: str):
        data = self._post("sendMessage", {
            "chat_id": chat_id,
            "text": f"Skip this transaction?\n\n<code>{transaction_id}</code>",
            "parse_mode": "HTML",
            "reply_markup": {
                "inline_keyboard": [[
                    {"text": "✅ Yes, skip", "callback_data": f"skip_do:{transaction_id}"},
                    {"text": "❌ Cancel",    "callback_data": "skip_cancel"},
                ]]
            }
        })
        if data and data.get("ok"):
            return data["result"]["message_id"]
        return None

    def delete_message(self, chat_id: int, message_id: int):
        self._post("deleteMessage", {"chat_id": chat_id, "message_id": message_id})

    def ack_callback(self, callback_query_id: str):
        # Only clears the button's spinner, and has to be quick: no retries.
        self._post("answerCallbackQuery", {"callback_query_id": callback_query_id}, attempts=1)




    def send_taxonomy_intro(self, chat_id: int, count: int, follow_up: int = 0):
        """The entry card. Sent once before the individual proposal cards so a
        burst of category questions arrives with an explanation rather than
        appearing out of nowhere a month after the last one."""
        if follow_up:
            text = (
                f"⏰ <b>Still waiting on {count} category suggestion"
                f"{'s' if count != 1 else ''}</b>\n\n"
                "No rush — they'll keep until you decide. Nothing changes unless you approve."
            )
        else:
            text = (
                "🗂 <b>Monthly taxonomy review</b>\n\n"
                f"I looked over your existing categories and found <b>{count}</b> "
                f"group{'s' if count != 1 else ''} of transactions that may deserve "
                "a category of their own.\n\n"
                "Each card below shows what it found and why. "
                "<b>Approving moves only the transactions listed on that card</b> — "
                "denying changes nothing at all."
            )
        self.send_message(chat_id, text)

    def send_taxonomy_proposal(self, chat_id: int, proposal: dict):
        """One card per proposed category, carrying its own evidence so the
        decision can be made from the notification without opening anything."""
        examples = proposal.get("examples") or []
        count = proposal["evidence_count"]
        plural = "s" if count != 1 else ""
        is_move = proposal.get("action") == "move"
        # A move reassigns into a category the user already has, so it must not
        # read as "a new category" -- that is a materially different decision.
        if is_move:
            heading = f"↪️ Move into <b>{proposal['proposed_sub']}</b>"
        else:
            heading = f"🏷 New category: <b>{proposal['proposed_sub']}</b>"
        if is_move:
            target = proposal["proposed_sub"]
            where = f" (in {proposal['target_parent']})" if proposal.get("target_parent") else ""
            action_line = (
                f"Would move <b>{count}</b> transaction{plural} from "
                f"<b>{proposal['source_sub']}</b> into your existing "
                f"<b>{target}</b>{where}."
            )
        else:
            action_line = (
                f"Would split <b>{count}</b> transaction{plural} out of "
                f"<b>{proposal['source_sub']}</b> (in {proposal['parent_name']}) "
                f"into a new category."
            )
        lines = [heading, "", f"<i>{proposal['rationale']}</i>", "", action_line]
        if examples:
            lines.append("")
            lines.append("<b>For example:</b>")
            lines += [f"  • {e}" for e in examples]
        return self._send_tracked({
            "chat_id": chat_id,
            "text": "\n".join(lines),
            "parse_mode": "HTML",
            "reply_markup": {"inline_keyboard": [[
                {"text": "✅ Approve", "callback_data": f"taxprop:approve:{proposal['local_id']}"},
                {"text": "❌ Deny", "callback_data": f"taxprop:deny:{proposal['local_id']}"},
            ]]},
        })

    def send_category_proposal(self, chat_id: int, proposal: dict):
        """Sent when Pass 1/2/3 of the real-time classifier can't cleanly place
        a transaction. Offers up to a few candidate placements as individual
        buttons -- a new parent, a stretch-fit into an existing one, maybe a
        different existing subcategory -- so the user picks instead of the
        classifier having to commit to one guess. Unlike the monthly review
        this can fire on a single transaction -- there's no cluster-size
        minimum. Until answered, the transaction(s) below stay unclassified
        rather than being filed under the nearest existing name."""
        examples = proposal.get("examples") or []
        options = proposal["options"]
        n = proposal["txn_count"]
        plural = "s" if n != 1 else ""
        numbers = ["1️⃣", "2️⃣", "3️⃣"]
        # A second-look card (placement_judge.py) isn't asking for a new category:
        # it questions where something was ALREADY going to be filed, and one of
        # its options is "leave it where it was".
        second_look = any(o.get("judge") for o in options)

        if second_look:
            lines = ["🔍 <b>Second look</b>", "", f"<b>{n}</b> transaction{plural} may be filed in the wrong place:"]
        else:
            lines = ["🗂 <b>New category needed</b>", "", f"Waiting to classify <b>{n}</b> transaction{plural}:"]
        # A resent card (follow_up_tg.run_category_follow_ups): say so, and on the
        # last one that it won't be asked again -- it just waits until answered.
        if proposal.get("follow_up"):
            reminder = ("⏰ <i>Last reminder: this one won't come up again, it just waits until you pick.</i>"
                        if proposal.get("last_reminder") else "⏰ <i>Reminder: still waiting for you.</i>")
            lines = [reminder, ""] + lines
        lines += [f"  • {e}" for e in examples[:4]]
        if second_look:
            # Say where it sits NOW. The "keep it" option names it, but only as one
            # choice among two -- you shouldn't have to work out which option is
            # the current placement to see what is supposedly wrong with it.
            current = next((o for o in options if o.get("is_original")), None)
            if current:
                lines += ["", f"Currently filed under: <b>{current['parent_name']} › {current['subcategory_name']}</b>"]
            lines += ["", "Pick where it belongs, ask for different options, or skip:"]
        else:
            lines += ["", "Pick whichever fits, ask for different options, or deny them all:"]

        buttons = []
        for i, opt in enumerate(options):
            num = numbers[i] if i < len(numbers) else f"{i + 1}."
            icon = "↩️" if opt.get("is_original") else ("🆕" if opt["parent_is_new"] else "📁")
            label = f"{opt['parent_name']} › {opt['subcategory_name']}"
            lines.append(f"\n{num} {icon} <b>{label}</b>\n{opt['rationale']}")
            buttons.append([{
                "text": f"{num} ↩️ Keep in {label}" if opt.get("is_original") else f"{num} {label}",
                "callback_data": f"catprop:select:{proposal['local_id']}:{i}",
            }])
        buttons.append([{
            "text": "🔄 Neither — try again" if second_look else "🔄 None of these — try again",
            "callback_data": f"catprop:regenerate:{proposal['local_id']}",
        }])
        buttons.append([{
            "text": "❌ Skip — no change" if second_look else "❌ Give up — leave unclassified",
            "callback_data": f"catprop:denyall:{proposal['local_id']}",
        }])
        # A second-look card can be about history that is still classified where it
        # is, so "stay unclassified" would be wrong there.
        lines += ["", "Nothing changes until you choose." if second_look else "Until you decide, these stay unclassified."]

        return self._send_tracked({
            "chat_id": chat_id,
            "text": "\n".join(lines),
            "parse_mode": "HTML",
            "reply_markup": {"inline_keyboard": buttons},
        })

    def send_rule_suggestion(self, chat_id: int, suggestion: dict):
        """Sent when the local pipeline finds a (merchant/counterparty,
        category, subcategory) pattern that has repeated 5+ times with zero
        disagreement -- offers to turn it into a Rule so future transactions
        from the same merchant classify themselves without a card ever going
        out at all."""
        field_label = "Merchant" if suggestion["match_field"] == "merchant_name" else "Counterparty"
        lines = [
            "💡 <b>Rule suggestion</b>",
            "",
            f"<b>{suggestion['txn_count']}</b> transactions from {field_label.lower()} "
            f"<b>{html.escape(suggestion['match_value'])}</b> have always been categorized as "
            f"<b>{html.escape(suggestion['category'])} › {html.escape(suggestion['subcategory'])}</b>.",
        ]
        # A rule that only files the payment has no context to give: no line saying "".
        if suggestion.get("auto_context"):
            lines += ["", f'Suggested context: "{html.escape(suggestion["auto_context"])}"']
        if suggestion.get("llm_reasoning"):
            lines += ["", f"🤖 {html.escape(suggestion['llm_reasoning'])}"]
        lines += ["", "Create a rule so future ones skip the card and go straight to that category?"]
        return self._send_tracked({
            "chat_id": chat_id,
            "text": "\n".join(lines),
            "parse_mode": "HTML",
            "reply_markup": {"inline_keyboard": [[
                {"text": "✅ Create rule", "callback_data": f"rulesug:approve:{suggestion['id']}"},
                {"text": "❌ No thanks", "callback_data": f"rulesug:deny:{suggestion['id']}"},
            ]]},
        })

    def send_card(self, payload, follow_up: int = 0, quick_categories: list[dict] | None = None):
        from datetime import datetime
        data = payload['data']
        log.info(f"send_card for {data['id']}: received quick_categories={quick_categories!r}")

        currency_symbols = {
            "GBP": "£", "USD": "$", "EUR": "€", "JPY": "¥",
            "CAD": "CA$", "AUD": "A$", "CHF": "Fr", "SEK": "kr",
            "NOK": "kr", "DKK": "kr", "SGD": "S$", "HKD": "HK$",
        }
        currency = data.get('currency', 'GBP')
        symbol = currency_symbols.get(currency, currency + " ")

        amount_pence = data['amount']
        prefix = "-" if amount_pence < 0 else "+"
        amount_str = f"{prefix}{symbol}{abs(amount_pence) / 100:.2f}"

        merchant = data.get('merchant')
        is_merchant = isinstance(merchant, dict)
        emoji = merchant.get('emoji', '💸') if is_merchant else '💸'
        merchant_name = merchant.get('name') if is_merchant else None

        created = re.sub(r'\.(\d+)', lambda m: '.' + (m.group(1) + '000000')[:6], data['created'].replace("Z", "+00:00"))
        dt = datetime.fromisoformat(created).astimezone(LONDON)
        date_str = dt.strftime("%d %b %Y · %H:%M")

        counterparty = data.get('counterparty')
        is_counterparty = isinstance(counterparty, dict)

        counterparty_name = counterparty.get('name') if is_counterparty else None
        merchant_category = merchant.get('category', '').replace('_', ' ').capitalize() if is_merchant else None
        transaction_category = data.get('category', '').replace('_', ' ').capitalize()
        settled = "Settled" if data.get('settled') else "Pending"

        addr = merchant.get('address', {}) if is_merchant else {}
        location_parts = [p for p in [
            addr.get('address'), addr.get('city'),
            addr.get('postcode'), addr.get('region'), addr.get('country')
        ] if p]
        location = ", ".join(location_parts)

        lines = []
        if follow_up > 0:
            follow_up_labels = {1: "1 hour", 2: "1 day", 3: "2 days"}
            lines += [
                f"⏰ <b>Reminder — {follow_up_labels.get(follow_up, f'#{follow_up}')} ago, still unenriched</b>",
                "",
            ]

        lines += [
            f"{emoji} {'🔴' if amount_pence < 0 else '🟢'} <b>{amount_str}</b>",
            "",
        ]

        if merchant_name:
            lines.append(f"🏪 <b>Merchant</b>: {merchant_name}")
        if counterparty_name:
            lines.append(f"👤 <b>Counterparty</b>: {counterparty_name}")
            if counterparty.get('sort_code') and counterparty.get('account_number'):
                lines.append(f"🏦 <b>Bank</b>: {counterparty['sort_code']} · {counterparty['account_number']}")

        lines.append(f"📝 <b>Description</b>: {data.get('description', '—')}")
        if merchant_category:
            lines.append(f"🏷 <b>Merchant Category</b>: {merchant_category}")
        lines.append(f"📂 <b>Transaction Category</b>: {transaction_category or '—'}")
        lines += [
            f"💱 <b>Currency</b>: {currency}",
            f"📋 <b>Status</b>: {settled}",
            f"🕐 <b>Created</b>: {date_str}",
        ]

        if data.get('settled'):
            settled_str = re.sub(r'\.(\d+)', lambda m: '.' + (m.group(1) + '000000')[:6], data['settled'].replace("Z", "+00:00"))
            settled_dt = datetime.fromisoformat(settled_str).astimezone(LONDON)
            lines.append(f"✅ <b>Settled</b>: {settled_dt.strftime('%d %b %Y · %H:%M')}")

        if location:
            lines.append(f"📍 <b>Location</b>: {location}")

        lines += [
            "",
            f"🔖 <b>ID</b>: <code>{data['id']}</code>",
        ]

        text = "\n".join(lines)

        keyboard_rows = []
        row = []
        for qc in (quick_categories or []):
            row.append({"text": qc["subcategory"], "callback_data": f"qcat:{data['id']}:{qc['id']}"})
            if len(row) == 3:
                keyboard_rows.append(row)
                row = []
        if row:
            keyboard_rows.append(row)
        keyboard_rows.append([
            {"text": "✏️ Enrich", "callback_data": f"enrich:{data['id']}"},
            {"text": "✂️ Split", "callback_data": f"split:{data['id']}"},
            {"text": "⏭ Skip", "callback_data": f"skip_confirm:{data['id']}"},
        ])

        payload_send = {
            "chat_id": self.chat_id,
            "text": text,
            "parse_mode": "HTML",
            "reply_markup": {
                "inline_keyboard": keyboard_rows
            }
        }
        return self._send_tracked(payload_send)




if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    bot = TelegramBot()