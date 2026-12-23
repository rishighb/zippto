"""
Phase 1b: Reproducible Data Cleaning Pipeline
Reads raw Zippto Night Owl CSVs, applies all fixes identified in the Phase 1 audit,
runs assertion checks (both anomaly-fix assertions and clean-baseline assertions),
saves cleaned analytical tables to ./clean_data/, and loads ./clean_data/zippto.db (SQLite)
for cross-verification with SQL queries.
"""

from pathlib import Path
import json
import sqlite3
import pandas as pd
import numpy as np

ROOT = Path(__file__).resolve().parent
OUT_DIR = ROOT / "clean_data"
OUT_DIR.mkdir(exist_ok=True)

CITY_MAP = {
    "bengaluru": "Bengaluru",
    "bangalore": "Bengaluru",
    "blr": "Bengaluru",
    "mumbai": "Mumbai",
    "bombay": "Mumbai",
    "gurugram": "Gurugram",
    "gurgaon": "Gurugram",
    "hyderabad": "Hyderabad",
    "hyd": "Hyderabad",
}

DATASET_START_IST = pd.Timestamp("2026-08-03 00:00:00", tz="Asia/Kolkata")
LAUNCH_IST = pd.Timestamp("2026-09-28 00:00:00", tz="Asia/Kolkata")
DATASET_END_IST = pd.Timestamp("2026-11-23 00:00:00", tz="Asia/Kolkata")


def parse_created_at_to_ist(df: pd.DataFrame) -> tuple[pd.Series, int]:
    """Parse legacy_pos ISO-UTC ('Z') and app naive IST timestamps into Asia/Kolkata."""
    is_utc = df["created_at"].str.endswith("Z")
    n_utc = int(is_utc.sum())

    ts_ist = pd.Series(pd.NaT, index=df.index, dtype="datetime64[us, Asia/Kolkata]")
    ts_ist.loc[is_utc] = (
        pd.to_datetime(df.loc[is_utc, "created_at"], utc=True)
        .dt.tz_convert("Asia/Kolkata")
    )
    ts_ist.loc[~is_utc] = (
        pd.to_datetime(df.loc[~is_utc, "created_at"], format="%Y-%m-%d %H:%M:%S")
        .dt.tz_localize("Asia/Kolkata")
    )

    assert ts_ist.isna().sum() == 0, "Found unparseable timestamps!"
    assert (is_utc == (df["source_system"] == "legacy_pos")).all(), "UTC format != legacy_pos mismatch!"
    return ts_ist, n_utc


