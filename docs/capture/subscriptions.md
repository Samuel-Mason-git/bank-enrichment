# Subscriptions

[← Back to the README](../../README.md)

Recurring payments are spotted automatically and listed on the dashboard's
[Subscriptions](../money/dashboard.md) page, with what each costs per month and per year.

- Matching is by merchant name *or* counterparty name, since many direct debits only populate the latter.
- A fast-cadence pattern (weekly or fortnightly) needs more supporting occurrences before it's suggested.
- A pattern whose last occurrence is stale relative to its cadence is ignored.
- A confirmed subscription auto-deactivates if no matching transaction has landed in the last 2 months.

## What's due, and your budgets

Confirmed, active subscriptions are what the dashboard expects next ("Next 30 days", "Before payday") and
what [budgets](../money/budgets.md) treat as fixed costs. Add rent and other set payments here too, with the
payee as the merchant.

- **Which payments count.** The payee must match and the amount be within 35% of the stored one (or £1, if
  more), one payment per period. So an ordinary order from the same shop isn't taken for the subscription.
- **When the next is expected.** A week or fortnight after the last payment, the usual day of the month, or the
  same date next year. One that hasn't arrived stays expected for 5 days (3 for a weekly one). After two missed
  in a row, nothing more is expected until it is paid again.
- **Which budget.** No category is stored on a subscription. It takes the category of its latest payment that
  is classified as spending (the largest part, for a split payment). Under each active subscription the page
  says **counts in** a category, with **(no budget)** if that has none, or **not in any budget** and why: no
  matching payment, payments not classified yet, or not classified as spending.

The "last paid" line on the page, and the alerts below, match on the payee alone.

## Alerts

Two things get a Telegram message, each once. Each can be switched off, and tuned, on the Settings
page's **Alerts** tab:

- **A new price.** When the newest payment to a subscription's merchant differs from the amount stored
  for it, you're told the new amount. By default that's at least 50p and 5%. Update the subscription on
  this page if it's the new price.
- **A missed payment.** When the last payment is older than the subscription's period plus a grace
  period, you're told. The grace is 7 days by default, for every frequency. A later payment ends that
  gap. A gap is reported only in the two weeks after it becomes one, so an old or cancelled subscription
  doesn't send a message when the feature is first switched on.

Subscriptions with no payment ever seen aren't checked.
