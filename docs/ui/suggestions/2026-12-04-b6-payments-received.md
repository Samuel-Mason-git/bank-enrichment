# Suggestion: Backlog 6, "Payments received" means one day on Activity and all time on Queue

## Suggestion

### 6. "Payments received" means one day on Activity and all time on Queue
- lens: look (label)
- Where: `src/dashboard/views/activity.py` line 164 (card "Payments received", `kinds == "arrived"`, help "New payments from Monzo.") and line 114 (the chart series with the same name); `src/dashboard/views/queue.py` line 85 ("Payments received", `stats['received']`, help "Every payment Monzo has sent, ever."). Both lines are the same on origin/main.
- What a person sees now: two cards with the same name. Activity's counts one chosen day; Queue's is a running total for the life of the app.
- Why it matters for the purpose: a daily count beside a running total with the same name invites a reading that is wrong by orders of magnitude.
- Evidence: `git grep -n "Payments received" origin/main -- src tests docs` at 9f115b7 returned:
  ```
  origin/main:src/dashboard/views/activity.py:114:fig.add_scatter(x=by_day["day"], y=by_day["payments"], name="Payments received", mode="lines+markers",
  origin/main:src/dashboard/views/activity.py:164:    ("Payments received", str(int((kinds == "arrived").sum())), ACTIVITY_COLOR, "New payments from Monzo.", ""),
  origin/main:src/dashboard/views/queue.py:85:    ("Payments received", f"{stats['received']:,}", QUEUE_COLOR, "Every payment Monzo has sent, ever.", ""),
  ```
- Change: Activity to "Arrived that day" (and the chart series at line 114 to match); Queue to "Payments received, all time". Pick one pair of names and use it in both places. The values do not change.
- DONE test: the two labels say their scope (one day, or all time), and neither says just "Payments received"; the card values are the same as before.
- needs owner: yes (the label says what the figure counts). Needs the owner's eyes: no.

## Evidence

- Base: origin/main at 9f115b7 (merge of PR #178). Worktree: `C:/Users/mason/Projects/worktrees/ui-b6-payments-received`, branch `ui-b6-payments-received`.
- `git grep -n "Payments received" origin/main -- src tests docs` at 9f115b7 returned:
  ```
  origin/main:src/dashboard/views/activity.py:114:fig.add_scatter(x=by_day["day"], y=by_day["payments"], name="Payments received", mode="lines+markers",
  origin/main:src/dashboard/views/activity.py:164:    ("Payments received", str(int((kinds == "arrived").sum())), ACTIVITY_COLOR, "New payments from Monzo.", ""),
  origin/main:src/dashboard/views/queue.py:85:    ("Payments received", f"{stats['received']:,}", QUEUE_COLOR, "Every payment Monzo has sent, ever.", ""),
  ```
- The grep matched only those three lines, so no existing test referenced the string "Payments received" before this change.

## What changed

- `src/dashboard/views/activity.py`: the card label is now "Arrived that day" (line 164), and the chart series name is now "Arrived that day" (line 114).
- `src/dashboard/views/queue.py`: the card label is now "Payments received, all time" (line 85).
- Card values, help text, queries, and figures are unchanged.
- Tests added (AppTest, same style as the existing page tests):
  - `tests/test_activity.py::test_activity_names_its_payment_count_as_one_day`: seeds one payment received at London noon today, then checks the card label, that "Payments received" is absent from the cards, that the chart spec names the series "Arrived that day", and that the "Arrived that day" card reads 1.
  - `tests/test_queue_and_payment.py::test_queue_names_its_payment_count_as_all_time`: checks the card label "Payments received, all time", that the bare "Payments received" label is gone from the Queue page, and that the card value equals the seeded `get_lifetime_stats()["received"]` (3).
- Both new tests fail on the old labels (checked by stashing the `src/` change) and pass on the new ones.

## Tests

- Targeted: `TEST_POSTGRES_URL=postgresql://postgres:x@localhost:55442/postgres REQUIRE_POSTGRES_TESTS=1 poetry run pytest -q -p no:warnings tests/test_activity.py tests/test_queue_and_payment.py -k "names_its"`: 2 passed, 23 deselected.
- Full suite: `TEST_POSTGRES_URL=postgresql://postgres:x@localhost:55442/postgres REQUIRE_POSTGRES_TESTS=1 poetry run pytest -q -p no:warnings --cov=src --cov-fail-under=80`
  - Result: 1 failed, 1558 passed, 2 skipped in 216.30s. Coverage 86.32% (required 80%).
  - The one failure is `tests/test_backup_location.py::test_a_windows_path_is_refused_with_the_wsl_form`, the allowed Windows-only failure.

## Could not check

- The rendered pages were not viewed in a browser; the checks are AppTest label checks (plus the Activity card value of 1 for the one payment seeded today), not a visual check of card width. A long label such as "Payments received, all time" could wrap on a narrow screen. Backlog 3 (PR #172) covers card scaling, and the 800px check is still the owner's to make.
- The Activity card values are covered by the code diff (values untouched), not by a before/after comparison. The Queue value is checked against the seeded lifetime count only.

## Reviewer notes

