"""The monthly checks: five read-only reviews that run on a schedule and say whether the app is healthy.

health     weekly, on the server's own login: is the worker running, is anything stuck, is money arriving.
rules      monthly, read-only: rules that contradict each other, never match, or disagree with their payments.
taxonomy   monthly, read-only: the shape of the category tree, including income and excluded roles.
figures    monthly, read-only: the totals add up, refunds net correctly, split parts add to their payments.
code       monthly, local: big files, untested modules, broken doc links, optionally the test suite.

Nothing here changes a payment, a rule or a category. Each run is stored in check_reports. See
docs/agents/monthly-checks.md, and run them with src/pipeline/run_monthly_checks.py.
"""
