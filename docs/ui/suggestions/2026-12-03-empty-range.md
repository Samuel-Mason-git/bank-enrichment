# Overview: an empty date range shows one line, not £0.00 cards

## 1. Backlog entry (copied from docs/ui/plan.md)

Owner approval, 3 Dec 2026: items 2, 3, 4 and 5 were approved to build, in that order, one per cycle. They are now numbered 1 to 4, because the old item 1 moved to Done. Item 4 (the split one) changes how split categories are read, so the designer must keep the rows identical and show the before and after timing in its suggestion file.

### 2. An empty date range shows £0.00 cards with no explanation
- lens: look
- Where: `src/dashboard/views/overview.py` lines 160-162 (the caption) and 164-189 (the cards), with no check on `filtered.empty`; `src/dashboard/ui.py` `_fmt` (lines 23-30).
- What a person sees now: a range with no payments shows four cards at £0.00, Savings Rate as "—", and "0 transactions · 0 unclassified." The only empty message, "No data in current filter range.", is inside the closed Monthly breakdown expander (line 308).
- Why it matters for the purpose: £0.00 income reads as a real result. A reader can take an empty filter for a month with no money at all, and trust a wrong answer.
- Evidence: `_fmt(0)` returns "£0.00" (only None or NaN gives "—"). Nothing in overview.py checks `filtered.empty` before the cards.
- Change: when `filtered` is empty, show one info line ("No payments in this range.") in place of the cards and the caption. Leave the page as it is when there is data.
- DONE test: a date range with no payments shows the info line and no £0.00 cards. A range with data renders the same cards as before.
- needs owner: yes (it changes how zero figures are shown).

## 2. Evidence (copied from the entry above)

- What a person sees now: a range with no payments shows four cards at £0.00, Savings Rate as "—", and "0 transactions · 0 unclassified." The only empty message, "No data in current filter range.", is inside the closed Monthly breakdown expander.
- Why it matters for the purpose: £0.00 income reads as a real result. A reader can take an empty filter for a month with no money at all, and trust a wrong answer.
- Evidence: `_fmt(0)` returns "£0.00" (only None or NaN gives "—"). On origin/main nothing in overview.py checks `filtered.empty` before the cards. The code, as on origin/main:

  ```python
  # `filtered` has one row per part of a split payment, so count payments, not rows.
  st.caption(f"{filtered['id'].nunique()} transactions · "
             f"{filtered.loc[filtered['llm_category'].isna(), 'id'].nunique()} unclassified.")

  _section(
      "Standard",
      "Every £ is counted by amount sign alone — money in is Income, "
      "money out is Spend, regardless of category or role.",
      "by amount sign",
  )
  _card_rows([
      (label, _fmt(std_val, is_pct), row_colors[label], standard_tooltips[label],
  ```

  and the `_fmt` helper in `src/dashboard/ui.py` (lines 23-30):

  ```python
  def _fmt(v, is_pct=False):
      if v is None or pd.isna(v):
          return "—"
      if is_pct:
          return f"{v:.1f}%".replace("-", "−")
      return f"{'−' if v < 0 else ''}£{abs(v):,.2f}"
  ```

  The monthly expander's own empty message on origin/main (overview.py line 353): `st.info("No data in current filter range.")`.

## 3. What changed

- `src/dashboard/views/overview.py`: when `filtered` is empty, the info line "No payments in this range." replaces the caption, and the Standard and Actual card sections are skipped. The charts, breakdown tables and Monthly breakdown still render. The earlier `st.stop()` ended the page run and hid them too, so it is gone.
- `tests/test_dashboard_apptest.py`: `test_empty_date_range_says_no_payments_instead_of_showing_zero_cards` now also asserts, on an empty range, that the `overview_outgoing_metric` and `overview_incoming_metric` selectboxes render, that each breakdown chart shows its "No ... in range." message (the `_breakdown_chart` else branch), and that the "Monthly breakdown" expander renders. With the chart message removed from overview.py the test fails. The populated-range check `_has_card(at, "Spend", "£")` is now `not _has_card(at, "Spend", "£0.00")`, so it no longer passes on a zero card.
- `tests/test_backup_location.py`: restored to origin/main's version (a separate commit).

## 4. Tests run

Postgres 18 on port 55433 (container `ui-pg-empty`), Windows, `poetry run`:

- `TEST_POSTGRES_URL=postgresql://postgres:x@localhost:55433/postgres REQUIRE_POSTGRES_TESTS=1 poetry run pytest tests/test_dashboard_apptest.py -k empty_date_range -q -p no:warnings`: 1 passed. Against the old overview.py (origin/main's version) the same test fails, so the new assertions check the change.
- `TEST_POSTGRES_URL=postgresql://postgres:x@localhost:55433/postgres REQUIRE_POSTGRES_TESTS=1 poetry run pytest -q -p no:warnings --cov=src --cov-fail-under=80`: 1538 passed, 1 failed, 2 skipped. Coverage 86.25%, gate 80% met. The one failure is `tests/test_backup_location.py::test_a_windows_path_is_refused_with_the_wsl_form`. It is Windows only and pre-existing on main, not caused by this PR: `tests/test_backup_location.py` is byte-identical to origin/main's version (commit 542c921 restores it), and it uses a Windows path that fails on this machine. It is expected to pass on Linux CI. Main was not run on this machine to confirm the failure there.

## 5. What could not be checked

- The owner's eyes on the empty range page: the owner should pick a date range with no payments on the Overview and confirm the info line reads well, the charts and tables below it make sense with no data, and the Monthly breakdown expander opens to its "No data in current filter range." message.
- The empty-range charts and tables were checked by the AppTest run (both selectboxes, both "No ... in range." messages and the Monthly breakdown expander render, no exception) but not in a browser.

## 6. Reviewer notes