def main() -> None:
    print("=" * 80)
    print("ZIPPTO NIGHT OWL — CLEANING PIPELINE & VERIFICATION LOG")
    print("=" * 80)

    # 1. Load raw extracts
    raw = pd.read_csv(ROOT / "orders.csv", low_memory=False)
    customers = pd.read_csv(ROOT / "customers.csv", low_memory=False)
    stores = pd.read_csv(ROOT / "stores.csv", low_memory=False)
    riders = pd.read_csv(ROOT / "riders.csv", low_memory=False)
    exp = pd.read_csv(ROOT / "experiment_assignment.csv", low_memory=False)
    rider_cost = pd.read_csv(ROOT / "cost_rider_by_hour.csv")
    with open(ROOT / "cost_sheet.json", "r", encoding="utf-8") as f:
        cost_sheet = json.load(f)

    n_raw = len(raw)
    print(f"[RAW] orders.csv rows loaded: {n_raw:,}")

    # 2. Standardize city spelling, casing, and whitespace
    raw_city_nunique = raw["city"].nunique(dropna=False)
    df = raw.copy()
    df["city_clean"] = df["city"].str.strip().str.lower().map(CITY_MAP)
    assert df["city_clean"].isna().sum() == 0, "Unmapped city spelling encountered!"
    assert set(df["city_clean"].unique()) == {"Bengaluru", "Mumbai", "Gurugram", "Hyderabad"}
    print(f"[FIX 1 - CITY] Standardized orders.city: {raw_city_nunique} raw strings -> {df['city_clean'].nunique()} canonical cities (0 unmapped)")

    # 3. Parse mixed UTC/IST timestamps into IST
    df["created_at_ist"], n_utc_raw = parse_created_at_to_ist(df)
    print(f"[FIX 2 - TIMESTAMPS] Parsed {n_utc_raw:,} UTC ('Z', legacy_pos) + {n_raw - n_utc_raw:,} IST (app) rows -> Asia/Kolkata (0 NaT)")

    # 4. Deduplicate on order_id (after city + timestamp standardization)
    # Note: Verify zero duplicate pairs conflict on any business/financial field before keeping one row.
    biz_cols = [
        "order_id", "customer_id", "store_id", "rider_id", "city_clean", "created_at_ist",
        "status", "gmv", "discount", "delivery_fee", "promo_code",
        "promised_minutes", "delivered_minutes", "is_test",
    ]
    n_exact_raw_dups = int(raw.duplicated(keep="first").sum())
    n_dup_biz = int(df.duplicated(subset=biz_cols, keep="first").sum())
    n_dup_oid = int(df.duplicated(subset=["order_id"], keep="first").sum())
    assert n_dup_biz == n_dup_oid, f"Conflicting business fields inside duplicate order_id groups! ({n_dup_biz} vs {n_dup_oid})"

    dup_status_counts = df.loc[df.duplicated(subset=["order_id"], keep="first"), "status"].value_counts().to_dict()
    dup_test_counts = int(df.loc[df.duplicated(subset=["order_id"], keep="first"), "is_test"].sum())

    # Prefer 'app' record deterministically when both 'app' and 'legacy_pos' exist for the same order_id
    df = df.sort_values(["order_id", "source_system"], ascending=[True, True])
    df_dedup = df.drop_duplicates(subset=["order_id"], keep="first").copy()
    n_after_dedup = len(df_dedup)
    assert df_dedup["order_id"].is_unique
    assert n_raw - n_after_dedup == n_dup_oid == 3702
    print(f"[FIX 3 - DEDUP] Removed {n_dup_oid:,} duplicate rows -> {n_after_dedup:,} unique order_id rows")
    print(f"    (raw exact full-row dups were only {n_exact_raw_dups:,}; {n_dup_oid - n_exact_raw_dups:,} hidden by city spelling / UTC vs IST format)")
    print(f"    Status breakdown of removed dups: {dup_status_counts} | test-order dups inside: {dup_test_counts}")

    # 5. Remove internal QA / test orders
    n_test_raw = int(raw["is_test"].sum())
    test_mask = df_dedup["is_test"] | (df_dedup["customer_id"] == "C_TEST_QA") | df_dedup["order_id"].str.startswith("T")
    # Confirm all three rules agree identically
    assert (df_dedup["is_test"] == (df_dedup["customer_id"] == "C_TEST_QA")).all()
    assert (df_dedup["is_test"] == df_dedup["order_id"].str.startswith("T")).all()
    test_status_counts = df_dedup.loc[test_mask, "status"].value_counts().to_dict()
    n_test_dedup = int(test_mask.sum())

    df_notest = df_dedup.loc[~test_mask].copy()
    n_after_test = len(df_notest)
    assert (df_notest["gmv"].abs() >= 20).all(), "Unexpected near-zero GMV row remained after test removal!"
    assert (df_notest["discount"] <= df_notest["gmv"].abs()).all(), "discount > gmv remained after test removal!"
    print(f"[FIX 4 - TEST ORDERS] Removed {n_test_dedup:,} unique QA/test rows ({n_test_raw:,} in raw) -> {n_after_test:,} rows")
    print(f"    Status breakdown of removed unique test rows: {test_status_counts}")

    # 6. Split out REFUNDED rows and attach to parent DELIVERED orders (stripping '-R')
    refunds = df_notest.loc[df_notest["status"] == "REFUNDED"].copy()
    delivered = df_notest.loc[df_notest["status"] == "DELIVERED"].copy()
    cancelled = df_notest.loc[df_notest["status"] == "CANCELLED"].copy()

    assert refunds["order_id"].str.endswith("-R").all(), "REFUNDED row missing '-R' suffix!"
    refunds["base_order_id"] = refunds["order_id"].str.removesuffix("-R")
    assert refunds["base_order_id"].is_unique, "Multiple refunds per order_id!"
    assert refunds["base_order_id"].isin(delivered["order_id"]).all(), "Orphan REFUNDED row not matched to DELIVERED!"
    assert (~refunds["base_order_id"].isin(cancelled["order_id"])).all(), "REFUNDED matched CANCELLED!"

    # Verify the +6h (360 min) timestamp offset before replacing refund timestamps with parent timestamps
    ref_chk = refunds[["base_order_id", "created_at_ist", "gmv", "customer_id", "store_id"]].merge(
        delivered[["order_id", "created_at_ist", "gmv", "customer_id", "store_id"]],
        left_on="base_order_id",
        right_on="order_id",
        suffixes=("_ref", "_del"),
    )
    diff_min = (ref_chk["created_at_ist_ref"] - ref_chk["created_at_ist_del"]).dt.total_seconds() / 60.0
    assert np.allclose(diff_min, 360.0), "Unexpected refund timestamp offset!"
    assert (ref_chk["customer_id_ref"] == ref_chk["customer_id_del"]).all()
    assert (ref_chk["store_id_ref"] == ref_chk["store_id_del"]).all()
    assert (-ref_chk["gmv_ref"] <= ref_chk["gmv_del"] + 0.01).all()

    refund_lookup = refunds[["base_order_id", "gmv", "created_at_ist"]].rename(
        columns={
            "base_order_id": "order_id",
            "gmv": "refund_gmv_neg",
            "created_at_ist": "refund_created_at_ist",
        }
    )
    refund_lookup["refund_amount"] = -refund_lookup["refund_gmv_neg"]
    refund_lookup["is_refunded"] = True

    orders_clean = delivered.merge(
        refund_lookup[["order_id", "refund_amount", "is_refunded", "refund_created_at_ist"]],
        on="order_id",
        how="left",
    )
    orders_clean["refund_amount"] = orders_clean["refund_amount"].fillna(0.0)
    orders_clean["is_refunded"] = orders_clean["is_refunded"].fillna(False).astype(bool)

    print(f"[FIX 5 & 6 - REFUNDS] Linked {len(refunds):,}/{len(refunds):,} '-R' refund rows to parent DELIVERED orders")
    print(f"    Verified exact +360 min offset on all {len(refunds):,} rows; refunds now inherit parent order's IST timestamp & hour band.")
    print(f"    Dropped {len(cancelled):,} CANCELLED rows -> {len(orders_clean):,} clean DELIVERED orders.")

    # 7. Derive analytical fields (IST time attributes, SLA, experiment, store, rider cost)
    orders_clean["city"] = orders_clean["city_clean"]
    orders_clean["order_date"] = orders_clean["created_at_ist"].dt.strftime("%Y-%m-%d")
    orders_clean["hour_ist"] = orders_clean["created_at_ist"].dt.hour
    orders_clean["hour_band"] = np.where(orders_clean["hour_ist"] < 4, "night", "day")
    orders_clean["is_night"] = orders_clean["hour_band"] == "night"
    orders_clean["since_launch"] = orders_clean["created_at_ist"] >= LAUNCH_IST
    orders_clean["week_num"] = ((orders_clean["created_at_ist"] - DATASET_START_IST).dt.days // 7) + 1
    orders_clean["launch_week"] = np.where(orders_clean["since_launch"], orders_clean["week_num"] - 8, np.nan)
    orders_clean["on_time"] = orders_clean["delivered_minutes"] <= orders_clean["promised_minutes"]
    orders_clean["net_gmv"] = orders_clean["gmv"] - orders_clean["refund_amount"]
    orders_clean["promo_code"] = orders_clean["promo_code"].fillna("")

    # Join dimensions & hourly rider cost
    orders_clean = orders_clean.merge(stores[["store_id", "city", "night_enabled"]].rename(columns={"city": "store_city"}), on="store_id", how="left")
    orders_clean = orders_clean.merge(riders.rename(columns={"city": "rider_city"}), on="rider_id", how="left")
    orders_clean = orders_clean.merge(customers[["customer_id", "city", "signup_date"]].rename(columns={"city": "customer_city"}), on="customer_id", how="left")
    orders_clean = orders_clean.merge(exp[["customer_id", "experiment_group"]], on="customer_id", how="left")
    orders_clean = orders_clean.merge(rider_cost, left_on="hour_ist", right_on="hour", how="left").drop(columns=["hour"])

    # Clean-baseline assertions (every check that came back clean)
    assert (orders_clean["city"] == orders_clean["store_city"]).all(), "Order city != store city!"
    assert (orders_clean["city"] == orders_clean["rider_city"]).all(), "Order city != rider city!"
    assert (orders_clean["city"] == orders_clean["customer_city"]).all(), "Order city != customer city!"
    assert orders_clean["experiment_group"].notna().all(), "Missing experiment_group on delivered order!"
    assert orders_clean["rider_cost_per_order"].notna().all(), "Missing rider cost!"
    assert (orders_clean["delivered_minutes"].notna()).all(), "Null delivered_minutes on delivered order!"
    assert (orders_clean["created_at_ist"] >= DATASET_START_IST).all() and (orders_clean["created_at_ist"] < DATASET_END_IST).all()
    assert orders_clean["week_num"].between(1, 16).all(), "Week number outside 1..16!"
    assert orders_clean.loc[~orders_clean["since_launch"], "is_night"].sum() == 0, "Pre-launch night order found!"
    assert orders_clean.loc[orders_clean["is_night"], "night_enabled"].all(), "Night order at non-night-enabled store!"
    assert (orders_clean.loc[~orders_clean["is_night"], "promised_minutes"] == 10).all()
    assert (orders_clean.loc[orders_clean["is_night"], "promised_minutes"] == 15).all()
    assert (orders_clean.loc[~orders_clean["is_night"], "delivery_fee"] == 15.0).all()
    assert (orders_clean.loc[orders_clean["is_night"] & (orders_clean["experiment_group"] == "free_delivery"), "delivery_fee"] == 0.0).all()
    assert (orders_clean.loc[orders_clean["is_night"] & (orders_clean["experiment_group"] == "control"), "delivery_fee"] == 25.0).all()
    assert (pd.to_datetime(orders_clean["order_date"]) >= pd.to_datetime(orders_clean["signup_date"])).all()

    # Unit economics per order (variable contribution BEFORE fixed night store cost allocation)
    gm = float(cost_sheet["gross_margin_on_goods"])
    pkg = float(cost_sheet["packaging_cost_per_order"])
    store_night_cost = float(cost_sheet["night_store_cost_per_store_per_night_inr"])

    orders_clean["net_revenue"] = gm * (orders_clean["gmv"] - orders_clean["discount"]) + orders_clean["delivery_fee"]
    orders_clean["packaging_cost"] = pkg
    orders_clean["cm_before_store"] = orders_clean["net_revenue"] - orders_clean["rider_cost_per_order"] - orders_clean["packaging_cost"]

    # Build complete night store-night calendar (16 night-enabled stores x 56 nights since launch)
    night_dates = pd.date_range("2026-09-28", "2026-11-22", freq="D").strftime("%Y-%m-%d")
    night_stores = stores.loc[stores["night_enabled"], ["store_id", "city"]].copy()
    store_nights = night_stores.assign(_k=1).merge(
        pd.DataFrame({"order_date": night_dates, "_k": 1}), on="_k"
    ).drop(columns=["_k"])
    assert len(store_nights) == 16 * 56 == 896

    sn_orders = (
        orders_clean.loc[orders_clean["since_launch"] & orders_clean["is_night"]]
        .groupby(["store_id", "order_date"], as_index=False)
        .agg(night_order_count=("order_id", "count"))
    )
    store_nights = store_nights.merge(sn_orders, on=["store_id", "order_date"], how="left")
    store_nights["night_order_count"] = store_nights["night_order_count"].fillna(0).astype(int)
    store_nights["fixed_store_cost"] = store_night_cost
    store_nights["week_num"] = ((pd.to_datetime(store_nights["order_date"]) - pd.Timestamp("2026-08-03")).dt.days // 7) + 1
    store_nights["launch_week"] = store_nights["week_num"] - 8
    store_nights["cost_per_order_if_active"] = np.where(
        store_nights["night_order_count"] > 0,
        store_nights["fixed_store_cost"] / store_nights["night_order_count"],
        np.nan,
    )

    n_zero_store_nights = int((store_nights["night_order_count"] == 0).sum())
    print(f"[STORE-NIGHTS] 16 night-enabled stores x {len(night_dates)} nights = {len(store_nights):,} store-nights")
    print(f"    Zero-order store-nights: {n_zero_store_nights:,} | Min orders/store-night: {store_nights['night_order_count'].min()} | Median: {store_nights['night_order_count'].median():.0f} | Max: {store_nights['night_order_count'].max()}")

    # Allocate store-night fixed cost onto active store-night orders (for drill-downs)
    # Note: overall margin calculations MUST always sum fixed_store_cost from store_nights directly so zero-order store-nights are never dropped!
    orders_clean = orders_clean.merge(
        store_nights[["store_id", "order_date", "cost_per_order_if_active"]],
        on=["store_id", "order_date"],
        how="left",
    )
    orders_clean["allocated_store_cost"] = np.where(
        orders_clean["since_launch"] & orders_clean["is_night"],
        orders_clean["cost_per_order_if_active"],
        0.0,
    )
    orders_clean.drop(columns=["cost_per_order_if_active", "city_clean", "store_city", "rider_city", "customer_city"], inplace=True)
    orders_clean["cm_after_store"] = orders_clean["cm_before_store"] - orders_clean["allocated_store_cost"]

    # Sanity check: sum of allocated store cost equals total fixed cost of active store-nights
    active_fixed = store_nights.loc[store_nights["night_order_count"] > 0, "fixed_store_cost"].sum()
    assert np.isclose(orders_clean["allocated_store_cost"].sum(), active_fixed, atol=1e-2)

    # Also check cancelled orders summary (kept separately for completeness / cancellation rate checks)
    cancelled_out = cancelled.copy()
    cancelled_out["city"] = cancelled_out["city_clean"]
    cancelled_out["order_date"] = cancelled_out["created_at_ist"].dt.strftime("%Y-%m-%d")
    cancelled_out["hour_ist"] = cancelled_out["created_at_ist"].dt.hour
    cancelled_out["hour_band"] = np.where(cancelled_out["hour_ist"] < 4, "night", "day")
    cancelled_out["since_launch"] = cancelled_out["created_at_ist"] >= LAUNCH_IST
    cancelled_out["week_num"] = ((cancelled_out["created_at_ist"] - DATASET_START_IST).dt.days // 7) + 1
    cancelled_out = cancelled_out.merge(exp[["customer_id", "experiment_group"]], on="customer_id", how="left")
    cancelled_out["created_at_ist"] = cancelled_out["created_at_ist"].dt.strftime("%Y-%m-%d %H:%M:%S")
    cancelled_out = cancelled_out[["order_id", "customer_id", "store_id", "rider_id", "city", "order_date", "created_at_ist",
                                   "hour_ist", "hour_band", "since_launch", "week_num", "source_system", "gmv", "discount",
                                   "delivery_fee", "promo_code", "promised_minutes", "experiment_group"]]

    # Format timestamps as ISO strings (IST local) for clean CSV & SQLite portability
    orders_out = orders_clean.copy()
    orders_out["created_at_ist"] = orders_out["created_at_ist"].dt.strftime("%Y-%m-%d %H:%M:%S")
    orders_out["refund_created_at_ist"] = orders_out["refund_created_at_ist"].dt.strftime("%Y-%m-%d %H:%M:%S").fillna("")
    orders_out["since_launch"] = orders_out["since_launch"].astype(int)
    orders_out["is_night"] = orders_out["is_night"].astype(int)
    orders_out["is_refunded"] = orders_out["is_refunded"].astype(int)
    orders_out["on_time"] = orders_out["on_time"].astype(int)
    orders_out["night_enabled"] = orders_out["night_enabled"].astype(int)

    out_cols = [
        "order_id", "customer_id", "store_id", "rider_id", "city", "night_enabled",
        "experiment_group", "signup_date", "source_system", "created_at", "created_at_ist",
        "order_date", "week_num", "launch_week", "hour_ist", "hour_band", "is_night", "since_launch",
        "gmv", "discount", "promo_code", "delivery_fee", "refund_amount", "is_refunded",
        "refund_created_at_ist", "net_gmv", "promised_minutes", "delivered_minutes", "on_time",
        "net_revenue", "rider_cost_per_order", "packaging_cost", "cm_before_store",
        "allocated_store_cost", "cm_after_store",
    ]
    orders_out = orders_out[out_cols]

    # Save CSVs
    orders_out.to_csv(OUT_DIR / "orders_clean.csv", index=False)
    store_nights.to_csv(OUT_DIR / "store_nights.csv", index=False)
    cancelled_out.to_csv(OUT_DIR / "orders_cancelled.csv", index=False)

    # Save SQLite DB for SQL cross-verification & bonus "ask the data" tab
    db_path = OUT_DIR / "zippto.db"
    if db_path.exists():
        db_path.unlink()
    with sqlite3.connect(db_path) as conn:
        orders_out.to_sql("orders_clean", conn, index=False)
        store_nights.to_sql("store_nights", conn, index=False)
        cancelled_out.to_sql("orders_cancelled", conn, index=False)
        customers.to_sql("customers", conn, index=False)
        stores.to_sql("stores", conn, index=False)
        riders.to_sql("riders", conn, index=False)
        exp.to_sql("experiment_assignment", conn, index=False)
        rider_cost.to_sql("cost_rider_by_hour", conn, index=False)
        # Save minimal raw audit metadata table for Q10/Q11 SQL reproducibility
        raw_meta = pd.DataFrame([{
            "raw_rows": n_raw,
            "raw_utc_rows": n_utc_raw,
            "raw_exact_dups": n_exact_raw_dups,
            "dup_rows_removed": n_dup_oid,
            "test_rows_raw": n_test_raw,
            "test_rows_removed_after_dedup": n_test_dedup,
            "refund_rows_linked": len(refunds),
            "cancelled_rows_excluded": len(cancelled),
            "clean_delivered_rows": len(orders_out),
        }])
        raw_meta.to_sql("cleaning_audit_log", conn, index=False)

        # Indexes for fast dashboard / query execution
        conn.execute("CREATE INDEX idx_orders_launch_band ON orders_clean(since_launch, hour_band, city)")
        conn.execute("CREATE INDEX idx_orders_customer ON orders_clean(customer_id)")
        conn.execute("CREATE INDEX idx_orders_store_date ON orders_clean(store_id, order_date)")
        conn.execute("CREATE INDEX idx_orders_exp ON orders_clean(experiment_group, since_launch, hour_band)")

    print("\n" + "=" * 80)
    print("ALL ASSERTIONS PASSED (ANOMALIES FIXED + CLEAN BASELINES VERIFIED)")
    print(f"Saved: {OUT_DIR / 'orders_clean.csv'} ({len(orders_out):,} rows)")
    print(f"Saved: {OUT_DIR / 'store_nights.csv'} ({len(store_nights):,} rows)")
    print(f"Saved: {OUT_DIR / 'orders_cancelled.csv'} ({len(cancelled_out):,} rows)")
    print(f"Saved: {db_path}")
    print("=" * 80)


if __name__ == "__main__":
    main()
