/* =====================================================================
   Day 3 - Analytics layer (views)
   Project : Olist e-commerce KPI forecasting & data-quality monitoring
   Run     : open in pgAdmin Query Tool (database: olist), press F5

   A VIEW is a saved query that behaves like a table. It stores no data;
   every time you SELECT from it, PostgreSQL runs the query underneath.
   We build small helper views first, then combine them into one clean
   "fact" table where every row is exactly ONE order.

   KPI definitions used everywhere in this project:
     revenue          = SUM of item price for DELIVERED orders (excludes freight)
     orders           = COUNT of DELIVERED orders
     avg_order_value  = revenue / orders
     late delivery    = delivered on a later calendar day than the estimate
   ===================================================================== */


/* ---------------------------------------------------------------------
   STEP 1 - Helper views: shrink every "many rows per order" table to
            ONE row per order ("add up first, join after")
   --------------------------------------------------------------------- */

-- 1a. Products inside each order -> one row per order
CREATE OR REPLACE VIEW v_order_item_totals AS
SELECT
    order_id,
    COUNT(*)                   AS num_items,
    COUNT(DISTINCT seller_id)  AS num_sellers,
    SUM(price)                 AS items_value,
    SUM(freight_value)         AS freight_value
FROM order_items
GROUP BY order_id;


-- 1b. Payments for each order -> one row per order
CREATE OR REPLACE VIEW v_order_payment_totals AS
SELECT
    order_id,
    COUNT(*)                   AS num_payments,
    SUM(payment_value)         AS total_paid,
    MAX(payment_installments)  AS max_installments,
    -- the payment type that paid the biggest share of the order
    (ARRAY_AGG(payment_type ORDER BY payment_value DESC))[1] AS main_payment_type
FROM payments
GROUP BY order_id;


-- 1c. Reviews: a few orders have more than one review -> keep the latest
CREATE OR REPLACE VIEW v_order_latest_review AS
SELECT DISTINCT ON (order_id)
    order_id,
    review_score,
    review_creation_date
FROM reviews
ORDER BY order_id, review_answer_timestamp DESC NULLS LAST;


/* ---------------------------------------------------------------------
   STEP 2 - fact_orders: THE main table. One row = one order.
            Every dashboard, KPI and forecast starts from here.
   --------------------------------------------------------------------- */
CREATE OR REPLACE VIEW fact_orders AS
SELECT
    -- who and what
    o.order_id,
    o.customer_id,
    c.customer_unique_id,
    c.customer_city,
    c.customer_state,
    o.order_status,
    (o.order_status = 'delivered')                          AS is_delivered,

    -- when (day / week / month versions make grouping easy later)
    o.order_purchase_timestamp,
    o.order_purchase_timestamp::date                        AS purchase_date,
    DATE_TRUNC('week',  o.order_purchase_timestamp)::date   AS purchase_week,
    DATE_TRUNC('month', o.order_purchase_timestamp)::date   AS purchase_month,

    -- delivery performance
    o.order_delivered_customer_date,
    o.order_estimated_delivery_date,
    o.delivery_days,
    o.is_late,
    (o.order_delivered_customer_date::date
       - o.order_estimated_delivery_date::date)             AS days_vs_estimate,

    -- money (COALESCE turns "no value" into 0)
    COALESCE(i.num_items, 0)                                AS num_items,
    i.num_sellers,
    COALESCE(i.items_value, 0)                              AS items_value,
    COALESCE(i.freight_value, 0)                            AS freight_value,
    COALESCE(i.items_value, 0) + COALESCE(i.freight_value, 0) AS order_value,
    p.total_paid,
    p.num_payments,
    p.main_payment_type,
    p.max_installments,

    -- customer experience
    r.review_score,

    -- is this the customer's 1st, 2nd, 3rd... order? (window function)
    ROW_NUMBER() OVER (
        PARTITION BY c.customer_unique_id
        ORDER BY o.order_purchase_timestamp
    )                                                       AS customer_order_number

FROM orders o
JOIN      customers               c ON c.customer_id = o.customer_id
LEFT JOIN v_order_item_totals     i ON i.order_id    = o.order_id
LEFT JOIN v_order_payment_totals  p ON p.order_id    = o.order_id
LEFT JOIN v_order_latest_review   r ON r.order_id    = o.order_id;


/* ---------------------------------------------------------------------
   STEP 3 - fact_order_items: one row = one product sold.
            Used for category and seller analysis.
   --------------------------------------------------------------------- */
CREATE OR REPLACE VIEW fact_order_items AS
SELECT
    oi.order_id,
    oi.order_item_id,
    oi.product_id,
    oi.seller_id,
    pr.product_category_name_english                       AS category,
    s.seller_state,
    s.seller_city,
    fo.customer_unique_id,
    fo.customer_state,
    fo.order_status,
    fo.is_delivered,
    fo.purchase_date,
    fo.purchase_month,
    fo.is_late,
    fo.review_score,
    oi.price,
    oi.freight_value
FROM order_items oi
JOIN      fact_orders fo ON fo.order_id  = oi.order_id
LEFT JOIN products    pr ON pr.product_id = oi.product_id
LEFT JOIN sellers     s  ON s.seller_id  = oi.seller_id;


