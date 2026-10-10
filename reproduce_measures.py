"""
reproduce_measures.py: evaluate all 11 DAX measures (via dax_repro.py) on the
synthetic data, per month and for the whole period, the way the Power BI
visuals would show them.

Writes docs/measure_values.json, docs/MEASURE_VALUES.md and two charts:
  screenshots/10_measures_budget_vs_actual.png
  screenshots/11_forecast_as_written_vs_corrected.png
"""
import calendar
import json
from datetime import date
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

import dax_repro as dx  # noqa: E402

ROOT = Path(__file__).resolve().parent
MONTHS = [(2025, m) for m in range(7, 13)]
NAMES = {7: "Jul", 8: "Aug", 9: "Sep", 10: "Oct", 11: "Nov", 12: "Dec"}


def month_end(y: int, m: int) -> date:
    return date(y, m, calendar.monthrange(y, m)[1])


def main() -> None:
    con = dx.connect()
    whole = dx.Filter()
    rows = []
    for y, m in MONTHS:
        f = dx.Filter(y, m)
        rows.append({
            "month": f"{y}-{m:02d}",
            "total_spending": round(dx.total_spending(con, f), 2),
            "budget_allocated": round(dx.budget_allocated(con, f), 2),
            "budget_variance": round(dx.budget_variance(con, f), 2),
            "budget_variance_pct": round(dx.budget_variance_pct(con, f) * 100, 1),
            "mom_change_pct": round(dx.mom_change(con, f) * 100, 1),
            "cumulative_spending": round(dx.cumulative_spending(con, month_end(y, m)), 2),
            "avg_transaction": round(dx.avg_transaction(con, f), 2),
            "days_until_budget_exceeded": round(dx.days_until_budget_exceeded(con, f), 1),
        })
    cats = [r[0] for r in con.execute("SELECT DISTINCT category FROM student_spending ORDER BY 1").fetchall()]
    out = {
        "period": "2025-07-01 to 2025-12-31 (synthetic)",
        "whole_period": {
            "total_spending": round(dx.total_spending(con, whole), 2),
            "monthly_burn_rate": round(dx.monthly_burn_rate(con, whole), 2),
            "monthly_burn_rate_corrected": round(dx.monthly_burn_rate_corrected(con, whole), 2),
            "budget_allocated": round(dx.budget_allocated(con, whole), 2),
            "budget_variance": round(dx.budget_variance(con, whole), 2),
            "budget_variance_pct": round(dx.budget_variance_pct(con, whole) * 100, 1),
            "avg_transaction": round(dx.avg_transaction(con, whole), 2),
            "spending_forecast_as_written": round(dx.spending_forecast(con, whole), 2),
            "spending_forecast_corrected": round(dx.spending_forecast_corrected(con, whole), 2),
            "transactions": int(con.execute("SELECT COUNT(*) FROM student_spending").fetchone()[0]),
        },
        "category_share_pct": {c: round(dx.category_share(con, c) * 100, 1) for c in cats},
        "by_month": rows,
    }
    (ROOT / "docs").mkdir(exist_ok=True)
    (ROOT / "docs" / "measure_values.json").write_text(json.dumps(out, indent=2), encoding="utf-8")

    w = out["whole_period"]
    md = ["# DAX measure values (computed by `reproduce_measures.py`)", "",
          "> Synthetic data (`generate_data.py`, seed 42), 2025-07 to 2025-12. Regenerate with",
          "> `python reproduce_measures.py`; do not edit by hand.", "",
          "## Whole period", "", "| Measure | Value |", "|---|---|"]
    md += [f"| {k} | {v:,}{'%' if k.endswith('pct') else ''} |" for k, v in w.items()]
    md += ["", "## By month (one Power BI month slicer selection per row)", "",
           "| Month | Total | Budget | Variance | Var % | MoM % | Cumulative | Avg txn | Days until exceeded |",
           "|---|---|---|---|---|---|---|---|---|"]
    md += [f"| {r['month']} | {r['total_spending']:,.2f} | {r['budget_allocated']:,.2f} | {r['budget_variance']:,.2f} | "
           f"{r['budget_variance_pct']} | {r['mom_change_pct']} | {r['cumulative_spending']:,.2f} | "
           f"{r['avg_transaction']:,.2f} | {r['days_until_budget_exceeded']} |" for r in rows]
    md += ["", "## Category share of total spending", "", "| Category | Share |", "|---|---|"]
    md += [f"| {c} | {v}% |" for c, v in sorted(out["category_share_pct"].items(), key=lambda kv: -kv[1])]
    (ROOT / "docs" / "MEASURE_VALUES.md").write_text("\n".join(md) + "\n", encoding="utf-8")

    # Chart 1: Total Spending vs Budget Allocated by month (measures 1, 3, 4).
    labels = [NAMES[m] for _, m in MONTHS]
    fig, ax = plt.subplots(figsize=(9, 5))
    x = range(len(rows))
    ax.bar([i - 0.2 for i in x], [r["total_spending"] for r in rows], 0.4, label="Total Spending (measure 1)", color="#2c7fb8")
    ax.bar([i + 0.2 for i in x], [r["budget_allocated"] for r in rows], 0.4, label="Budget Allocated (measure 3)", color="#bdbdbd")
    for i, r in enumerate(rows):
        ax.text(i - 0.2, r["total_spending"] + 40, f"{r['budget_variance_pct']:+.0f}%", ha="center", fontsize=9)
    ax.set_xticks(list(x), labels)
    ax.set_ylabel("USD")
    ax.set_title("DAX measures reproduced in DuckDB: spending vs budget (label = Budget Variance %)", fontsize=11)
    ax.legend()
    plt.tight_layout()
    fig.savefig(ROOT / "screenshots" / "10_measures_budget_vs_actual.png", dpi=150)
    plt.close(fig)

    # Chart 2: measure 10 as written vs corrected.
    fig, ax = plt.subplots(figsize=(9, 5))
    ax.plot(labels, [r["total_spending"] for r in rows], marker="o", label="Monthly Total Spending")
    ax.scatter(["Jan (fcst)"], [w["spending_forecast_as_written"]], color="#d95f02", zorder=3,
               label=f"Forecast as written in DAX: ${w['spending_forecast_as_written']:,.0f}")
    ax.scatter(["Jan (fcst)"], [w["spending_forecast_corrected"]], color="#1b9e77", marker="s", zorder=3,
               label=f"Least-squares trend: ${w['spending_forecast_corrected']:,.0f}")
    ax.set_ylabel("USD")
    ax.set_title("Measure 10: the DAX 'linear forecast' uses the MAX month, not the last month", fontsize=11)
    ax.legend()
    plt.tight_layout()
    fig.savefig(ROOT / "screenshots" / "11_forecast_as_written_vs_corrected.png", dpi=150)
    plt.close(fig)
    print(json.dumps(w, indent=2))


if __name__ == "__main__":
    main()
