"""spending_pace: this month's running spend against the average of the last complete months."""
import math
from datetime import date

import pandas as pd

from dashboard_helpers import spending_pace


def _lines(rows):
    return pd.DataFrame([{"created_at": pd.Timestamp(d), "amount": a, "role": role, "skipped": skipped}
                         for d, a, role, skipped in rows])


def test_this_month_runs_to_today_against_the_average_usual_month():
    lines = _lines([
        ("2026-11-02", -100.0, "spend", False), ("2026-11-20", -50.0, "spend", False),
        ("2026-10-02", -300.0, "spend", False),
        ("2026-12-01", -40.0, "spend", False), ("2026-12-05", -60.0, "spend", False),
        ("2026-12-05", -500.0, "saving", False),      # not spend
        ("2026-12-06", -70.0, "spend", True),         # skipped
        ("2026-12-06", 25.0, "spend", False),         # money in: not spend
    ])
    pace = spending_pace(lines, date(2026, 12, 7))
    assert len(pace) == 31
    by_day = pace.set_index("Day")
    assert by_day.loc[1, "This month"] == 40 and by_day.loc[7, "This month"] == 100
    assert math.isnan(by_day.loc[8, "This month"])
    assert by_day.loc[2, "Usual"] == (100 + 300) / 2
    assert by_day.loc[31, "Usual"] == (150 + 300) / 2   # November's 30 days carry their total to the 31st


def test_only_the_last_three_months_with_spend_count():
    rows = [(f"2026-{m:02d}-03", -10.0 * m, "spend", False) for m in range(5, 12)]
    pace = spending_pace(_lines(rows), date(2026, 12, 7))
    assert pace.set_index("Day").loc[3, "Usual"] == (90 + 100 + 110) / 3


def test_no_earlier_month_means_nothing_to_compare_with():
    assert spending_pace(_lines([("2026-12-01", -40.0, "spend", False)]), date(2026, 12, 7)) is None
