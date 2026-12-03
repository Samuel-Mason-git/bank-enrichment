# UI plan

The loop works from this file. The planner picks one item from Backlog into In progress. The designer builds it and moves it to Review with its PR number. The reviewer checks the PR. The owner merges.

Each item: the page or file, the problem, the change, and the DONE test (what a person would see, or a test that must pass).

## Backlog

- **Overview: say what the caption counts.** `src/dashboard/views/overview.py`. The caption "N transactions · M unclassified" doesn't say that a split payment counts once in the first number and once per unplaced part in the second. DONE: the caption text says so, in plain words, and a test checks the text.
- **Queue: the split and skip actions.** `src/dashboard/views/queue.py`. A payment in the queue has no split or skip shortcut; you have to open its page. DONE: the planner first checks whether this is wanted, and writes the item only if the owner agrees. (Needs the owner's yes before it's built.)

## In progress

(none)

## Review

(none)

## Done

- Split editor: skipped payments explained, form starts from the saved split, unplaced parts counted (#156).
- Every dashboard page renders on seeded data (#157).
- Activity and AI page reads cached (#158).
