# Running the UI loop

Start it in Claude Code, in this repo, with:

    /loop Run one UI cycle: (1) run the ui-planner agent, which audits the dashboard and the app's checks and refreshes the ranked Backlog in docs/ui/plan.md; (2) if Backlog has an item that doesn't need the owner, run the ui-designer agent on the top one; (3) run the ui-reviewer agent on every open ui- PR. Then stop and report in five lines or fewer. If the planner finds nothing worth doing, stop the loop.

Without an interval, `/loop` paces itself. Cancel it any time.

The owner's part, every time:
- Look at each page the PR changes, on the dashboard, before merging.
- Merge the PRs you're happy with. The loop never merges.
- Reorder, drop or add to the Backlog in docs/ui/plan.md. The planner works from what it finds, and your edits win.

To watch a single PR through CI and review comments until it's merged or closed, use `/steward` on that branch.
