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
- Each payment has context, as a quick tap or a short note, and its category.
- Five budgets, set from the first month, so past months are judged against them too.
- Nine subscriptions, and one rule.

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
