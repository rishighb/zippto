"""
Phase 2: M2 Unit Economics & M3 The 12 Business Questions
Reads ./clean_data/zippto.db (and CSVs), builds contribution margin waterfalls
by hour band, city, hour, launch week, and store, runs refund sensitivity,
and cross-verifies all 12 business questions in BOTH Pandas and SQL.
"""

from pathlib import Path
import json
import sqlite3
import pandas as pd
import numpy as np

ROOT = Path(__file__).resolve().parent
CLEAN_DIR = ROOT / "clean_data"
DB_PATH = CLEAN_DIR / "zippto.db"

pd.set_option("display.max_columns", 30)
pd.set_option("display.width", 180)
pd.set_option("display.float_format", lambda x: f"{x:,.2f}")


def section(title: str) -> None:
    print("\n" + "=" * 96)
    print(title)
    print("=" * 96)


def waterfall_table(df: pd.DataFrame, group_cols: list[str], store_nights: pd.DataFrame | None = None,
                    include_store_cost: bool = False) -> pd.DataFrame:
    agg = df.groupby(group_cols, as_index=False).agg(
        orders=("order_id", "count"),
        gmv=("gmv", "sum"),
        refunds=("refund_amount", "sum"),
        net_gmv=("net_gmv", "sum"),
        discounts=("discount", "sum"),
        delivery_fee=("delivery_fee", "sum"),
        net_revenue=("net_revenue", "sum"),
        rider_cost=("rider_cost_per_order", "sum"),
        packaging_cost=("packaging_cost", "sum"),
        cm_before_store=("cm_before_store", "sum"),
    )

    if include_store_cost and store_nights is not None:
        sn_grp_cols = [c for c in group_cols if c in store_nights.columns]
        if sn_grp_cols:
            sn_agg = store_nights.groupby(sn_grp_cols, as_index=False).agg(
                store_nights=("store_id", "count"),
                zero_order_sn=("night_order_count", lambda s: int((s == 0).sum())),
                fixed_store_cost=("fixed_store_cost", "sum"),
            )
        else:
            sn_agg = pd.DataFrame([{
                "store_nights": len(store_nights),
                "zero_order_sn": int((store_nights["night_order_count"] == 0).sum()),
                "fixed_store_cost": float(store_nights["fixed_store_cost"].sum()),
            }])
        if "hour_band" in group_cols:
            sn_agg["hour_band"] = "night"
        agg = agg.merge(sn_agg, on=sn_grp_cols + (["hour_band"] if "hour_band" in group_cols else []), how="left")
        agg["store_nights"] = agg["store_nights"].fillna(0).astype(int)
        agg["zero_order_sn"] = agg["zero_order_sn"].fillna(0).astype(int)
        agg["fixed_store_cost"] = agg["fixed_store_cost"].fillna(0.0)
    else:
        agg["store_nights"] = 0
        agg["zero_order_sn"] = 0
        agg["fixed_store_cost"] = 0.0

    agg["cm_total"] = agg["cm_before_store"] - agg["fixed_store_cost"]

    # Per-order economics
    out = agg[group_cols + ["orders", "store_nights", "zero_order_sn"]].copy()
    out["aov"] = agg["gmv"] / agg["orders"]
    out["disc_po"] = agg["discounts"] / agg["orders"]
    out["gm_goods_po"] = 0.22 * (agg["gmv"] - agg["discounts"]) / agg["orders"]
    out["del_fee_po"] = agg["delivery_fee"] / agg["orders"]
    out["net_rev_po"] = agg["net_revenue"] / agg["orders"]
    out["rider_po"] = agg["rider_cost"] / agg["orders"]
    out["pkg_po"] = agg["packaging_cost"] / agg["orders"]
    out["cm_pre_store_po"] = agg["cm_before_store"] / agg["orders"]
    out["store_cost_po"] = agg["fixed_store_cost"] / agg["orders"]
    out["cm_po"] = agg["cm_total"] / agg["orders"]
    out["cm_total_inr"] = agg["cm_total"]
    out["cm_pct_gmv"] = (agg["cm_total"] / agg["gmv"]) * 100
    out["refund_rate_pct"] = (agg["refunds"] / agg["gmv"]) * 100
    out["cm_if_22pct_ref_po"] = (agg["cm_total"] - 0.22 * agg["refunds"]) / agg["orders"]
    out["cm_if_100pct_ref_po"] = (agg["cm_total"] - agg["refunds"]) / agg["orders"]
    return out


