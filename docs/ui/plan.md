# UI plan

How the loop runs: the look and speed reviewers add Candidates. The planner reads the purpose, judges every candidate against it, and writes the ranked Backlog. The ui-designer builds the top item and moves it to Review with its PR number. The ui-reviewer checks the PR. The owner merges, and can reorder, drop or add to any section by editing this file.

## Purpose

- The app records what each payment meant at the time, kept apart from its categories, so the record outlasts any category scheme.
- The owner uses the dashboard to see and ask about their money with the least effort.
- A page is useful when it helps the owner answer a real question about their money, quickly, and trust the answer.
- A problem the owner needs to know about (a failed run, a failed check) belongs on a page they open, not only in a table they must go and look for.
- Speed matters only after the answer is clear and right.

(Planner's first draft, from README.md "What is this?", "What it does" and docs/money/dashboard.md, origin/main 718dfc0. The owner's edits win. Re-read 3 Dec 2026 against README.md and docs/money/dashboard.md: still right, no change.)

## Candidates

Every candidate from this run's look, speed and purpose lenses is either in the Backlog or rejected below. None is left unranked. Ranked this run: P1 (now Done), P2 (merged into Backlog 1), L-d (Backlog 5), L-c (Backlog 6), L-e (Backlog 7). The rest are rejected below, with reasons.

### Rejected this run

- **L-a. An empty range is worded five different ways.** Lens: look. Where: `src/dashboard/views/overview.py` line 242 and 308; `views/over_time.py` lines 67, 116 and 247; `views/drill_down.py` line 14; `views/merchants.py` line 28. Rejected: wording only; it does not change what a figure means. Backlog 2 changes what an empty range shows, so revisit this after Backlog 2 is built.
- **L-b. Savings Rate and Saved have different colours on the Overview and Over Time.** Lens: look. Where: `src/dashboard/ui.py` lines 130 and 132; `src/dashboard/views/over_time.py` lines 197 and 245. Rejected: colour only, with no change to any figure or answer, and the fix needs the owner's eyes to judge the teal and blue. Revisit after the Backlog clears.
- **Old Backlog 6. Activity and AI pages draw with no loading state.** Lens: look. Where: `src/dashboard/ui.py` lines 9-12 (`cached_read`, `show_spinner=False`). Rejected: a loading label on two pages, and the owner has not said the gap is a problem. Revisit after the Backlog clears.
- **Old Backlog 7. Payment details re-run its reads on every click.** Lens: speed. Where: `src/dashboard/views/payment.py` lines 157, 211, 59 and 61. Rejected: below the bar, because speed comes after the answer is clear (Purpose, last line), and the reads were not timed. Revisit after the Backlog clears.
- **S1. Every cache miss waits about 1.1s on the `transactions` view, on three pages.** Lens: speed. Where: `src/dashboard/dashboard.py` lines 43-63 (`load_transactions`); `src/dashboard/views/queue.py` lines 19-22; `src/dashboard/views/payment.py` lines 25-28; the view in `sql/postgres/schema.sql` (`transactions`, `transaction_roles`). Evidence: read-only timing on 3 Dec 2026: `load_transactions` best wall 1.02 s for 1,014 rows. Rejected for this run: it is the largest speed wait, but speed comes after the answer is clear, and a rewrite of the view that feeds every figure needs the owner's approval and a restored copy to test on. Next in line when the Backlog clears. Item 4 (split parts) reads the same view, so the two overlap.
- **S2. Queue and Payment details each run the same query under their own cache.** Lens: speed. Where: `src/dashboard/views/queue.py` lines 19-22 and `src/dashboard/views/payment.py` lines 25-28. Rejected: speed only, and small. Revisit with S1, which it depends on.
- **S3. The Overview's monthly table runs four row-by-row loops on every rerun, even when collapsed.** Lens: speed. Where: `src/dashboard/views/overview.py` lines 268-275 (the four `apply(..., axis=1)` calls) and `_categories_for` (lines 34-56). Rejected: speed only, estimated from a bench and not timed in the live app, and the change touches the monthly table's figures. Revisit after the Backlog clears.
- **Look 5, "transactions" and "payments" used for the same count.** Wording only. It does not change what a figure means or what the owner can answer. Revisit after the Backlog clears.
- **Speed 8, Settings, Rules and Subscriptions re-read small tables.** About 40ms per click on Settings and less elsewhere, with no answer changed. Below the bar set by the purpose; revisit only if the other items are done.
- **Speed, Queue lifetime stats re-read on every Queue click.** `get_lifetime_stats` is uncached (`src/dashboard/views/queue.py` line 42) but takes about 20 ms on the live database (read-only `EXPLAIN ANALYZE`, 10 ms execution). Below the bar; same reason as speed 8. Revisit only if S1 and S2 are done.
- **Ask page.** Checked: every answer shows its workings (ask.py lines 47-58) and a caption under it (lines 122-123). Nothing found to add.
- **Budget page.** Checked: states its basis ("Spent counts as the Overview counts spend", budget.py line 151). Its "Over" card is labelled in words, so the colour in Backlog 7 is an addition, not a fix. Nothing else found.
- **Queue page.** Checked: its caption says what is waiting and how long (queue.py lines 52-55). Nothing found to add.

