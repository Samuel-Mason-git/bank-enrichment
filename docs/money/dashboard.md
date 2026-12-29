# Dashboard

[← Back to the README](../../README.md)

Everything you see and manage is in the Streamlit dashboard on your own machine (Part 2 of [SETUP.md](../../SETUP.md)); the server has no web pages of its own.

![A tour of the dashboard: the Overview, then Transactions, Category Drill-Down, Budget and Queue](../images/tour.gif)

## Pages

The pages are grouped in the top bar: **Ask** and **Budget** on their own, then three menus: **Your money** (overview, trends, transactions, drill-downs, merchants, subscriptions), **Manage** (queue, payment details, rules, settings) and **Behind the scenes** (activity, AI usage).

A Streamlit dashboard runs on your machine and reads the shared database directly, over a private connection.
The sidebar holds the filters shared by Overview, Over Time, Transactions, Category Drill-Down and Top Merchants.
Every other page works on its own (Budget on its own month, Ask on the dates in the question) and has no sidebar,
so it gets the full width. The filters are kept while you visit those pages.

- **Period**: a quick preset (This month, Last month, and 3, 6 or 12 months, which are whole calendar months ending with this month), and a month stepper (‹ November 2026 ›) that walks
  one calendar month at a time. "Custom dates" holds the start and end boxes; "Reset date range" appears
  once they differ from the preset.
- **Find**: a text search across merchant, payee, description and context, and an **Exclude** list for hiding noise:
  pick merchants/counterparties from a dropdown.
- **More filters** (folded away): parent and subcategory, paste transaction IDs to exclude one-offs that have no name
  to match on, and the toggles for skipped and unclassified payments. Show unclassified hides them from the lists and
  the CSV only, never from a total.

Exclusions apply to the current period and the previous period it's compared against, so every figure
stays consistent. The CSV export is on the Transactions page and lists each payment, and each part of a split payment on its own row with its own amount and category. A **Refresh data** button beside the page title, on every page, reads the payments again. Filters last for the browser session only and are never written to the database —
excluding something hides it from view, it does not delete or reclassify it.

