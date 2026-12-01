# Refunds

[← Back to the README](../../README.md)

When a shop gives money back, the refund is money coming in. Without a link, it counts as income's excluded
"Refunds", and the original purchase stays at full value in its category, so your spend looks higher than it was.

Linking a refund to the payment it returns fixes that. The payment's spend goes down by the amount given back,
and the refund stops counting as anything. The category, budget and Overview figures follow the link.

## How a refund is matched

The app suggests a link on the payment page of an incoming payment. A suggestion is made only when:

- the refund is money in, not a top-up, and isn't skipped or split;
- there's an earlier payment out from the same merchant (or the same counterparty), within 90 days;
- that payment isn't skipped or split, and something of it is still left to give back.

Between candidates, the one with the exact amount is preferred, then the nearest in time.

**Nothing is linked until you confirm it.** Tap **Link to that payment** on the refund's page. A wrong guess
can't quietly change your numbers.

## Partial refunds

A refund can be less than the payment it returns: £15 back on a £40 purchase links £15, and £25 of the purchase
still counts as spend. One payment can be given back in several refunds, but never for more than its amount.
A link takes the smaller of what's left of the refund and what's left of the payment.

## What a link can't do

Linking is refused, with the reason shown, when:

- the refund comes before the payment, or more than 90 days after it;
- either payment is skipped, or split across categories (link to an unsplit payment instead);
- the refund is already linked (unlink it first to choose another payment);
- the payment has already been given back in full.

## Unlinking

On the refund's page, **Unlink this refund** takes the link away. The payment and the refund go back to
counting as they did before. The link's history is kept, like splits.

## Where to see it

- **The refund's page:** the suggestion, or the payment it's linked to, with **Link** or **Unlink**.
- **The payment it returned:** a line under **Refunds** for each refund linked to it.
- **The figures:** the Overview, Over Time, budgets and the Ask agent's totals all count the link.
