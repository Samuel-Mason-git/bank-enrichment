# Overview: link the unclassified count to Queue

## 1. Backlog entry (copied from docs/ui/plan.md)

### 5. The unclassified count is a grey caption on the Overview, with no link to fix it
- lens: look
- Where: `src/dashboard/views/overview.py` lines 161-162 (caption "N transactions · N unclassified."); `src/dashboard/ui.py` lines 137-146 (`settings_link`, the link helper already used on Budget); `src/dashboard/dashboard.py` lines 287-288 (only `settings_page` is stored in session state for that helper; the Queue page at line 303 is not). The Queue page is `src/dashboard/views/queue.py`.
- What a person sees now: at the top of the Overview, a small grey line says how many payments have no category. Nothing says it is a to-do, and nothing points to Queue, where it is done. The Overview has no link to Queue at all.
- Why it matters for the purpose: a count the owner can act on is the one most likely to be missed when it sits in grey caption text above the headline figures.
- Evidence: read-only count on 3 Dec 2026: 4 payments with no category that are not skipped, all in the last 30 days (25 with no category in all, including skipped; 1,014 in total). `overview.py` has no reference to Queue (grep).
- Change: when the unclassified count in range is above zero, replace the count in the caption with a link to Queue (for example "4 unclassified. Sort them on Queue."). Register the Queue page in session state beside `settings_page`, and add a small link helper beside `settings_link`. At zero, show the caption as it is now.
- DONE test: with unclassified payments in range, the Overview shows a link to the Queue page next to the count; with none, the caption shows the count alone. `dashboard.py` stores the Queue page in session state the way it stores `settings_page`.
- needs owner: no. Needs the owner's eyes: yes, to judge how prominent the link should be.
- Order note: Backlog 2 (the empty range) also changes the caption at lines 161-162. Build Backlog 2 first, then this.

## 2. Evidence (copied from the entry above)

- The plan's read-only count (3 Dec 2026): 4 payments with no category, not skipped, in the last 30 days; 25 with no category in all; 1,014 payments in total.
- `grep -rn "queue" src/dashboard/views/overview.py` on the branch base: no reference to Queue before this change.
- Streamlit 1.67 AppTest: the rendered link's `proto.page` is `"queue"`, so the test can check the target, not only the label.

## 3. What changed

- `src/dashboard/dashboard.py`: `queue_page = st.Page(...)` is created once, stored in `st.session_state["queue_page"]` beside `settings_page`, and used in the "Manage" navigation group in place of the inline `st.Page`.
- `src/dashboard/ui.py`: new `queue_link(n)` helper beside `settings_link`. Shows `st.page_link` to the Queue page with the label "N unclassified. Sort them on Queue."; falls back to a caption if the page is not registered.
- `src/dashboard/views/overview.py`: the caption now reads "N transactions" alone and then calls `queue_link` when the unclassified count (payments, not split rows) is above zero. At zero, the caption is unchanged: "N transactions · 0 unclassified."
- `tests/test_dashboard_apptest.py`: `test_overview_links_to_queue_while_payments_are_unclassified`. It asserts the link appears with one unclassified payment, that its target is `queue`, and that it disappears after classification. The caption checks cover both states.
- `tests/test_backup_location.py`: restored to main's version in its own commit (see Tests). This file is out of scope for this change.

Scope: no change to any figure, query, or filter. The unclassified count uses the same expression as before.

## 4. Tests run

Postgres 18 on port 55436 (container `ui-pg-unclass`), Windows, from the worktree:

- Targeted: `TEST_POSTGRES_URL=postgresql://postgres:x@localhost:55436/postgres REQUIRE_POSTGRES_TESTS=1 poetry run pytest -q -p no:warnings tests/test_dashboard_apptest.py -k queue_while`: 1 passed, 51 deselected.
- Full suite: `TEST_POSTGRES_URL=postgresql://postgres:x@localhost:55436/postgres REQUIRE_POSTGRES_TESTS=1 poetry run pytest -q -p no:warnings --cov=src --cov-fail-under=80`:
  - 1538 passed, 2 skipped, 1 failed in 329.58s.
  - The one failure is `tests/test_backup_location.py::test_a_windows_path_is_refused_with_the_wsl_form`, the expected Windows-only failure of main's test (CI runs on Linux).
  - Coverage: TOTAL 86.19%, gate of 80% reached.

## 5. What could not be checked

- How prominent the link looks on the Overview: the owner should open it with the live database and judge the link against the figures above it.
- The live database was not used; the test seeds its own data.
- Layout at mid-width screens: not seen rendered.

## 6. Reviewer notes

Pending review.
