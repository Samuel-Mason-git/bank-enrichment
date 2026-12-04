# Suggestion: Backlog 8, monthly breakdown names its basis and the savings-pots rate gets one name

Built from Backlog item 8 in `docs/ui/plan.md`. Branch `ui-b8-monthly-names`, based on origin/main 9f115b7. Approval: the owner's to confirm. origin/main `docs/ui/plan.md` has no item 8, and its approval line (3 Dec 2026) covers items 2, 3, 4 and 5 only.

## Suggestion

### 8. The Overview's monthly breakdown names its basis, and its two savings rates get one name each
- lens: look (label)
- Where: `src/dashboard/views/overview.py`, the expander "Monthly breakdown" (origin/main line 317; worktree line 260), the rate columns (origin/main lines 343, 353 and 362-363; worktree lines 285-286, 294 and 301-304). `src/dashboard/views/over_time.py`, the Saved Rate column of the Monthly Totals table (worktree line 154; the table is at origin/main line 261). Compare the table's expander on Over Time, "Monthly Totals (Actual)" (origin/main line 261).
- What a person sees now: the expander says nothing about its basis, although the Standard and Actual cards above name theirs. "Savings Rate" is Net over Income, and "Saved Rate" sits beside it with the help text "Saved as a share of Income.", with no word about savings pots.
- Why it matters for the purpose: the monthly table is read against the cards. A reader who compares a month's Net here with a Standard card can take two bases for one figure. Two rate columns with near-identical names invite a comparison the page does not show.
- Evidence: the lines above, read on origin/main (f111e31) and the worktree. Done item 1 (#170) named the basis on the cards only.
- Change: retitle the expander "Monthly breakdown (Actual)", as Over Time does. Rename the Saved Rate column on both pages to one agreed name (for example "Put aside", or "% to pots"), with the help text "Saved into savings pots, as a share of Income. Blank when there was no income that month.". The owner chooses the name. Values unchanged.
- DONE test: the expander title says Actual; the saved-pots column has the one agreed name and help text on the Overview and Over Time; every value is the same as before on the seeded fixtures.
- needs owner: yes (it changes the names of figures and what the labels say they count). Needs the owner's eyes: no.

## Evidence

Grep, run on origin/main 9f115b7 with `git grep -n "Saved Rate" origin/main -- src tests`, output verbatim:

```
origin/main:src/dashboard/views/over_time.py:154:    monthly_totals_raw["Saved Rate"] = (
origin/main:src/dashboard/views/over_time.py:266:                "Invested", "Investment Rate", "Saved", "Saved Rate",
origin/main:src/dashboard/views/over_time.py:295:                "Saved Rate": st.column_config.NumberColumn(
origin/main:src/dashboard/views/over_time.py:296:                    "Saved Rate", format="%.1f%%",
origin/main:src/dashboard/views/overview.py:343:        _monthly["Saved Rate"] = _monthly["_saved"] / _per_income * 100
origin/main:src/dashboard/views/overview.py:353:                      "Net", "Savings Rate", "Saved Rate"]],
origin/main:src/dashboard/views/overview.py:362:                "Saved Rate": st.column_config.NumberColumn(
origin/main:src/dashboard/views/overview.py:363:                    "Saved Rate", format="%.1f%%", help="Saved as a share of Income."),
```

Source on origin/main, verbatim:

`src/dashboard/views/over_time.py`, lines 154-156 and 295-296:

```
    monthly_totals_raw["Saved Rate"] = (
        monthly_totals_raw["Saved"] / monthly_totals_raw["Income"].replace(0, float("nan")) * 100
    ).round(1)
```

```
                "Saved Rate": st.column_config.NumberColumn(
                    "Saved Rate", format="%.1f%%",
                    help="Saved as a percentage of Income. Blank when there was no income that month."),
```

`src/dashboard/views/overview.py`, lines 314-317, 343 and 362-363:

```
st.divider()
with st.expander("Monthly breakdown", expanded=False):
```

```
        _monthly["Saved Rate"] = _monthly["_saved"] / _per_income * 100
```

```
                "Saved Rate": st.column_config.NumberColumn(
                    "Saved Rate", format="%.1f%%", help="Saved as a share of Income."),
```

- Before this change the Overview's expander title had no basis, while Over Time's said "(Actual)". The Overview's "Saved Rate" help read "Saved as a share of Income.", and Over Time's read "Saved as a percentage of Income. Blank when there was no income that month." Both columns were named "Saved Rate" with the same figure, and the Overview's "Savings Rate" sits beside it.
- The grep above shows the only uses of "Saved Rate" in `src` and `tests` on origin/main are the lines listed, so no other page or test depends on the old name.

## What changed

- `overview.py`: expander title "Monthly breakdown" becomes "Monthly breakdown (Actual)". The column "Saved Rate" becomes "Put aside", with help "Saved into savings pots, as a share of Income. Blank when there was no income that month.", the same sentence Over Time had before. Values are computed exactly as before (only the name and help change).
- `over_time.py`: the Monthly Totals column "Saved Rate" becomes "Put aside" in the computation, the column list and the column config. Its help keeps the original sentence, "Blank when there was no income that month.", so both pages carry the same help text.
- `tests/test_dashboard_apptest.py`: the existing assertion on the expander label now expects "Monthly breakdown (Actual)". The new test `test_monthly_tables_name_their_basis_and_share_one_savings_pots_name` seeds an October 2026 with £2,000.00 income, £250.00 invested and £500.00 saved (the figures `_seed_investment_and_saving` and the existing refund test already assert). It checks that the Actual cards show Income £2,000.00, Invested £250.00 and Saved £500.00, and that the Overview's October row shows Income 2000.0, Invested 250.0, Saved 500.0, Net 2000.0, Savings Rate 100.0 and Put aside 25.0 (the value the old "Saved Rate" column gave). It also checks that "Put aside" has the agreed help text on the Overview and Over Time, and that no "Saved Rate" column is left.
- No change to payments, splits, schema, the worker, dependencies or any figure's computation.

## Tests

Commands, in the worktree `C:/Users/mason/Projects/worktrees/ui-b8-monthly-names`, with `TEST_POSTGRES_URL` and `REQUIRE_POSTGRES_TESTS=1` set:

- Targeted: `poetry run pytest -q -p no:warnings tests/test_dashboard_apptest.py -k "monthly_tables or monthly_breakdown or empty_date_range or savings_rate or basis"` gave 6 passed, 50 deselected.
- Full suite: `poetry run pytest -q -p no:warnings --cov=src --cov-fail-under=80` gave 1557 passed, 1 failed, 2 skipped (1560 collected), total coverage 86.47%, above the 80% gate. The one failure is `tests/test_backup_location.py::test_a_windows_path_is_refused_with_the_wsl_form`, the pre-existing Windows-only failure that is accepted.

## Could not check

- Not rendered in a browser. The labels and help text were checked through Streamlit's AppTest data (column names and column config), not by looking at the page, and nothing was checked at 800px.
- The DONE test asks that "every value is the same as before on the seeded fixtures". The new test checks the Overview's October row against the figures the old column gave, but it does not compare Over Time's values before and after, and it does not run the old code side by side.
- The name "Put aside" was chosen by the builder from the two examples in the plan. The plan says the owner chooses the name, so the owner needs to confirm it or swap it for "% to pots" or another name. Changing it is a one-word edit in the two files.
- The owner's approval of item 8 is not recorded in origin/main `docs/ui/plan.md`. It is the owner's to confirm.

## Reviewer notes
