# Card definitions readable on touch screens

## Suggestion

### 12. Card definitions appear only on hover, so they cannot be read on a phone
- lens: look (labels and density)
- Where: `src/dashboard/ui.py`, `_info_icon` (origin/main line 35: an ⓘ with a `title` attribute), used by the card and section helpers. Cards that carry definitions include `src/dashboard/views/overview.py` (the card definitions, `standard_tooltips` at head line 151) and `over_time.py` (head line 180).
- What a person sees now: the definition of each card (what "Actual Net" counts, say) shows only when the pointer rests on a small ⓘ. There is no click or focus handler in `ui.py`.
- Why it matters for the purpose: on a phone or touch screen there is no hover, so the definitions cannot be read there, and they are how an owner checks a figure.
- Evidence: the `title` attribute on origin/main line 35. Estimate from the code, not tested on a touch device.
- Change: each card's definition opens on tap, in a popover under the card (an ⓘ button, Streamlit's native `st.popover`). The owner chose this layout.
- DONE test: on a touch device, or in a touch emulation, each card's definition can be read without hovering; the values are unchanged.
- needs owner: yes (the definitions are labels that say what a figure counts, and the owner chooses the layout). Needs the owner's eyes: yes (on a phone or touch screen).

Owner decision: the owner chose the tap-to-open popover (not the text under the value). The popover sits under each card, not inside it, because `st.popover` cannot be placed inside the card's HTML. Card values, colours and vs-prev pills are unchanged.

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

- `src/dashboard/ui.py`: `_card` no longer takes or draws a definition. `_card_rows` draws the card with `st.markdown` as before, then, when the card has a definition, an `st.popover("ⓘ")` directly under it whose body is the definition text. The popover opens on tap, so it works on touch without hover, and it has no `title=` attribute. Section headings (`_section`) keep their ⓘ, since they are not cards; that is outside this item's DONE test.
- Card values, colours and the vs-prev pills are unchanged.
- `tests/test_dashboard_apptest.py`: new test `test_card_definitions_open_in_a_popover_not_a_hover_title`. It seeds one spend transaction and classifies it as Food & Drink / Groceries, then opens Overview, Over Time and Drill-Down. On each it finds the card's markdown by its label (every match, since Overview has a Standard and an Actual Income card) and asserts it has no `title=`, no ⓘ and no definition text. It then asserts the definition appears exactly once on the page, as the popover body.
- `tests/test_dashboard_apptest.py`: `test_biggest_transaction_card_shows_counterparty_not_unknown` looked up "Landlord" inside the card's markdown. That text is the card's definition, now in the popover, so the assertion now checks the popover body starts with "Landlord on " and that "Unknown on " is absent. The expected value is the same.

## Tests

- Focused run: `... poetry run pytest -q -p no:warnings tests/test_dashboard_apptest.py -k "popover or biggest_transaction"`: 2 passed, 55 deselected.
- Full suite: `TEST_POSTGRES_URL=postgresql://postgres:x@localhost:55445/postgres REQUIRE_POSTGRES_TESTS=1 poetry run pytest -q -p no:warnings --cov=src --cov-fail-under=80`
- Result: 1 failed, 1563 passed, 2 skipped. Coverage 86.50% (gate 80%).
- The one failure is `tests/test_backup_location.py::test_a_windows_path_is_refused_with_the_wsl_form`, the allowed Windows-only pre-existing failure.

## Could not check

- Touch behaviour: not tested on a touch device or in touch emulation. The owner should open the Overview and Over Time on a phone (or in browser touch emulation), tap an ⓘ, and confirm the definition shows and can be read without hovering. Also check that the popover's longer category lists on the Actual cards (which come from `_categories_for`) wrap cleanly at narrow widths, and that the extra ⓘ row under each card keeps the card rows lined up.
- Section headings (Standard, Actual and similar) still use the hover-only ⓘ. Not in this item's DONE test.
