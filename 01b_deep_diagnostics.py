"""
Phase 1b: Targeted Deep-Dive Diagnostics (Read-Only)
Follows up on every anomaly flagged in 01_data_audit.py without modifying raw files.
"""

from pathlib import Path
import pandas as pd
import numpy as np

DATA_DIR = Path(__file__).resolve().parent
pd.set_option("display.max_columns", 30)
pd.set_option("display.width", 160)
pd.set_option("display.max_colwidth", 60)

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


def section(title: str) -> None:
    print("\n" + "=" * 90)
    print(title)
    print("=" * 90)


def parse_created_at_ist_readonly(df: pd.DataFrame) -> pd.Series:
    """Parse legacy_pos (UTC 'Z') and app (naive IST) into tz-aware IST for inspection."""
    is_utc = df["created_at"].str.endswith("Z")
    out = pd.Series(pd.NaT, index=df.index, dtype="datetime64[us, Asia/Kolkata]")
    out.loc[is_utc] = pd.to_datetime(df.loc[is_utc, "created_at"], utc=True).dt.tz_convert("Asia/Kolkata")
    out.loc[~is_utc] = pd.to_datetime(df.loc[~is_utc, "created_at"], format="%Y-%m-%d %H:%M:%S").dt.tz_localize("Asia/Kolkata")
    return out


