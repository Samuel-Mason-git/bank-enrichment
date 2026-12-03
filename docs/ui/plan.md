# UI plan

How the loop runs: the look and speed reviewers add Candidates. The planner reads the purpose, judges every candidate against it, and writes the ranked Backlog. The ui-designer builds the top item and moves it to Review with its PR number. The ui-reviewer checks the PR. The owner merges, and can reorder, drop or add to any section by editing this file.

## Purpose

- The app records what each payment meant at the time, kept apart from its categories, so the record outlasts any category scheme.
- The owner uses the dashboard to see and ask about their money with the least effort.
- A page is useful when it helps the owner answer a real question about their money, quickly, and trust the answer.
- A problem the owner needs to know about (a failed run, a failed check) belongs on a page they open, not only in a table they must go and look for.
- Speed matters only after the answer is clear and right.

(Planner's first draft, from README.md "What is this?", "What it does" and docs/money/dashboard.md, origin/main 718dfc0. The owner's edits win.)

## Candidates

Every candidate from the look and speed lenses, and the purpose lens, has been ranked into the Backlog or rejected below. None is left unranked.

Ranked from the look and speed lenses: look 1 (Standard and Actual labels) is Backlog 2; look 2 is Backlog 3; look 3 is Backlog 4; look 4 is Backlog 6; look 5 is rejected (below); speed 6 is Backlog 5; speed 7 is Backlog 7; speed 8 is rejected (below).

Added by the purpose lens this run:

- **P1. Run failures and failed checks are on no page.** Lens: purpose. Ranked as Backlog 1.
- **P2. The Overview's monthly table uses a different basis, unlabelled.** Lens: purpose. Merged into Backlog 2, with look 1.

Rejected this run:

- **Look 5, "transactions" and "payments" used for the same count.** Wording only. It does not change what a figure means or what the owner can answer. Revisit after the Backlog clears.
- **Speed 8, Settings, Rules and Subscriptions re-read small tables.** About 40ms per click on Settings and less elsewhere, with no answer changed. Below the bar set by the purpose; revisit only if the other items are done.
- **Ask page.** Checked: every answer shows its workings (ask.py lines 47-58) and a caption under it (lines 122-123). Nothing found to add.
- **Budget page.** Checked: states its basis ("Spent counts as the Overview counts spend", budget.py line 151). Nothing found to add.
- **Queue page.** Checked: its caption says what is waiting and how long (queue.py lines 52-55). Nothing found to add.

## Backlog

Ranked by the planner, best first. Rank rule: how much the item helps the owner use the app for its purpose.

Owner approval, 3 Dec 2026: items 2, 3, 4 and 5 are approved to build, in that order, one per cycle. Item 5 changes how split categories are read, so the designer must keep the rows identical and show the before and after timing in its suggestion file.

### 1. Run failures and failed checks are on no page
- lens: purpose
- Where: `src/dashboard/views/overview.py` lines 155-162 (add the line above the cards, after the caption at 161); `src/dashboard/views/activity.py` lines 133-134 and 158-159 (the day-only query and the "Runs with problems" card that the owner currently has to find); `src/pipeline/monthly_checks/health.py` lines 33-36 (where the warning is written); `src/pipeline/monthly_checks/report.py` line 64 (where check results are stored). Nothing in `src/dashboard` reads `check_reports`. The Settings "Checks" tab (`src/dashboard/settings_tabs/checks.py`) shows only which model each agent uses.
- What a person sees now: the Overview, the first page, shows no sign of any problem. The Activity page opens on today. Failed runs are shown only for the day picked. Monthly check findings go to Telegram (docs/agents/monthly-checks.md, line 56) and are not kept anywhere on the dashboard.
- Why it matters for the purpose: the owner trusts the figures only if they know the pipeline is healthy. Right now a failed run or a warning is visible only to someone who thinks to open Activity and page back through days.
- Evidence (read-only SELECTs, 3 Dec 2026):
  - `check_reports`, latest row per check (4 rows, so the limit of 20 did not cut any off): health, 1 Dec 22:00, status `warn`, with "4 run(s) this week had a failed step. The Activity page lists what failed."; taxonomy, same time, `warn`, "16 subcategories with nothing in them"; rules and figures, `ok`.
  - `runs` with status `problems`, the 4 most recent: 1 Dec 08:00 (1 error), 26 Nov 17:00, 16:00 and 15:00 (2 errors each). All four are in the table; the first three are outside the last 7 days, so the warning counts only the 1 Dec run "this week".
  - So the health check's own message points to a page where the owner must pick each day to find the failure.
