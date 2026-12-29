# Asking at the point of purchase

[← Back to the README](../../README.md)

A payment that no rule settles arrives in Telegram with a one-line question while you still remember it: one tap files it, a sentence explains it, or you skip it. Your answer, or a tap, is the context Claude classifies from. Payments a rule settles never reach Telegram. Follow-ups and the rest of the flow are in [How it works](how-it-works.md).

<img src="../images/telegram-card.gif" width="360" alt="A payment arrives on Telegram and one quick tap files it as Coffee Shops">

## Why context at the point of purchase

Traditional budgeting tools ask you to categorise transactions at the end of 
the month. By then, you've forgotten why you spent £12 at a service station or 
what that random Amazon charge was.

Every payment a rule doesn't cover sends you a Telegram question the moment it happens 
and asks for one sentence of context. That's it. Thirty seconds while the memory 
is still there.

## Quick categories

Typing a sentence for every transaction adds up. The server works out your most-used
subcategories overall and per-merchant from your labelled transactions, so the next
Telegram notification for a matching merchant shows up to 3 one-tap buttons for 
that merchant's usual categories, or 5 general ones if the merchant hasn't built up enough 
history yet, alongside the usual Enrich and Skip buttons. Tapping one instantly saves that
category as your context — no typing required, and the next pipeline run files it there
(after the [second look](../classification/second-look.md)). Each button names its category by id, so a card tapped
days later still files exactly what it said, even if the buttons have changed since.

The per-merchant personalization depends on Monzo actually sending a `merchant` name on new
transactions, which in turn depends on Monzo's own access confirmation staying current — see
step 4 of [SETUP.md](../../SETUP.md#4-connect-monzo). If that lapses, categorization itself
keeps working fine from the raw description text; only the personalized quick-pick buttons fall
back to a generic top-5 list instead of that merchant's own history.

## Unusual payments

A payment that's an outlier for its merchant gets its own Telegram alert, within the hour. The check
uses that merchant's payments over the past year, and needs at least five of them. It compares
amounts on a log scale, so a £3 coffee and a £300 shop are judged by the same measure: how far
the payment is from the usual, relative to how much that merchant normally varies. It's flagged at
a modified z-score of 3.5 or more, and the payment has to be at least £5 above the usual. Each
payment alerts once, and skipped payments are never checked. It can be switched off, and tuned (how sensitive it is, how many earlier payments it needs, and the least it has to be above the usual), on the Settings page's Alerts tab.

`/unusual` on Telegram lists the unusual payments of the last 30 days by the same test, even with the alert off.

<img src="../images/telegram-unusual.gif" width="360" alt="A £16.80 Blue Coffee payment arrives, then /unusual lists it: usually about £3.92">

Missed a question? `/review` sends the oldest payment still waiting for your answer, with its quick taps.
