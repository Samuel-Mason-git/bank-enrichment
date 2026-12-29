# Budgets

[← Back to the README](../../README.md)

A budget is a monthly amount for one spending category, for example Food & Drink £500. Only spending categories can have one. Income, savings, investments and transfers can't.

![The Budget page: each category against its budget, then setting Entertainment to £320 and saving](../images/budget.gif)

**What counts.** A category's spending is its outgoing spend-role money, the same way the Overview counts it. Transfers, pot moves and refunds never use up a budget. Skipped transactions are left out. An unclassified payment is counted in the month's all-spend figure, which is the Overview's Spend; it counts against a category's budget once it's classified. The Budget page names the all-spend figure, how much of it is unclassified, and how much sits outside the budgeted categories.

**Past months.** Setting, changing or removing a budget counts from that month on. Past months keep the budgets they had: a new £150 budget doesn't make last month look £150 better. If you change a budget during a month, the whole month uses the amount it ended with. This goes for the Budget page's month picker, its six-month chart, the monthly summary and the Ask agent. A category you have since archived or deleted, or that is no longer a spending one, drops out of past months too.

**Fixed costs.** Payments to your confirmed [subscriptions](dashboard.md) (add rent there if it isn't one) are known in advance, so a budget keeps them apart:
- **Still due** is what is expected before the month ends. **Free to spend** is the budget minus spent and still due.
- **Heading for** counts fixed costs once each, and only carries your other spending on at its rate so far.
- **Over** means spent plus still due is more than the budget.
- **Nearly used up**, **halfway** and **off pace** are judged on your other spending against what the budget leaves after fixed costs, so rent on the 1st doesn't set them off.
- A payment counts for a subscription when it [matches](../capture/subscriptions.md) and the amount is within 35% of the stored one (or £1, if more). If a price moves further than that, update the subscription.
- The next date is a week or fortnight after the last payment, the usual day of the month, or the same date next year. A charge that hasn't arrived stays due for 5 days (3 for a weekly one). After two missed in a row it is no longer expected.
- A charge goes in the category of the subscription's latest classified payment. Subscriptions don't store one; the Subscriptions page says under each which budget it counts in, or why it is in none.

**The Budget page** (top bar, beside Ask):
- Set a monthly amount per category. Categories without one get a suggestion: the average of your last three full months, rounded up to £10. Setting a budget to 0 removes it. Saving changes only the amounts you edited, so a budget set on Telegram while the page is open is kept.
- Summary cards: budgeted, spent, left, where the month is heading and, when subscriptions are still expected, what is still due.
- A bar per category on a fixed 0–100% scale, so they compare directly. Fixed costs come first: solid slate once paid, hatched while still due. Other spending follows. A category that is, or will be, over its budget is red and labelled with by how much. The solid line is where you'd be if your other spending were spread evenly through the month. The dashed line is the budget. Telegram draws the same bars.
- A "Before payday" section: what is still expected to go out before your next payday, from the median of your last three pay cycles, with the subscriptions due before then. It needs three complete cycles.
- A six-month chart of spending against what your budgets were in each month. A month without any shows spending in today's budgeted categories, with no budget line, or nothing if you have no budgets today either.

**Telegram messages.** Set in Settings → Budgets (the Budget page links there):
- **The budget message** (text, and a chart of bars): off, every morning, weekdays only, on the days of the week you choose (twice a week is two days), or once a month on a day you pick, e.g. payday. Mondays is the default. The worker sends it at its first run on that day, from 08:00, so a morning message is there when you wake up.
- **Alerts**, each at most once per category per month, each on or off:
  - **Halfway** (off by default): a warning at 50% used, so a category that goes early is caught. Where there are fixed costs, this and the next are shares of what's left after them.
  - **Nearly used up** (on by default): at 80%. Set the point from 50% to 100%.
  - **Over budget** (on by default): spent, or spent plus still due, is more than the budget.
  - **Off pace** (on by default): from day 7 by default, when heading for more than 110% of the budget (of what's left after fixed costs, where there are any). Both can be changed.
  - **Weekly total** (off by default): a message when this week's spending across the budgeted categories passes a limit you set. Once a week.
- **Per category:** pick the categories that shouldn't send alerts at all, such as rent.
- **Quiet hours** (22:00 to 08:00 by default): alerts wait and go out at the first run after them. The worker runs 08:00 to 22:00, so a window across midnight holds them until morning.
- The weekly summary gets the budget lines and charts for the newest week. The monthly summary gets the budget lines, a spending-by-category chart, and the Budget page's six-month chart, ending with the month it covers. If none of those months had a budget, that chart shows all spending instead.
- Where subscriptions are still expected, the budget message also says how much is due and free, and lists what is still to come, including charges in categories without a budget.
- **`/budget`** sends this month's budgets on demand: the text and the chart. Below the headline it adds money in: this month's income against all your spending ("£2,000 in this month, £1,350 spent in all: £650 more in than out so far"), and, once a regular payday is found, your budgets as a share of your last pay and the next payday with what usually goes out before it (the Budget page's "Before payday"). The scheduled budget message carries the same lines. If income can't be read, they're left out and the rest still goes. When the text fits a photo's caption (1,024 characters), they come as one message; otherwise the chart comes first, then the text. It works only from your own chat. See [Telegram](../capture/telegram.md).

<img src="../images/telegram-setbudget.gif" width="360" alt="/setbudget entertainment 300, confirmed with a tap">

**`/setbudget <category> <amount>`** on Telegram sets a budget after a tap to confirm, with the current budget and the suggestion shown; `/setbudget <category> off` removes one. `/payday` sends the "Before payday" figures on their own. See [Telegram](../capture/telegram.md).

**The Ask agent** can read budgets ("am I on track?"), including fixed costs paid, still due and free, and can suggest a budget for you to confirm. Its suggestion shows a **Set it / Dismiss** card on the Ask page, and two buttons on Telegram. Nothing changes until you press Set it. A Telegram suggestion expires after 30 minutes.

**Where it's kept.** Today's budgets live in the `budgets` table. Past ones are read from the record of every settings change (`settings_changes`), through the `budget_history` view. Both tables are backed up, so they're in any backup of the database (see [Backups](../data/backups.md)). The alerts already sent are kept in `budget_alerts`, so an alert isn't repeated.

## On the Overview and on Telegram

The Overview shows this month's budgets, and how each month went against them:

![Budgets on the Overview, with spent against budget month by month](../images/overview-budgets.png)

`/budget` sends the same standing to Telegram, with money in and the next payday:

<img src="../images/telegram-budget.gif" width="360" alt="The /budget message: a bar chart and each budget's standing">