/* ---------------------------------------------------------------------
   STEP 4 - dim_customer: one row = one REAL customer (customer_unique_id)
   --------------------------------------------------------------------- */
CREATE OR REPLACE VIEW dim_customer AS
SELECT
    customer_unique_id,
    MIN(customer_state)                                     AS customer_state,
    MIN(purchase_date)                                      AS first_order_date,
    MAX(purchase_date)                                      AS last_order_date,
    COUNT(*)                                                AS total_orders,
    COUNT(*) FILTER (WHERE is_delivered)                    AS delivered_orders,
    SUM(items_value) FILTER (WHERE is_delivered)            AS lifetime_revenue,
    (COUNT(*) FILTER (WHERE is_delivered) > 1)              AS is_repeat_customer
FROM fact_orders
GROUP BY customer_unique_id;


/* ---------------------------------------------------------------------
   STEP 5 - dim_date: a calendar table, one row per day.
            Power BI and the forecast need every day present,
            even days with zero orders.
   --------------------------------------------------------------------- */
CREATE OR REPLACE VIEW dim_date AS
SELECT
    d::date                                   AS date,
    EXTRACT(YEAR    FROM d)::int              AS year,
    EXTRACT(QUARTER FROM d)::int              AS quarter,
    EXTRACT(MONTH   FROM d)::int              AS month,
    TO_CHAR(d, 'Mon')                         AS month_name,
    DATE_TRUNC('month', d)::date              AS month_start,
    DATE_TRUNC('week',  d)::date              AS week_start,
    EXTRACT(ISODOW  FROM d)::int              AS day_of_week,   -- 1 = Monday
    TO_CHAR(d, 'Dy')                          AS day_name,
    (EXTRACT(ISODOW FROM d) IN (6, 7))        AS is_weekend,
    -- Black Friday = the Friday after the 4th Thursday of November
    (d::date IN (DATE '2016-11-25', DATE '2017-11-24', DATE '2018-11-23')) AS is_black_friday
FROM GENERATE_SERIES(
        (SELECT MIN(order_purchase_timestamp)::date FROM orders),
        (SELECT MAX(order_purchase_timestamp)::date FROM orders),
        INTERVAL '1 day'
     ) AS d;


/* ---------------------------------------------------------------------
   STEP 6 - KPI views at monthly and weekly level (inputs to forecasting)
   --------------------------------------------------------------------- */
CREATE OR REPLACE VIEW kpi_monthly AS
SELECT
    purchase_month                                          AS month,
    COUNT(*) FILTER (WHERE is_delivered)                    AS orders,
    ROUND(SUM(items_value) FILTER (WHERE is_delivered)::numeric, 2) AS revenue,
    ROUND((SUM(items_value) FILTER (WHERE is_delivered)
           / NULLIF(COUNT(*) FILTER (WHERE is_delivered), 0))::numeric, 2) AS avg_order_value,
    COUNT(DISTINCT customer_unique_id) FILTER (WHERE is_delivered) AS active_customers,
    ROUND(100.0 * AVG(is_late::int) FILTER (WHERE is_delivered), 2) AS late_rate_pct,
    ROUND(AVG(review_score)::numeric, 2)                    AS avg_review_score,
    COUNT(*) FILTER (WHERE order_status = 'canceled')       AS canceled_orders
FROM fact_orders
GROUP BY purchase_month;


CREATE OR REPLACE VIEW kpi_weekly AS
SELECT
    purchase_week                                           AS week,
    COUNT(*) FILTER (WHERE is_delivered)                    AS orders,
    ROUND(SUM(items_value) FILTER (WHERE is_delivered)::numeric, 2) AS revenue,
    ROUND(100.0 * AVG(is_late::int) FILTER (WHERE is_delivered), 2) AS late_rate_pct
FROM fact_orders
GROUP BY purchase_week;


/* =====================================================================
   CHECKS - run these one at a time after creating the views
   (select a query with the mouse, then press F5 to run only that query)
   ===================================================================== */

-- Check 1: fact_orders must have exactly one row per order (expect 99441 and 99441)
-- SELECT COUNT(*) AS rows, COUNT(DISTINCT order_id) AS unique_orders FROM fact_orders;

-- Check 2: does what customers paid match items + freight? (data-quality check)
-- SELECT COUNT(*)                                                      AS orders_checked,
--        COUNT(*) FILTER (WHERE ABS(total_paid - order_value) > 1)     AS mismatched_orders,
--        ROUND(SUM(total_paid)::numeric, 2)                            AS total_paid,
--        ROUND(SUM(order_value)::numeric, 2)                           AS total_items_plus_freight
-- FROM fact_orders
-- WHERE is_delivered AND total_paid IS NOT NULL;

-- Check 3: the monthly KPI table
-- SELECT * FROM kpi_monthly ORDER BY month;

-- Check 4: how many customers ever came back?
-- SELECT COUNT(*) AS customers,
--        COUNT(*) FILTER (WHERE is_repeat_customer) AS repeat_customers,
--        ROUND(100.0 * COUNT(*) FILTER (WHERE is_repeat_customer) / COUNT(*), 2) AS repeat_rate_pct
-- FROM dim_customer
-- WHERE delivered_orders > 0;
