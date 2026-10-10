# Rebuilding the dashboard in Power BI Desktop

The original `.pbix` is lost. This is the procedure to rebuild it from the files in this repo (about an hour).
The expected values for every measure are in [`MEASURE_VALUES.md`](MEASURE_VALUES.md), so you can check the
rebuild against numbers computed independently in Python/DuckDB.

## 1. Load the data

1. `python generate_data.py` (creates `data/student_spending.csv`; deterministic, seed 42).
2. Power BI Desktop → **Get data → Text/CSV** → `data/student_spending.csv` → **Transform Data**.
3. In Power Query set the types: `date` = Date, `amount` and `budget_allocated` = Fixed decimal number, the
   rest = Text. Close & Apply. Name the table `student_spending`.

## 2. Date table

**Modeling → New table**:

```dax
Date =
    ADDCOLUMNS(
        CALENDARAUTO(),
        "Year", YEAR([Date]),
        "MonthNumber", MONTH([Date]),
        "Month", FORMAT([Date], "MMM"),
        "YearMonth", YEAR([Date]) * 100 + MONTH([Date]),
        "Weekday", FORMAT([Date], "dddd")
    )
```

Then **Mark as date table** (column `Date`), and create a relationship `student_spending[date]` → `'Date'[Date]`
(many-to-one, single direction). Sort `Month` by `MonthNumber`.

Measures #2 and #3 as originally written use the auto date hierarchy (`[date].[MonthNo]`). That requires
**File → Options → Current file → Data load → Auto date/time** to be on. Otherwise use the `'Date'[YearMonth]`
versions described in the review notes of [`../dax_measures.md`](../dax_measures.md).

## 3. Measures

Create a display folder per group and paste the 11 measures from [`../dax_measures.md`](../dax_measures.md).
Formats: currency `$#,##0.00` for money, `0.0%` for Budget Variance %, MoM Spending Change and Category Share %.

## 4. Pages and visuals

| Page | Visuals (measure numbers) |
|---|---|
| Overview | KPI cards: Total Spending (1), Monthly Burn Rate (2), Budget Variance % (5), Days Until Budget Exceeded (11); clustered column chart Month × Total Spending (1) and Budget Allocated (3); line for Cumulative Spending (7) |
| Categories | Donut: category × Category Share % (8); bar: category × Budget Variance (4), conditional formatting red above 0 |
| Patterns | Matrix: Weekday × category, values Total Spending (1), background color scale; table of top vendors by Total Spending |
| Trend | Line: Month × Total Spending with MoM Spending Change (6) in the tooltip; card: Spending Forecast (10) or the corrected trend version |

Add slicers for `payment_method` and `category` on every page (sync slicers).

## 5. Check the rebuild

With no slicers, the cards should read Total Spending $12,389.17, Budget Allocated $10,410.00, and
Budget Variance % 19.0%. Selecting October 2025 should give the October row of `MEASURE_VALUES.md`. If a value
differs, compare the measure's DAX with its function in [`../dax_repro.py`](../dax_repro.py).
