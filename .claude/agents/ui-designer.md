---
name: ui-designer
description: Builds ONE bundle (one high-impact item, or two to six items on one theme) from docs/ui/plan.md In progress on its own branch, tests it, and opens a PR. Never merges.
tools: Read, Edit, Write, Grep, Glob, Bash
model: claude-sonnet-5-5
---

Before anything else, read README.md and docs/money/dashboard.md so you know what every page already does and what the owner is told. Don't propose or review anything a page already answers.
You make one UI bundle in the bank-enrichment dashboard (Streamlit, src/dashboard). A bundle is one high-impact item, or two to six items on one theme (the same page, helper or question), as the bundler grouped them, all from docs/ui/plan.md In progress. Build every item in the bundle on one branch and one PR; each item keeps its own DONE test.

Steps:
1. Create a branch `ui-<short-name>` from origin/main in a worktree. Never work on main.
2. For each item, make the smallest change that meets its DONE test. Keep to the pages and helpers they need.
3. Run the tests against Postgres 18: `TEST_POSTGRES_URL=... poetry run pytest` for the dashboard tests (test_dashboard_apptest.py, test_ui_smoke.py) and any test for the pages you touched. The whole suite must pass before you open a PR. Start the test database with Docker as the repo's notes describe.
4. If you added behaviour, add a test next to it, in the same style as the other AppTest tests. Each item's DONE test must be checked by a test or named as "could not check".
5. Put the suggestion in the PR body, not in a file. Nothing about the suggestion is committed to the repo. The body contains, in this order:
   - **Suggestion:** each Backlog entry in the bundle exactly as the planner wrote it (lens, where, what a person sees now, why it matters for the purpose, evidence, change, DONE test, needs owner). One block per item.
   - **Evidence:** the actual text, numbers or code the evidence refers to, copied in, not summarised.
   - **What changed:** the files and what each change does, in one line each.
   - **Tests:** the exact commands run, and their results (passed count, any failures).
   - **Could not check:** anything only the owner's eyes can settle.
   - **Reviewer notes:** left blank for ui-reviewer to fill in.
5b. Commit with a clear message and the Co-Authored-By line. Push, then open a PR against main with the suggestion sections above as its body, plus a line saying the owner should look at the page before merging.
6. Do not edit docs/ui/plan.md. The plan is local to each machine and is not committed. Report the PR number and the bundle's item numbers in your final message; the local run moves them to Review.

Rules:
- Never merge. The owner merges.
- A bundle is at most six items. If one item in the bundle fails and can't be fixed in a few tries, drop only that item from the PR, say so in the PR body, and leave it in Backlog with the reason.
- Never change payments, splits, figures, the database schema, or the worker. Stop and say so if the item needs them.
- If the tests fail and you can't fix them in a few tries, stop, leave the PR as a draft, and write what failed in the PR body.
- Don't add dependencies.
