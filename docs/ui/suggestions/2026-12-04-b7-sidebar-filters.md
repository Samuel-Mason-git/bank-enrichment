# Backlog 7: the sidebar's date and category filters show on pages that ignore them

## Suggestion

### 7. The sidebar's date and category filters show on pages that ignore them
- lens: look
- Where: `src/dashboard/dashboard.py`, the Date Range, Categories and Search blocks (origin/main line 127 onward, drawn before `page.run()` at line 307, on every page). Pages that do not use them: `views/subscriptions.py` line 10 and `views/settings.py` line 28 (both `df, = shared('df')`, the unfiltered frame); `views/budget.py` (its own month picker), `views/queue.py`, `views/payment.py`, `views/rules.py`, `views/activity.py` and `views/ai.py` (none takes a shared frame). `views/ask.py` already says it ignores the sidebar.
- What a person sees now: the same filter block on all 14 pages. Only the Ask page says the filters are ignored.
- Why it matters for the purpose: an owner who sets "This month" and then opens Subscriptions may read its list as filtered to that month, when it is not. A figure that looks filtered and is not is a wrong answer the owner can trust.
- Evidence: the lines above, read on origin/main. Code reading, not seen rendered.
- Change: show the filter block only on the five pages that use it (Overview, Over Time, Transactions, Category Drill-Down, Top Merchants), or put a one-line caption under the sidebar's heading on the others. The owner chooses between hiding and captioning.
- DONE test: on Budget, Subscriptions, Settings, Queue, Payment details, Rules, Activity and AI usage, the sidebar either hides the date and category filters or shows a caption that the page ignores them; the five filtered pages look as they do now.
- needs owner: yes (the caption is a label, and the owner chooses hide or caption). Needs the owner's eyes: yes.

## Evidence

Read on the worktree base, origin/main at 9f115b7 (PR #178 merge), before any change:

- `src/dashboard/dashboard.py`: the sidebar's "Date Range" block at line 127, "Categories" at line 162, "Search & Display" at line 176, and "Exclude" at line 182. `st.navigation` at line 281 runs after the sidebar is drawn, and `page.run()` at line 307. The filtered frames (`filtered`, `filtered_lines`, and their previous-period twins) are passed to pages through `share()` at line 269.
- Pages that read the shared frames: `overview.py` (`filtered_lines`), `over_time.py` (`filtered_lines`), `transactions.py` (`filtered`), `drill_down.py` (`filtered_lines`), `merchants.py` (`filtered`). These are the five the DONE test keeps as they are.
- Pages that do not: `subscriptions.py` line 10 and `settings.py` line 28 read `shared('df')`, the unfiltered frame. Budget, Queue, Payment details, Rules, Activity and AI usage take no shared frame.
- The line numbers in the Backlog entry match the current file.

## What changed

- `src/dashboard/dashboard.py`:
  - Under the sidebar's "Filters" title, a placeholder container (`_filter_note`) is created before the filter blocks.
  - After `st.navigation`, when `page.title` is one of Budget, Subscriptions, Settings, Queue, Payment details, Rules, Activity or AI usage, a caption goes into the placeholder: "This page ignores the date, category, search and exclude filters below."
  - The filters themselves, and the data passed to pages, are unchanged. The caption was chosen over hiding, because hiding would need the navigation to run before the sidebar and would change which filter state the Export CSV button uses. The owner's choice between hide and caption is still open (see Reviewer notes).
  - The caption names search and exclude too, because those filters are also ignored on these pages. The Backlog entry names only date and category.
- `tests/test_dashboard_apptest.py`: two parametrized tests added at the end of the file, in the existing AppTest style.
  - `test_sidebar_says_when_a_page_ignores_its_filters`, 8 cases (budget, subscriptions, settings, queue, payment, rules, activity, ai).
  - `test_sidebar_has_no_ignore_note_on_pages_that_use_the_filters`, 5 cases (overview, over_time, transactions, drill_down, merchants).
- No change to payments, splits, schema, the worker, dependencies, `.gitignore`, or `docs/ui/plan.md`.

## Tests

Commands run in `C:/Users/mason/Projects/worktrees/ui-b7-sidebar-filters` against Postgres 18 in Docker (`ui-pg-b7`, port 55441):

- New tests only: `poetry run pytest -q -p no:warnings tests/test_dashboard_apptest.py -k "ignores_its_filters or ignore_note"`: 13 passed.
- The same new tests with `src/dashboard/dashboard.py` stashed (without the change): 8 failed, 5 passed. The 5 that pass are the filtered-page cases, which should pass without the change.
- Full suite: `TEST_POSTGRES_URL=postgresql://postgres:x@localhost:55441/postgres REQUIRE_POSTGRES_TESTS=1 poetry run pytest -q -p no:warnings --cov=src --cov-fail-under=80`
  - Result: 1 failed, 1569 passed, 2 skipped in 243.94s.
  - Coverage: 86.29% (required 80%).
  - The one failure is `tests/test_backup_location.py::test_a_windows_path_is_refused_with_the_wsl_form`, the Windows-only failure the brief allows.

## Could not check

- Not seen rendered. The caption's position under the sidebar's heading, its wrapping at narrow widths, and the look of the five filtered pages were not viewed in a browser. The AppTest checks text and element placement only.
- The 800px check is still the owner's to make.
- Hiding was not built. The owner chooses between hide and caption; if hiding is wanted, the navigation has to be read before the sidebar is drawn.
- The Export CSV button still follows the filters on the eight pages that ignore them, because it sits on the shared sidebar. This was not changed.

## Reviewer notes

Pending review.
