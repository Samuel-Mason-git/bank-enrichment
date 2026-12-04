# Over Time: name the chart and the transfers column

## Suggestion

### 9. Over Time names what its heading and its table count
- lens: look (label, consistency)
- Where: `src/dashboard/views/over_time.py`, the heading "Savings & Investing Over Time" (origin/main line 185) and its chart, whose lines are Savings Rate %, Investment Rate % and "Net (£, right axis)" (origin/main lines 196-210; the code comment says Net "isn't what went into savings pots"). The Averages card key "Transferred / Excluded" (origin/main line 176, built from the `Transferred` column) and the Monthly Totals column "Transferred" (origin/main lines 129, 140 and 266). `src/dashboard/views/overview.py` uses "Transferred / Excluded" for the same figure (origin/main lines 175-189).
- What a person sees now: the chart's heading says savings and investing, but its lines are two rates and Net. The Averages card and the Overview call the figure "Transferred / Excluded", and the Monthly Totals column for the same figure says "Transferred".
- Why it matters for the purpose: the heading says which money the chart counts, and its lines count something else; a reader who compares a card with the table cannot be sure they are the same figure.
- Evidence: the lines above, read on origin/main. The column is `Transferred` in `monthly_totals_raw` and is only renamed in the display.
- Change: (a) retitle the heading to name what the lines show, e.g. "Savings rate, investment rate and net over time". (b) Change the display label of the Monthly Totals column to "Transferred / Excluded" (help text can stay). The data keeps its internal name. Values unchanged.
- DONE test: the heading names the three lines; the Monthly Totals column reads "Transferred / Excluded"; every line and value is the same as before.
- needs owner: yes (it changes what a chart and a figure column are called; no values change). Needs the owner's eyes: no.

Owner approval: given 4 Dec 2026.

## Evidence

- `src/dashboard/views/over_time.py` line 185 (origin/main 9f115b7): the subheader "Savings & Investing Over Time" sits over a chart whose lines are "Savings Rate (%)", "Investment Rate (%)" and "Net (£, right axis)" (lines 197, 200 and 206). Line 204 says Net "isn't what went into savings pots; that's Saved", so the heading names money the chart does not show.
- `over_time.py` line 176: the Averages card is keyed "Transferred / Excluded". `src/dashboard/views/overview.py` lines 175 and 186 use the same name for the same figure.
- `over_time.py` lines 129, 140 and 267: the Monthly Totals column is `Transferred`, and lines 298-299 give it the display label "Transferred" (the `column_config` key is the data column name).

## What changed

- `src/dashboard/views/over_time.py`, line 185: the subheader is now "Savings rate, investment rate and net over time".
- `src/dashboard/views/over_time.py`, line 299: the Monthly Totals column's display label is now "Transferred / Excluded". The data column stays `Transferred`, and the help text is unchanged.
- No values, data columns, chart traces or other pages were changed.
- `tests/test_dashboard_apptest.py`: one new test, `test_over_time_heading_names_its_lines_and_its_transferred_column_matches_the_card`, in the same AppTest style. It checks the new heading, that the old heading is gone, the column label read from the table's column config, and that the Averages card shows "Transferred / Excluded".

## Tests

Postgres 18 test database: `docker run -d --name ui-pg-b9 -e POSTGRES_PASSWORD=x -p 55444:5432 postgres:18`. From the worktree, after `poetry install --no-root`:

- New test on its own: `TEST_POSTGRES_URL=postgresql://postgres:x@localhost:55444/postgres REQUIRE_POSTGRES_TESTS=1 poetry run pytest -q -p no:warnings tests/test_dashboard_apptest.py -k over_time_heading`. Result: 1 passed, 55 deselected.
- Full suite: `TEST_POSTGRES_URL=postgresql://postgres:x@localhost:55444/postgres REQUIRE_POSTGRES_TESTS=1 poetry run pytest -q -p no:warnings --cov=src --cov-fail-under=80`. Result: 1557 passed, 2 skipped, 1 failed. The one failure is `tests/test_backup_location.py::test_a_windows_path_is_refused_with_the_wsl_form`, the allowed Windows-only failure. Coverage 86.31%, above the 80% gate.

## Could not check

- The page was not looked at in a browser. The new heading's length and the "Transferred / Excluded" header's width in the Monthly Totals table have not been seen rendered.
- The values were not compared before and after on a seeded fixture. The change touches only two display strings, so values are unchanged by construction, and the test checks labels, not every value.
- The Overview's cards and the chart's legend were not re-checked after the change.

## Reviewer notes

Pending review.
