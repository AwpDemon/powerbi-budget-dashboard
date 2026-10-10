"""Tests for dax_repro.py: hand-computed values on a tiny fixture, plus
properties that must hold on the real (synthetic) dataset."""
import json
import sys
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import dax_repro as dx  # noqa: E402

FIXTURE = """transaction_id,date,category,vendor,amount,payment_method,budget_allocated
T1,2025-01-05,Rent,Landlord,800,Debit Card,800
T2,2025-01-10,Food,Shop,20,Credit Card,100
T3,2025-01-20,Food,Shop,30,Cash,100
T4,2025-02-05,Rent,Landlord,800,Debit Card,800
T5,2025-02-15,Food,Shop,60,Credit Card,100
T6,2025-03-05,Rent,Landlord,800,Debit Card,800
T7,2025-03-07,Food,Shop,10,Cash,100
T8,2025-03-07,Food,Shop,10,Credit Card,100
T9,2026-01-05,Rent,Landlord,800,Debit Card,800
"""
# Month totals: Jan-25 850, Feb-25 860, Mar-25 820, Jan-26 800 (total 3,330)


@pytest.fixture(scope="module")
def con(tmp_path_factory):
    p = tmp_path_factory.mktemp("d") / "fixture.csv"
    p.write_text(FIXTURE, encoding="utf-8")
    return dx.connect(p)


JAN25 = dx.Filter(2025, 1)


def test_total_and_average(con):
    assert dx.total_spending(con) == 3330
    assert dx.avg_transaction(con) == pytest.approx(3330 / 9)
    assert dx.total_spending(con, dx.Filter(payment_methods=("Credit Card",))) == 90


def test_burn_rate_monthno_ignores_year(con):
    # DAX counts DISTINCT MonthNo: {1, 2, 3} -> 3, so Jan-25 and Jan-26 merge.
    assert dx.monthly_burn_rate(con) == pytest.approx(3330 / 3)
    assert dx.monthly_burn_rate_corrected(con) == pytest.approx(3330 / 4)


def test_budget_allocated_dedupes_per_category_month(con):
    # Food has 2 Jan-25 rows but its 100 budget counts once.
    assert dx.budget_allocated(con, JAN25) == 900
    # Whole period: (Rent, Food) x MonthNo {1,2,3}; Jan-26 rent merges into MonthNo 1.
    assert dx.budget_allocated(con) == 3 * 800 + 3 * 100


def test_variance(con):
    assert dx.budget_variance(con, JAN25) == -50
    assert dx.budget_variance_pct(con, JAN25) == pytest.approx(-50 / 900)


def test_mom_change(con):
    assert dx.mom_change(con, dx.Filter(2025, 2)) == pytest.approx((860 - 850) / 850)
    assert dx.mom_change(con, JAN25) == 0  # previous month empty -> DIVIDE alternate result
    with pytest.raises(ValueError):
        dx.mom_change(con, dx.Filter())


def test_cumulative_ignores_date_filter_but_keeps_others(con):
    assert dx.cumulative_spending(con, date(2025, 2, 28)) == 1710
    assert dx.cumulative_spending(con, date(2025, 2, 28), dx.Filter(categories=("Food",))) == 110


def test_category_share(con):
    assert dx.category_share(con, "Food") == pytest.approx(130 / 3330)
    assert dx.category_share(con, "Food", JAN25) == pytest.approx(50 / 850)


def test_forecast_as_written_uses_max_not_last(con):
    # max 860 + (860 - 800) / (4 - 1) = 880, even though spending is falling.
    assert dx.spending_forecast(con) == pytest.approx(880)


def test_forecast_corrected_is_least_squares(con):
    # y = [850, 860, 820, 800] at x = 1..4: slope -19, intercept at xbar 832.5 -> x=5: 785
    assert dx.spending_forecast_corrected(con) == pytest.approx(785)


def test_days_until_budget_exceeded(con):
    # 850 spent over 3 distinct days -> 283.33/day; 50 left -> 0.176 days
    assert dx.days_until_budget_exceeded(con, JAN25) == pytest.approx(50 / (850 / 3))
    assert dx.days_until_budget_exceeded(con, dx.Filter(2025, 2)) == pytest.approx(40 / (860 / 2))
    over = dx.Filter(2026, 1, ("Rent",))
    assert dx.days_until_budget_exceeded(con, over) == 0  # exactly at budget -> 0


# ---- properties on the real synthetic dataset --------------------------------

@pytest.fixture(scope="module")
def real():
    return dx.connect()


def test_real_monthly_budget_is_sum_of_category_budgets(real):
    df = pd.read_csv(dx.DATA)
    expected = df.groupby("category")["budget_allocated"].max().sum()
    for m in range(7, 13):
        assert dx.budget_allocated(real, dx.Filter(2025, m)) == expected


def test_real_once_a_month_bills_occur_once(real):
    df = pd.read_csv(dx.DATA, parse_dates=["date"])
    for cat in ("Rent", "Utilities"):
        counts = df[df.category == cat].groupby(df.date.dt.month).size()
        assert (counts == 1).all(), f"{cat} charged more than once in a month"


def test_real_cumulative_and_shares(real):
    assert dx.cumulative_spending(real, date(2025, 12, 31)) == pytest.approx(dx.total_spending(real))
    cats = [r[0] for r in real.execute("SELECT DISTINCT category FROM student_spending").fetchall()]
    assert sum(dx.category_share(real, c) for c in cats) == pytest.approx(1.0)


def test_real_mom_matches_pandas(real):
    df = pd.read_csv(dx.DATA, parse_dates=["date"])
    m = df.groupby(df.date.dt.month)["amount"].sum()
    for month in range(8, 13):
        assert dx.mom_change(real, dx.Filter(2025, month)) == pytest.approx(m[month] / m[month - 1] - 1)


def test_committed_measure_values_match(real):
    committed = json.loads((ROOT / "docs" / "measure_values.json").read_text(encoding="utf-8"))
    w = committed["whole_period"]
    assert w["total_spending"] == round(dx.total_spending(real), 2)
    assert w["spending_forecast_as_written"] == round(dx.spending_forecast(real), 2)
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert f"${w['total_spending']:,.2f}" in readme
    assert f"{w['budget_variance_pct']}%" in readme
