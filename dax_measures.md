# DAX Measures — Student Budget Tracker Dashboard

> The Power BI `.pbix` that used these measures is lost. Every measure below is reproduced in DuckDB SQL in
> [`dax_repro.py`](dax_repro.py) (tested in `tests/test_measures.py`), and their values on the synthetic data
> are in [`docs/MEASURE_VALUES.md`](docs/MEASURE_VALUES.md). The review notes at the end list three measures
> that do not compute what their description says.

All measures are designed for a PowerBI data model with a single fact table `student_spending` and a date table generated via `CALENDARAUTO()`.

---

## 1. Total Spending

Aggregates all transaction amounts for the current filter context.

```dax
Total Spending =
    SUM(student_spending[amount])
```

---

## 2. Monthly Burn Rate

Calculates average monthly expenditure across all months in the filtered period. Used in the KPI card and burn rate trend chart.

```dax
Monthly Burn Rate =
    DIVIDE(
        [Total Spending],
        DISTINCTCOUNT(student_spending[date].[MonthNo]),
        0
    )
```

---

## 3. Budget Allocated (Total)

Sums the budget column, de-duplicated per category per month to avoid inflating from multiple transactions.

```dax
Budget Allocated =
    SUMX(
        SUMMARIZE(
            student_spending,
            student_spending[category],
            student_spending[date].[MonthNo],
            "MonthBudget", MAX(student_spending[budget_allocated])
        ),
        [MonthBudget]
    )
```

---

## 4. Budget Variance

Shows how much the student is over or under budget. Negative values indicate under-budget (good), positive values indicate overspending.

```dax
Budget Variance =
    [Total Spending] - [Budget Allocated]
```

---

## 5. Budget Variance %

Percentage deviation from budget. Displayed as a conditional-formatted KPI.

```dax
Budget Variance % =
    DIVIDE(
        [Budget Variance],
        [Budget Allocated],
        0
    )
```

---

## 6. Month-over-Month Change

Compares current month spending to the previous month. Powers the MoM trend indicator arrow on the dashboard.

```dax
MoM Spending Change =
    VAR CurrentMonth = [Total Spending]
    VAR PreviousMonth =
        CALCULATE(
            [Total Spending],
            DATEADD('Date'[Date], -1, MONTH)
        )
    RETURN
        DIVIDE(
            CurrentMonth - PreviousMonth,
            PreviousMonth,
            0
        )
```

---

## 7. Running Total (Cumulative Spend)

Running sum of spending within the selected period. Used in the area chart overlay on the monthly trend visual.

```dax
Cumulative Spending =
    CALCULATE(
        [Total Spending],
        FILTER(
            ALL('Date'[Date]),
            'Date'[Date] <= MAX('Date'[Date])
        )
    )
```

---

## 8. Category Share %

Percentage each category contributes to total spending. Drives the donut chart labels.

```dax
Category Share % =
    DIVIDE(
        [Total Spending],
        CALCULATE(
            [Total Spending],
            ALL(student_spending[category])
        ),
        0
    )
```

---

## 9. Average Transaction Size

Mean transaction value, filterable by category, vendor, or payment method.

```dax
Avg Transaction =
    AVERAGE(student_spending[amount])
```

---

## 10. Spending Forecast (Linear)

Two-month forward forecast using a simple linear extrapolation of monthly totals. Used in the burn rate chart's forecast region.

```dax
Spending Forecast =
    VAR MonthlyData =
        SUMMARIZE(
            student_spending,
            student_spending[date].[Year],
            student_spending[date].[MonthNo],
            "MonthTotal", [Total Spending]
        )
    VAR AvgSpend = AVERAGEX(MonthlyData, [MonthTotal])
    VAR MonthCount = COUNTROWS(MonthlyData)
    VAR LastMonth = MAXX(MonthlyData, [MonthTotal])
    VAR Slope =
        DIVIDE(LastMonth - MINX(MonthlyData, [MonthTotal]), MonthCount - 1, 0)
    RETURN
        LastMonth + Slope
```

---

## 11. Days Until Budget Exceeded

Estimates how many days into the current month the student can spend at their current daily rate before exceeding the monthly budget. Displayed as a gauge visual.

```dax
Days Until Budget Exceeded =
    VAR DailyRate =
        DIVIDE(
            [Total Spending],
            DISTINCTCOUNT(student_spending[date]),
            0
        )
    VAR RemainingBudget = [Budget Allocated] - [Total Spending]
    RETURN
        IF(
            RemainingBudget > 0,
            DIVIDE(RemainingBudget, DailyRate, 0),
            0
        )
```

---

## Usage Notes

- **Date Table:** Create a date table with `'Date' = CALENDARAUTO()` and mark it as the date table in the model.
- **Relationships:** Link `student_spending[date]` to `'Date'[Date]` (many-to-one).
- **Formatting:** Apply currency format (`$#,##0.00`) to all monetary measures and percentage format (`0.0%`) to variance and share measures.
- **Conditional Formatting:** Apply red/green color rules to `Budget Variance` and `MoM Spending Change` for at-a-glance status.

---

## Review notes (October 2026, found while reproducing the measures)

1. **#10 Spending Forecast is not a linear forecast.** `LastMonth = MAXX(MonthlyData, [MonthTotal])` is the
   *largest* month, not the most recent, and `Slope = (max - min) / (n - 1)` is never negative, so the measure
   can only project spending upward. On the synthetic data it returns $2,298.23, while a least-squares trend
   over the six months gives $2,083.43 (`spending_forecast` vs `spending_forecast_corrected` in `dax_repro.py`).
   A corrected version (**untested in Power BI**; the Python equivalent is tested) using the Date table from
   [`docs/POWERBI_REBUILD.md`](docs/POWERBI_REBUILD.md):

   ```dax
   Spending Forecast (Trend) =
       VAR Months =
           ADDCOLUMNS(
               SUMMARIZE('Date', 'Date'[YearMonth]),
               "Spend", [Total Spending]
           )
       VAR Spent = FILTER(Months, [Spend] > 0)
       VAR Indexed = ADDCOLUMNS(Spent, "X", RANKX(Spent, 'Date'[YearMonth], , ASC))
       VAR Fit = LINESTX(Indexed, [Spend], [X])
       VAR Slope = SELECTCOLUMNS(Fit, "s", [Slope1])
       VAR Intercept = SELECTCOLUMNS(Fit, "i", [Intercept])
       RETURN Intercept + Slope * (COUNTROWS(Indexed) + 1)
   ```

2. **#2 and #3 use `student_spending[date].[MonthNo]`**, the month number without the year. On data spanning
   more than 12 months, January of two different years would count as one month (burn rate too high) and as
   one budget period (budget too low). The fixture in `tests/test_measures.py` demonstrates both. Fix: group by
   `'Date'[YearMonth]` instead of `[MonthNo]`. (The six months of synthetic data are in one year, so the
   published values are unaffected.)

3. **#11 Days Until Budget Exceeded** divides by `DISTINCTCOUNT(student_spending[date])`, the days *with*
   transactions, not elapsed calendar days, so the daily rate is overstated when some days have no spending.
   With the synthetic data every month is over budget, so the measure is 0 in every month.