## Backlog

Ranked by the planner, best first. Rank rule: how much the item helps the owner use the app for its purpose.

Owner approval, 3 Dec 2026: items 2, 3, 4 and 5 were approved to build, in that order, one per cycle. They are now numbered 1 to 4, because the old item 1 moved to Done. Item 4 (the split one) changes how split categories are read, so the designer must keep the rows identical and show the before and after timing in its suggestion file.

### 2. An empty date range shows £0.00 cards with no explanation
- lens: look
- Where: `src/dashboard/views/overview.py` lines 160-162 (the caption) and 164-189 (the cards), with no check on `filtered.empty`; `src/dashboard/ui.py` `_fmt` (lines 23-30).
- What a person sees now: a range with no payments shows four cards at £0.00, Savings Rate as "—", and "0 transactions · 0 unclassified." The only empty message, "No data in current filter range.", is inside the closed Monthly breakdown expander (line 308).
- Why it matters for the purpose: £0.00 income reads as a real result. A reader can take an empty filter for a month with no money at all, and trust a wrong answer.
- Evidence: `_fmt(0)` returns "£0.00" (only None or NaN gives "—"). Nothing in overview.py checks `filtered.empty` before the cards.
- Change: when `filtered` is empty, show one info line ("No payments in this range.") in place of the cards and the caption. Leave the page as it is when there is data.
- DONE test: a date range with no payments shows the info line and no £0.00 cards. A range with data renders the same cards as before.
- needs owner: yes (it changes how zero figures are shown).

### 3. Overview card figures may be cut off at mid-width screens
- lens: look
- Where: `src/dashboard/ui.py` lines 96-99 (the figure: `font-size:1.6rem`, `white-space:nowrap; overflow:hidden; text-overflow:ellipsis`) and lines 115-122 (`_card_rows`, `per_row=4`, `st.columns(per_row)`).
- What a person sees now: each row is always four columns. Streamlit stacks columns only at phone width, so between about 640px and 1000px with the sidebar open, each card is roughly 150px wide. A large figure such as "−£28,906.31" may not fit at 1.6rem and would end in an ellipsis.
- Why it matters for the purpose: the ellipsis hides digits from the figure the card exists to show.
- Evidence: the layout code above. This is an estimate from CSS and column widths, not something I have seen rendered. Needs the owner's eyes at about 800px wide, with the sidebar open, on the Overview.
- Change: let the figure's font size scale down at narrow widths (a CSS `clamp()` on `font-size`), or use two columns per row below a width threshold.
- DONE test: at about 800px wide with the sidebar open, the largest Overview figure shows in full with no ellipsis, checked by eye.
- needs owner: yes (figures). Needs the owner's eyes: yes.

### 4. Split payments: every cache miss reads the whole transaction_lines view
- lens: speed
- Where: `src/dashboard/dashboard.py` lines 66-85 (`load_split_parts`), called at line 110. It runs before the open page on every rerun, with the 60-second cache around it.
- What a person waits for now: the first click after the cache runs out, or after any save clears it (a payment save, a rule change, Refresh data), waits for `load_transactions` (about 1.0s) and then `load_split_parts` (about 1.2s), so roughly 2.2s before the page starts to draw, behind the "Loading split payments..." spinner.
- Why it matters for the purpose: it happens on the first click after every save, and about once a minute while the dashboard is in use. Each wait is a full-table read that returns 3 split rows today.
- Evidence: read-only EXPLAIN on the query. Plan total cost is 284,495..284,508 for `load_split_parts`, against 96,217..96,232 for `load_transactions`. The plan scans every transaction through `transaction_lines` (its unsplit branch uses `NOT EXISTS` over all payments) and only then keeps the split ones. Best-of-three timings on the same connection: `load_split_parts` 1.17s for 3 rows; `load_transactions` 0.99s for 1,014 rows; `SELECT 1` 0.01s. Re-checked 3 Dec 2026: lines 66-85 now take the split ids from `split_events`, but the query still reads `transaction_lines` for those ids. Best wall time 1.21s for 3 rows; `EXPLAIN ANALYZE` execution 1.21s. The change below still applies.
- Change: read the latest split's lines straight from `split_events` for the split payments only, joining parent and subcategory names and roles the way `transaction_lines` does, so `transaction_lines` is never read.
- DONE test: `load_split_parts` returns the same rows (id, line_no, amount, llm_category, llm_subcategory, role) before and after for every split payment; EXPLAIN shows no scan of unsplit payments; cold-cache time for the load is recorded before and after with the same script, and is lower after.
- needs owner: yes (the category and role of each split part feed the category totals).

