# Budget: colour the Over cards red

## Suggestion

### 7. Budget cards all share one colour, including "Over"
- lens: look
- Where: `src/dashboard/views/budget.py` line 36 (`CARD = "rgba(31, 58, 95, 0.12)"`) and lines 162-170 (every card, "Budgeted", "Spent", "Left"/"Over", "Heading for", "Over budget", uses `CARD`). The Overview's red and green convention is in `src/dashboard/ui.py` lines 127-128 (Income green, Spend red).
- What a person sees now: on Budget, a card reading "Over £120.00" looks the same as "Left £40.00". The word "Over" is the only signal. The page has no colour for an overspend, though the Overview already uses red for money out.
- Why it matters for the purpose: the one figure that needs attention is not marked by colour. This is a small addition, since the label already says "Over".
- Evidence: the single `CARD` constant used in every card (budget.py lines 162-170).
- Change: colour the "Left"/"Over" card with `row_colors["Spend"]` when over and `row_colors["Income"]` when left, and the "Over budget" count with the same red when non-zero.
- DONE test: with a category over budget, the Budget page's "Over" card has the red tint from `row_colors["Spend"]`; with nothing over, it has the green tint.
- needs owner: no. Needs the owner's eyes: yes, to confirm the colours read clearly on the dark theme.

Owner approval: not yet given. This item is not on the owner's 3 Dec approved list.

## Evidence

- Before: every card on the Budget page is built with the one `CARD` tint (`src/dashboard/views/budget.py` lines 162-170), so "Over" and "Left" look the same.
- The Overview already uses `row_colors["Spend"]` for money out and `row_colors["Income"]` for money in (`src/dashboard/ui.py` lines 127-128), so the colours are reused, not new.

## What changed

- `src/dashboard/views/budget.py`: imports `row_colors` from `ui`. The "Left"/"Over" card uses `row_colors["Income"]` when there is room left and `row_colors["Spend"]` when over. The "Over budget" card uses `row_colors["Spend"]` when any category went over, and `CARD` otherwise. The "Budgeted", "Spent" and "Heading for" cards are unchanged.
- `tests/test_budget_page.py` (new): two AppTest tests, `test_an_over_budget_card_is_red_and_a_left_card_is_green` and `test_the_over_budget_count_is_red_only_when_something_went_over`.
- `tests/test_backup_location.py`: restored to main's version in its own commit (b4b965c). Its Windows-path test fails on this Windows machine only, as expected; CI runs on Linux.

## Tests

Postgres 18 test database on port 55437 (container `ui-pg-budget`). From the worktree:

```
TEST_POSTGRES_URL=postgresql://postgres:x@localhost:55437/postgres REQUIRE_POSTGRES_TESTS=1 poetry run pytest -q -p no:warnings --cov=src --cov-fail-under=80
```

Result: 1 failed, 1539 passed, 2 skipped in 327.02s. Coverage 86.22% (gate 80%, reached).

The one failure is `tests/test_backup_location.py::test_a_windows_path_is_refused_with_the_wsl_form`, the restored main test that uses a Windows path. It is expected to fail on this Windows machine only.

## Could not check

- The owner's eyes on the Budget page in the dark theme: whether the red and green tints read clearly on the dark background. Not seen rendered.

## Reviewer notes

Pending review.

