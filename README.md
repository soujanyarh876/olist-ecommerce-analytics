# Olist E-commerce: KPI Analytics, Data-Quality Monitoring & Forecasting

An end-to-end analytics project on ~100k real orders from Olist, a Brazilian e-commerce marketplace (Sep 2016 – Oct 2018).
It covers the full analyst workflow: **cleaning and modelling data in PostgreSQL, finding business insights in SQL,
monitoring data quality and forecasting in Python, and reporting in Power BI and Excel.**

**Tools:** PostgreSQL · SQL · Python (pandas, scikit-learn, statsmodels, matplotlib) · Power BI (DAX) · Excel 2019 (Power Query, Power Pivot, Data Tables, Scenario Manager)

![Overview dashboard](images/overview.png)

---

## Headline findings

1. **Almost nobody comes back.** Only **3.0%** of 93,358 customers ever placed a second order, and no monthly cohort reached a 1% return rate one month later. Growth is driven almost entirely by new customers.
2. **Late deliveries wreck reviews.** On-time orders average **4.22★** (10% are 1–2★ reviews). Orders that arrive 8+ days late average **1.70★** (79% are 1–2★).
3. **A late first order means fewer return visits.** Customers whose first order was late came back **2.49%** of the time vs **3.04%** for on-time customers (18% lower), and rated that first order 2.27★ vs 4.29★.
4. **Delivery breaks down under peak load.** The late rate jumped to 12.4% in Nov 2017 (Black Friday), 14.1% in Feb 2018 and 19.0% in Mar 2018, when the average review fell to 3.75★.
5. **Retention, not logistics, is the revenue lever.** In the what-if model, cutting late deliveries from 6.8% to 4% removes ~97 bad reviews a month but adds only ~R$1.7k a year. Raising the repeat rate by 1 percentage point adds **~R$107k a year**.
6. **Top revenue categories:** health_beauty (9.3%), watches_gifts (8.8%) and bed_bath_table (7.7%, the most orders but a lower 3.92★ rating). **AL** (north-east Brazil, far from the São Paulo seller hub) has the highest late-delivery rate.

---

## What's in the project

### 1. Data cleaning & modelling (Python + PostgreSQL)
- `python/02_clean_and_load.py` cleans 9 raw CSVs and loads them into PostgreSQL with primary keys. Every cleaning decision is logged to `data_quality_log.csv`. For example:
  - removed impossible delivered-before-purchase dates
  - dropped duplicate (review_id, order_id) pairs
  - translated product categories to English
  - collapsed 1M geolocation rows to one per zip code
- `sql/02_analytics_views.sql` builds a **star schema** of 9 views:
  - fact tables: `fact_orders`, `fact_order_items`
  - dimension tables: `dim_customer`, `dim_date`
  - KPI tables: `kpi_monthly`, `kpi_weekly`
- One-to-many tables (items, payments, reviews) are **aggregated to one row per order before joining**, so revenue is never double counted. Checked: 99,441 orders in = 99,441 rows out.

### 2. Business insights (SQL)
`sql/03_business_insights.sql` contains:
- top categories, with a window function for revenue share
- state-level delivery performance
- late delivery vs review score
- monthly **cohort retention** (CTEs, month-offset logic, cohorts cut off at Feb 2018 so each has 6 months of follow-up)
- **RFM segmentation** with `NTILE`. Frequency is used as a 1 vs 2+ flag, because 97% of customers have a single order and NTILE would split identical customers at random.

### 3. Data-quality rule catalogue (SQL)
`sql/04_data_quality_rules.sql` defines **16 automated rules across 5 dimensions** (completeness, uniqueness, validity, consistency, integrity) in one view, `dq_rule_results`.
- All critical rules pass: no duplicates after joins, no invalid prices or scores, no orphan products.
- Every failing rule affects **under 2%** of rows. Examples: 775 orders without items, 246 payment mismatches, 304 deliveries over 60 days.

### 4. Data-quality monitoring with anomaly detection (Python)
`python/03_dq_monitor.py` replays the data **day by day, as if it were arriving live**, and tracks 5 health metrics:
- order volume
- duplicate rate
- missing delivery dates
- payment mismatches
- average item value

Each day is scored only against the **previous 28 days** (rolling median + MAD robust z-score), and separately by an **Isolation Forest**.

**Evaluation by injection:** 30 known problems were planted in 2018 (duplicates, missing dates, payment errors, volume drops, price-unit errors), at two sizes:

| Method | Large problems caught | Small problems caught | False alerts (of 210 normal days) |
|---|---|---|---|
| Robust z (median/MAD) | **96.7%** | **83.3%** | 7 / 6 |
| Isolation Forest | 63.3% | 63.3% | 5 / 4 |

- The simple robust method beat the ML model. Isolation Forest missed every duplicate problem, because duplicates never occurred in its training year.
- Small volume drops are the hardest case (17% caught), since they hide inside normal weekday swings.
- On the real data, the monitor independently flagged **Black Friday 2017** and the **incomplete final days of the dataset**.

### 5. Forecasting with an honest backtest (Python)
`python/04_forecast.py` forecasts weekly orders and revenue with 5 methods:
- naive
- seasonal naive
- 4-week moving average
- ETS (damped trend)
- SARIMAX with a Black Friday dummy

They are compared with a **rolling-origin backtest**: 30 forecast origins × 4 weeks ahead, trained only on the past each time.