- Change: on the Overview, above the cards, show one line only when there are runs with status `problems` in the last 7 days, for example "4 runs this week had a failed step, and the taxonomy check has 16 empty subcategories. See Activity." Link or name the Activity page. Show nothing when there are none. Read the latest `check_reports` row per check for the warning text. No new table, no change to what is written.
- DONE test: with the database as above, the Overview shows the line with "4 runs" and the taxonomy warning; with no `problems` runs in 7 days and no warnings, the line does not appear. A search of `src/dashboard` finds the `check_reports` read, and nothing that writes.
- needs owner: no (display only; no payments, splits, figures, schema or worker change). Needs the owner's eyes: no.

### 2. The Overview's figures do not say which basis each Net and Savings Rate uses
- lens: look (look 1), with purpose (P2)
- Where: `src/dashboard/views/overview.py` lines 164-181 (both `_section` calls, with the Standard and Actual titles and the subtitles "by amount sign" and "by category role"), lines 170-174 and 184-189 (the cards with the same labels); the monthly table at lines 268-286 (Income, Spend, Net and Savings Rate built from role masks) and 300-302 (the Net help text "Income minus Spend." says nothing about basis); `src/dashboard/ui.py` lines 105-112 (`_section`, and the ⓘ tooltip that holds the explanation).
- What a person sees now: two rows of cards titled Income, Spend, Net and Savings Rate with different numbers, and a monthly table below with the same labels on a third basis. The basis is in small grey subtitle text (`rgba(255,255,255,0.5)`, 0.8rem) and in the ⓘ tooltip, which shows on hover only. The monthly table's Net and Savings Rate have no basis at all.
- Why it matters for the purpose: these are the first figures people read. The same label on two or three bases invites comparing them as one measure, which is the question the owner most needs answered.
- Evidence: Standard counts by amount sign (overview.py lines 12-17). Actual counts by role (lines 19-24 for the previous period, and the role masks from line 30 on). The monthly table uses the role lists (lines 264-275), so its Income and Spend are not the Standard figures. Code reading only; I did not compare the numbers, and the owner's eyes should confirm the gap in practice.
- Change: show the basis as visible text in each section title (for example "Standard · counted by amount sign"), at the same size as the card labels. Add the same basis to the monthly table's heading or Net column help. Keep the labels on the cards as they are.
- DONE test: with the Overview open, each section header shows its basis as plain text, and the monthly expander's table shows its basis in visible text, not only a `help` tooltip. The text is in the page's markdown output.
- needs owner: yes (the labels say what the figures count). Needs the owner's eyes: yes, to confirm the monthly table is meant to be on the Actual basis.

### 3. An empty date range shows £0.00 cards with no explanation
- lens: look
- Where: `src/dashboard/views/overview.py` lines 160-162 (the caption) and 164-189 (the cards), with no check on `filtered.empty`; `src/dashboard/ui.py` `_fmt`.
- What a person sees now: a range with no payments shows four cards at £0.00, Savings Rate as "—", and "0 transactions · 0 unclassified." The only empty message, "No data in current filter range.", is inside the closed Monthly breakdown expander (line 308).
- Why it matters for the purpose: £0.00 income reads as a real result. A reader can take an empty filter for a month with no money at all, and trust a wrong answer.
- Evidence: `_fmt(0)` returns "£0.00" (only None or NaN gives "—"). Nothing in overview.py checks `filtered.empty` before the cards.
- Change: when `filtered` is empty, show one info line ("No payments in this range.") in place of the cards and the caption. Leave the page as it is when there is data.
- DONE test: a date range with no payments shows the info line and no £0.00 cards. A range with data renders the same cards as before.
- needs owner: yes (it changes how zero figures are shown).

### 4. Overview card figures may be cut off at mid-width screens
- lens: look
- Where: `src/dashboard/ui.py` lines 96-99 (the figure: `font-size:1.6rem`, `white-space:nowrap; overflow:hidden; text-overflow:ellipsis`) and lines 115-122 (`_card_rows`, `per_row=4`, `st.columns(per_row)`).
- What a person sees now: each row is always four columns. Streamlit stacks columns only at phone width, so between about 640px and 1000px with the sidebar open, each card is roughly 150px wide. A large figure such as "−£28,906.31" may not fit at 1.6rem and would end in an ellipsis.
- Why it matters for the purpose: the ellipsis hides digits from the figure the card exists to show.
- Evidence: the layout code above. This is an estimate from CSS and column widths, not something I have seen rendered. Needs the owner's eyes at about 800px wide, with the sidebar open, on the Overview.
- Change: let the figure's font size scale down at narrow widths (a CSS `clamp()` on `font-size`), or use two columns per row below a width threshold.
- DONE test: at about 800px wide with the sidebar open, the largest Overview figure shows in full with no ellipsis, checked by eye.
- needs owner: yes (figures). Needs the owner's eyes: yes.