def main() -> None:
    orders = pd.read_csv(DATA_DIR / "orders.csv", low_memory=False)
    customers = pd.read_csv(DATA_DIR / "customers.csv", low_memory=False)
    stores = pd.read_csv(DATA_DIR / "stores.csv", low_memory=False)
    riders = pd.read_csv(DATA_DIR / "riders.csv", low_memory=False)

    # ------------------------------------------------------------------
    # A. TIMESTAMP PARSING & HOURLY PROFILE CHECK (RAW vs IST-CONVERTED)
    # ------------------------------------------------------------------
    section("A. TIMESTAMP PARSING & HOURLY PROFILE (RAW vs IST)")
    is_utc = orders["created_at"].str.endswith("Z")
    print(f"Rows ending with 'Z' (UTC format): {is_utc.sum():,}")
    print(f"Rows with source_system == 'legacy_pos': {(orders['source_system'] == 'legacy_pos').sum():,}")
    print(f"Mismatch between endsWith('Z') and source_system=='legacy_pos': {(is_utc != (orders['source_system'] == 'legacy_pos')).sum():,}")

    ts_ist = parse_created_at_ist_readonly(orders)
    raw_hour = pd.Series(np.nan, index=orders.index)
    raw_hour.loc[is_utc] = pd.to_datetime(orders.loc[is_utc, "created_at"], utc=True).dt.hour
    raw_hour.loc[~is_utc] = pd.to_datetime(orders.loc[~is_utc, "created_at"], format="%Y-%m-%d %H:%M:%S").dt.hour

    tmp = orders.assign(ts_ist=ts_ist, raw_hr=raw_hour.astype(int), ist_hr=ts_ist.dt.hour)
    launch = pd.Timestamp("2026-09-28 00:00:00", tz="Asia/Kolkata")
    tmp["period"] = np.where(tmp["ts_ist"] < launch, "pre_launch", "post_launch")

    print(f"\nNull ts_ist after dual-format parse: {ts_ist.isna().sum():,}")
    print(f"IST date range (all rows): {ts_ist.min()} to {ts_ist.max()}")
    print("\nIST date range by source_system:")
    print(tmp.groupby("source_system")["ts_ist"].agg(["count", "min", "max"]).to_string())

    print("\nCheck raw hour vs IST hour (% within source_system) — PRE-LAUNCH (before 2026-09-28 IST):")
    pre = tmp[tmp["period"] == "pre_launch"]
    pre_cmp = pd.DataFrame({
        "legacy_pos_RAW_hr%": pre[pre["source_system"] == "legacy_pos"]["raw_hr"].value_counts(normalize=True) * 100,
        "legacy_pos_IST_hr%": pre[pre["source_system"] == "legacy_pos"]["ist_hr"].value_counts(normalize=True) * 100,
        "app_RAW_IST_hr%": pre[pre["source_system"] == "app"]["ist_hr"].value_counts(normalize=True) * 100,
        "legacy_pos_IST_cnt": pre[pre["source_system"] == "legacy_pos"]["ist_hr"].value_counts(),
        "app_IST_cnt": pre[pre["source_system"] == "app"]["ist_hr"].value_counts(),
    }).fillna(0).sort_index()
    print(pre_cmp.round(2).to_string())

    print("\nCheck IST hour distribution — POST-LAUNCH (on/after 2026-09-28 IST):")
    post = tmp[tmp["period"] == "post_launch"]
    post_cmp = pd.DataFrame({
        "legacy_pos_RAW_hr%": post[post["source_system"] == "legacy_pos"]["raw_hr"].value_counts(normalize=True) * 100,
        "legacy_pos_IST_hr%": post[post["source_system"] == "legacy_pos"]["ist_hr"].value_counts(normalize=True) * 100,
        "app_RAW_IST_hr%": post[post["source_system"] == "app"]["ist_hr"].value_counts(normalize=True) * 100,
        "legacy_pos_IST_cnt": post[post["source_system"] == "legacy_pos"]["ist_hr"].value_counts(),
        "app_IST_cnt": post[post["source_system"] == "app"]["ist_hr"].value_counts(),
    }).fillna(0).sort_index()
    print(post_cmp.round(2).to_string())

    # Check pre-launch night orders (00:00-04:00 IST)
    pre_night = pre[(pre["ist_hr"] >= 0) & (pre["ist_hr"] < 4)]
    print(f"\nPre-launch orders in 00:00-04:00 IST window: {len(pre_night):,}")
    if len(pre_night) > 0:
        print(pre_night.head(5).to_string())

    # Check if night orders (00:00-04:00 IST) occur in non-night-enabled stores
    tmp_s = tmp.merge(stores[["store_id", "night_enabled"]], on="store_id", how="left")
    post_night = tmp_s[(tmp_s["period"] == "post_launch") & (tmp_s["ist_hr"] < 4)]
    print("\nPost-launch 00:00-04:00 IST orders by store night_enabled:")
    print(post_night.groupby(["night_enabled", "status"]).size().unstack(fill_value=0).to_string())
    non_ne_night = post_night[~post_night["night_enabled"]]
    if len(non_ne_night) > 0:
        print("Sample post-launch night orders at night_enabled=False stores:")
        print(non_ne_night[["order_id", "customer_id", "store_id", "created_at", "source_system", "status", "gmv", "is_test"]].head(8).to_string())

    # Check orders outside 16 weeks (2026-08-03 00:00 IST to 2026-11-23 00:00 IST)
    start_16w = pd.Timestamp("2026-08-03 00:00:00", tz="Asia/Kolkata")
    end_16w = pd.Timestamp("2026-11-23 00:00:00", tz="Asia/Kolkata")
    print(f"\nOrders before {start_16w}: {(ts_ist < start_16w).sum():,}")
    print(f"Orders on/after {end_16w}: {(ts_ist >= end_16w).sum():,}")
    if (ts_ist >= end_16w).sum() > 0:
        print("Sample orders on/after 2026-11-23 IST:")
        print(tmp[tmp["ts_ist"] >= end_16w][["order_id", "created_at", "ts_ist", "source_system", "status", "is_test"]].head(5).to_string())

    # ------------------------------------------------------------------
    # B. DUPLICATE DEEP-DIVE (EXACT vs NORMALIZED)
    # ------------------------------------------------------------------
    section("B. DUPLICATE DEEP-DIVE (WHY 3,702 > 1,133?)")
    norm = orders.copy()
    norm["city_norm"] = norm["city"].str.strip().str.lower().map(CITY_MAP)
    norm["ts_ist"] = ts_ist

    # Check which columns actually differ within duplicate order_id groups
    dup_oids = norm.loc[norm.duplicated(subset=["order_id"], keep=False), "order_id"].unique()
    print(f"Distinct order_ids with >1 row: {len(dup_oids):,}")
    dup_sub = norm[norm["order_id"].isin(dup_oids)]

    # Raw column differences
    print("\nNumber of duplicate order_ids that differ on each RAW column:")
    raw_cols = [c for c in orders.columns if c != "order_id"]
    for c in raw_cols:
        n_diff = dup_sub.groupby("order_id")[c].nunique(dropna=False).gt(1).sum()
        if n_diff > 0:
            print(f"  {c:20s}: {n_diff:,} order_ids differ")

    print("\nNumber of duplicate order_ids that differ on NORMALIZED fields:")
    norm_cols = ["customer_id", "store_id", "rider_id", "city_norm", "ts_ist", "source_system", "status",
                 "gmv", "discount", "delivery_fee", "promo_code", "promised_minutes", "delivered_minutes", "is_test"]
    for c in norm_cols:
        n_diff = dup_sub.groupby("order_id")[c].nunique(dropna=False).gt(1).sum()
        if n_diff > 0:
            print(f"  {c:20s}: {n_diff:,} order_ids differ")

    # Check duplicate row counts excluding raw city/created_at/source_system
    biz_cols = ["order_id", "customer_id", "store_id", "rider_id", "city_norm", "ts_ist", "status",
                "gmv", "discount", "delivery_fee", "promo_code", "promised_minutes", "delivered_minutes", "is_test"]
    n_biz_dups = norm.duplicated(subset=biz_cols, keep="first").sum()
    n_oid_dups = norm.duplicated(subset=["order_id"], keep="first").sum()
    print(f"\nExtra duplicate rows matching ALL business fields (city_norm + ts_ist): {n_biz_dups:,}")
    print(f"Extra duplicate rows matching order_id alone: {n_oid_dups:,}")

    # Copy-count distribution by order_id
    print("\nCopy-count distribution by order_id:")
    print(orders.groupby("order_id").size().value_counts().sort_index().to_string())

    # Overlap between duplicates and is_test / status
    dup_extra_oid = norm[norm.duplicated(subset=["order_id"], keep="first")]
    print("\nExtra duplicate rows (order_id) by status x is_test:")
    print(pd.crosstab(dup_extra_oid["status"], dup_extra_oid["is_test"], margins=True).to_string())

    # Check which order_id patterns differ between raw dup copies (e.g., exact vs city-only vs ts/source_system)
    def dup_reason(g: pd.DataFrame) -> str:
        diffs = []
        if g["city"].nunique() > 1:
            diffs.append("city_spelling")
        if g["created_at"].nunique() > 1 or g["source_system"].nunique() > 1:
            diffs.append("source_system_and_ts_format")
        other = [c for c in ["customer_id", "store_id", "rider_id", "status", "gmv", "discount", "delivery_fee",
                              "promo_code", "promised_minutes", "delivered_minutes", "is_test"]
                 if g[c].nunique(dropna=False) > 1]
        if other:
            diffs.append("OTHER:" + ",".join(other))
        return "exact_identical" if not diffs else " + ".join(diffs)

    reasons = dup_sub.groupby("order_id").apply(dup_reason, include_groups=False)
    print("\nBreakdown of the 3,702 duplicate order_id groups by what differs:")
    print(reasons.value_counts().to_string())

    # ------------------------------------------------------------------
    # C. TEST ORDERS CHECK
    # ------------------------------------------------------------------
    section("C. TEST ORDERS & PREFIX CHECK")
    orders["_oid_prefix"] = orders["order_id"].str[0]
    print("order_id first character vs is_test:")
    print(pd.crosstab(orders["_oid_prefix"], orders["is_test"], margins=True).to_string())
    print("\nis_test vs (customer_id == 'C_TEST_QA'):")
    print(pd.crosstab(orders["is_test"], orders["customer_id"] == "C_TEST_QA", margins=True).to_string())
    print("\nis_test vs gmv == 1.0:")
    print(pd.crosstab(orders["is_test"], orders["gmv"] == 1.0, margins=True).to_string())
    print("\nis_test rows summary (gmv, status, source_system):")
    print(orders[orders["is_test"]].groupby(["status", "source_system"])["gmv"].agg(["count", "min", "max"]).to_string())
    print("\nis_test rows with duplicates (order_id):")
    print(orders[orders["is_test"]].duplicated(subset=["order_id"], keep="first").sum())
    print("\nCheck if any REFUNDED order_id starts with 'T' or has is_test==True:")
    print(((orders["status"] == "REFUNDED") & (orders["order_id"].str.startswith("T") | orders["is_test"])).sum())
    # Non-test rows with unusually low GMV
    low_gmv = orders[(~orders["is_test"]) & (orders["status"] != "REFUNDED") & (orders["gmv"] < 50)]
    print(f"\nNon-test, non-REFUNDED rows with gmv < 50: {len(low_gmv):,}")
    if len(low_gmv) > 0:
        print(low_gmv.head(5).to_string())

    # ------------------------------------------------------------------
    # D. REFUNDED ROWS LINKAGE CHECK (STRIP '-R')
    # ------------------------------------------------------------------
    section("D. REFUNDED ROW LINKAGE (STRIPPING '-R' SUFFIX)")
    ref = norm[norm["status"] == "REFUNDED"].copy()
    deliv = norm[norm["status"] == "DELIVERED"].copy()
    canc = norm[norm["status"] == "CANCELLED"].copy()

    print(f"All REFUNDED order_ids end with '-R': {ref['order_id'].str.endswith('-R').all()} ({ref['order_id'].str.endswith('-R').sum():,}/{len(ref):,})")
    ref["base_order_id"] = ref["order_id"].str.removesuffix("-R")
    deliv_dedup = deliv.drop_duplicates(subset=["order_id"])
    canc_dedup = canc.drop_duplicates(subset=["order_id"])
    ref_dedup = ref.drop_duplicates(subset=["order_id"])

    in_deliv = ref_dedup["base_order_id"].isin(deliv_dedup["order_id"])
    in_canc = ref_dedup["base_order_id"].isin(canc_dedup["order_id"])
    print(f"Unique REFUNDED rows (after order_id dedup): {len(ref_dedup):,}")
    print(f"  base_order_id matches DELIVERED: {in_deliv.sum():,}")
    print(f"  base_order_id matches CANCELLED: {in_canc.sum():,}")
    print(f"  base_order_id unmatched: {(~in_deliv & ~in_canc).sum():,}")
    print(f"  Multiple refunds for same base_order_id: {ref_dedup.duplicated(subset=['base_order_id']).sum():,}")

    # Compare refund amount vs delivered GMV, timestamp, customer_id, store_id
    rj = ref_dedup.merge(
        deliv_dedup[["order_id", "customer_id", "store_id", "city_norm", "ts_ist", "gmv", "discount", "delivery_fee", "is_test"]],
        left_on="base_order_id",
        right_on="order_id",
        how="left",
        suffixes=("_ref", "_deliv"),
    )
    rj["refund_pct_of_gmv"] = (-rj["gmv_ref"]) / rj["gmv_deliv"] * 100
    rj["ts_diff_min"] = (rj["ts_ist_ref"] - rj["ts_ist_deliv"]).dt.total_seconds() / 60
    print("\nRefund % of parent delivered GMV:")
    print(rj["refund_pct_of_gmv"].describe(percentiles=[0.01, 0.25, 0.5, 0.75, 0.99]).round(2).to_string())
    print(f"Full refunds (abs(gmv_ref) == gmv_deliv): {(np.isclose(-rj['gmv_ref'], rj['gmv_deliv'], atol=0.02)).sum():,}")
    print(f"Refunds exceeding parent GMV: {(-rj['gmv_ref'] > rj['gmv_deliv'] + 0.01).sum():,}")
    print(f"Refund timestamp == parent delivered timestamp: {(rj['ts_diff_min'] == 0).sum():,} / {len(rj):,}")
    print(f"Refund customer_id matches parent: {(rj['customer_id_ref'] == rj['customer_id_deliv']).sum():,} / {len(rj):,}")
    print(f"Refund store_id matches parent: {(rj['store_id_ref'] == rj['store_id_deliv']).sum():,} / {len(rj):,}")
    print(f"Refunds linked to is_test==True orders: {rj['is_test_deliv'].fillna(False).sum():,}")

    # Check if refund timestamp differs from parent, show summary
    if (rj["ts_diff_min"] != 0).any():
        print("\nts_diff_min (refund - delivered) summary:")
        print(rj["ts_diff_min"].describe().round(2).to_string())

    # ------------------------------------------------------------------
    # E. DIMENSION & BUSINESS-RULE CHECKS
    # ------------------------------------------------------------------
    section("E. DIMENSION CONSISTENCY & BUSINESS RULES")
    # Riders city vs stores city
    o_r = norm.merge(riders.rename(columns={"city": "rider_city"}), on="rider_id", how="left")
    print("orders.city_norm vs riders.city mismatches:", (o_r["city_norm"] != o_r["rider_city"]).sum())
    o_c = norm.merge(customers.rename(columns={"city": "cust_city"}), on="customer_id", how="left")
    print("orders.city_norm vs customers.city mismatches (excl. C_TEST_QA):", ((o_c["customer_id"] != "C_TEST_QA") & (o_c["city_norm"] != o_c["cust_city"])).sum())

    # promised_minutes == 10 vs 15
    print("\npromised_minutes by hour band (IST) on post-launch non-test DELIVERED:")
    post_del = norm[(norm["status"] == "DELIVERED") & (~norm["is_test"]) & (norm["ts_ist"] >= launch)].copy()
    post_del["is_night"] = post_del["ts_ist"].dt.hour < 4
    print(pd.crosstab(post_del["is_night"], post_del["promised_minutes"], margins=True).to_string())

    # promo_code vs discount & night/day
    print("\npromo_code vs discount summary (non-test DELIVERED, deduped):")
    nt_del = norm[(norm["status"] == "DELIVERED") & (~norm["is_test"])].drop_duplicates(subset=["order_id"]).copy()
    nt_del["is_night"] = nt_del["ts_ist"].dt.hour < 4
    print(nt_del.groupby("promo_code", dropna=False)["discount"].agg(["count", "min", "median", "max"]).to_string())
    print("\npromo_code by is_night (all 16 weeks, non-test DELIVERED):")
    print(pd.crosstab(nt_del["promo_code"].fillna("<NONE>"), nt_del["is_night"], margins=True).to_string())

    # discount > gmv check on non-test orders
    print(f"\nNon-test DELIVERED orders with discount > gmv: {(nt_del['discount'] > nt_del['gmv']).sum():,}")
    print(f"Non-test DELIVERED orders with delivery_fee by is_night & post_launch:")
    nt_del["post_launch"] = nt_del["ts_ist"] >= launch
    print(pd.crosstab([nt_del["post_launch"], nt_del["is_night"]], nt_del["delivery_fee"], margins=True).to_string())

    # Check discount / gmv on NIGHT15 and SAVE15
    print("\nCity spelling breakdown across orders (raw -> canonical):")
    print(orders.assign(city_norm=norm["city_norm"]).groupby(["city_norm", "city"]).size().to_string())

    # Check customer signup dates
    c_dt = pd.to_datetime(customers["signup_date"])
    print(f"\ncustomers.signup_date range: {c_dt.min().date()} to {c_dt.max().date()}")
    print(f"Orders placed BEFORE customer signup_date: {(pd.to_datetime(o_c.loc[o_c['customer_id'] != 'C_TEST_QA', 'ts_ist'].dt.date) < pd.to_datetime(o_c.loc[o_c['customer_id'] != 'C_TEST_QA', 'signup_date'])).sum():,}")


if __name__ == "__main__":
    main()
