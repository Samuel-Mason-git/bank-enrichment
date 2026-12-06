# Telegram

[← Back to the README](../../README.md)

The bot talks only to your own chat (`TELEGRAM_CHAT_ID`). Anyone else who messages it is ignored.

## Commands

| Command | What it does |
|---|---|
| `/ask <question>` | Asks the Ask agent about your money, e.g. `/ask how much did I spend this week?`. A follow-up within the chat timeout carries on the conversation. See [Ask](../money/ask.md). |
| `/ask` on its own | Starts a fresh chat. |
| `/budget` | This month's budgets, including subscriptions still due and what's free to spend: the text, and a chart of the bars in one message when the text fits a photo caption (1,024 characters). Otherwise the chart comes first, then the text. See [Budgets](../money/budgets.md). |
| `/health` | Is the app working: the server answers, the database is reachable, when the last Monzo payment arrived, how the last worker run went, and whether the Claude key is set. It never calls Claude or Monzo, so it costs nothing. A line starts with ⚠️ when something needs a look. |
| `/help` | The commands, and what a plain message does. |

`/ask` and `/budget` can be switched off, or their timings changed, on the Settings page's Ask and Budgets tabs.

## Plain messages

A plain message (anything that isn't a command) answers the payment the bot has just asked about: a sentence of context, or Skip. A category button is the same as typing that category as the context. See [Asking at the point of purchase](point-of-purchase.md).

## Splitting a payment

Some payments cover more than one category: a supermarket trip with toiletries and coffee, say. On the card, tap **✂️ Split**, then:

Every message shows the payment, the parts so far and what's left.

1. **Pick the first category.** Tap one of the suggestions: the merchant's own categories come first, then the ones used in recent splits. To find another, type part of its name (for example `groc`) and send it. The bot lists the matches as buttons. If there are more than eight, **Show more** pages through them.
2. **Say how much of the payment it is.** Tap an amount (£5, £10, £20, or **All** of what's left), or type one and send it, for example `12.50`. Only amounts that fit what's left are offered as buttons.
3. **Add another part**, or tap **The rest goes to one category** to give the remainder to the last one.
4. **Confirm.** The bot shows every part and its amount. Tap **✅ Confirm** to save, or **Cancel** to change nothing.

Made a mistake? **Undo last part** takes the last part back, and you choose its category again. It's offered once there's a part, and at the confirm step.

The parts have to add up to the payment exactly. A split you start and don't finish expires after ten minutes, and nothing is saved. The dashboard's payment page does the same thing, with the same checks.

## Messages the bot sends you

- **A payment question** for each payment no rule covers, with quick taps for that merchant's usual categories.
- **Budget messages and alerts**, on the days you choose in Settings → Budgets.
- **Weekly and monthly summaries**. See [Summaries](../money/summaries.md).
- **Unusual payments and subscription changes**, from the Alerts tab. See [Point of purchase](point-of-purchase.md#unusual-payments) and [Subscriptions](subscriptions.md#alerts).
- **Failure alerts** when Claude calls fail. See [Failure alerts](../classification/failure-alerts.md).
- **The worker has stopped running**, if a scheduled run (hourly, 08:00 to 22:00 London time) hasn't
  started half an hour after it was due. The server checks every 15 minutes, tells you once, with the
  commands to look at it, and once more when runs start again. Nothing is expected overnight, so the
  quiet hours never set it off.
- **Category and rule decisions** that need your approval. See [New categories](../classification/new-categories.md) and [Rules](rules.md).

## Setting it up

The setup command registers the webhook ([SETUP.md](../../SETUP.md), step 2). The optional `/setcommands` step in [SETUP.md](../../SETUP.md#registering-the-telegram-webhook-by-hand) makes `/ask`, `/budget`, `/health` and `/help` appear as you type.
