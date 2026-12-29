# New categories

[← Back to the README](../../README.md)

## New Category Approval

A category is never created silently. When Pass 1/2/3 can't cleanly place a transaction 
under anything that already exists, the transaction is held (it stays unclassified rather 
than being filed under the nearest existing name) and a Telegram card offers up to 3 
candidate placements — each shown as its own button, e.g. "🆕 Tax › Self Assessment" 
alongside "📁 Professional Services › Tax Payments" — with a one-line rationale for each. 
Tap the one that fits and it's created and applied on the next run; tap **❌ None of these** 
and the transaction is released back for reclassification, with every declined name now 
off the table (and no bias toward forcing it into an existing category — a rejection is 
evidence none of the offered ideas were right, existing or new). There is no minimum size; 
a single unusual transaction is reason enough to ask.

<img src="../images/telegram-new-category.gif" width="360" alt="A new-category card for a pet shop payment: Shopping › Pet Supplies or Personal Care & Consumables › Pet Supplies, picked with a tap">

The same card waits on the dashboard's Queue page:

![A new-category card on the Queue: picking Shopping › Pet Supplies](../images/new-category.gif)

## Monthly Taxonomy Review

Once a month, the pipeline separately reviews subcategories with at least 8 transactions, 
looking for a coherent cluster inside one that the subcategory name actively misdescribes 
(the kind of pattern that only becomes obvious once several transactions have accumulated — 
Passes 0–3 in [Classification](classification.md) only ever see one batch at a time). Proposals are held to a stricter bar 
than real-time proposals — a cluster must be a real, sizeable share of its parent, not 
a rename or a one-off — and go out as their own Telegram cards, capped at 2 per month. 
Nothing changes until you approve one.
