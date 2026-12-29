# Subscriptions

[← Back to the README](../../README.md)

Recurring payments are spotted automatically and listed on the dashboard's
[Subscriptions](../money/dashboard.md) page, with what each costs per month and per year.

![The Subscriptions page: the next 30 days, then adding one by hand](../images/subscriptions.gif)

- Suggestions group payments by merchant name, or payee when there is none, since many direct debits only populate the latter.
- A fast-cadence pattern (weekly or fortnightly) needs more supporting occurrences before it's suggested.
- A pattern whose last occurrence is stale relative to its cadence is ignored.
- A confirmed subscription auto-deactivates if no matching transaction has landed in the last 2 months.

## What's due, and your budgets

Confirmed, active subscriptions are what the dashboard expects next ("Next 30 days", "Before payday") and
what [budgets](../money/budgets.md) treat as fixed costs. Add rent and other set payments here too, with the
payee as the merchant.

<img src="../images/telegram-upcoming.gif" width="300" alt="/upcoming"> <img src="../images/telegram-subs.gif" width="300" alt="/subs">

On Telegram, `/upcoming` lists what's expected in the next 30 days (`/upcoming 7` for a week), and `/subs`
lists your active subscriptions with what they cost a month, with a button to switch off one you've cancelled.
See [Telegram](telegram.md).

- **Finding the payments.** Like a [rule](rules.md), each subscription says where to look (**merchant, payee or
  description** by default, or just one of them), how (**is exactly** by default, **contains** or **regex**, case
  ignored) and for what text (its display name if left empty). The page shows the payments it would find as you
  set it up. **Start from a payment** fills these and the amount from one you pick. Use *contains* for a name that varies, such as a gym that appears under two names.
- **Which payments count.** Of those, the amount must be within 35% of the stored one (or £1, if more), one
  payment per period. So an ordinary order from the same shop isn't taken for the subscription.
- **When the next is expected.** A week or fortnight after the last payment, the usual day of the month, or the
  same date next year. One that hasn't arrived stays expected for 5 days (3 for a weekly one). After two missed
  in a row, nothing more is expected until it is paid again.
- **Which budget.** No category is stored on a subscription. It takes the category of its latest payment that
  is classified as spending (the largest part, for a split payment). Under each active subscription the page
  says **counts in** a category, with **(no budget)** if that has none, or **not in any budget** and why: no
  matching payment, payments not classified yet, or not classified as spending.

The "last paid" line and the alerts below find payments the same way. A charge of a different amount shortly
after one of the right amount is passed over, so a second charge from the same company isn't read as a new price.
The auto switch-off is more forgiving: with *is exactly*, any text containing it keeps the subscription on.

## Alerts

Three things get a Telegram message, each once. Each can be switched off, and tuned, on the Settings
page's **Alerts** tab:

- **A new price.** When the newest payment to a subscription's merchant differs from the amount stored
  for it, you're told the new amount. By default that's at least 50p and 5%. Update the subscription on
  this page if it's the new price.
- **A price that has repeated.** When the last 3 payments (2 to 6, your choice) have all been the same new
  amount, about a period apart, you're asked whether to change the stored amount to it, with **Update** and
  **Keep** buttons. Nothing changes without a tap. **Keep** also stops the price messages about that amount.
  Bills that vary don't trigger it, and nor does a second charge from the same company.
- **A missed payment.** When the last payment is older than the subscription's period plus a grace
  period, you're told. The grace is 7 days by default, for every frequency. A later payment ends that
  gap. A gap is reported only in the two weeks after it becomes one, so an old or cancelled subscription
  doesn't send a message when the feature is first switched on.

Subscriptions with no payment ever seen aren't checked.
