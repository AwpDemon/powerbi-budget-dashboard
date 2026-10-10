"""
dax_repro.py: the 11 DAX measures in dax_measures.md, reproduced in DuckDB SQL.

The Power BI .pbix is lost, so these functions are the executable record of
what each measure computes. Each takes a filter context (the slicers a Power BI
visual would apply) and returns the measure value. Where the DAX as written has
a bug, the function reproduces the DAX faithfully and a `*_corrected` variant
shows the intended calculation; the README documents the difference.

DAX conventions mirrored here:
- DIVIDE(a, b, 0) returns 0 when b is 0 (not an error).
- Measures that use student_spending[date].[MonthNo] see the month number only
  (no year), exactly like the auto date hierarchy in the DAX.
- MoM and Cumulative use a separate Date table, so they ignore the date filter
  on the fact table but keep category / payment-method filters.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path

import duckdb

DATA = Path(__file__).resolve().parent / "data" / "student_spending.csv"


@dataclass(frozen=True)
class Filter:
    """A Power BI filter context: None means 'no slicer applied'."""
    year: int | None = None
    month: int | None = None
    categories: tuple[str, ...] | None = None
    payment_methods: tuple[str, ...] | None = None

    def where(self, include_date: bool = True) -> tuple[str, list]:
        parts, params = ["1=1"], []
        if include_date and self.year is not None:
            parts.append("year(date) = ?")
            params.append(self.year)
        if include_date and self.month is not None:
            parts.append("month(date) = ?")
            params.append(self.month)
        if self.categories:
            parts.append(f"category IN ({','.join('?' * len(self.categories))})")
            params += list(self.categories)
        if self.payment_methods:
            parts.append(f"payment_method IN ({','.join('?' * len(self.payment_methods))})")
            params += list(self.payment_methods)
        return " AND ".join(parts), params


def connect(csv_path: Path | str = DATA) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect(":memory:")
    con.execute("CREATE TABLE student_spending AS SELECT * FROM read_csv_auto(?)", [str(csv_path)])
    return con


def _scalar(con, sql: str, params: list) -> float:
    v = con.execute(sql, params).fetchone()[0]
    return float(v) if v is not None else 0.0


def divide(a: float, b: float, alternate: float = 0.0) -> float:
    return a / b if b else alternate


# 1. Total Spending = SUM(amount)
def total_spending(con, f: Filter = Filter()) -> float:
    w, p = f.where()
    return _scalar(con, f"SELECT SUM(amount) FROM student_spending WHERE {w}", p)


# 2. Monthly Burn Rate = DIVIDE([Total Spending], DISTINCTCOUNT([date].[MonthNo]), 0)
def monthly_burn_rate(con, f: Filter = Filter()) -> float:
    w, p = f.where()
    months = _scalar(con, f"SELECT COUNT(DISTINCT month(date)) FROM student_spending WHERE {w}", p)
    return divide(total_spending(con, f), months)


def monthly_burn_rate_corrected(con, f: Filter = Filter()) -> float:
    """Counts distinct (year, month) so January 2025 and January 2026 are two months."""
    w, p = f.where()
    months = _scalar(con, f"SELECT COUNT(DISTINCT (year(date), month(date))) FROM student_spending WHERE {w}", p)
    return divide(total_spending(con, f), months)


# 3. Budget Allocated = SUMX(SUMMARIZE(category, MonthNo, MAX(budget_allocated)), [MonthBudget])
def budget_allocated(con, f: Filter = Filter()) -> float:
    w, p = f.where()
    return _scalar(con, f"""
        SELECT SUM(month_budget) FROM (
            SELECT category, month(date) AS month_no, MAX(budget_allocated) AS month_budget
            FROM student_spending WHERE {w} GROUP BY 1, 2)""", p)


# 4. Budget Variance = [Total Spending] - [Budget Allocated]
def budget_variance(con, f: Filter = Filter()) -> float:
    return total_spending(con, f) - budget_allocated(con, f)


# 5. Budget Variance % = DIVIDE([Budget Variance], [Budget Allocated], 0)
def budget_variance_pct(con, f: Filter = Filter()) -> float:
    return divide(budget_variance(con, f), budget_allocated(con, f))


def _previous_month(year: int, month: int) -> tuple[int, int]:
    return (year - 1, 12) if month == 1 else (year, month - 1)


# 6. MoM Spending Change = DIVIDE(current - previous, previous, 0), previous via DATEADD(-1 MONTH)
def mom_change(con, f: Filter) -> float:
    if f.year is None or f.month is None:
        raise ValueError("MoM change needs a single month in the filter context")
    py, pm = _previous_month(f.year, f.month)
    prev = total_spending(con, Filter(py, pm, f.categories, f.payment_methods))
    cur = total_spending(con, f)
    return divide(cur - prev, prev)


# 7. Cumulative Spending = CALCULATE([Total Spending], FILTER(ALL('Date'[Date]), 'Date'[Date] <= MAX('Date'[Date])))
def cumulative_spending(con, as_of: date, f: Filter = Filter()) -> float:
    w, p = f.where(include_date=False)
    return _scalar(con, f"SELECT SUM(amount) FROM student_spending WHERE {w} AND date <= ?", p + [as_of])


# 8. Category Share % = DIVIDE([Total Spending], CALCULATE([Total Spending], ALL(category)), 0)
def category_share(con, category: str, f: Filter = Filter()) -> float:
    one = Filter(f.year, f.month, (category,), f.payment_methods)
    all_cats = Filter(f.year, f.month, None, f.payment_methods)
    return divide(total_spending(con, one), total_spending(con, all_cats))


# 9. Avg Transaction = AVERAGE(amount)
def avg_transaction(con, f: Filter = Filter()) -> float:
    w, p = f.where()
    return _scalar(con, f"SELECT AVG(amount) FROM student_spending WHERE {w}", p)


def _month_totals(con, f: Filter) -> list[float]:
    w, p = f.where()
    rows = con.execute(f"""
        SELECT year(date), month(date), SUM(amount) FROM student_spending WHERE {w}
        GROUP BY 1, 2 ORDER BY 1, 2""", p).fetchall()
    return [float(r[2]) for r in rows]


# 10. Spending Forecast, AS WRITTEN: LastMonth = MAXX(month totals) (the largest month,
# not the latest), Slope = (max - min) / (n - 1), result = LastMonth + Slope.
def spending_forecast(con, f: Filter = Filter()) -> float:
    totals = _month_totals(con, f)
    if not totals:
        return 0.0
    hi, lo, n = max(totals), min(totals), len(totals)
    return hi + divide(hi - lo, n - 1)


def spending_forecast_corrected(con, f: Filter = Filter()) -> float:
    """Least-squares linear trend over the month totals, projected one month ahead."""
    totals = _month_totals(con, f)
    n = len(totals)
    if n < 2:
        return totals[0] if totals else 0.0
    xs = list(range(1, n + 1))
    xbar, ybar = sum(xs) / n, sum(totals) / n
    slope = sum((x - xbar) * (y - ybar) for x, y in zip(xs, totals)) / sum((x - xbar) ** 2 for x in xs)
    return ybar + slope * ((n + 1) - xbar)


# 11. Days Until Budget Exceeded: DailyRate = Total / DISTINCTCOUNT(date) (days WITH spending),
# Remaining = Budget - Total, result = IF(Remaining > 0, DIVIDE(Remaining, DailyRate, 0), 0)
def days_until_budget_exceeded(con, f: Filter = Filter()) -> float:
    w, p = f.where()
    days = _scalar(con, f"SELECT COUNT(DISTINCT date) FROM student_spending WHERE {w}", p)
    total = total_spending(con, f)
    remaining = budget_allocated(con, f) - total
    rate = divide(total, days)
    return divide(remaining, rate) if remaining > 0 else 0.0


MEASURES = {
    "Total Spending": total_spending,
    "Monthly Burn Rate": monthly_burn_rate,
    "Budget Allocated": budget_allocated,
    "Budget Variance": budget_variance,
    "Budget Variance %": budget_variance_pct,
    "Avg Transaction": avg_transaction,
    "Spending Forecast": spending_forecast,
    "Days Until Budget Exceeded": days_until_budget_exceeded,
}

