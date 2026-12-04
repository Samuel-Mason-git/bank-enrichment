# Card definitions readable on touch screens

## Suggestion

### 12. Card definitions appear only on hover, so they cannot be read on a phone
- lens: look (labels and density)
- Where: `src/dashboard/ui.py`, `_info_icon` (origin/main line 35: an ⓘ with a `title` attribute), used by the card and section helpers. Cards that carry definitions include `src/dashboard/views/overview.py` (the card definitions, `standard_tooltips` at head line 151) and `over_time.py` (head line 180).
- What a person sees now: the definition of each card (what "Actual Net" counts, say) shows only when the pointer rests on a small ⓘ. There is no click or focus handler in `ui.py`.
- Why it matters for the purpose: on a phone or touch screen there is no hover, so the definitions cannot be read there, and they are how an owner checks a figure.
- Evidence: the `title` attribute on origin/main line 35. Estimate from the code, not tested on a touch device.
- Change: show each card's definition as small text under its value, or open it on tap in a popover. The owner chooses.
- DONE test: on a touch device, or in a touch emulation, each card's definition can be read without hovering; the values are unchanged.
- needs owner: yes (the definitions are labels that say what a figure counts, and the owner chooses the layout). Needs the owner's eyes: yes (on a phone or touch screen).

Owner approval: given on 4 Dec 2026. The plan's Change offers two layouts (small text under the value, or a tap-to-open popover) and the approval does not say which; this PR builds the first, as the smallest change. If the owner wanted the popover, say so and it can be swapped.

## Evidence

Before, on origin/main, `src/dashboard/ui.py` lines 33-37 wrote each card's definition into a `title` attribute on an ⓘ:

```python
def _info_icon(tooltip: str) -> str:
    return (
        f'<span title="{html.escape(tooltip)}" '
        f'style="cursor:help;opacity:0.6;margin-left:5px;font-size:0.72rem;">ⓘ</span>'
    )
```

A `title` only shows on hover, so a phone or touch screen cannot read it. The card helper `_card` (`ui.py` line 89 onward) was the one place every card's definition was drawn, and it called `_info_icon(tooltip)` for each card. Cards passing a definition include Overview (`src/dashboard/views/overview.py`, `standard_tooltips`, e.g. `"Income": "Every transaction with a positive amount, regardless of category."`), Over Time (`over_time.py`, `f"Average monthly {label.lower()} across the selected range."`) and Drill-Down (`drill_down.py`, `"Transactions in this category, in the selected range."`).

The plan's estimate (from the code, not a device) is the only evidence; no touch device was used.

## What changed

- `src/dashboard/ui.py`: `_card` no longer draws the ⓘ for a card's tooltip. It writes the tooltip as a small line (0.72rem, 75% white) under the figure, above the vs-prev pill. Section headings (`_section`) keep their ⓘ, since they are not cards; that is outside this item's DONE test.
- Card values, colours and the vs-prev pills are unchanged.
- `tests/test_dashboard_apptest.py`: new test `test_card_definitions_are_written_on_the_card_not_in_a_hover_title`. It seeds one spend transaction and classifies it as Food & Drink / Groceries, then opens Overview, Over Time and Drill-Down. On each it finds the card's markdown by its label and definition text (exactly one match) and asserts it has no `title=` and no ⓘ.

## Tests

- New test, run first: `TEST_POSTGRES_URL=postgresql://postgres:x@localhost:55445/postgres REQUIRE_POSTGRES_TESTS=1 poetry run pytest -q -p no:warnings tests/test_dashboard_apptest.py -k "definitions or savings_rate"`: 2 passed, 54 deselected.
- Full suite: `TEST_POSTGRES_URL=postgresql://postgres:x@localhost:55445/postgres REQUIRE_POSTGRES_TESTS=1 poetry run pytest -q -p no:warnings --cov=src --cov-fail-under=80`
- Result: 1 failed, 1557 passed, 2 skipped. Coverage 86.31% (gate 80%).
- The one failure is `tests/test_backup_location.py::test_a_windows_path_is_refused_with_the_wsl_form`, the allowed Windows-only pre-existing failure.

## Could not check

- Touch behaviour: not tested on a touch device or in touch emulation. The owner should open the Overview and Over Time on a phone (or in browser touch emulation) and confirm each card's definition can be read without hovering, and that the longer category lists on the Actual cards (which come from `_categories_for`) wrap cleanly at narrow widths.
- Section headings (Standard, Actual and similar) still use the hover-only ⓘ. Not in this item's DONE test.

## Reviewer notes
