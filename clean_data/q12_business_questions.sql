-- Zippto Night Owl: Verified SQL queries for all 12 business questions (SQLite)
-- Database: clean_data/zippto.db (built by 02_clean_data.py)

-- Q1
SELECT COUNT(*) AS delivered_orders_all_16w
            FROM orders_clean;

-- Q2
SELECT city,
                   ROUND(SUM(gmv - refund_amount), 2) AS net_gmv,
                   RANK() OVER (ORDER BY SUM(gmv - refund_amount) DESC) AS city_rank
            FROM orders_clean
            WHERE since_launch = 1
            GROUP BY city
            ORDER BY net_gmv DESC;

-- Q3
SELECT COUNT(*) AS total_orders,
                   SUM(is_night) AS night_orders,
                   ROUND(100.0 * SUM(is_night) / COUNT(*), 4) AS night_share_pct
            FROM orders_clean
            WHERE since_launch = 1;

-- Q4
SELECT hour_band,
                   COUNT(*) AS orders,
                   ROUND(AVG(gmv), 2) AS aov_gmv
            FROM orders_clean
            WHERE since_launch = 1
            GROUP BY hour_band
            ORDER BY hour_band DESC;

-- Q5
SELECT hour_band,
                   COUNT(*) AS orders,
                   SUM(on_time) AS on_time_orders,
                   ROUND(100.0 * SUM(on_time) / COUNT(*), 4) AS on_time_pct
            FROM orders_clean
            WHERE since_launch = 1
            GROUP BY hour_band
            ORDER BY hour_band DESC;

-- Q6
WITH band_agg AS (
                SELECT hour_band,
                       COUNT(*) AS orders,
                       SUM(net_revenue) AS net_revenue,
                       SUM(rider_cost_per_order) AS rider_cost,
                       SUM(packaging_cost) AS packaging_cost
                FROM orders_clean
                WHERE since_launch = 1
                GROUP BY hour_band
            ),
            night_fixed AS (
                SELECT 'night' AS hour_band,
                       SUM(fixed_store_cost) AS store_cost
                FROM store_nights
            )
            SELECT b.hour_band,
                   b.orders,
                   ROUND(b.net_revenue / b.orders, 2) AS net_rev_per_order,
                   ROUND(b.rider_cost / b.orders, 2) AS rider_per_order,
                   ROUND(b.packaging_cost / b.orders, 2) AS pkg_per_order,
                   ROUND(COALESCE(n.store_cost, 0) / b.orders, 2) AS store_cost_per_order,
                   ROUND((b.net_revenue - b.rider_cost - b.packaging_cost - COALESCE(n.store_cost, 0)) / b.orders, 2) AS cm_per_order
            FROM band_agg b
            LEFT JOIN night_fixed n ON b.hour_band = n.hour_band
            ORDER BY b.hour_band DESC;

-- Q7
WITH city_night AS (
                SELECT city,
                       COUNT(*) AS night_orders,
                       SUM(net_revenue - rider_cost_per_order - packaging_cost) AS cm_before_store
                FROM orders_clean
                WHERE since_launch = 1 AND is_night = 1
                GROUP BY city
            ),
            city_fixed AS (
                SELECT city,
                       SUM(fixed_store_cost) AS fixed_store_cost
                FROM store_nights
                GROUP BY city
            )
            SELECT c.city,
                   c.night_orders,
                   ROUND((c.cm_before_store - f.fixed_store_cost) / c.night_orders, 2) AS cm_per_night_order,
                   ROUND(c.cm_before_store - f.fixed_store_cost, 2) AS total_night_cm
            FROM city_night c
            JOIN city_fixed f ON c.city = f.city
            ORDER BY cm_per_night_order ASC;

-- Q8
WITH cust_night AS (
                SELECT customer_id, COUNT(*) AS night_orders
                FROM orders_clean
                WHERE since_launch = 1 AND is_night = 1
                GROUP BY customer_id
            )
            SELECT COUNT(*) AS night_customers,
                   SUM(CASE WHEN night_orders >= 2 THEN 1 ELSE 0 END) AS repeat_customers,
                   ROUND(100.0 * SUM(CASE WHEN night_orders >= 2 THEN 1 ELSE 0 END) / COUNT(*), 4) AS night_repeat_rate_pct
            FROM cust_night;

-- Q9
SELECT hour_band,
                   ROUND(SUM(gmv), 2) AS gross_gmv,
                   ROUND(SUM(refund_amount), 2) AS refunded_gmv,
                   ROUND(100.0 * SUM(refund_amount) / SUM(gmv), 4) AS refund_rate_pct
            FROM orders_clean
            WHERE since_launch = 1
            GROUP BY hour_band
            ORDER BY hour_band DESC;

-- Q10
SELECT raw_rows, raw_exact_dups, dup_rows_removed
            FROM cleaning_audit_log;

-- Q11
SELECT raw_rows, raw_utc_rows,
                   ROUND(100.0 * raw_utc_rows / raw_rows, 2) AS pct_raw_utc
            FROM cleaning_audit_log;

-- Q12
WITH assigned AS (
                SELECT experiment_group, COUNT(*) AS assigned_users
                FROM experiment_assignment
                GROUP BY experiment_group
            ),
            night_orders AS (
                SELECT experiment_group, COUNT(*) AS night_orders
                FROM orders_clean
                WHERE since_launch = 1 AND is_night = 1
                GROUP BY experiment_group
            )
            SELECT a.experiment_group,
                   a.assigned_users,
                   COALESCE(n.night_orders, 0) AS night_orders,
                   ROUND(1.0 * COALESCE(n.night_orders, 0) / a.assigned_users, 6) AS orders_per_user
            FROM assigned a
            LEFT JOIN night_orders n ON a.experiment_group = n.experiment_group
            ORDER BY a.experiment_group DESC;

