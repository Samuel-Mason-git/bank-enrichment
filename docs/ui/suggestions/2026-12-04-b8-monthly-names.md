# Suggestion: Backlog 8, monthly breakdown names its basis and the savings-pots rate gets one name

Built from the approved Backlog item 8 in `docs/ui/plan.md` (owner approved 4 Dec 2026). Branch `ui-b8-monthly-names`, based on origin/main 9f115b7.

## Suggestion

### 8. The Overview's monthly breakdown names its basis, and its two savings rates get one name each
- lens: look (label)
- Where: `src/dashboard/views/overview.py`, the expander "Monthly breakdown" (origin/main line 317; worktree line 260), the rate columns (origin/main lines 343, 353 and 362-363; worktree lines 285-286, 294 and 301-304). `src/dashboard/views/over_time.py`, the Saved Rate column of the Monthly Totals table (worktree line 154; the table is at origin/main line 261). Compare the table's expander on Over Time, "Monthly Totals (Actual)" (origin/main line 261).
- What a person sees now: the expander says nothing about its basis, although the Standard and Actual cards above name theirs. "Savings Rate" is Net over Income, and "Saved Rate" sits beside it with the help text "Saved as a share of Income.", with no word about savings pots.
- Why it matters for the purpose: the monthly table is read against the cards. A reader who compares a month's Net here with a Standard card can take two bases for one figure. Two rate columns with near-identical names invite a comparison the page does not show.
- Evidence: the lines above, read on origin/main (f111e31) and the worktree. Done item 1 (#170) named the basis on the cards only.
- Change: retitle the expander "Monthly breakdown (Actual)", as Over Time does. Rename the Saved Rate column on both pages to one agreed name (for example "Put aside", or "% to pots"), with the help text "Saved into savings pots, as a share of Income.". The owner chooses the name. Values unchanged.
- DONE test: the expander title says Actual; the saved-pots column has the one agreed name and help text on the Overview and Over Time; every value is the same as before on the seeded fixtures.
- needs owner: yes (it changes the names of figures and what the labels say they count). Needs the owner's eyes: no.

## Evidence

- Read on origin/main 9f115b7. Line numbers in the plan (written against f111e31) still match: `src/dashboard/views/overview.py` line 317 (the "Monthly breakdown" expander), lines 343 and 362-363 (the Saved Rate column); `src/dashboard/views/over_time.py` line 154 (Saved Rate computed), line 261 (the "Monthly Totals (Actual)" expander), lines 295-296 (its column config).
- Before this change the Overview's expander title had no basis, while Over Time's said "(Actual)". The Overview's "Saved Rate" help read "Saved as a share of Income.", and Over Time's read "Saved as a percentage of Income. Blank when there was no income that month." Both columns were named "Saved Rate" with the same figure, and the Overview's "Savings Rate" sits beside it.
- `grep -rn "Saved Rate" src tests` before the change found only the three over_time.py lines and the two overview.py lines listed above, so no other page or test depends on the old name.

## What changed

- `overview.py`: expander title "Monthly breakdown" becomes "Monthly breakdown (Actual)". The column "Saved Rate" becomes "Put aside", with help "Saved into savings pots, as a share of Income.". Values are computed exactly as before (only the name changes).
- `over_time.py`: the Monthly Totals column "Saved Rate" becomes "Put aside" in the computation, the column list and the column config, with the same help text. The Over Time column loses its old "Blank when there was no income that month." note, so both pages carry the same help text as the DONE test asks.
- `tests/test_dashboard_apptest.py`: the existing assertion on the expander label now expects "Monthly breakdown (Actual)". New test `test_monthly_tables_name_their_basis_and_share_one_savings_pots_name` checks, on the Overview and on Over Time, that the table has a "Put aside" column, no "Saved Rate" column, and that the column's help is the agreed text.
- No change to payments, splits, schema, the worker, dependencies or any figure's computation.

## Tests

Commands, in the worktree `C:/Users/mason/Projects/worktrees/ui-b8-monthly-names`:

- Targeted: `TEST_POSTGRES_URL=postgresql://postgres:x@localhost:55440/postgres REQUIRE_POSTGRES_TESTS=1 poetry run pytest -q -p no:warnings tests/test_dashboard_apptest.py -k "monthly_tables or monthly_breakdown or empty_date_range or savings_rate"` gave 5 passed, 51 deselected.
- Full suite: `TEST_POSTGRES_URL=postgresql://postgres:x@localhost:55440/postgres REQUIRE_POSTGRES_TESTS=1 poetry run pytest -q -p no:warnings --cov=src --cov-fail-under=80` gave 1557 passed, 1 failed, 2 skipped (1560 collected). The one failure is `tests/test_backup_location.py::test_a_windows_path_is_refused_with_the_wsl_form`, the allowed Windows-only failure. Total coverage 86.31%, above the 80% gate.

## Could not check

- Not rendered in a browser. The labels and help text were checked through Streamlit's AppTest data (column names and column config), not by looking at the page, and nothing was checked at 800px.
- The DONE test asks that "every value is the same as before on the seeded fixtures". No before-and-after value comparison was run. The change renames the column and the title only, and the test does not compare the numbers.
- The name "Put aside" was chosen by the builder from the two examples in the plan. The plan says the owner chooses the name, so the owner needs to confirm it or swap it for "% to pots" or another name. Changing it is a one-word edit in the two files.

## Reviewer notes

Pending review.
