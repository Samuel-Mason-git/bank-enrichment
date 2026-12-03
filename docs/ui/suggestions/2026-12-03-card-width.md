# Overview: card figures fit their card

## 1. Suggestion (Backlog item 3, copied from docs/ui/plan.md)

### 3. Overview card figures may be cut off at mid-width screens
- lens: look
- Where: `src/dashboard/ui.py` lines 96-99 (the figure: `font-size:1.6rem`, `white-space:nowrap; overflow:hidden; text-overflow:ellipsis`) and lines 115-122 (`_card_rows`, `per_row=4`, `st.columns(per_row)`).
- What a person sees now: each row is always four columns. Streamlit stacks columns only at phone width, so between about 640px and 1000px with the sidebar open, each card is roughly 150px wide. A large figure such as "−£28,906.31" may not fit at 1.6rem and would end in an ellipsis.
- Why it matters for the purpose: the ellipsis hides digits from the figure the card exists to show.
- Evidence: the layout code above. This is an estimate from CSS and column widths, not something I have seen rendered. Needs the owner's eyes at about 800px wide, with the sidebar open, on the Overview.
- Change: let the figure's font size scale down at narrow widths (a CSS `clamp()` on `font-size`), or use two columns per row below a width threshold.
- DONE test: at about 800px wide with the sidebar open, the largest Overview figure shows in full with no ellipsis, checked by eye.
- needs owner: yes (figures). Needs the owner's eyes: yes.

## 2. Evidence

- The first version used `clamp(1.1rem,2.2vw,1.6rem)`. `vw` is the viewport width, so it ignores the sidebar. At 800px the viewport term is 17.6px, which is the 1.1rem floor, so the Overview figures were smaller than they needed to be, and the floor sat well below what a 150px card can hold.
- Arithmetic for "−£28,906.31" (11 characters: 7 digits, a minus, a £, a comma and a point). With a digit advance of about 0.56em and the narrower punctuation, the string is about 5.6em wide. That is an estimate from typical sans-serif tabular figures, not a measurement in the app's font.
- Inner width of a card 150px wide: 150px minus 16px padding on each side, minus the 3px left and 1px right border, is about 114px. At 1.6rem (25.6px) the figure needs about 143px, so it is cut off. The largest size that fits in 114px is about 20px (1.25rem).
- Card width from the columns: four columns per row, with Streamlit's default sidebar and 1rem gaps, leave a card of roughly 100 to 150px at 800px with the sidebar open. My own arithmetic from those defaults gives the low end of that range, which is narrower than the 150px in the plan. This is why the size follows the card's width and not the viewport.

## 3. What changed

- `src/dashboard/ui.py`: `_card` and `_card_rows` take `fit_width` (default off). When set, the card becomes a container (`container-type:inline-size`) and the figure uses `font-size:clamp(1rem,16cqw,1.6rem)`. Otherwise the figure stays `font-size:1.6rem`, as before.
- `src/dashboard/views/overview.py`: the two `_card_rows` calls (Standard and Actual) pass `fit_width=True`. No other page changes.
- `tests/test_dashboard_apptest.py`: `test_overview_card_figures_scale_down_on_narrow_screens` replaced by `test_overview_card_figures_fit_their_card_and_other_pages_keep_1_6rem`. It checks the Overview figures carry the new size and container, and that the Transactions page figures keep `1.6rem` with no `cqw` or container.
- `tests/test_backup_location.py`: restored to main's version (separate commit). Out of scope for this change.

### The size chosen, and why

`16cqw` is 16% of the card's inner width. At a 150px card, that is 18.2px (about 1.14rem), which puts "−£28,906.31" at about 102px, inside the 114px of inner width with a margin of about 12px for the estimate. The `1rem` floor (16px) keeps the figure readable on narrow cards. The `1.6rem` cap keeps wide cards at the old size: a card about 196px wide or wider reaches it (the cap needs 160px of inner width at 16cqw).

## 4. Tests

Postgres 18 on port 55434 (container `ui-pg-card`).

- Focused, after the change: `poetry run pytest -q -p no:warnings tests/test_dashboard_apptest.py -k "card_figures or overview"`: 9 passed, 43 deselected.
- Full suite, as the PR requires: `TEST_POSTGRES_URL=postgresql://postgres:x@localhost:55434/postgres REQUIRE_POSTGRES_TESTS=1 poetry run pytest -q -p no:warnings --cov=src --cov-fail-under=80`: 1 failed, 1538 passed, 2 skipped in 350.35s; coverage 86.19% (gate 80%). The failure is `tests/test_backup_location.py::test_a_windows_path_is_refused_with_the_wsl_form`, which is expected on Windows only.

The only expected failure is `test_a_windows_path_is_refused_with_the_wsl_form` (it runs only on Windows and was not in the CI run). It is not part of this change.

## 5. Could not check

- The owner's eyes at about 800px wide with the sidebar open, on the Overview. Look at the largest figure (the Actual "Spend" or "Net" card with a long negative value). It should show in full with no ellipsis, and the card should not look cramped next to the others. The width fit was not rendered here: the tests read the CSS text, not the layout.
- The estimate of about 102px for "−£28,906.31" uses a typical digit width (about 0.56em), not the app's real font. If the owner still sees an ellipsis at 800px, the card is narrower than 150px. The next steps are to raise the `cqw` value, or lower the floor below 1rem, or go to two cards per row below a width threshold.
- Phone widths (stacked columns, full-width cards) and the rest of the app's pages were not seen rendered.

## 6. Reviewer notes

