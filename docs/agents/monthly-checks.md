# Monthly checks

[← Back to the README](../../README.md)

Five checks look over the app on a schedule and say whether anything needs a look. None of them change a payment, a
rule or a category. Each run is kept in the `check_reports` table, so you can see how a check has done over time, and
anything that isn't all clear is sent to Telegram.

They don't call Claude. Each check is a set of deterministic queries and comparisons, so a run is free and gives the
same answer for the same data.

| Check | Runs | What it looks at |
|---|---|---|
| **health** | weekly | Is the worker running on schedule? Is any run stuck or failing? Is the label queue backing up? Has money stopped arriving? What the classifier has cost this month. |
| **rules** | monthly | Rules that point at an archived category, that contradict each other, that have never matched a payment, or that match payments filed somewhere else. |
| **taxonomy** | monthly | The shape of the category tree: income that's really money back, spend that's really money in, categories nothing uses, near-duplicate names, empty categories. |
| **figures** | monthly | Do the numbers add up: every split's parts add to its payment, the totals reconcile to the payments, refunds never give back more than they cost or bring in, no refund is linked to a split, and no part is left without a category. |
| **code** | monthly, by hand | Files over 800 lines, pipeline modules no test mentions, broken links in the docs. With `--tests`, the test suite too. |

A check's result is one of three things, and the worst finding sets it:

- **ok** — nothing to look at.
- **warn** — worth a look, but nothing is wrong with the figures.
- **fail** — something is wrong. Look at this one first. The figures check's failures mean the numbers themselves are
  off.

The checks run from the worker, and only the ones that are due. The code check runs by hand.

## Running them

The worker runs the four database checks itself, after the taxonomy review, and each one runs only when it's due:
health every seven days, the rest every twenty-eight. Nothing needs scheduling.

By hand, from the repository root:

```
python src/pipeline/run_monthly_checks.py                 # whichever checks are due
python src/pipeline/run_monthly_checks.py rules figures   # these now, whether due or not
python src/pipeline/run_monthly_checks.py code --tests    # the code check, with the test suite
```

## Where the results go

Each run is a row in `check_reports`: which check, when, its status, and its findings as JSON. The table is backed up
with everything else. Anything not all clear is also sent to Telegram, unless `--no-telegram` is given.

## What it doesn't do

- It doesn't fix anything. A check says what's wrong; you decide what to change. The taxonomy review, which proposes
  category changes on Telegram, is separate and keeps its own guardrails.
- It doesn't read the bank's payloads or the app's settings: each check reads only the tables it needs.
- It doesn't send any payment details to Claude.
