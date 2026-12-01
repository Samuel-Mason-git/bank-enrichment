# Monthly checks

[← Back to the README](../../README.md)

Five checks look over the app on a schedule and say whether anything needs a look. None of them change a payment, a
rule or a category. Each run is kept in the `check_reports` table, so you can see how a check has done over time, and
anything that isn't all clear is sent to Telegram.

They don't call Claude. Each check is a set of deterministic queries and comparisons, so a run is free and gives the
same answer for the same data.

| Check | Runs | Reads through | What it looks at |
|---|---|---|---|
| **health** | weekly | the app's own login | Is the worker running on schedule? Is any run stuck or failing? Is the label queue backing up? Has money stopped arriving? What the classifier has cost this month. |
| **rules** | monthly | the monitor login | Rules that point at an archived category, that contradict each other, that have never matched a payment, or that match payments filed somewhere else. |
| **taxonomy** | monthly | the monitor login | The shape of the category tree: income that's really money back, spend that's really money in, categories nothing uses, near-duplicate names, empty categories. |
| **figures** | monthly | the monitor login | Do the numbers add up: every split's parts add to its payment, the totals reconcile to the payments, refunds never give back more than they cost or bring in, no refund is linked to a split, and no part is left without a category. |
| **code** | monthly | the repository only | Files over 800 lines, pipeline modules no test mentions, broken links in the docs. With `--tests`, the test suite too. |

A check's result is one of three things, and the worst finding sets it:

- **ok** — nothing to look at.
- **warn** — worth a look, but nothing is wrong with the figures.
- **fail** — something is wrong. Look at this one first. The figures check's failures mean the numbers themselves are
  off.

## Running them

From the repository root:

```
python src/pipeline/run_monthly_checks.py                  # every check that's due
python src/pipeline/run_monthly_checks.py rules figures    # these now, whether due or not
python src/pipeline/run_monthly_checks.py --due --no-telegram
python src/pipeline/run_monthly_checks.py code --tests     # the code check, with the test suite
```

The exit status is 1 if any check failed. A check counts as due when it has never run, or its last run is older than
its frequency (seven days for health, twenty-eight for the rest). So a daily schedule with `--due` runs each check
when it's due, without the day needing to be fixed.

To schedule it on Windows, add a daily Task Scheduler task that runs
`python src/pipeline/run_monthly_checks.py --due` from the repository folder, using the same Python as the app.

## The monitor login

The rules, taxonomy and figures checks read through a separate, read-only login, so they can't change anything even
by mistake. It's set up once, as the database owner:

```
psql -f sql/postgres/monitor_role.sql
```

It's granted read access to the tables and views those checks read, and nothing else. Then set these in
`config/.env`:

```
MONITOR_DB_USER=bank_enrichment_monitor
MONITOR_DB_PASSWORD=...
```

Without them, those three checks use the app's own login and say so in the log. The tests fail if a check starts
reading something the monitor login isn't granted, so the two stay in step.

The health check always uses the app's own login, since it reads the worker's own run log.

## Where the results go

Each run is a row in `check_reports`: which check, when, its status, and its findings as JSON. The table is backed up
with everything else. Anything not all clear is also sent to Telegram, unless `--no-telegram` is given.

## What it doesn't do

- It doesn't fix anything. A check says what's wrong; you decide what to change. The taxonomy review, which proposes
  category changes on Telegram, is separate and keeps its own guardrails.
- It doesn't read the bank's payloads or the app's settings, only the tables listed in `monitor_role.sql`.
- It doesn't send any payment details to Claude.
