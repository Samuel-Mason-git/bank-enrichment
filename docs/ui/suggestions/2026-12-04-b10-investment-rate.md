# Suggestion: Investment Rate in the Overview's monthly table (Backlog 10)

## Suggestion

### 10. Investment Rate is on Over Time but not in the Overview's monthly table
- lens: look (consistency), answers a question the Overview does not
- Where: `src/dashboard/views/over_time.py` lines 146-148 (Investment Rate), 200 (its chart line) and 266 (its table column), on origin/main. `src/dashboard/views/overview.py`: the monthly table (origin/main lines 343-363) has Invested, Saved, Net, Savings Rate and Saved Rate, and no Investment Rate (checked on origin/main).
- What a person sees now: "Saved Rate" is in both monthly tables, but "Investment Rate" is only on Over Time, so the share of income going into investments is on one page only.
- Why it matters for the purpose: "how much of my income goes where" is answered on one page and not the other.
- Evidence: the lines above. Before building, confirm the Overview's Invested uses the same role as Over Time's (`role == "investment"`, over_time.py line 127); the Overview takes its roles from `ROLE_METRICS["Invested"]`, and `dashboard_helpers.py` was not checked for this item.
- Change: add an Investment Rate column to the Overview's monthly table, beside Saved Rate, with the same formula (Invested as a share of Income, blank when there is no income).
- DONE test: for the same month, the Overview's monthly table and Over Time's table show the same Investment Rate.
- needs owner: yes (adds a figure to the Overview). Needs the owner's eyes: no.

## Evidence

- `src/dashboard/views/over_time.py` (origin/main 9f115b7): Investment Rate is computed from `Invested` (`role == "investment"`, summed and negated) divided by `Income` (`role == "income"`, positive amounts), blank where Income is zero. It appears in the Monthly Totals table and the chart.
- `src/dashboard/views/overview.py` monthly breakdown (origin/main 9f115b7): the table had Invested, Saved, Net, Savings Rate and Saved Rate, and no Investment Rate.
- `src/dashboard/dashboard_helpers.py` `ROLE_METRICS["Invested"] == ("investment",)`, and `ROLE_METRICS["Income"] == ("income",)`. So the Overview's monthly Invested and Income use the same roles as Over Time. Both net withdrawals the same way (negative = taken back out). Both blank the rate where Income is zero; Income here is a sum of positive amounts only, so it is never negative. The plan's open question about `dashboard_helpers.py` is answered by this reading.

## What changed

- `src/dashboard/views/overview.py`: the monthly breakdown gets an `Investment Rate` column, computed as `_invested / _per_income * 100` (the same basis as the existing Saved Rate column), placed after Saved Rate, with help text "Invested as a share of Income.". No other values, labels or layout changed.
- `tests/test_dashboard_apptest.py`: one new test class, `TestInvestmentRateMatchesOverTime`, that seeds one month with £2,000 Income and £500 invested, then checks the Overview's table and Over Time's Monthly Totals show the same Investment Rate (25.0%).

No change to payments, splits, schema, the worker, or dependencies.

## Tests

- New test: `TEST_POSTGRES_URL=postgresql://postgres:x@localhost:55443/postgres REQUIRE_POSTGRES_TESTS=1 poetry run pytest -q -p no:warnings tests/test_dashboard_apptest.py -k "InvestmentRateMatchesOverTime or monthly_breakdown"`: 3 passed.
- Full suite: `TEST_POSTGRES_URL=postgresql://postgres:x@localhost:55443/postgres REQUIRE_POSTGRES_TESTS=1 poetry run pytest -q -p no:warnings --cov=src --cov-fail-under=80`: 1 failed, 1557 passed, 2 skipped. Coverage 86.47% (gate 80%). The one failure is `tests/test_backup_location.py::test_a_windows_path_is_refused_with_the_wsl_form`, the allowed Windows-only failure.

## Could not check

- Not viewed in a browser. The test reads the rendered dataframes through AppTest, not the screen.
- The Overview monthly breakdown is inside a collapsed expander; the layout of the extra column was not seen.
- The DONE test's "same as before on the seeded fixtures" holds for the existing columns by inspection (only one column is added), not by a before/after value diff on a fixture.
- Not run against the owner's real database; only the seeded test database.

## Reviewer notes

Pending review.
