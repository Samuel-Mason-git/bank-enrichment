# Running the UI loop

The loop has five stages. Each stage waits for the one before it, except where noted.

1. **Suggest.** The look and speed lenses add candidates to docs/ui/plan.md. The planner ranks them into the Backlog, with a suggestion for each item: the change, its evidence, its DONE test, and whether it needs the owner. Nothing is built at this stage.
2. **Order and approve.** The owner reads the Backlog and approves items, in the order given. An item is built only after the owner approves it in plan.md. Items marked "needs owner: yes" are never built without approval.
3. **Build.** One agent per approved bundle. A bundle is one item, or up to three small items that touch the same page or helper. Each bundle works in its own worktree and branch from origin/main, runs the full suite, commits locally, and opens a PR. Bundles run in parallel, since each has its own branch. Agents never edit docs/ui/plan.md, so there are no merge conflicts in the plan; the owner updates it.
4. **Review and fix, up to five rounds.** A reviewer checks each PR against each of its items and the repo rules. If the verdict is CHANGES NEEDED, a fixer agent pushes fixes to the same branch and the reviewer checks again. This repeats for up to five rounds per PR. After five rounds, or on READY FOR OWNER, the loop stops for that PR and reports.
5. **Clean up after merge.** Once the owner merges a PR, the loop tidies the plan so the next cycle starts clean:
   - In docs/ui/plan.md, remove each merged item from Review and add one line to Done with its PR number and "merged". Remove any Backlog text for it; the Backlog keeps only unbuilt items.
   - Delete the suggestion files for the merged items from docs/ui/suggestions/ in a local commit on the item's branch. The PR keeps the full history, so nothing is lost.
   - At the start of each cycle, clear the Candidates section and the Gaps list, then rebuild them from the lens reviews. Keep the Rejected list, so rejected items are not reconsidered every cycle unless the owner reopens them.
   - Keep the Purpose and the Done list. They are what the next cycle starts from.

Rules that apply at every stage:
- The loop never merges, approves, or marks a PR ready. The owner does.
- Never change payments, splits, figures, the schema or the worker from a UI item. Stop and ask instead.
- Stop and report if a fix needs a permission the agent doesn't have, rather than working around it.
- Small items are bundled, not dropped. A bundle is at most three items, and each item keeps its own DONE test.
- Approved items are committed to main in docs/ui/plan.md before any builder starts, so every branch and reviewer reads the same plan. A builder never needs to edit plan.md.
- Every review and every CI claim names the exact head SHA it refers to. A review whose SHA is no longer the PR head is discarded and the PR is reviewed again.
- A fixer reports `gh pr checks` output verbatim for its new head. "Pending" is not reported as green.
- Merging is done in one pass per overlap group. After each merge, the loop updates the remaining branches from main (`gh pr update-branch`), waits for their CI on the new head, and only then merges the next one. The owner is not asked to re-run this.
- One shared Postgres test database is started once per run and stopped at the end of the run. Fixers do not start their own containers.
- Each round ends with one status table: PR, head SHA, verdict, CI, next step. Agent hand-back messages are not repeated in full.
- At most three review or fix agents run at once.

The owner's part:
- Read the suggestion file in each PR (docs/ui/suggestions/): the suggestion, its evidence, the tests run, and what could not be checked.
- Look at each page the PR changes, on the dashboard, before merging.
- Merge the PRs you're happy with. Merge in the order the Backlog gives where PRs overlap.
- Read the Purpose in docs/ui/plan.md, and correct it if the planner has misread the app. Reorder, drop or add to any section; your edits win.

To watch a single PR through CI and review comments until it's merged or closed, use `/steward` on that branch.

Start a run in Claude Code, in this repo, with:

    /loop Run one UI cycle, then stop and report in five lines or fewer. Each cycle: (1) run ui-look and ui-speed to add their candidates to docs/ui/plan.md; (2) run ui-planner to rank them into the Backlog; (3) if the top Backlog bundle is approved and doesn't need the owner, run ui-designer on it; (4) run ui-reviewer on every open ui- PR. If the planner finds nothing worth doing, stop the loop.
