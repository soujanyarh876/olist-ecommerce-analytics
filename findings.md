# Key findings (SQL analysis)
1. Retention: only 3.00% of 93,358 customers ever ordered twice; every monthly cohort has <1% month-1 return rate.
2. Late delivery vs reviews: on-time orders average 4.22 stars (10% bad reviews); 8+ days late average 1.70 (79% bad reviews).
3. Late-delivery spikes: Nov 2017 (Black Friday, 12.4%), Feb 2018 (14.1%), Mar 2018 (19.0%) - review score fell to 3.75 in Mar 2018.
4. Top revenue categories: health_beauty (9.3%), watches_gifts (8.8%), bed_bath_table (7.7%, most orders but lower 3.92 rating).
5. Highest late rate by state: AL (northeast, far from seller hub in SP).
6. Data consistency: payments reconcile with items+freight for 99.75% of delivered orders.

Completeness means a required value is missing. For example, 8 delivered orders had no delivery date. Validity means a value is impossible by itself. For example, 9 payments were zero or negative. Consistency means two values contradict each other. For example, 6 orders were marked canceled but still had a delivery date, and 246 orders were paid a different amount than items plus freight.

Day 4 - Rule catalogue (16 rules, view dq_rule_results)
- 5 dimensions: completeness, uniqueness, validity, consistency, integrity
- All critical checks pass (no join duplicates, no invalid prices/scores, no orphan products)
- Largest failures: 775 orders without items (likely canceled/unavailable), 814 shared review_ids,
  646 delivered orders without review, 304 deliveries > 60 days. All failures < 2% of rows.

7. DQ monitor (rolling median/MAD, 28-day window, |z|>4): caught 96.7% of large and 83.3% of small
   injected anomalies (~3% false alerts). Simple method beat Isolation Forest (63.3%).
   Weak spot: small volume drops (17%) - hidden inside normal weekday swings.
   Also flagged real events: Black Friday 2017 and incomplete final days of Aug 2018.

Each day is compared only with the previous 28 days, for two reasons. A real monitor can't see the future, and the business grew about 5×, so the definition of normal changes over time. A rolling window adapts to that growth.

Built a daily data-quality monitor (rolling median/MAD + Isolation Forest) and evaluated it by injecting 30 known anomalies: 96.7% detection for large failures, 83.3% for subtle ones, with ~3% false-alert rate; it also flagged real events (Black Friday spike, incomplete final weeks of data).

8. Forecasting (weekly, rolling-origin backtest, 30 origins x 4 weeks ahead):
   ETS (damped trend) chosen - 16.5% MAPE on revenue (best), 18.2% on orders,
   80% intervals covered actuals 75-85% of the time (well calibrated).
   SARIMAX with Black Friday regressor did not beat naive -> rejected.
   Seasonal naive failed (57%) because the business grew ~5x in a year.
   Excluded the incomplete final week (flagged by DQ monitor) - it would have pulled the forecast down ~35%.
Forecast weekly orders and revenue using exponential smoothing, benchmarked against 4 baselines in a 30-origin rolling backtest (16.5% MAPE, 80% prediction intervals with 75–85% empirical coverage).

A calculated column is computed once per row at refresh and stored in the model. A measure is computed at query time and responds to the filters on the report. For aggregations like totals and rates I use measures, because they're dynamic and don't take up memory.

order_items has many rows per order. If I merged it directly, orders with several items would be duplicated, inflating order counts and averages. So I aggregated items to one row per order with Group By first, then merged. It's the same 'aggregate before join' rule I used in SQL.
