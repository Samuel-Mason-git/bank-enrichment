# Weekly and monthly summaries

[← Back to the README](../../README.md)

The pipeline sends two kinds of Telegram summary, automatically.

<img src="../images/telegram-week.png" width="260" alt="The weekly summary"> <img src="../images/telegram-month.png" width="260" alt="The monthly summary"> <img src="../images/telegram-year.png" width="260" alt="The year in review">

**Weekly summary** — sent every Monday for the week just ended (Mon–Sun):

- Total spend and income (skipped transactions excluded)
- Net for the week
- Spend and income broken down by parent category
- Any unclassified amount shown as a separate line so the totals always add up

**Monthly summary** — sent once the month ends, the next time the pipeline runs:

- Total spend and income
- Net (saved or overspent)
- Full breakdown by parent category for both spend and income

The weekly summary also gets this week's budget lines and charts, and the monthly summary gets the budgets the month had, a spending chart and a six-month trend: spending in the budgeted categories against each month's own budgets, or all spending if none of the six months had a budget (see [Budgets](budgets.md)).

**The year in review** comes once, on the worker's first run of a new year, for the year just gone: what it came to and how much of income each part was, the months that cost most and least, where most of it went, and a chart of each month. A year with no payments sends nothing, and only the year just gone is sent.

You don't have to wait for them: on Telegram, `/week`, `/month` and `/year` send this week, month or year so far, and `/week last`, `/month last` and `/year last` the one before. Those on-demand copies aren't recorded, so the scheduled summary still comes. See [Telegram](../capture/telegram.md).

Both summaries catch up automatically if the pipeline was inactive — a summary is sent for each missed period in order, and each is recorded in the database so it is never sent twice.
