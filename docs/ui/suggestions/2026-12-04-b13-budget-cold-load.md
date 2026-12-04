# Budget: read the ledger once per page load

## Suggestion

### 13. Budget takes about 5.7 s on a cold cache, because its reads each recompute the payment ledger
- lens: speed (tag `lens: speed`)
- Where: `src/dashboard/views/budget.py`, `_standing` (origin/main line 23) and `_history` (line 29), both cached 60 s; the month's standing at line 157 (and the current month too when a past month is picked, line 158); `_history_chart()` at line 192. The reads are in `src/pipeline/budgets.py`: `spent_by_category` (line 134), `suggestions`, `month_budgets` and `history`.
- What a person waits for now: opening Budget, changing its month, or the first click after a minute. The month's figures take about 3.7 s, and the six-month chart about 2.0 s more, one after the other. A past month also loads the current month, another 3.7 s.
- Why it matters for the purpose: this is the slowest page in the app, and it is where the owner checks money at month end. It is ranked last because speed comes after the answer; the items above come first.
- Evidence (read-only, medians of 3, worktree run): `spent_by_category` for Dec 2026 1,561 ms; `suggestions` for Dec 2026 2,107 ms; `history(6)` 2,010 ms; `month_budgets` for Dec 2026 3,786 ms. EXPLAIN ANALYZE of the Dec spend query: 1,557 ms; the created_at filter runs after `transaction_lines` has been built for all 1,022 payments. Backlog 4 (merged, #173) covered split parts only.
- Change: compute the view once per page load: one grouped read over the whole window the page needs (the selected month, its suggestion months and the six history months), and let `month_budgets`, `suggestions` and `history` take their figures from it. Telegram and Ask call the same functions, so keep their signatures.
- DONE test: a query counter on the connection shows one Budget page load reads `transaction_lines` once, and a rerun for the same month reads nothing (`test_a_cold_budget_load_reads_the_ledger_once`); `month_budgets` and `history` return the hard-coded figures origin/main produced for the seeded fixtures (`test_one_shared_read_gives_the_same_history_and_standings`). The under-2 s cold load is not a suite test: it was measured by a manual probe (see Timing).
- needs owner: yes (it changes the code that computes budget figures; the values must not change). Needs the owner's eyes: no.

Owner approval: given on 4 Dec 2026.

## Evidence

- Before (test DB seed, see Timing): a cold Budget load read `transaction_lines` 3 times (the selected month's standing, its suggestions' spend window, and the six-month history), and a month change read it 2 more times.
- The code path is in `src/dashboard/views/budget.py` (`_standing`, `_history`) and `src/pipeline/budgets.py` (`spent_by_category`, `suggestions`, `month_budgets`, `history`), each of which ran its own grouped query over `transaction_lines`.
- Line numbers on this branch (PR head dcf1559, not origin/main): `budgets.py` `spent_by_category` line 135, `spend_by_month` line 148, `_spent_in` line 163, `suggestions` line 173, `month_budgets` line 262, `history` line 305. `budget.py` `_spend` line 24, `_standing` line 31, `_history` line 37.

## What changed

- `src/pipeline/budgets.py`:
  - New `spend_by_month(first, last, con=None)`: one grouped query over `transaction_lines` returning outgoing spend-role money per (month, parent category). Same filters as `spent_by_category`.
  - New `_spent_in(spend, first, last)`: sums those rows per category for a range of months, with exact `Decimal` sums so the figures match `spent_by_category` to the penny.
  - `month_budgets`, `suggestions` and `history` take an optional `spend=` argument. When it is not given they make their own single read, so Telegram, Ask, the worker and the monthly summary keep their signatures and behaviour.
  - `spent_by_category` is unchanged (still used by `week_alert_due`).
  - `suggestions` still runs its one `transaction_roles` count query; that is not a `transaction_lines` read.
- `src/dashboard/views/budget.py`: a new cached `_spend()` reads the ledger once for the sixteen months the page can need (the selected month back eleven months, plus its three suggestion months, and the six history months). `_standing` and `_history` pass it in. The 60 s cache and its clearing on save are unchanged.
- `tests/test_budgets.py`: `test_one_shared_read_gives_the_same_history_and_standings`. Hard-coded history values for the `shop` fixture (Jul 90, Aug 120, Sep 145, Oct 110, budgets 250), and hard-coded `month_budgets` values for Sep and Oct (budgets Food & Drink 200, Shopping 50: day, days, statuses with projected, state and note), captured from origin/main's code on the same data. The shared-read standings are also checked equal to the standalone ones. `test_an_unbudgeted_category_gets_its_spend_and_suggestion_from_the_shared_read`: the same hard-coded approach for Sep and Oct with Shopping unbudgeted (its spend, suggested amount, and the Food & Drink standing), captured from origin/main on the same seed.
- `tests/test_budget_page.py`: `test_a_cold_budget_load_reads_the_ledger_once`. Counts `transaction_lines` reads on the connection: exactly 1 on a cold load, no extra read when the month is changed, and no extra read on a rerun for the same month.
- No schema, worker, payments or splits changes. No new dependencies.

## Tests

Test database: Postgres 18 in Docker (container `ui-pg-b13`, port 55446).

Targeted, after the change:

```
TEST_POSTGRES_URL=postgresql://postgres:x@localhost:55446/postgres REQUIRE_POSTGRES_TESTS=1 poetry run pytest -q -p no:warnings tests/test_budgets.py tests/test_budget_page.py
```

Result: 54 passed.

Full suite:

```
TEST_POSTGRES_URL=postgresql://postgres:x@localhost:55446/postgres REQUIRE_POSTGRES_TESTS=1 poetry run pytest -q -p no:warnings --cov=src --cov-fail-under=80
```

Result: 1 failed, 1559 passed, 2 skipped in 180.49s. Coverage 86.33% (gate 80%, reached). The one failure is `tests/test_backup_location.py::test_a_windows_path_is_refused_with_the_wsl_form`, the allowed Windows-only failure. The pytest exit code is 1 only because of it.

Figures check (not committed, a temporary probe run before and after): for each of the 12 selectable months, `month_budgets` (all fields, via `dataclasses.asdict`), plus `history(6)`, on a seeded database. Result: identical before and after, and the rendered Budget page cards (the markdown text) for the default month and September are identical.

## Timing

Method: a one-off manual pytest probe, not committed and not part of the suite (it has no assertion on time), run against the test DB seeded with the shared test fixtures (`money` and `shop`, 10 hand-written payments) plus 1,000 generated payments from June 2025 to Dec 2026 (random, seed 13) and three budgets. It ran Streamlit's `AppTest` on `views/budget.py` with the date fixed to 4 Dec 2026. "Cold" means `st.cache_data` cleared before each run. The Postgres buffer cache was warm, and this was a local Docker Postgres, so these are not the owner's timings. Three cold runs each:

| | cold run 1 (incl. warm-up) | cold run 2 | cold run 3 | median | `transaction_lines` reads per cold load | month change reads |
|---|---|---|---|---|---|---|
| Before (main) | 5.52 s | 0.76 s | 0.72 s | 0.76 s | 3 | 2 |
| After | 3.52 s | 0.63 s | 0.62 s | 0.63 s | 1 | 0 |

The seed is small enough that the gain here is modest. The 5.7 s on the owner's real data is not reproduced in this environment.

## Could not check

- The owner's real-data timing. The 5.7 s cold load and the 3.7 s and 2.0 s figures came from the owner's database, not from this test seed. The local seed cold load is 0.6 to 0.8 s before and after, so the manual probe's under-2 s result holds here but says little about the owner's data. Please check the Budget page on the real database.
- Whether the sixteen-month window stays fast on a much larger ledger. It is one grouped query, so the cost should track the single read that already happened.

## Reviewer notes

Pending review.
