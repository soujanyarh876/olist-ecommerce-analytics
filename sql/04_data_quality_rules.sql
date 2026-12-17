/* =========================================================================
   04_data_quality_rules.sql
   Olist analytics project - data-quality rule catalogue

   Every rule answers ONE yes/no question about each row: "is this row bad?"
   Each rule returns exactly one line with the same 7 columns:
     rule_id, dimension, table_name, rule_description, severity,
     rows_checked, rows_failed
   (fail % and PASS/FAIL are worked out in the query at the bottom)
   UNION ALL stacks all those lines into one result = the rule catalogue.

   HOW TO RUN: highlight the whole CREATE VIEW (down to its semicolon) and
   press F5. Then highlight the last SELECT at the bottom and press F5.

   Dimensions used:
     COMPLETENESS - is a value that should be there missing?
     UNIQUENESS   - is something that should appear once duplicated?
     VALIDITY     - is a value impossible (negative price, score 7...)?
     CONSISTENCY  - do two related values disagree with each other?
     INTEGRITY    - does a row point to something that does not exist?
   ========================================================================= */

CREATE OR REPLACE VIEW dq_rule_results AS

/* ---------------- COMPLETENESS ---------------- */

-- C1: a delivered order must have a delivery date
SELECT 'C1' AS rule_id, 'Completeness' AS dimension, 'orders' AS table_name,
       'Delivered order has no delivery date' AS rule_description, 'High' AS severity,
       COUNT(*) AS rows_checked,
       COUNT(*) FILTER (WHERE order_delivered_customer_date IS NULL) AS rows_failed
FROM orders
WHERE order_status = 'delivered'

UNION ALL
-- C2: every order should have at least one item
SELECT 'C2', 'Completeness', 'orders',
       'Order has no items', 'Medium',
       COUNT(*), COUNT(*) FILTER (WHERE num_items = 0)
FROM fact_orders

UNION ALL
-- C3: every order should have a payment record
SELECT 'C3', 'Completeness', 'orders',
       'Order has no payment record', 'High',
       COUNT(*), COUNT(*) FILTER (WHERE total_paid IS NULL)
FROM fact_orders

UNION ALL
-- C4: delivered orders usually get a review
SELECT 'C4', 'Completeness', 'orders',
       'Delivered order has no review', 'Low',
       COUNT(*), COUNT(*) FILTER (WHERE review_score IS NULL)
FROM fact_orders
WHERE is_delivered

UNION ALL
-- C5: products should have a real category
SELECT 'C5', 'Completeness', 'products',
       'Product category missing (filled as unknown)', 'Low',
       COUNT(*), COUNT(*) FILTER (WHERE product_category_name = 'unknown')
FROM products

UNION ALL
-- C6: an approved order should have an approval timestamp
SELECT 'C6', 'Completeness', 'orders',
       'Delivered order has no approval time', 'Medium',
       COUNT(*), COUNT(*) FILTER (WHERE order_approved_at IS NULL)
FROM orders
WHERE order_status = 'delivered'

/* ---------------- UNIQUENESS ---------------- */

UNION ALL
-- U1: order_id must appear once in the fact table (join explosion test)
SELECT 'U1', 'Uniqueness', 'fact_orders',
       'Duplicate order_id after joins', 'High',
       COUNT(*), COUNT(*) - COUNT(DISTINCT order_id)
FROM fact_orders

UNION ALL
-- U2: a review_id should belong to only one order
SELECT 'U2', 'Uniqueness', 'reviews',
       'review_id shared by more than one order', 'Low',
       COUNT(*), COUNT(*) - COUNT(DISTINCT review_id)
FROM reviews

/* ---------------- VALIDITY ---------------- */

UNION ALL
-- V1: item prices must be positive
SELECT 'V1', 'Validity', 'order_items',
       'Item price is zero or negative', 'High',
       COUNT(*), COUNT(*) FILTER (WHERE price <= 0)
FROM order_items

UNION ALL
-- V2: payments should be positive
SELECT 'V2', 'Validity', 'payments',
       'Payment value is zero or negative', 'Medium',
       COUNT(*), COUNT(*) FILTER (WHERE payment_value <= 0)
FROM payments

UNION ALL
-- V3: review score must be between 1 and 5
SELECT 'V3', 'Validity', 'reviews',
       'Review score outside 1-5', 'High',
       COUNT(*), COUNT(*) FILTER (WHERE review_score NOT BETWEEN 1 AND 5)
FROM reviews

UNION ALL
-- V4: an order cannot be delivered before it was bought
SELECT 'V4', 'Validity', 'orders',
       'Delivered before purchase date', 'High',
       COUNT(*), COUNT(*) FILTER (WHERE order_delivered_customer_date < order_purchase_timestamp)
FROM orders

UNION ALL
-- V5: delivery taking more than 60 days is suspicious
SELECT 'V5', 'Validity', 'orders',
       'Delivery took more than 60 days', 'Low',
       COUNT(*), COUNT(*) FILTER (WHERE delivery_days > 60)
FROM orders
WHERE order_status = 'delivered'

/* ---------------- CONSISTENCY ---------------- */

UNION ALL
-- K1: what was paid should equal items + freight (1 real tolerance)
SELECT 'K1', 'Consistency', 'fact_orders',
       'Amount paid differs from items + freight by more than 1', 'Medium',
       COUNT(*), COUNT(*) FILTER (WHERE ABS(total_paid - order_value) > 1)
FROM fact_orders
WHERE is_delivered AND total_paid IS NOT NULL

UNION ALL
-- K2: an order that was NOT delivered should not have a delivery date
SELECT 'K2', 'Consistency', 'orders',
       'Not delivered but has a delivery date', 'Medium',
       COUNT(*), COUNT(*) FILTER (WHERE order_delivered_customer_date IS NOT NULL)
FROM orders
WHERE order_status <> 'delivered'

/* ---------------- INTEGRITY ---------------- */

UNION ALL
-- I1: every item must point to a product that exists
SELECT 'I1', 'Integrity', 'order_items',
       'Item refers to a product not in products table', 'High',
       COUNT(*), COUNT(*) FILTER (WHERE p.product_id IS NULL)
FROM order_items oi
LEFT JOIN products p ON p.product_id = oi.product_id
;

/* -------------------------------------------------------------------------
   Read the catalogue with the fail % worked out and worst rules first
   ------------------------------------------------------------------------- */
SELECT
    rule_id,
    dimension,
    table_name,
    rule_description,
    severity,
    rows_checked,
    rows_failed,
    ROUND(100.0 * rows_failed / NULLIF(rows_checked, 0), 3)   AS fail_pct,
    CASE WHEN rows_failed = 0 THEN 'PASS' ELSE 'FAIL' END     AS status
FROM dq_rule_results
ORDER BY
    CASE severity WHEN 'High' THEN 1 WHEN 'Medium' THEN 2 ELSE 3 END,
    rows_failed DESC;
