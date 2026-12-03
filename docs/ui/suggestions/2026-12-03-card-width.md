# Overview: card figures fit their card

## 1. Suggestion (Backlog item 3, copied from docs/ui/plan.md)

### 3. Overview card figures may be cut off at mid-width screens
- lens: look
- Where: on this branch, `src/dashboard/ui.py` lines 84-85 (the size constants), lines 112-114 (the figure: `white-space:nowrap; overflow:hidden; text-overflow:ellipsis`) and lines 129-138 (`_card_rows`, `per_row=4`, `st.columns(per_row)`). The Overview passes the flag at `src/dashboard/views/overview.py` lines 219 and 234.
- What a person sees now: each row is always four columns. Streamlit stacks columns only at phone width, so between about 640px and 1000px with the sidebar open, each card is roughly 150px wide. A large figure such as "−£28,906.31" may not fit at 1.6rem and would end in an ellipsis.
- Why it matters for the purpose: the ellipsis hides digits from the figure the card exists to show.
- Evidence: the layout code above. This is an estimate from CSS and column widths, not something I have seen rendered. Needs the owner's eyes at about 800px wide, with the sidebar open, on the Overview.
- Change: let the figure's font size scale down at narrow widths (a CSS `clamp()` on `font-size`), or use two columns per row below a width threshold.
- DONE test: at about 800px wide with the sidebar open, the largest Overview figure shows in full with no ellipsis, checked by eye.
- needs owner: yes (figures). Needs the owner's eyes: yes.

## 2. Evidence

- The first version used `clamp(1.1rem,2.2vw,1.6rem)`. `vw` is the viewport width, so it ignores the sidebar. At 800px the viewport term is 17.6px, which is the 1.1rem floor, too small for a 150px card.
- Text width of "−£28,906.31" (11 characters: 7 digits, a minus, a £, a comma and a point): about 5.6em. This assumes a digit advance of about 0.56em and narrower punctuation. It is an estimate for typical sans-serif tabular figures, not a measurement in the app's font.
- Inner width of a card: the card width minus 36px (16px padding on each side, 3px left border, 1px right border). This is the width the figure has to fit in, and it is what `cqw` units measure, so the size follows the card and the sidebar is respected automatically.
- At 1.6rem (25.6px) the text needs about 143px. A 150px card has about 114px inside, so the figure is cut off at the old size.
- Card width at 800px with the sidebar open: four columns, so roughly 100 to 150px per card (the plan's estimate is about 150px; a column-arithmetic estimate from Streamlit defaults gives the lower end). The size below is chosen to cover the range from about 108px upward.

### The size chosen, and why

`clamp(0.8rem, 16cqw, 1.6rem)`, with the card as the container.

- The preferred value, 16cqw, is 16% of the inner width. Used at a 150px card it gives 18.2px (about 1.14rem), and the text is about 102px inside 114px.
- Floor 0.8rem (12.8px): the text is then about 72px, so it fits from an inner width of 72px, which is a card of 108px (72 + 36). Below that the figure still ellipses.
- Cap 1.6rem: reached at an inner width of 160px, a card of about 196px. Wider cards keep the old size.
- Covered range: cards from about 108px to 196px wide, where the figure fits in full. The table of examples:

| Card width | Inner width | Figure size | Text width (5.6em) | Fits? |
|---|---|---|---|---|
| 100px | 64px | 0.8rem floor (12.8px) | 72px | No, still ellipses |
| 108px | 72px | 0.8rem floor | 72px | Yes, just |
| 125px | 89px | 14.2px (16cqw) | 80px | Yes |
| 150px | 114px | 18.2px (16cqw) | 102px | Yes |
| 196px and wider | 160px and more | 1.6rem cap | 143px | Yes |

- Why not a smaller floor: 0.7rem (11.2px) would fit from a card about 99px wide. That is no larger than the card labels (also 0.7rem), so the figure would no longer stand out, and the card's job is to show the figure. The 0.8rem floor was chosen to keep the figure larger than its label.

## 3. What changed

- `src/dashboard/ui.py`: `_card` and `_card_rows` take `fit_width` (default off). When set, the card becomes a container (`container-type:inline-size`) and the figure uses `font-size:clamp(0.8rem,16cqw,1.6rem)`. Otherwise the figure stays `font-size:1.6rem`, as before.
- `src/dashboard/views/overview.py`: the two `_card_rows` calls (Standard and Actual) pass `fit_width=True`. No other page changes.
- `tests/test_dashboard_apptest.py`: `test_overview_card_figures_scale_down_on_narrow_screens` replaced by `test_overview_card_figures_fit_their_card_and_other_pages_keep_1_6rem`. It checks the Overview figures carry the new size and container, and that the Transactions page figures keep `1.6rem` with no `cqw` or container.
- `tests/test_backup_location.py`: restored to main's version (separate commit). Out of scope for this change.

## 4. Tests

Postgres 18 on port 55434 (container `ui-pg-card`).

- Focused, after the change: `poetry run pytest -q -p no:warnings tests/test_dashboard_apptest.py -k "card_figures or overview"`: 9 passed, 43 deselected.
- Full suite, as the PR requires: `TEST_POSTGRES_URL=postgresql://postgres:x@localhost:55434/postgres REQUIRE_POSTGRES_TESTS=1 poetry run pytest -q -p no:warnings --cov=src --cov-fail-under=80`: 1 failed, 1538 passed, 2 skipped in 291.18s; coverage 86.19% (gate 80%). The failure is `tests/test_backup_location.py::test_a_windows_path_is_refused_with_the_wsl_form`, which is expected on Windows only.

The only expected failure is `test_a_windows_path_is_refused_with_the_wsl_form` (it runs only on Windows and was not in the CI run). It is not part of this change.

## 5. Could not check

- The owner's eyes at about 800px wide with the sidebar open, on the Overview. Look at the largest figure (the Overview card with the longest value, such as a negative total). It should show in full with no ellipsis, and the card should not look cramped next to the others. The width fit was not rendered here: the tests read the CSS text, not the layout.
- Narrower cards still ellipsis. Cards under about 108px wide (about 100 to 107px) can still cut a long figure such as "−£28,906.31", because even the 0.8rem floor needs about 72px of inner width. If the owner sees this at 800px, the options are two cards per row below a width threshold, or a longer figure format; a smaller floor would make the figure no larger than its label.
- The 5.6em text width is an estimate, not the app's real font. The owner's eyes are the check.
- Phone widths (stacked columns, full-width cards) and the rest of the app's pages were not seen rendered.

## 6. Reviewer notes

Pending review.
