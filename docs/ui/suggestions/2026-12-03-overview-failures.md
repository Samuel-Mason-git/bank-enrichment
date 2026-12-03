# Overview: say when runs or checks have failed

## 1. Backlog entry (copied from docs/ui/plan.md)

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

## 2. Evidence (copied from the entry above)

- What a person sees now: the Overview, the first page, shows no sign of any problem. The Activity page opens on today. Failed runs are shown only for the day picked. Monthly check findings go to Telegram (docs/agents/monthly-checks.md, line 56) and are not kept anywhere on the dashboard.
- Why it matters for the purpose: the owner trusts the figures only if they know the pipeline is healthy. Right now a failed run or a warning is visible only to someone who thinks to open Activity and page back through days.
- Evidence (read-only SELECTs, 3 Dec 2026):
  - `check_reports`, latest row per check (4 rows, so the limit of 20 did not cut any off): health, 1 Dec 22:00, status `warn`, with "4 run(s) this week had a failed step. The Activity page lists what failed."; taxonomy, same time, `warn`, "16 subcategories with nothing in them"; rules and figures, `ok`.

## 3. What changed

- `src/dashboard/views/overview.py`: reads runs with status `problems` in the last 7 days and the latest row of each `check_reports` check (SELECT only, cached 60s via `cached_read`); shows one `st.warning` line after the caption when there is something to report, nothing otherwise. Leaves out health's own 'failed step' finding, since the run count is live. Returns nothing on a database without these tables.
- `tests/test_dashboard_apptest.py`: `import json`; two AppTest tests, `test_overview_says_when_runs_or_checks_have_failed` and `test_overview_shows_no_problem_line_when_nothing_has_failed`.

No schema, payment, split, figure or worker code changed. No dependencies added.

## 4. Tests run

Postgres 18 (`docker run -d --name ui-fail-pg -e POSTGRES_PASSWORD=testpw -p 5439:5432 postgres:18`), WSL (Ubuntu-24.04), `poetry install --no-root` first:

- `pytest tests/test_dashboard_apptest.py tests/test_ui_smoke.py -k "overview or smoke or dashboard"`: 65 passed.
- `pytest tests -q` (the full suite, as the instructions require): 1538 passed, 1 warning (a pytest deprecation warning from anyio's plugin, not this change).

DONE test: the two new AppTest tests cover the line appearing with "2 runs in the last 7 days" and the taxonomy warning, and the line not appearing with no recent problem runs or warnings. The search of `src/dashboard` finds one `check_reports` read (overview.py) and no writes.

## 5. What could not be checked

- Looking at the Overview with the real database: the owner should open it and confirm the line reads well and shows the figures they expect (the test database was seeded by the test, not the live one).
- The 7-day window is counted from the current time, so the count on the live database may differ from the evidence above (which was taken on 3 Dec).
- Layout of the warning at mid-width screens; not seen rendered.

## 6. Reviewer notes