| Tab | Description |
|-----|-------------|
| Overview | Actual metric cards first (Income, Spend, Net, Net % (Net divided by Income), Invested, Saved, then Excluded out and Excluded in, which show the transfers and excluded payments in each direction), the headline figures, then an "All money in and out" section (All money in, All money out, All net, All Net %) counted by amount sign alone. Each card has a colored delta badge vs the previous period (direction-aware — e.g. a rise in Spend reads as unfavorable, a rise in Income as favorable). Outgoings/Incomings breakdown charts with a metric selector and Category/Subcategory toggle. At the foot, a collapsed "Sent summaries" list checks each Telegram weekly and monthly summary against the Actual figures for its period, and names any figure that differs. Below that, a warning appears only when a monthly check is a warning or has failed, or a run in the last 7 days had a failed step; it links to Settings and Activity, and shows nothing when all is well. |
| Ask | Questions about your money in plain English, answered from your own data by an agent (see [Ask](ask.md)). Takes no dashboard filters: the dates come from the question. |
| Budget | Monthly budgets per spending category, with Spent on the Actual basis (every outgoing spend-role payment, unclassified ones included, as the Overview's Spend counts it; a line under the table gives all spend for the month, the unclassified part, and what no budget covers): a fixed 0–100% bar for each, with subscriptions shown first as fixed costs (paid, and hatched while still due), categories that are or will be over in red and labelled, a pace line, a "Before payday" section (what is still expected to go out before the next payday, from the median of your last three pay cycles, with the subscriptions due; "Not enough history yet" until three complete cycles exist), suggestions for categories without one, a six-month chart against each month's own budgets, and a link to the Telegram settings. A past month is shown against the budgets it had (see [Budgets](budgets.md)). |
| Over Time | Average-per-period stat cards; a Savings & Investing chart (Net %, Investment Rate %, and Net £ together); standalone Invested and Saved trend charts; Spending Over Time / Income Over Time sections with per-category and per-subcategory monthly trend lines (each with a Total line and a 3-month rolling average overlaid); a Monthly Totals table (collapsed by default; Saved is the £ figure and Saved % is Saved divided by Income, like Invested and Investment Rate) with a tooltip on every column header. The current month, while it is unfinished, is marked "(so far)" in the Monthly Totals table and the Overview monthly breakdown, and the Averages caption says whether it is counted. |
| Transactions | Full filterable table with a few "fun fact" stat cards up top (unique merchants, biggest transaction, busiest day, etc). Category and Subcategory are edited via dropdowns restricted to your existing taxonomy, so labels stay consistent; Date and Context are also editable; Merchant and Description are read-only. |
| Category Drill-Down | Pick any parent category to see role-based metric cards (Income/Spend/Invested/Saved — Invested/Saved already net deposits against withdrawals; Transferred/Excluded splits into separate Outgoing/Incoming cards whenever a category has both), subcategory breakdown charts, and a Subcategory Summary table with average transaction size, last-seen date, and % of category. |
| Top Merchants | Ranks merchants by Total Spend or Frequency (toggle), with search, a Top-N selector, and stat cards (merchant count, total spend, average per merchant, top merchant). Matches on merchant name or counterparty name, so direct debits and bank transfers that never populate a merchant name are still included. |
| Subscriptions | A "Next 30 days" section at the top lists each active subscription's expected charge (worked out as for [fixed costs in budgets](budgets.md), marked as an estimate) with a total. Each active subscription says which budget it counts in, or why it is in none (see [Subscriptions](../capture/subscriptions.md)). A new one can be started from a payment. Adding or editing one chooses where to look (merchant, payee, description), how (exactly, contains, regex) and shows the payments found. Auto-detected recurring payments — grouped by merchant name *or* counterparty name (many direct debits only populate the latter), requires more supporting occurrences before suggesting a fast-cadence (weekly/fortnightly) pattern, and ignores patterns whose last occurrence is stale relative to their cadence. Confirmed subscriptions auto-deactivate if no matching transaction has landed in the last 2 months. |
| Queue | Payments still waiting for something: an answer from you, a category from the classifier, or a new-category card you haven't picked from. Shows how long each has waited and how often you've been asked. Pick one to answer, skip or delete it. **Run the pipeline now** starts the same run as the hourly worker, from the dashboard, so you don't wait an hour for the classifier. Its output is shown on the page, and it stops if the worker is already running. |
| Payment details | One payment in full: every field Monzo sent, what it has now, everything that's happened to it (arriving, questions, answers, labels, reviews), and the raw payload. Answer, skip, unskip or delete it from here. |
| Rules | Every rule, against every payment ever received rather than recent ones. Shows what a rule would catch as you type it, what each saved rule has caught, and which rules catch a given payment. |
| Settings | Split into tabs: **Categories**, **Budgets** (when the budget message and the alerts go to Telegram), **Alerts** (the unusual-payment alert: on or off, and how sensitive), **Ask** (the daily limit), **Backups**, and **Danger zone**. Categories: stat cards (parent categories, subcategories, % classified). Tree view of all categories with a Role selector per parent (and per-subcategory override) driving the Standard vs Actual figures elsewhere. Add, rename, move, and delete categories — renaming keeps a category's custom Role, and a clear error is shown if a rename would collide with an existing category name. Click any subcategory to view its transactions or bulk-reassign them. Wipe labels per category to force re-classification, or wipe the entire taxonomy structure from the Danger Zone at the bottom (heavily guarded — requires typing a confirmation phrase). Also holds the Ask page's daily spending limit and the Backups section (see [Backups](../data/backups.md)). |
| Activity | What the app did on any day: each hourly run (and any it missed), every warning and error from the server and the worker, and everything that happened to your payments. |
| AI usage | What the calls to Claude cost and did: spend by day, job, model and prompt version; each call's tokens, cost, response and thinking; and how good the answers were (how often you corrected the classifier, what the placement judge caught, the payments you flagged as wrongly classified by month and prompt version, and the subcategory renames, merges and deletes that moved labels). Flag one from a Transactions row; only a flag counts as a classifier error, not a correction. |

## What the pages look like

All of these are from [demo mode](../setup/demo.md), on invented payments.

### Overview

![The Overview: scrolling through the cards, the spending pace, budgets and what needs you, and opening an ⓘ](../images/overview.gif)

![Where did it go: spending by category, with each one's share of spend and of income](../images/overview-where.png)

![Month by month: money in, money out and what was kept](../images/overview-month-by-month.png)

### Transactions

Search from the sidebar, and every figure on the page follows it.

![Transactions: searching for coffee narrows the cards and the table, then choosing a category to edit](../images/transactions.gif)

### Payment details

One payment in full: where it came from, what it has now, its context and its whole history. A payment that covers more than one thing can be split here: describe each part in a few words and give its amount, leaving one blank for whatever is left.

![Splitting a £59.71 shop on its payment page: shampoo and toothpaste £8.40, the weekly food shop for the rest](../images/payment-split.gif)

### Category Drill-Down

![Category Drill-Down: choosing Food & Drink, then Coffee Shops](../images/drill-down.gif)

### Over Time

![Over Time: switching the category heatmap to % of income, and tracking Shopping too](../images/over-time.gif)

### Top Merchants

![Merchants: ranking by how often you pay them, then searching for coffee](../images/merchants.gif)

### Queue

Answer a payment here instead of on Telegram: pick it, type a few words, save.

![The Queue: picking a payment that needs an answer and giving it context](../images/queue.gif)

### Activity

![Activity: stepping back a day at a time, with each day's runs](../images/activity.gif)

Budget, Subscriptions, Rules, AI usage and Settings are shown on their own pages: [Budgets](budgets.md), [Subscriptions](../capture/subscriptions.md), [Rules](../capture/rules.md), [AI usage](../classification/ai-usage.md), [Settings](settings.md).
