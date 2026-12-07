"""The Over Time page's figures, kept apart from Streamlit so they can be tested: each month's Actual totals, a
typical month and how it's moving, spend by category per month, and the categories that moved most.

Every figure is Actual, counted by category role as the Overview's cards are. The unfinished current month ("so
far") is shown on the charts but left out of anything that compares months, since half a month reads as a drop."""
import pandas as pd

from dashboard_helpers import ROLE_METRICS

TREND_MONTHS = 3   # "lately": the last this-many complete months, against the same number before them
TOTAL_COLUMNS = ["Spend", "Income", "Invested", "Saved", "Transferred"]


def months_between(date_from, date_to) -> list[str]:
    """Every calendar month in the range as "YYYY-MM", oldest first, quiet months included."""
    return [str(m) for m in pd.period_range(pd.Timestamp(date_from), pd.Timestamp(date_to), freq="M")]


def monthly_totals(lines: pd.DataFrame, months: list[str]) -> pd.DataFrame:
    """One row per month (oldest first, a quiet month at £0): Spend, Income, Invested, Saved and Transferred, then
    Net, Net %, Investment Rate, Saved % and the month-on-month changes in Spend and Income."""
    def total(mask, flip):
        return lines[mask].groupby("month")["amount"].sum().mul(flip)

    role = lines["role"]
    out = pd.concat([
        total((role.isin(ROLE_METRICS["Spend"])) & (lines["amount"] < 0), -1).rename("Spend"),
        total((role.isin(ROLE_METRICS["Income"])) & (lines["amount"] > 0), 1).rename("Income"),
        total(role.isin(ROLE_METRICS["Invested"]), -1).rename("Invested"),
        total(role.isin(ROLE_METRICS["Saved"]), -1).rename("Saved"),
        total(role.isin(ROLE_METRICS["Transferred / Excluded"]) & (lines["amount"] < 0), -1).rename("Transferred"),
    ], axis=1).reindex(pd.Index(months, name="month")).fillna(0.0).astype(float)
    out = out.reset_index().rename(columns={"month": "Month"})
    income = out["Income"].where(out["Income"] > 0)
    out["Net"] = out["Income"] - out["Spend"]
    out["Net %"] = (out["Net"] / income * 100).round(1)
    out["Investment Rate"] = (out["Invested"] / income * 100).round(1)
    out["Saved %"] = (out["Saved"] / income * 100).round(1)
    for col in ("Spend", "Income"):   # a month after a £0 one has no meaningful % change, so it's blank
        out[f"{col} MoM"] = (out[col].pct_change(fill_method=None).mul(100)
                             .replace([float("inf"), float("-inf")], float("nan")).round(1))
    return out


def complete(totals: pd.DataFrame, so_far: str | None) -> pd.DataFrame:
    """The months that are finished: every one but the current month while it's still going."""
    return totals[totals["Month"] != so_far] if so_far else totals


def trend(values: pd.Series, months: int = TREND_MONTHS, points: bool = False) -> float | None:
    """How the last `months` compare with the `months` before them, as a % change in their mean (or, with points,
    the difference itself: for a figure that's already a %); with fewer months than that, the halves of what there
    is. None with under two months, or nothing to compare against."""
    values = values.dropna()
    k = min(months, len(values) // 2)
    if k < 1:
        return None
    recent, before = values.iloc[-k:].mean(), values.iloc[-2 * k:-k].mean()
    if points:
        return round(recent - before, 1)
    if before == 0:
        return None
    return round((recent - before) / abs(before) * 100, 1)


def typical_month(done: pd.DataFrame) -> dict[str, tuple[float | None, float | None]]:
    """Each figure's typical month (the median, so one odd month doesn't move it) and its trend, from finished
    months. Net % and the rates skip months with no income."""
    out = {}
    for col in ("Income", "Spend", "Net", "Net %", "Invested", "Saved"):
        values = done[col].dropna()
        out[col] = (float(values.median()) if len(values) else None, trend(values, points=col == "Net %"))
    return out


def by_category(lines: pd.DataFrame, months: list[str], metric: str = "Spend",
                group: str = "llm_category") -> pd.DataFrame:
    """£ per category (rows, biggest overall first) per month (columns, every month in range), for one metric's
    roles and direction: Spend counts money out, Income money in. Unclassified lines are "Unclassified"."""
    sign = -1 if metric == "Spend" else 1
    rows = lines[lines["role"].isin(ROLE_METRICS[metric]) & (lines["amount"] * sign > 0)].copy()
    if rows.empty:
        return pd.DataFrame(columns=months, dtype=float)
    rows[group] = rows[group].fillna("Unclassified")
    table = (rows.groupby([group, "month"])["amount"].sum().abs().unstack("month")
             .reindex(columns=months).fillna(0.0).astype(float))
    table.index.name = None
    return table.loc[table.sum(axis=1).sort_values(ascending=False).index]


def movers(table: pd.DataFrame, done_months: list[str], months: int = TREND_MONTHS, count: int = 5) -> pd.DataFrame:
    """The categories whose monthly spend moved most, the last `months` finished months against the `months`
    before (halves of what there is when that's fewer): Category, Before, Lately (each a monthly mean), Change (£
    a month) and Change % (blank for a category that's new). Biggest move in pounds first."""
    cols = ["Category", "Before", "Lately", "Change", "Change %"]
    done = [m for m in table.columns if m in set(done_months)]
    k = min(months, len(done) // 2)
    if k < 1 or table.empty:
        return pd.DataFrame(columns=cols)
    before = table[done[-2 * k:-k]].mean(axis=1)
    lately = table[done[-k:]].mean(axis=1)
    out = pd.DataFrame({"Category": table.index, "Before": before.values, "Lately": lately.values})
    out["Change"] = out["Lately"] - out["Before"]
    out["Change %"] = (out["Change"] / out["Before"].where(out["Before"] > 0) * 100).round(0)
    out = out[out["Change"].abs() >= 1]
    return out.reindex(out["Change"].abs().sort_values(ascending=False).index).head(count).reset_index(drop=True)
