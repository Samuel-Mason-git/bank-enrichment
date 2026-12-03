# Split payments: read the split parts without the transaction_lines view

## Suggestion

### 4. Split payments: every cache miss reads the whole transaction_lines view
- lens: speed
- Where: `src/dashboard/dashboard.py` lines 66-85 (`load_split_parts`), called at line 110. It runs before the open page on every rerun, with the 60-second cache around it.
- What a person waits for now: the first click after the cache runs out, or after any save clears it (a payment save, a rule change, Refresh data), waits for `load_transactions` (about 1.0s) and then `load_split_parts` (about 1.2s), so roughly 2.2s before the page starts to draw, behind the "Loading split payments..." spinner.
- Why it matters for the purpose: it happens on the first click after every save, and about once a minute while the dashboard is in use. Each wait is a full-table read that returns 3 split rows today.
- Evidence: read-only EXPLAIN on the query. Plan total cost is 284,495..284,508 for `load_split_parts`, against 96,217..96,232 for `load_transactions`. The plan scans every transaction through `transaction_lines` (its unsplit branch uses `NOT EXISTS` over all payments) and only then keeps the split ones. Best-of-three timings on the same connection: `load_split_parts` 1.17s for 3 rows; `load_transactions` 0.99s for 1,014 rows; `SELECT 1` 0.01s. Re-checked 3 Dec 2026: lines 66-85 now take the split ids from `split_events`, but the query still reads `transaction_lines` for those ids. Best wall time 1.21s for 3 rows; `EXPLAIN ANALYZE` execution 1.21s. The change below still applies.
- Change: read the latest split's lines straight from `split_events` for the split payments only, joining parent and subcategory names and roles the way `transaction_lines` does, so `transaction_lines` is never read.
- DONE test: `load_split_parts` returns the same rows (id, line_no, amount, llm_category, llm_subcategory, role) before and after for every split payment; EXPLAIN shows no scan of unsplit payments; cold-cache time for the load is recorded before and after with the same script, and is lower after.
- needs owner: yes (the category and role of each split part feed the category totals).

## Evidence

- Plan item 4 (`docs/ui/plan.md` on `ui-loop`): `load_split_parts` plan total 284,495..284,508 against 96,217..96,232 for `load_transactions` (read-only EXPLAIN recorded on the owner's data, 3 Dec 2026). The old query scans every payment through `transaction_lines`.
- Re-checked on the owner's data: best wall time 1.21 s for 3 rows, against 1.02 s for `load_transactions` on 1,014 rows.
- The old query is on `origin/main` in `load_split_parts` (`src/dashboard/dashboard.py`, before this change).

## What changed

- `src/pipeline/split_store.py`: new `read_split_parts()`. It reads `split_events` (latest split per payment, only if it has lines) and joins `transactions`, `parent_categories`, `subcategories` and `category_roles` the way `transaction_lines` does. It returns `(columns, rows)` with the columns `id, line_no, amount, llm_category, llm_subcategory, role`. Blank line added before the function.
- `src/dashboard/dashboard.py`: `load_split_parts` calls `split_store.read_split_parts()`. The 60-second cache is unchanged.
- `tests/test_split_parts.py`: the rows are compared to `transaction_lines` for the split payments. Two checks added: the cleared payment matches the view's unsplit line (line_no 0) and is left out of the read; and an AST check that the SQL strings in `read_split_parts` never name `transaction_lines` (the docstring is excluded, as it names the view on purpose).
- `tests/test_backup_location.py`: restored to `origin/main`'s version in its own commit (`Backup test: restore main's version (CI runs on Linux)`). The Windows-path test fails on this Windows machine only.

## Tests

Commands, run from the worktree `C:/Users/mason/Projects/worktrees/ui-split-reads`:

- `TEST_POSTGRES_URL=postgresql://postgres:x@localhost:55435/postgres REQUIRE_POSTGRES_TESTS=1 poetry run pytest -q -p no:warnings tests/test_split_parts.py`: 3 passed.
- `TEST_POSTGRES_URL=postgresql://postgres:x@localhost:55435/postgres REQUIRE_POSTGRES_TESTS=1 poetry run pytest -q -p no:warnings --cov=src --cov-fail-under=80`: 1 failed, 1540 passed, 2 skipped in 336.31 s. Total coverage 86.19% (gate 80%). The one failure is `tests/test_backup_location.py::test_a_windows_path_is_refused_with_the_wsl_form`, the restored Windows-path test, expected on this machine only.

## Timing

- Carried over, not re-measured. The numbers are from the designer's seed: 278 ms before and 111 ms after, median of 7 to 8 runs, cold cache.
- Why not re-measured: the test DB on port 55435 has no tables (the `public` schema is empty and the test fixture's schema is dropped at session end). Building a seed would be a write, and this run is limited to read-only queries on the test DB.
- The designer's exact method is not written down in what I have, so it is not re-verified here.

## EXPLAIN

- Old query (`origin/main` `load_split_parts`) on the test DB: `ERROR: relation "split_events" does not exist`. No plan produced.
- New query (`read_split_parts`) on the test DB: the same error. No plan produced.
- Plan total for the old query on the owner's data, as recorded in plan.md: 284,495..284,508. The new query's plan total has not been measured.

## Could not check

- The owner's real data timing for the new read. The plan records 1.21 s before for `load_split_parts` on the owner's data. No after number exists for that data.
- Re-measured timings on the seed (the test DB has no seed; see Timing).
- EXPLAIN plan totals for both queries on a seeded test DB (see EXPLAIN).
- Owner sign-off: required before merge, since this changes how split categories are read.

## Reviewer notes

