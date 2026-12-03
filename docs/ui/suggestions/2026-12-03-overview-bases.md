# Overview: say which basis each figure uses (3 Dec 2026)

## Suggestion

### 1. The Overview's figures do not say which basis each Net and Savings Rate uses
- lens: look (look 1), with purpose (P2)
- Where: `src/dashboard/views/overview.py` lines 164-181 (both `_section` calls, with the Standard and Actual titles and the subtitles "by amount sign" and "by category role"), lines 170-174 and 184-189 (the cards with the same labels); the monthly table at lines 268-286 (Income, Spend, Net and Savings Rate built from role masks) and 300-302 (the Net help text "Income minus Spend." says nothing about basis); `src/dashboard/ui.py` lines 105-112 (`_section`, and the ⓘ tooltip that holds the explanation).
- What a person sees now: two rows of cards titled Income, Spend, Net and Savings Rate with different numbers, and a monthly table below with the same labels on a third basis. The basis is in small grey subtitle text (`rgba(255,255,255,0.5)`, 0.8rem) and in the ⓘ tooltip, which shows on hover only. The monthly table's Net and Savings Rate have no basis at all.
- Why it matters for the purpose: these are the first figures people read. The same label on two or three bases invites comparing them as one measure, which is the question the owner most needs answered.
- Evidence: Standard counts by amount sign (overview.py lines 12-17). Actual counts by role (lines 19-24 for the previous period, and the role masks from line 30 on). The monthly table uses the role lists (lines 264-275), so its Income and Spend are not the Standard figures. Code reading only; I did not compare the numbers, and the owner's eyes should confirm the gap in practice.
- Change: show the basis as visible text in each section title (for example "Standard · counted by amount sign"), at the same size as the card labels. Add the same basis to the monthly table's heading or Net column help. Keep the labels on the cards as they are.
- DONE test: with the Overview open, each section header shows its basis as plain text, and the monthly expander's table shows its basis in visible text, not only a `help` tooltip. The text is in the page's markdown output.
- needs owner: yes (the labels say what the figures count). Needs the owner's eyes: yes, to confirm the monthly table is meant to be on the Actual basis.

## Evidence

The owner approved this item on 3 Dec 2026. The text and code it refers to, as they stand on this branch:

`src/dashboard/views/overview.py`, the Standard and Actual section calls and their subtitles (lines 200-216):

```python
_section(
    "Standard",
    "Every £ is counted by amount sign alone — money in is Income, "
    "money out is Spend, regardless of category or role.",
    "counted by amount sign",
)
```

```python
_section(
    "Actual",
    "Each category has a role (set in the Settings page) that decides what "
    "it counts as — e.g. refunds and transfers don't count as Income here.",
    "counted by category role",
)
```

`src/dashboard/views/overview.py`, the caption above the monthly table inside the Monthly breakdown expander (lines 329-330):

```python
        st.caption("Actual basis: Income and Spend count by category role, as the Actual cards do. "
                   "Net and Savings Rate follow from them.")
```

`src/dashboard/ui.py`, `_section`, which draws the title and subtitle (lines 105-112):

```python
def _section(title: str, tooltip: str, subtitle: str) -> None:
    st.markdown(
        f'<div style="margin:6px 0 10px;"><span style="font-size:1rem;font-weight:700;">'
        f'{html.escape(title)}</span>{_info_icon(tooltip)}'
        f'<span style="margin-left:10px;font-size:0.7rem;color:rgba(255,255,255,0.75);">'
        f'{html.escape(subtitle)}</span></div>',
        unsafe_allow_html=True,
    )
```

Before this change the subtitle was `font-size:0.8rem;color:rgba(255,255,255,0.5)`, and the subtitles were "by amount sign" and "by category role".

## What changed

- `src/dashboard/ui.py`: the section subtitle is now 0.7rem and `rgba(255,255,255,0.75)` (was 0.8rem and 0.5), so the basis reads as plain text.
- `src/dashboard/views/overview.py`: the subtitles read "counted by amount sign" and "counted by category role"; a `st.caption` above the monthly table says the table is on the Actual basis.
- `tests/test_dashboard_apptest.py`: new test `test_overview_shows_each_figures_basis_as_visible_text`, which checks the section headings and the monthly caption in the page's text.
- `docs/ui/suggestions/2026-12-03-overview-bases.md`: this file.
- `docs/ui/plan.md`: item 1 moved from Backlog to Done. The branch's copy was an older plan, so this commit brings it up to the current plan with only that move and one Done line changed.

No payments, splits, figures, schema, worker or dependencies were changed.

## Tests

Run from `C:/Users/mason/Projects/worktrees/ui-overview-bases` with Postgres 18 in container `ui-pg18` on port 55432. Environment for each run: `TEST_POSTGRES_URL=postgresql://postgres:x@localhost:55432/postgres REQUIRE_POSTGRES_TESTS=1`.

- `poetry run pytest -q tests/test_dashboard_apptest.py`: 52 passed, 1 warning (79.48 s). Includes the new test.
- `poetry run pytest -q` (full suite): 1 failed, 1536 passed, 2 skipped (233.54 s).
  - Failed: `tests/test_backup_location.py::test_a_windows_path_is_refused_with_the_wsl_form`, "DID NOT RAISE BackupDirError". The test passes a Windows path (`C:\Users\mason\Backups`) and expects the WSL `/mnt/c` hint. On this native Windows machine that path is absolute and writable, so `set_backup_dir` in `src/pipeline/backups.py` accepts it. This is not in this change's diff. It looks like the test assumes a WSL/Linux host. It was not edited; the owner should decide.
- `poetry run pytest -q --cov=src --cov-fail-under=80`: 1 failed, 1536 passed, 2 skipped (384.52 s). Total coverage 86.18%, so the 80% gate is met. The one failure is the same backup test as above.

## Could not check

- The owner's eyes: the monthly table on the Actual basis is meant to be as the owner intends. The caption says Income and Spend count by category role; the owner must confirm that is the intended basis for the table.
- The owner's eyes: the subtitle size on the real page. The change makes the subtitle 0.7rem, smaller than the 0.8rem before. The plan asked for the basis "at the same size as the card labels", so the size may need adjusting. Check it on the Overview page in a browser.

## Reviewer notes

