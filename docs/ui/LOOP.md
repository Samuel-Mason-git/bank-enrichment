# Running the UI loop

Start it in Claude Code, in this repo, with:

    /loop Run one UI cycle: (1) run the ui-planner agent to pick the next item from docs/ui/plan.md; (2) if it picked one, run the ui-designer agent on it; (3) run the ui-reviewer agent on every open ui- PR. Then stop and report in five lines or fewer. If Backlog is empty and nothing is In progress or Review, stop the loop.

Without an interval, `/loop` paces itself. Cancel it any time.

The owner's part, every time:
- Look at each page the PR changes, on the dashboard, before merging.
- Merge the PRs you're happy with. The loop never merges.
- Add items to Backlog in docs/ui/plan.md when you have them.

To watch a single PR through CI and review comments until it's merged or closed, use `/steward` on that branch.
