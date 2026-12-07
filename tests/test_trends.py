"""The Over Time page's figures (src/dashboard/trends.py)."""
import math

import pandas as pd

import trends


def _lines(rows):
    """(month, amount, role, category, subcategory) -> the page's line frame."""
    return pd.DataFrame([{"month": m, "amount": a, "role": r, "llm_category": c, "llm_subcategory": s}
                         for m, a, r, c, s in rows])


def test_monthly_totals_count_a_quiet_month_as_zero_and_derive_the_rates():
    lines = _lines([
        ("2026-01", 2000.0, "income", "Income", "Salary"), ("2026-01", -500.0, "spend", "Food", "Groceries"),
        ("2026-01", -200.0, "investment", "Investments", "ISA"), ("2026-01", -100.0, "saving", "Savings", "Pot"),
        ("2026-03", -300.0, "spend", "Food", "Groceries"), ("2026-03", -50.0, "transfer", "Transfers", "Out"),
    ])
    t = trends.monthly_totals(lines, trends.months_between("2026-01-01", "2026-03-31")).set_index("Month")
    assert list(t.index) == ["2026-01", "2026-02", "2026-03"]
    assert t.loc["2026-01", "Net"] == 1500 and t.loc["2026-01", "Net %"] == 75.0
    assert t.loc["2026-01", "Investment Rate"] == 10.0 and t.loc["2026-01", "Saved %"] == 5.0
    assert t.loc["2026-02", "Spend"] == 0 and math.isnan(t.loc["2026-02", "Net %"])
    assert t.loc["2026-03", "Transferred"] == 50
    assert math.isnan(t.loc["2026-03", "Spend MoM"])   # after a £0 month


def test_the_typical_month_is_the_median_and_its_trend_compares_the_last_three_with_the_three_before():
    done = pd.DataFrame({"Month": [f"2026-0{m}" for m in range(1, 7)],
                         "Income": [2000.0] * 6, "Spend": [1000, 1000, 1000, 1200, 1200, 1200.0],
                         "Net": [1000, 1000, 1000, 800, 800, 800.0], "Net %": [50, 50, 50, 40, 40, 40.0],
                         "Invested": [0.0] * 6, "Saved": [0.0] * 6})
    typical = trends.typical_month(done)
    assert typical["Spend"] == (1100.0, 20.0)
    assert typical["Net %"] == (45.0, -10.0)   # in points, not a % of a %
    assert typical["Invested"] == (0.0, None)   # nothing before to compare with


def test_the_unfinished_month_is_left_out_of_comparisons():
    totals = pd.DataFrame({"Month": ["2026-11", "2026-12"], "Spend": [900.0, 100.0]})
    assert list(trends.complete(totals, "2026-12")["Month"]) == ["2026-11"]
    assert list(trends.complete(totals, None)["Month"]) == ["2026-11", "2026-12"]


def test_spend_by_category_has_every_month_biggest_category_first_and_ignores_money_in():
    lines = _lines([
        ("2026-01", -50.0, "spend", "Transport", "Train"), ("2026-02", -400.0, "spend", "Food", "Groceries"),
        ("2026-02", 30.0, "spend", "Food", "Groceries"), ("2026-02", -20.0, "spend", None, None),
    ])
    table = trends.by_category(lines, ["2026-01", "2026-02", "2026-03"])
    assert list(table.index) == ["Food", "Transport", "Unclassified"]
    assert list(table.columns) == ["2026-01", "2026-02", "2026-03"]
    assert table.loc["Food", "2026-02"] == 400 and table.loc["Transport", "2026-03"] == 0


def test_movers_are_the_biggest_moves_in_pounds_a_month():
    months = [f"2026-0{m}" for m in range(1, 7)]
    table = pd.DataFrame([[100, 100, 100, 220, 220, 220],    # Eating Out: up £120 a month
                          [300, 300, 300, 240, 240, 240],    # Transport: down £60
                          [0, 0, 0, 0, 0, 30]],              # Gym: new
                         index=["Eating Out", "Transport", "Gym"], columns=months, dtype=float)
    moved = trends.movers(table, months)
    assert list(moved["Category"]) == ["Eating Out", "Transport", "Gym"]
    assert moved.loc[0, "Change"] == 120 and moved.loc[0, "Change %"] == 120
    assert moved.loc[1, "Change"] == -60
    assert math.isnan(moved.loc[2, "Change %"])   # new: nothing before


def test_movers_need_two_finished_months():
    table = pd.DataFrame({"2026-01": [10.0]}, index=["Food"])
    assert trends.movers(table, ["2026-01"]).empty