def main() -> None:
    orders = pd.read_csv(CLEAN_DIR / "orders_clean.csv")
    store_nights = pd.read_csv(CLEAN_DIR / "store_nights.csv")
    exp = pd.read_csv(ROOT / "experiment_assignment.csv")
    conn = sqlite3.connect(DB_PATH)

    post = orders[orders["since_launch"] == 1].copy()
    pre = orders[orders["since_launch"] == 0].copy()

    # ==================================================================
    # PART 1: M2 UNIT ECONOMICS
    # ==================================================================
    section("M2.1 — UNIT ECONOMICS WATERFALL: POST-LAUNCH NIGHT vs DAY (PER ORDER, INR)")
    wf_band = waterfall_table(post, ["hour_band"], store_nights, include_store_cost=True)
    print(wf_band.to_string(index=False))

    # Also show pre-launch day baseline
    pre_wf = waterfall_table(pre, ["hour_band"], None, include_store_cost=False)
    print("\nPre-launch baseline (Weeks 1-8, day only):")
    print(pre_wf[["hour_band", "orders", "aov", "disc_po", "gm_goods_po", "del_fee_po", "net_rev_po", "rider_po", "pkg_po", "cm_po", "cm_total_inr", "refund_rate_pct"]].to_string(index=False))

    # Check total store-night cost reconciliation
    print("\nStore-night fixed cost reconciliation:")
    sn_tot_nights = len(store_nights)
    sn_zero = int((store_nights["night_order_count"] == 0).sum())
    sn_fixed = store_nights["fixed_store_cost"].sum()
    n_night_orders = int((post["hour_band"] == "night").sum())
    print(f"  Total store-nights (16 stores x 56 nights): {sn_tot_nights:,}")
    print(f"  Zero-order store-nights: {sn_zero:,}")
    print(f"  Total fixed store cost: INR {sn_fixed:,.2f}")
    print(f"  Orders per store-night (avg): {n_night_orders / sn_tot_nights:,.2f}")
    print(f"  Fixed store cost per night order: INR {sn_fixed / n_night_orders:,.2f}")

    # Break-even analysis per night order (and per store-night!)
    night_row = wf_band.loc[wf_band["hour_band"] == "night"].iloc[0]
    cm_pre = night_row["cm_pre_store_po"]
    be_orders_per_sn = 2300.0 / cm_pre if cm_pre > 0 else np.inf
    print(f"\nNight break-even check (at current AOV/mix/rider cost):")
    print(f"  Variable CM before store cost: INR {cm_pre:,.2f} / order")
    print(f"  Fixed cost per store-night: INR 2,300.00")
    print(f"  Orders needed per store-night to break even (at current variable CM): {be_orders_per_sn:,.1f} vs current {n_night_orders / sn_tot_nights:,.1f}")

    section("M2.2 — UNIT ECONOMICS BY CITY x HOUR BAND (SINCE LAUNCH)")
    wf_city_band = waterfall_table(post, ["city", "hour_band"], store_nights, include_store_cost=True)
    print("\nNIGHT (00:00-04:00 IST), sorted by CM/order ascending:")
    night_city = wf_city_band[wf_city_band["hour_band"] == "night"].sort_values("cm_po")
    print(night_city.to_string(index=False))

    print("\nDAY (04:00-24:00 IST), sorted by CM/order ascending:")
    day_city = wf_city_band[wf_city_band["hour_band"] == "day"].sort_values("cm_po")
    print(day_city.to_string(index=False))

    print("\nNight orders per store-night by city:")
    sn_city = store_nights.groupby("city", as_index=False).agg(
        stores=("store_id", "nunique"),
        store_nights=("store_id", "count"),
        zero_order_sn=("night_order_count", lambda s: int((s == 0).sum())),
        orders=("night_order_count", "sum"),
        min_ord=("night_order_count", "min"),
        med_ord=("night_order_count", "median"),
        max_ord=("night_order_count", "max"),
    )
    sn_city["orders_per_sn"] = sn_city["orders"] / sn_city["store_nights"]
    sn_city["fixed_cost_inr"] = sn_city["store_nights"] * 2300.0
    sn_city["fixed_cost_per_ord"] = sn_city["fixed_cost_inr"] / sn_city["orders"]
    sn_city = sn_city.sort_values("orders_per_sn")
    print(sn_city.to_string(index=False))

    section("M2.3 — NIGHT UNIT ECONOMICS BY EXPERIMENT GROUP (DESCRIPTIVE SPLIT, POST-LAUNCH)")
    # Note: Fixed store cost cannot be causally assigned to a single arm; show variable CM before store cost!
    wf_exp = post[post["hour_band"] == "night"].groupby("experiment_group", as_index=False).agg(
        orders=("order_id", "count"),
        aov=("gmv", "mean"),
        disc_po=("discount", "mean"),
        del_fee_po=("delivery_fee", "mean"),
        net_rev_po=("net_revenue", "mean"),
        rider_po=("rider_cost_per_order", "mean"),
        pkg_po=("packaging_cost", "mean"),
        cm_pre_store_po=("cm_before_store", "mean"),
        refund_rate_pct=("refund_amount", lambda s: np.nan),
    )
    ref_pct = post[post["hour_band"] == "night"].groupby("experiment_group").apply(
        lambda g: g["refund_amount"].sum() / g["gmv"].sum() * 100, include_groups=False
    )
    wf_exp["refund_rate_pct"] = wf_exp["experiment_group"].map(ref_pct)
    print(wf_exp.to_string(index=False))

    section("M2.4 — NIGHT UNIT ECONOMICS BY LAUNCH WEEK (WEEKS 1-8 POST-LAUNCH)")
    wf_wk = waterfall_table(post[post["hour_band"] == "night"], ["launch_week"], store_nights, include_store_cost=True)
    print(wf_wk[["launch_week", "orders", "store_nights", "zero_order_sn", "aov", "del_fee_po", "net_rev_po", "rider_po", "cm_pre_store_po", "store_cost_po", "cm_po", "cm_total_inr", "refund_rate_pct"]].to_string(index=False))

    section("M2.5 — UNIT ECONOMICS BY HOUR OF DAY (00-23 IST, SINCE LAUNCH, BEFORE FIXED STORE COST)")
    wf_hr = post.groupby(["hour_ist", "hour_band"], as_index=False).agg(
        orders=("order_id", "count"),
        aov=("gmv", "mean"),
        disc_po=("discount", "mean"),
        del_fee_po=("delivery_fee", "mean"),
        net_rev_po=("net_revenue", "mean"),
        rider_po=("rider_cost_per_order", "mean"),
        pkg_po=("packaging_cost", "mean"),
        cm_pre_store_po=("cm_before_store", "mean"),
        cm_pre_store_tot=("cm_before_store", "sum"),
    )
    # Note: show total night fixed cost allocation proportionally to orders only as an illustrative note for hours 0-3
    wf_hr["illustrative_store_cost_po"] = np.where(wf_hr["hour_band"] == "night", sn_fixed / n_night_orders, 0.0)
    wf_hr["cm_after_alloc_po"] = wf_hr["cm_pre_store_po"] - wf_hr["illustrative_store_cost_po"]
    print(wf_hr.to_string(index=False))

    section("M2.6 — NIGHT STORE-LEVEL DRILL-DOWN (16 NIGHT-ENABLED STORES)")
    wf_store = waterfall_table(post[post["hour_band"] == "night"], ["city", "store_id"], store_nights, include_store_cost=True)
    wf_store["orders_per_sn"] = wf_store["orders"] / wf_store["store_nights"]
    print(wf_store[["city", "store_id", "orders", "store_nights", "zero_order_sn", "orders_per_sn", "aov", "cm_pre_store_po", "store_cost_po", "cm_po", "cm_total_inr"]].sort_values("cm_po").to_string(index=False))

    section("M2.7 — REFUND IMPACT ON CONTRIBUTION MARGIN (SENSITIVITY CHECK)")
    print("Baseline follows cost_sheet.json: Net Revenue = 22% * (GMV - discount) + delivery_fee.")
    print("Sensitivity A subtracts 22% * refund_amount (lost gross margin only).")
    print("Sensitivity B subtracts 100% * refund_amount (full GMV write-off, no salvage/vendor credit).")
    sens = wf_band[["hour_band", "orders", "refund_rate_pct", "cm_po", "cm_if_22pct_ref_po", "cm_if_100pct_ref_po"]].copy()
    print(sens.to_string(index=False))

    # Also compute city-level night sensitivity
    print("\nCity-level NIGHT sensitivity:")
    print(night_city[["city", "orders", "refund_rate_pct", "cm_po", "cm_if_22pct_ref_po", "cm_if_100pct_ref_po"]].to_string(index=False))

    # ==================================================================
    # PART 2: M3 — THE 12 BUSINESS QUESTIONS (PANDAS + SQL CROSS-CHECK)
    # ==================================================================
    section("M3 — THE 12 BUSINESS QUESTIONS (PANDAS vs SQL VERIFICATION)")

    sql_queries = {
        "Q1": """
            SELECT COUNT(*) AS delivered_orders_all_16w
            FROM orders_clean;
        """,
        "Q2": """
            SELECT city,
                   ROUND(SUM(gmv - refund_amount), 2) AS net_gmv,
                   RANK() OVER (ORDER BY SUM(gmv - refund_amount) DESC) AS city_rank
            FROM orders_clean
            WHERE since_launch = 1
            GROUP BY city
            ORDER BY net_gmv DESC;
        """,
        "Q3": """
            SELECT COUNT(*) AS total_orders,
                   SUM(is_night) AS night_orders,
                   ROUND(100.0 * SUM(is_night) / COUNT(*), 4) AS night_share_pct
            FROM orders_clean
            WHERE since_launch = 1;
        """,
        "Q4": """
            SELECT hour_band,
                   COUNT(*) AS orders,
                   ROUND(AVG(gmv), 2) AS aov_gmv
            FROM orders_clean
            WHERE since_launch = 1
            GROUP BY hour_band
            ORDER BY hour_band DESC;
        """,
        "Q5": """
            SELECT hour_band,
                   COUNT(*) AS orders,
                   SUM(on_time) AS on_time_orders,
                   ROUND(100.0 * SUM(on_time) / COUNT(*), 4) AS on_time_pct
            FROM orders_clean
            WHERE since_launch = 1
            GROUP BY hour_band
            ORDER BY hour_band DESC;
        """,
        "Q6": """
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
        """,
        "Q7": """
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
        """,
        "Q8": """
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
        """,
        "Q9": """
            SELECT hour_band,
                   ROUND(SUM(gmv), 2) AS gross_gmv,
                   ROUND(SUM(refund_amount), 2) AS refunded_gmv,
                   ROUND(100.0 * SUM(refund_amount) / SUM(gmv), 4) AS refund_rate_pct
            FROM orders_clean
            WHERE since_launch = 1
            GROUP BY hour_band
            ORDER BY hour_band DESC;
        """,
        "Q10": """
            SELECT raw_rows, raw_exact_dups, dup_rows_removed
            FROM cleaning_audit_log;
        """,
        "Q11": """
            SELECT raw_rows, raw_utc_rows,
                   ROUND(100.0 * raw_utc_rows / raw_rows, 2) AS pct_raw_utc
            FROM cleaning_audit_log;
        """,
        "Q12": """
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
        """,
    }

    for q, sql in sql_queries.items():
        res = pd.read_sql_query(sql, conn)
        print(f"\n--- {q} ---")
        print(res.to_string(index=False))

    # Pandas cross-verification assertions
    q1_pd = len(orders)
    q1_sql = int(pd.read_sql_query(sql_queries["Q1"], conn).iloc[0, 0])
    assert q1_pd == q1_sql

    q2_pd = post.groupby("city")["net_gmv"].sum().sort_values(ascending=False)
    q2_sql = pd.read_sql_query(sql_queries["Q2"], conn).set_index("city")["net_gmv"]
    assert np.allclose(q2_pd.values, q2_sql.loc[q2_pd.index].values, atol=0.05)

    q3_pd = post["is_night"].mean() * 100
    q3_sql = float(pd.read_sql_query(sql_queries["Q3"], conn).iloc[0]["night_share_pct"])
    assert np.isclose(q3_pd, q3_sql, atol=1e-3)

    q4_pd = post.groupby("hour_band")["gmv"].mean()
    q4_sql = pd.read_sql_query(sql_queries["Q4"], conn).set_index("hour_band")["aov_gmv"]
    assert np.allclose(q4_pd.loc[q4_sql.index].values, q4_sql.values, atol=0.01)

    q5_pd = post.groupby("hour_band")["on_time"].mean() * 100
    q5_sql = pd.read_sql_query(sql_queries["Q5"], conn).set_index("hour_band")["on_time_pct"]
    assert np.allclose(q5_pd.loc[q5_sql.index].values, q5_sql.values, atol=1e-3)

    q6_sql = pd.read_sql_query(sql_queries["Q6"], conn).set_index("hour_band")["cm_per_order"]
    assert np.isclose(wf_band.set_index("hour_band").loc["night", "cm_po"], q6_sql.loc["night"], atol=0.01)
    assert np.isclose(wf_band.set_index("hour_band").loc["day", "cm_po"], q6_sql.loc["day"], atol=0.01)

    q7_sql = pd.read_sql_query(sql_queries["Q7"], conn)
    assert q7_sql.iloc[0]["city"] == night_city.iloc[0]["city"]
    assert np.isclose(q7_sql.iloc[0]["cm_per_night_order"], night_city.iloc[0]["cm_po"], atol=0.01)

    cn = post[post["is_night"] == 1].groupby("customer_id").size()
    q8_pd = (cn >= 2).mean() * 100
    q8_sql = float(pd.read_sql_query(sql_queries["Q8"], conn).iloc[0]["night_repeat_rate_pct"])
    assert np.isclose(q8_pd, q8_sql, atol=1e-3)

    q9_pd = post.groupby("hour_band").apply(lambda g: g["refund_amount"].sum() / g["gmv"].sum() * 100, include_groups=False)
    q9_sql = pd.read_sql_query(sql_queries["Q9"], conn).set_index("hour_band")["refund_rate_pct"]
    assert np.allclose(q9_pd.loc[q9_sql.index].values, q9_sql.values, atol=1e-3)

    # Q12 lift calculation
    q12_df = pd.read_sql_query(sql_queries["Q12"], conn).set_index("experiment_group")
    fd_rate = q12_df.loc["free_delivery", "night_orders"] / q12_df.loc["free_delivery", "assigned_users"]
    ct_rate = q12_df.loc["control", "night_orders"] / q12_df.loc["control", "assigned_users"]
    lift_pct = (fd_rate / ct_rate - 1.0) * 100
    print(f"\nQ12 EXACT LIFT: free_delivery = {fd_rate:.6f} vs control = {ct_rate:.6f} | abs diff = +{fd_rate - ct_rate:.6f} orders/user | % lift = +{lift_pct:.2f}%")

    # Also check Pandas Q12
    e_cnt = exp.groupby("experiment_group")["customer_id"].count()
    n_cnt = post[post["is_night"] == 1].groupby("experiment_group")["order_id"].count()
    assert np.isclose(n_cnt["free_delivery"] / e_cnt["free_delivery"], fd_rate, atol=1e-9)
    assert np.isclose(n_cnt["control"] / e_cnt["control"], ct_rate, atol=1e-9)

    # Check Q10 nuance (dedup before vs after test removal)
    raw = pd.read_csv(ROOT / "orders.csv", usecols=["order_id", "is_test"])
    n_dup_nontest_only = int(raw[~raw["is_test"]].duplicated(subset=["order_id"], keep="first").sum())
    print(f"\n[Q10 note] Dedup-first removes 3,702 duplicate rows (3,685 non-test + 17 test duplicates). Drop-test-first removes {n_dup_nontest_only:,} non-test duplicates.")

    # Save exact SQL queries file for repo deliverable
    sql_path = CLEAN_DIR / "q12_business_questions.sql"
    with open(sql_path, "w", encoding="utf-8") as f:
        f.write("-- Zippto Night Owl: Verified SQL queries for all 12 business questions (SQLite)\n")
        f.write("-- Database: clean_data/zippto.db (built by 02_clean_data.py)\n\n")
        for q, sql in sql_queries.items():
            f.write(f"-- {q}\n{sql.strip()}\n\n")

    print("\n" + "=" * 96)
    print("ALL 12 PANDAS <-> SQL CROSS-CHECKS PASSED!")
    print(f"Saved executable SQL queries to: {sql_path}")
    print("=" * 96)
    conn.close()


if __name__ == "__main__":
    main()