| Model | MAPE orders | MAPE revenue | 80%-interval coverage |
|---|---|---|---|
| **ETS (damped)** ✅ chosen | 18.2% | **16.5%** | 85% / 75% (well calibrated) |
| 4-week moving average | **17.1%** | 16.6% | no interval |
| Naive | 19.3% | 19.0% | no interval |
| SARIMAX + Black Friday | 19.8% | 18.7% | 68% / 71% (overconfident) → rejected |
| Seasonal naive | 57.2% | 58.2% | fails: the business grew ~5× in a year |

The incomplete final week was **excluded after the DQ monitor flagged it**. Leaving it in would have pulled the forecast down by ~35%.

### 6. Power BI dashboard (`powerbi/`)
- **Overview page:**
  - 6 KPI cards
  - monthly revenue
  - orders vs late-rate combo chart
  - top 10 categories
  - late rate by state
  - review score by delivery bucket
  - year slicer
- **Forecast & Data Quality page:**
  - forecast with backtest line and 80% band
  - accuracy table
  - rule catalogue with traffic-light formatting
  - daily monitor with alert markers
  - detection-rate cards
- **Model:** star schema with single-direction relationships, a marked date table, and DAX measures. These include `CALCULATE`, `DIVIDE`, `SAMEPERIODLASTYEAR`, and a period-aware repeat-customer measure using `VAR` / `ADDCOLUMNS` / context transition.

![Forecast & data quality page](images/forecast_dq.png)

### 7. Excel what-if model (`excel/olist_scenario_model.xlsx`)
- **Power Query:** loads the cleaned CSVs, aggregates items and reviews per order, then merges them. It's fully refreshable.
- **Power Pivot:** a data model with DAX measures and a monthly KPI pivot table plus combo chart.
- **Scenario model:**
  - `CUBEVALUE` pulls live figures from the data model
  - a **two-way Data Table** compares late rate against retention uplift
  - **Scenario Manager** compares three plans: Base, Logistics fix, Logistics + retention

---

## KPI definitions

| KPI | Definition |
|---|---|
| Revenue | Sum of item `price` for **delivered** orders. Excludes freight. Currency is R$ (BRL). |
| Orders | Count of delivered orders |
| Average order value | Revenue ÷ Orders |
| Late rate | Delivered on a later calendar day than the estimated delivery date ÷ delivered orders |
| Average review | Mean review score of delivered orders (latest review per order) |
| Customer | `customer_unique_id`, the real person. `customer_id` is one per order. |
| Repeat customer | A customer with 2+ delivered orders |
| Analysis window | Jan 2017 – Aug 2018. Late 2016 is too sparse, and Sep–Oct 2018 is incomplete. |

**Reconciliation:** the three tools agree. Nov 2017 shows **7,289 orders and R$987,765.37** in SQL, Power BI and Excel.
While reconciling, a 0.07★ gap in average review turned out to come from canceled orders being included in one tool. Both tools were aligned to the delivered-only definition above.

---

## Limitations & assumptions

- **Correlation, not causation.** Late delivery is *associated* with lower reviews and repeat rates. Customers with late first orders (many in Feb–Mar 2018) also had less time left in the data to return.
- **What-if model assumptions:**
  - each returning customer places exactly 1 extra order
  - repeat and review rates stay fixed within each group
- **Right-censoring.** Recent cohorts and months have less follow-up time. Cohorts were cut at Feb 2018, and the forecast data ends at the last complete week (13 Aug 2018).
- **Forecasting** uses only ~1.6 years of weekly data, which is not enough to learn yearly seasonality (Holt-Winters seasonal needs 2+ full years). Weekly errors of ~17% reflect real volatility such as holiday dips and the May 2018 disruption.
- **Anomaly-detection evaluation** uses synthetic, injected problems. Real-world detection rates depend on what failures actually look like.

---

## Project structure

```
olist-analytics/
├── 01_explore_data.py            # first look: rows, types, missing values, key checks
├── python/
│   ├── config.py                 # database settings (password NOT committed)
│   ├── 02_clean_and_load.py      # clean CSVs -> PostgreSQL + DQ log
│   ├── 03_dq_monitor.py          # daily DQ monitor + anomaly-injection evaluation
│   ├── 04_forecast.py            # weekly forecasting + rolling backtest
│   └── 05_prepare_powerbi.py     # reshape forecast output for Power BI
├── sql/
│   ├── 01_monthly_revenue.sql
│   ├── 02_analytics_views.sql    # star schema + KPI views
│   ├── 03_business_insights.sql  # categories, states, reviews, cohorts, RFM
│   └── 04_data_quality_rules.sql # 16-rule DQ catalogue
├── powerbi/olist_dashboard.pbix
├── excel/olist_scenario_model.xlsx
├── outputs/                      # charts and CSV results from the Python scripts
├── images/                       # dashboard screenshots for this README
├── findings.md
└── data_quality_notes.txt
```

## How to reproduce

1. Download the [Olist dataset from Kaggle](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce) into `data/raw/`. The data is not included in this repo.
2. Create a PostgreSQL database called `olist`, and put your password in `python/config.py`.
3. Install the libraries:
   ```
   pip install pandas sqlalchemy psycopg2-binary scikit-learn statsmodels matplotlib
   ```
4. Run, from the project folder:
   ```
   python python\02_clean_and_load.py
   ```
   Then run `sql/02_analytics_views.sql` and `sql/04_data_quality_rules.sql` in pgAdmin.
5. Run:
   ```
   python python\03_dq_monitor.py
   python python\04_forecast.py
   python python\05_prepare_powerbi.py
   ```
6. Open the `.pbix` and `.xlsx` files and refresh them.

---
*Dataset: Olist Brazilian E-Commerce Public Dataset (Kaggle, CC BY-NC-SA 4.0).*
