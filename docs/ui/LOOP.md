# Running the UI loop

The plan and the suggestions are local. Nothing about the plan or a suggestion is committed to the repo; each PR carries its suggestion in its body. Anyone who clones the repo can run the loop, and it creates their own plan.

First run on a machine: copy docs/ui/plan.template.md to docs/ui/plan.md (it is git-ignored) and write your own Purpose into it. The planner refines the Purpose on each run.

The loop has five stages. Each stage waits for the one before it, except where noted.

1. **Suggest.** The look, charts, visual, docs, figures and addition lenses add candidates to the local docs/ui/plan.md. The planner scores each one's impact (high, medium or low, with a reason) and ranks them into the Backlog, with a suggestion for each item: the change, its evidence, its DONE test, and whether it needs the owner. The bundler then groups the Backlog into themed bundles, one per PR, and writes them into the plan. Nothing is built at this stage.
2. **Order and approve.** The owner reads the Bundles and approves them, in the order given, in the local plan. A bundle is built only when approved. Any bundle with an item marked "needs owner: yes" also needs the owner's named decision on that item.
3. **Build.** One agent per approved bundle. A bundle is a theme of two to six items that the bundler grouped. Each bundle works in its own worktree and branch from origin/main, runs the full suite, commits locally, and opens a PR whose body holds each item's suggestion. Bundles run in parallel, since each has its own branch. Builders do not edit the plan; the run moves the bundle to Review from the PR number the builder reports.
4. **Review and fix, up to five rounds.** A reviewer checks each PR against each of its items and the repo rules, using the PR body as the suggestion. If the verdict is CHANGES NEEDED, a fixer agent pushes fixes to the same branch and the reviewer checks again. This repeats for up to five rounds per PR. After five rounds, or on READY FOR OWNER, the loop stops for that PR and reports.
5. **Clean up after merge.** Once the owner merges a PR, the loop updates the local plan so the next cycle starts clean:
   - Remove the merged item from Review and add one line to Done with its PR number and "merged". Remove any Backlog text for it.
   - At the start of each cycle, clear the Candidates section and the Gaps list, then rebuild them from the lens reviews. Keep the Rejected list, so rejected items are not reconsidered every cycle unless the owner reopens them.
   - Keep the Purpose and the Done list. They are what the next cycle starts from.

Rules that apply at every stage:
- The loop never merges, approves, or marks a PR ready. The owner does.
- Never change payments, splits, figures, the schema or the worker from a UI item. Stop and ask instead.
- Stop and report if a fix needs a permission the agent doesn't have, rather than working around it.
- Small items are bundled, not dropped. A bundle is two to six items on one theme, and each item keeps its own DONE test. A single low-impact item is not its own PR; a single high-impact item or a clear speed win may be.
- Every review and every CI claim names the exact head SHA it refers to. A review whose SHA is no longer the PR head is discarded and the PR is reviewed again.
- A fixer reports `gh pr checks` output verbatim for its new head. "Pending" is not reported as green.
- Merging is done in one pass per overlap group. After each merge, the loop updates the remaining branches from main (`gh pr update-branch`), waits for their CI on the new head, and only then merges the next one. The owner is not asked to re-run this.
- One shared Postgres test database is started once per run and stopped at the end of the run. Fixers do not start their own containers.
- Each round ends with one status table: PR, head SHA, verdict, CI, next step. Agent hand-back messages are not repeated in full.
- At most three review or fix agents run at once.

The owner's part:
- Read the suggestion in each PR body: the suggestion, its evidence, the tests run, and what could not be checked.
- Look at each page the PR changes, on the dashboard, before merging.
- Merge the PRs you're happy with. Merge in the order the Backlog gives where PRs overlap.
- Read the Purpose in your local docs/ui/plan.md, and correct it if the planner has misread the app. Reorder, drop or add to any section; your edits win.

To watch a single PR through CI and review comments until it's merged or closed, use `/steward` on that branch.

Start a run in Claude Code, in this repo, with:

    /loop Run one UI cycle, then stop and report in five lines or fewer. Each cycle: (1) run ui-look, ui-charts, ui-visualiser, ui-docs, ui-figures and ui-addition to add their candidates to docs/ui/plan.md; (2) run ui-planner to score and rank them into the Backlog; (3) run ui-bundler to group the Backlog into bundles; (4) stop and wait for the owner to approve bundles. For each approved bundle, run ui-designer; (5) run ui-reviewer on every open ui- PR. If the planner finds nothing worth doing, stop the loop.