### 5. Split payments: every cache miss reads the whole transaction_lines view
- lens: speed
- Where: `src/dashboard/dashboard.py` lines 66-85 (`load_split_parts`), called at line 110. It runs before the open page on every rerun, with the 60-second cache around it.
- What a person waits for now: the first click after the cache runs out, or after any save clears it (a payment save, a rule change, Refresh data), waits for `load_transactions` (about 1.0s) and then `load_split_parts` (about 1.2s), so roughly 2.2s before the page starts to draw, behind the "Loading split payments..." spinner.
- Why it matters for the purpose: it happens on the first click after every save, and about once a minute while the dashboard is in use. Each wait is a full-table read that returns 3 split rows today.
- Evidence: read-only EXPLAIN on the query. Plan total cost is 284,495..284,508 for `load_split_parts`, against 96,217..96,232 for `load_transactions`. The plan scans every transaction through `transaction_lines` (its unsplit branch uses `NOT EXISTS` over all payments) and only then keeps the split ones. Best-of-three timings on the same connection: `load_split_parts` 1.17s for 3 rows; `load_transactions` 0.99s for 1,014 rows; `SELECT 1` 0.01s.
- Change: read the latest split's lines straight from `split_events` for the split payments only, joining parent and subcategory names and roles the way `transaction_lines` does, so unsplit payments are never scanned.
- DONE test: `load_split_parts` returns the same rows (id, line_no, amount, llm_category, llm_subcategory, role) before and after for every split payment; EXPLAIN shows no scan of unsplit payments; cold-cache time for the load is recorded before and after with the same script, and is lower after.
- needs owner: yes (the category and role of each split part feed the category totals).

### 6. Activity and AI pages draw with no loading state
- lens: look
- Where: `src/dashboard/ui.py` lines 9-12 (`cached_read` passes `show_spinner=False`); `src/dashboard/views/activity.py` lines 17-24 (every read goes through `cached_read`), with the caption at line 98 and the first query-driven block at line 154; `src/dashboard/views/ai.py` lines 22-30, caption at line 67, first query-driven section "Spend" at line 84.
- What a person sees now: the dashboard's own loaders show a text spinner ("Loading transactions...", "Loading split payments...", `src/dashboard/dashboard.py` lines 43, 66, 88). The Activity and AI reads, cached in #158, pass `show_spinner=False`. On a cold cache, or the first visit after the 60-second TTL runs out, the page is part-drawn with no sign it is working until the queries return. Needs the owner's eyes to confirm how long the gap is.
- Why it matters for the purpose: a blank gap looks like a broken page, and the owner cannot tell a slow query from an error, which is the difference between "wait" and "look at Activity".
- Evidence: `cached_read(fn, ttl=60)` returns `st.cache_data(ttl=ttl, show_spinner=False)(...)`. Both pages wrap their reads in it.
- Change: add a spinner label parameter to `cached_read` (for example `"Loading activity..."` and `"Loading AI calls..."`) and pass one from each page. Keep the caching.
- DONE test: `cached_read` takes a spinner label, and both pages pass one. With the cache cleared, the page shows that text until the reads finish.
- needs owner: no.

### 7. Payment details: the open payment's reads run on every rerun
- lens: speed
- Where: `src/dashboard/views/payment.py` line 157 (`get_payment`), line 211 (`get_payment_history`), lines 59 and 61 (`get_split`, `get_subcategory_options`, in the split editor). All four are uncached (`src/pipeline/payment_store.py`, `src/pipeline/split_store.py`). Line 99 (`dbf.get_con()`) only runs on save.
- What a person waits for now: each click on the page (picking a payment, a button, a selectbox) repeats the history query for that payment, and the split lookups whenever the split editor shows. `load_payments` is cached for 30s, but these are not.
- Why it matters for the purpose: this is where the owner reads what a payment meant and what has happened to it, so every control on it repeats the reads.
- Evidence: code only, not timed. `get_payment_history` is one query that UNIONs several tables (`transactions_raw`, `transaction_updates` and others). I did not get its plan: the SQL extraction from `payment_store.py` was not finished. The save path already calls `st.cache_data.clear()` (`src/dashboard/payment_actions.py` line 85), so a cache keyed by payment id has a clear point.
- Change: cache `get_payment`, `get_payment_history`, `get_split` and `get_subcategory_options` per payment id with `st.cache_data` (ttl 30), and let the existing save paths clear it.
- DONE test: with a payment open, a widget click doesn't run `get_payment_history` again (checked by counting calls in a test); a split or payment save shows the new history on the next run. Changes made by the Telegram bot or server appear within 30 seconds, not at once.
- needs owner: yes (payment history and split display are payment data).

## In progress

(none)

## Review

(none)

## Done

- Split editor: skipped payments explained, form starts from the saved split, unplaced parts counted (#156).
- Every dashboard page renders on seeded data (#157).
- Activity and AI page reads cached (#158).