### 5. The unclassified count is a grey caption on the Overview, with no link to fix it
- lens: look
- Where: `src/dashboard/views/overview.py` lines 161-162 (caption "N transactions · N unclassified."); `src/dashboard/ui.py` lines 137-146 (`settings_link`, the link helper already used on Budget); `src/dashboard/dashboard.py` lines 287-288 (only `settings_page` is stored in session state for that helper; the Queue page at line 303 is not). The Queue page is `src/dashboard/views/queue.py`.
- What a person sees now: at the top of the Overview, a small grey line says how many payments have no category. Nothing says it is a to-do, and nothing points to Queue, where it is done. The Overview has no link to Queue at all.
- Why it matters for the purpose: a count the owner can act on is the one most likely to be missed when it sits in grey caption text above the headline figures.
- Evidence: read-only count on 3 Dec 2026: 4 payments with no category that are not skipped, all in the last 30 days (25 with no category in all, including skipped; 1,014 in total). `overview.py` has no reference to Queue (grep).
- Change: when the unclassified count in range is above zero, replace the count in the caption with a link to Queue (for example "4 unclassified. Sort them on Queue."). Register the Queue page in session state beside `settings_page`, and add a small link helper beside `settings_link`. At zero, show the caption as it is now.
- DONE test: with unclassified payments in range, the Overview shows a link to the Queue page next to the count; with none, the caption shows the count alone. `dashboard.py` stores the Queue page in session state the way it stores `settings_page`.
- needs owner: no. Needs the owner's eyes: yes, to judge how prominent the link should be.
- Order note: Backlog 2 (the empty range) also changes the caption at lines 161-162. Build Backlog 2 first, then this.

### 6. "Savings Rate" and "Saved Rate" sit side by side and mean different things
- lens: look
- Where: `src/dashboard/views/overview.py` lines 285-286 and 301-304 (monthly table: Savings Rate is Net over Income; Saved Rate is Saved over Income); `src/dashboard/views/over_time.py` lines 143-155 and the column configuration at lines 281-297 (the same pair on Over Time).
- What a person sees now: two rate columns with near-identical names, one for Net and one for money put into savings pots, with only a help tooltip on the Saved Rate column to tell them apart. Both help texts say "Saved as a share of Income" or "Net as a share of Income", with no mention of savings pots.
- Why it matters for the purpose: the owner may read "Saved Rate" as a second savings rate and compare the two, which answers a question the page does not show.
- Evidence: the code lines above, read only. The Over Time help text at line 297 is the same as the Overview's at line 304 in meaning.
- Change: rename the Saved column and its rate to "Put aside" or "% to pots" (one name on both pages), with help text "Saved into savings pots, as a share of Income." Keep the figures the same.
- DONE test: the monthly table and Over Time show the rate under one agreed name, and its help text says what it counts. The numbers match the values before.
- needs owner: yes (the label says what the figure counts). Needs the owner's eyes: no.

### 7. Budget cards all share one colour, including "Over"
- lens: look
- Where: `src/dashboard/views/budget.py` line 36 (`CARD = "rgba(31, 58, 95, 0.12)"`) and lines 162-170 (every card, "Budgeted", "Spent", "Left"/"Over", "Heading for", "Over budget", uses `CARD`). The Overview's red and green convention is in `src/dashboard/ui.py` lines 127-128 (Income green, Spend red).
- What a person sees now: on Budget, a card reading "Over £120.00" looks the same as "Left £40.00". The word "Over" is the only signal. The page has no colour for an overspend, though the Overview already uses red for money out.
- Why it matters for the purpose: the one figure that needs attention is not marked by colour. This is a small addition, since the label already says "Over".
- Evidence: the single `CARD` constant used in every card (budget.py lines 162-170).
- Change: colour the "Left"/"Over" card with `row_colors["Spend"]` when over and `row_colors["Income"]` when left, and the "Over budget" count with the same red when non-zero.
- DONE test: with a category over budget, the Budget page's "Over" card has the red tint from `row_colors["Spend"]`; with nothing over, it has the green tint.
- needs owner: no. Needs the owner's eyes: yes, to confirm the colours read clearly on the dark theme.

## In progress

(none)

## Review

(none)

## Done

- Overview: each Standard and Actual section names its basis in visible text, and the monthly table says it is on the Actual basis (local commit on ui-overview-bases; not pushed, no PR, per the owner).
- Overview: say when runs or checks have failed (#167).
- Split editor: skipped payments explained, form starts from the saved split, unplaced parts counted (#156).
- Every dashboard page renders on seeded data (#157).
- Activity and AI page reads cached (#158).
