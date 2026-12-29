# Demo mode

[← Back to the README](../../README.md)

The dashboard on six months of invented payments, with nothing to set up but Docker and the Python
dependencies. Use it to try the app, take screenshots, or work on the dashboard without your own data.

```bash
poetry install
poetry run python demo/run.py          # start, fill the first time, open the dashboard
poetry run python demo/run.py --stop   # stop; the next start begins from empty
```

The dashboard opens on <http://localhost:8502>. Every page shows a **Demo mode** banner.

## What's in it

- About 750 payments over the last six months, up to today, across every default category: a salary,
  rent and bills on fixed days, everyday spending, a week abroad, savings and investments.
- How each was answered: mostly quick taps on Telegram, some notes for the classifier, a few left
  until they timed out, and the rent, salary and morning coffee caught by three rules.
- What the app did along the way: the hourly runs (08:00 to 22:00) of the last 90 days, the Claude
  calls each made and what they cost, a couple of runs with problems, the second look's verdicts,
  and the weekly and monthly summaries and budget alerts that would have been sent.
- Things waiting for you: three payments in the queue, one on a second-look card, a rule suggestion,
  and a split shop.
- Five budgets, set from the first month, so past months are judged against them too, nine
  subscriptions, and the monthly checks' reports.

Every name is made up. The same month always gives the same payments.

## What it can't reach

The demo reads `demo/demo.env` instead of `config/.env`, and blanks every key and token, so a real
setup on the same machine is left alone:

- **Its own database:** a throwaway Postgres in Docker on port 5433, kept in memory and wiped when
  stopped. Your own Postgres on 5432 isn't touched.
- **No Claude key:** Ask and classification say they need one, rather than calling Claude.
- **No Telegram, Monzo or backups:** nothing is sent anywhere.

The seed refuses to run on any database whose name doesn't start with `demo_`, or on one that
already has payments.
