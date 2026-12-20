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


# ── One category (the Drill-Down page) ────────────────────────────────────────
# How each role's money is counted, as the Overview's cards count it: Spend is money out, Income money in, Invested
# and Saved are net (a withdrawal comes off), and Transferred / Excluded counts its two sides apart.
ROLE_FIGURES = {   # role -> [(card label, side)]
    "spend": [("Spend", "out")], "income": [("Income", "in")],
    "investment": [("Invested", "net")], "saving": [("Saved", "net")],
    "transfer": [("Excluded out", "out"), ("Excluded in", "in")],
    "excluded": [("Excluded out", "out"), ("Excluded in", "in")],
}


def side_amount(lines: pd.DataFrame, side: str) -> pd.Series:
    """Each line's part in a figure, as a positive number: money out, money in, or net out (a withdrawal negative)."""
    if side == "out":
        return (-lines["amount"]).clip(lower=0)
    if side == "in":
        return lines["amount"].clip(lower=0)
    return -lines["amount"]


def category_figures(lines: pd.DataFrame) -> list[dict]:
    """The figures one category's lines make, one per role and side it has (Excluded out and in apart), biggest
    first: label, role, side and amount. A category is almost always one role; Income can carry an Excluded part."""
    out = {}
    for role, figures in ROLE_FIGURES.items():
        mine = lines[lines["role"] == role]
        if mine.empty:
            continue
        for label, side in figures:
            amount = float(side_amount(mine, side).sum())
            if abs(amount) >= 0.005:
                key = label
                if key in out:
                    out[key]["amount"] += amount
                    out[key]["roles"].append(role)
                else:
                    out[key] = {"label": label, "roles": [role], "side": side, "amount": amount}
    return sorted(out.values(), key=lambda f: abs(f["amount"]), reverse=True)


def figure_lines(lines: pd.DataFrame, figure: dict) -> pd.DataFrame:
    """The lines behind one figure, with its part of each as "value"."""
    mine = lines[lines["role"].isin(figure["roles"])].copy()
    mine["value"] = side_amount(mine, figure["side"])
    return mine[mine["value"] != 0] if figure["side"] != "net" else mine


def grouped_by_month(values: pd.DataFrame, months: list[str], group: str) -> pd.DataFrame:
    """A figure's "value" per group (rows, biggest overall first) per month (every month in range)."""
    if values.empty:
        return pd.DataFrame(columns=months, dtype=float)
    values = values.assign(**{group: values[group].fillna("Unclassified")})
    table = (values.groupby([group, "month"])["value"].sum().unstack("month")
             .reindex(columns=months).fillna(0.0).astype(float))
    table.index.name = None
    return table.loc[table.sum(axis=1).sort_values(ascending=False).index]


RECENT_MONTHS = 6   # "a usual month" on the Overview: the median of the last this-many finished months


def recent_typical(lines: pd.DataFrame, today, column: str, months: int = RECENT_MONTHS) -> float | None:
    """The median of `column` (Income, Spend, ...) over the last `months` finished months of `lines`, whatever range
    is picked, or None before there's a finished month."""
    if lines.empty:
        return None
    this_month = pd.Timestamp(today).strftime("%Y-%m")
    all_months = months_between(lines["created_at"].min(), today)
    done = complete(monthly_totals(lines, all_months), this_month)
    values = done[column].tail(months)
    return float(values.median()) if len(values) else None


def usual_movers(lines: pd.DataFrame, today, count: int = 3) -> tuple[pd.DataFrame, pd.DataFrame]:
    """The spending categories up most and down most lately (movers: the last TREND_MONTHS finished months against
    the TREND_MONTHS before), over every payment whatever the range: (up, down), `count` each, biggest move first."""
    if lines.empty:
        empty = pd.DataFrame(columns=["Category", "Before", "Lately", "Change", "Change %"])
        return empty, empty
    this_month = pd.Timestamp(today).strftime("%Y-%m")
    all_months = months_between(lines["created_at"].min(), today)
    done = [m for m in all_months if m != this_month]
    table = by_category(lines, all_months)
    moved = movers(table, done, count=len(table))
    moved = moved[moved["Category"] != "Unclassified"]
    up = moved[moved["Change"] > 0].head(count).reset_index(drop=True)
    down = moved[moved["Change"] < 0].head(count).reset_index(drop=True)
    return up, down
