# Telegram

[← Back to the README](../../README.md)

The bot talks only to your own chat (`TELEGRAM_CHAT_ID`). Anyone else who messages it is ignored.

## Commands

| Command | What it does |
|---|---|
| `/budget` | This month's budgets, including subscriptions still due and what's free to spend, and money in: this month's income against all your spending, your budgets as a share of your last pay, and the next payday with what usually goes out before it. The text, and a chart of the bars in one message when the text fits a photo caption (1,024 characters). Otherwise the chart comes first, then the text. See [Budgets](../money/budgets.md). |
| `/spent <what>` | One category, subcategory or merchant: this month so far against last month by the same day, all of last month, the average of the last three months, and the latest five payments. A category named exactly wins, then the only category whose name contains what you typed (`/spent take` finds Takeaway), then any payee containing it (`/spent tesco`). If several categories fit, it lists them to choose from. Spending only, split payments by their parts. |
| `/week`, `/week last` | This week's summary so far (Monday to today), or last week's: the same text and chart as the weekly summary. It isn't recorded as sent, so the scheduled summary still comes. See [Summaries](../money/summaries.md). |
| `/year`, `/year last` | The year in review so far, or last year's: spend, income and what was put away (each as a share of income), the months that cost most and least, the top categories and places, and how the payments got their context, with a chart of each month. Not recorded as sent. |
| `/month`, `/month last` | This month's summary so far, or last month's, with the budget lines (last month's use the budgets it had) and a spending-by-category chart. Not recorded as sent either. |
| `/payday` | The next payday (an estimate, from the usual day your pay arrives), your last pay, what's gone out since, and about how much more usually goes out before payday, with the subscriptions due before then. It needs pay on about the same day for three months; the forecast of what's still to go needs three full pay cycles at your current pay. Spending only. |
| `/upcoming`, `/upcoming 7` | Subscriptions and set payments expected in the next 30 days (or the number of days you give, up to 90), with their estimated dates and the total. One that's late is listed as "not in yet". It also names any with no payment seen (so no date) and any that missed their last two. Dates come from each subscription's last payment. See [Subscriptions](subscriptions.md). |
| `/subs` | Your active subscriptions, biggest first, and what they cost a month and a year. Each has a button: tap one you've cancelled to switch it off. It stays on the Subscriptions page, switched off, and you can switch it back on there. |
| `/unusual` | Payments in the last 30 days well above what that merchant usually costs, by the same test as the unusual-payment alert, with your Alerts-tab settings. It works even with the alert switched off. See [Point of purchase](point-of-purchase.md#unusual-payments). |
| `/review` | How many payments are waiting for your answer, and the oldest one's card again, with its quick taps, Skip and Split. Answer it, then send `/review` for the next. Sending it doesn't count as a follow-up, so the follow-up schedule is unchanged. It also says how many are waiting for the classifier or for a new-category decision. |
| `/setbudget <category> <amount>` | Sets a category's monthly budget, for example `/setbudget groceries 300` or `/setbudget Food & Drink £1,250`. The bot shows the current budget and the suggested amount, and nothing changes until you tap **Set it**. `/setbudget groceries off` removes a budget, also after a tap. Either counts from this month on: past months keep the budgets they had. Only spending categories, £1 to £100,000. |
| `/ask <question>` | Asks the Ask agent about your money, e.g. `/ask how much did I spend this week?`. A follow-up within the chat timeout carries on the conversation. See [Ask](../money/ask.md). |
| `/ask` on its own | Starts a fresh chat. |
| `/health` | Is the app working: the server answers, the database is reachable, when the last Monzo payment arrived, how the last worker run went, and whether the Claude key is set. It never calls Claude or Monzo, so it costs nothing. A line starts with ⚠️ when something needs a look. |
| `/help` | The commands, and what a plain message does. |

<img src="../images/telegram-spent.gif" width="300" alt="/spent groceries"> <img src="../images/telegram-upcoming.gif" width="300" alt="/upcoming"> <img src="../images/telegram-payday.gif" width="300" alt="/payday">

<img src="../images/telegram-subs.gif" width="300" alt="/subs"> <img src="../images/telegram-review.gif" width="300" alt="/review"> <img src="../images/telegram-health.gif" width="300" alt="/health">

<img src="../images/telegram-unusual.gif" width="300" alt="/unusual"> <img src="../images/telegram-help.gif" width="300" alt="/help">

None of the look-up commands call Claude or Monzo, so they cost nothing. They only read, apart from the buttons on `/subs` and `/setbudget`.

`/ask` and `/budget` can be switched off, or their timings changed, on the Settings page's Ask and Budgets tabs.

## Plain messages

A plain message (anything that isn't a command) answers the payment the bot has just asked about: a sentence of context, or Skip. A category button is the same as typing that category as the context. See [Asking at the point of purchase](point-of-purchase.md).

## Splitting a payment

Some payments cover more than one category: a supermarket trip with toiletries and coffee, say. On the card, tap **✂️ Split**, then:

Every message shows the payment, the parts so far and what's left.

1. **Say what the first part was**, in a few words (for example `shampoo`), and send it. There's no category list to pick from.
2. **Say how much of the payment it is.** Tap an amount (£5, £10, £20, or **All** of what's left), or type one and send it, for example `4.50`. Only amounts that fit what's left are offered as buttons.
3. **Add another part** by sending its words, or tap **The rest goes to one part** to give the remainder to the next part you describe.
4. **Save.** The bot shows every part and its amount. Tap **✅ Save**, or **Cancel** to change nothing. Each part's words are then sorted into a category, the same way a payment's context is, and the bot replies with where each part went.

Made a mistake? **Undo last part** takes the last part back. It's offered once there's a part, and at the save step as **Take the last part back**.

<img src="../images/telegram-split.gif" width="360" alt="Splitting a £23.40 shop: shampoo £4.50, the weekly food shop for the rest, saved and sorted into two categories">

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

<img src="../images/telegram-card.gif" width="300" alt="A payment question"> <img src="../images/telegram-second-look.gif" width="300" alt="A second-look card"> <img src="../images/telegram-rule-suggestion.gif" width="300" alt="A rule suggestion">

## Setting it up

The setup command registers the webhook ([SETUP.md](../../SETUP.md), step 2). The optional `/setcommands` step in [SETUP.md](../../SETUP.md#registering-the-telegram-webhook-by-hand) makes every command appear as you type.
