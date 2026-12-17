/* =========================================================================
   03_business_insights.sql
   Olist analytics project - Day 3 part 2: business-insight queries

   HOW TO RUN: open this file in pgAdmin (olist database), highlight ONE
   query at a time (from its SELECT / WITH to its semicolon) and press F5.
   Running the whole file at once only shows the last result.

   All queries use DELIVERED orders only, so revenue matches kpi_monthly.
   ========================================================================= */


/* -------------------------------------------------------------------------
   QUERY 1 - Top 10 product categories by revenue
   Question: which categories make the money, and are their customers happy?
   ------------------------------------------------------------------------- */
SELECT
    COALESCE(category, 'unknown')                              AS category,
    COUNT(DISTINCT order_id)                                   AS orders,
    ROUND(SUM(price)::numeric, 2)                              AS revenue,
    ROUND((100.0 * SUM(price) / SUM(SUM(price)) OVER ())::numeric, 2)
                                                               AS revenue_share_pct,
    ROUND(AVG(review_score)::numeric, 2)                       AS avg_review
FROM fact_order_items
WHERE is_delivered
GROUP BY COALESCE(category, 'unknown')
ORDER BY revenue DESC
LIMIT 10;


/* -------------------------------------------------------------------------
   QUERY 2 - Revenue, delivery speed and late rate by customer state
   Question: where are our customers, and where is delivery a problem?
   ------------------------------------------------------------------------- */
SELECT
    customer_state,
    COUNT(*)                                                   AS orders,
    ROUND(SUM(items_value)::numeric, 2)                        AS revenue,
    ROUND(AVG(delivery_days)::numeric, 1)                      AS avg_delivery_days,
    ROUND(100.0 * AVG(is_late::int), 2)                        AS late_rate_pct,
    ROUND(AVG(review_score)::numeric, 2)                       AS avg_review
FROM fact_orders
WHERE is_delivered
GROUP BY customer_state
ORDER BY revenue DESC;


/* -------------------------------------------------------------------------
   QUERY 3 - Does late delivery cause bad reviews?
   Groups orders by how early/late they arrived vs the promised date.
   days_vs_estimate: negative = early, 0 = on the day, positive = late.
   ------------------------------------------------------------------------- */
SELECT
    CASE
        WHEN days_vs_estimate <= -10 THEN '1. 10+ days early'
        WHEN days_vs_estimate <= 0   THEN '2. on time (0-9 days early)'
        WHEN days_vs_estimate <= 7   THEN '3. 1-7 days late'
        ELSE                              '4. 8+ days late'
    END                                                        AS delivery_bucket,
    COUNT(*)                                                   AS orders,
    ROUND(AVG(review_score)::numeric, 2)                       AS avg_review,
    ROUND(100.0 * COUNT(*) FILTER (WHERE review_score <= 2) / COUNT(*), 2)
                                                               AS pct_bad_reviews
FROM fact_orders
WHERE is_delivered
  AND days_vs_estimate IS NOT NULL
  AND review_score IS NOT NULL
GROUP BY delivery_bucket
ORDER BY delivery_bucket;


/* -------------------------------------------------------------------------
   QUERY 4 - Cohort retention
   A "cohort" = all customers whose FIRST delivered order was in the same
   month. For each cohort: what % ordered again 1, 2, 3 and 6 months later?
   Cohorts stop at Feb 2018 so every cohort has 6 months of follow-up data.
   ------------------------------------------------------------------------- */
WITH first_orders AS (
    SELECT
        customer_unique_id,
        MIN(purchase_month)                                    AS cohort_month
    FROM fact_orders
    WHERE is_delivered
    GROUP BY customer_unique_id
),
activity AS (
    SELECT DISTINCT
        f.customer_unique_id,
        f.cohort_month,
        (EXTRACT(YEAR  FROM o.purchase_month) * 12 + EXTRACT(MONTH FROM o.purchase_month))
      - (EXTRACT(YEAR  FROM f.cohort_month)   * 12 + EXTRACT(MONTH FROM f.cohort_month))
                                                               AS month_number
    FROM fact_orders o
    JOIN first_orders f ON f.customer_unique_id = o.customer_unique_id
    WHERE o.is_delivered
)
SELECT
    cohort_month,
    COUNT(*) FILTER (WHERE month_number = 0)                   AS cohort_size,
    ROUND(100.0 * COUNT(*) FILTER (WHERE month_number = 1)
                / COUNT(*) FILTER (WHERE month_number = 0), 2) AS m1_pct,
    ROUND(100.0 * COUNT(*) FILTER (WHERE month_number = 2)
                / COUNT(*) FILTER (WHERE month_number = 0), 2) AS m2_pct,
    ROUND(100.0 * COUNT(*) FILTER (WHERE month_number = 3)
                / COUNT(*) FILTER (WHERE month_number = 0), 2) AS m3_pct,
    ROUND(100.0 * COUNT(*) FILTER (WHERE month_number = 6)
                / COUNT(*) FILTER (WHERE month_number = 0), 2) AS m6_pct
FROM activity
WHERE cohort_month BETWEEN DATE '2017-01-01' AND DATE '2018-02-01'
GROUP BY cohort_month
ORDER BY cohort_month;


/* -------------------------------------------------------------------------
   QUERY 5 - RFM customer segmentation
   R = Recency   (days since last order - smaller is better)
   F = Frequency (number of orders)
   M = Monetary  (total spent)
   NTILE(5) splits customers into 5 equal-sized groups (1 = worst, 5 = best).
   F is NOT scored with NTILE: ~97% of customers have exactly 1 order, so
   NTILE would split identical customers into different groups at random.
   We use F as a simple flag instead: 1 order vs 2+ orders.
   ------------------------------------------------------------------------- */
WITH ref AS (
    SELECT MAX(purchase_date) + 1                              AS ref_date
    FROM fact_orders
    WHERE is_delivered
),
base AS (
    SELECT
        fo.customer_unique_id,
        MIN(r.ref_date) - MAX(fo.purchase_date)                AS recency_days,
        COUNT(*)                                               AS frequency,
        SUM(fo.items_value)                                    AS monetary
    FROM fact_orders fo
    CROSS JOIN ref r
    WHERE fo.is_delivered
    GROUP BY fo.customer_unique_id
),
scored AS (
    SELECT
        *,
        NTILE(5) OVER (ORDER BY recency_days DESC)             AS r_score,
        NTILE(5) OVER (ORDER BY monetary ASC)                  AS m_score
    FROM base
),
segmented AS (
    SELECT
        *,
        CASE
            WHEN frequency >= 2 AND r_score >= 4 THEN '1. Loyal & active'
            WHEN frequency >= 2                  THEN '2. Loyal but lapsing'
            WHEN r_score >= 4 AND m_score >= 4   THEN '3. New big spenders'
            WHEN r_score >= 4                    THEN '4. New small spenders'
            WHEN m_score >= 4                    THEN '5. Lost big spenders'
            ELSE                                      '6. Lost small spenders'
        END                                                    AS segment
    FROM scored
)
SELECT
    segment,
    COUNT(*)                                                   AS customers,
    ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 2)         AS pct_customers,
    ROUND(AVG(recency_days)::numeric, 0)                       AS avg_recency_days,
    ROUND(AVG(monetary)::numeric, 2)                           AS avg_spend,
    ROUND(SUM(monetary)::numeric, 2)                           AS total_revenue,
    ROUND((100.0 * SUM(monetary) / SUM(SUM(monetary)) OVER ())::numeric, 2)
                                                               AS pct_revenue
FROM segmented
GROUP BY segment
ORDER BY segment;
