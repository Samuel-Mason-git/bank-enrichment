# Running the UI loop

Start it in Claude Code, in this repo, with:

    /loop Run at most three UI cycles, then stop and report. Each cycle: (1) run ui-look and ui-speed to add their candidates to docs/ui/plan.md; (2) run ui-planner, which reads the purpose and ranks the candidates into the Backlog; (3) if the top Backlog item doesn't need the owner, run ui-designer on it; (4) run ui-reviewer on every open ui- PR. Then stop and report in five lines or fewer. If the planner finds nothing worth doing, stop the loop.

Without an interval, `/loop` paces itself. The cycle limit is the budget: each cycle makes at most one PR. Check spend with `/cost`. Cancel it any time.

The owner's part, every time:
- Read the suggestion file in each PR (docs/ui/suggestions/): the suggestion, its evidence, the tests run, and what could not be checked.
- Look at each page the PR changes, on the dashboard, before merging.
- Merge the PRs you're happy with. The loop never merges.
- Read the Purpose in docs/ui/plan.md, and correct it if the planner has misread the app. Reorder, drop or add to any section; your edits win.

To watch a single PR through CI and review comments until it's merged or closed, use `/steward` on that branch.
