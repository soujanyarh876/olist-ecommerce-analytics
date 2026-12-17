-- SELECT is_late, COUNT(*) AS num_orders
-- FROM orders
-- WHERE order_status = 'delivered'
-- GROUP BY is_late;

SELECT  o.purchase_month,
        ROUND(SUM(oi.price)::numeric, 2)                              AS revenue,
        COUNT(DISTINCT o.order_id)                                    AS num_orders,
        ROUND((SUM(oi.price) / COUNT(DISTINCT o.order_id))::numeric, 2) AS avg_order_value
FROM    orders o
JOIN    order_items oi ON o.order_id = oi.order_id
WHERE   o.order_status = 'delivered'
GROUP BY o.purchase_month
ORDER BY o.purchase_month;