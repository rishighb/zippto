"""
Phase 1: Raw Data Profiling & Discovery Audit
Read-only diagnostic checks on all Zippto Night Owl extract files.
No rows are modified or dropped here.
"""

from pathlib import Path
import pandas as pd
import numpy as np

DATA_DIR = Path(__file__).resolve().parent

pd.set_option("display.max_columns", 30)
pd.set_option("display.width", 160)
pd.set_option("display.max_colwidth", 60)

def section(title: str) -> None:
    print("\n" + "=" * 90)
    print(title)
    print("=" * 90)


def main() -> None:
    # Load raw files as-is (keep string columns raw before coercion)
    orders = pd.read_csv(DATA_DIR / "orders.csv", low_memory=False)
    customers = pd.read_csv(DATA_DIR / "customers.csv", low_memory=False)
    stores = pd.read_csv(DATA_DIR / "stores.csv", low_memory=False)
    riders = pd.read_csv(DATA_DIR / "riders.csv", low_memory=False)
    exp = pd.read_csv(DATA_DIR / "experiment_assignment.csv", low_memory=False)
    rider_cost = pd.read_csv(DATA_DIR / "cost_rider_by_hour.csv")

    tables = {
        "orders": (orders, "order_id"),
        "customers": (customers, "customer_id"),
        "stores": (stores, "store_id"),
        "riders": (riders, "rider_id"),
        "experiment_assignment": (exp, "customer_id"),
        "cost_rider_by_hour": (rider_cost, "hour"),
    }

    # ------------------------------------------------------------------
    # 1. STRUCTURE & GRAIN CHECK
    # ------------------------------------------------------------------
    section("1. STRUCTURE & GRAIN CHECK")
    for name, (df, key) in tables.items():
        n_rows, n_cols = df.shape
        n_unique_key = df[key].nunique(dropna=False) if key in df.columns else None
        exact_dups = df.duplicated(keep=False).sum()
        exact_dup_extra = df.duplicated(keep="first").sum()
        key_dups_extra = df.duplicated(subset=[key], keep="first").sum() if key in df.columns else None
        print(f"\n--- {name} ---")
        print(f"Shape: {n_rows:,} rows x {n_cols} cols")
        print(f"Primary key candidate '{key}': {n_unique_key:,} unique | extra key-dups: {key_dups_extra:,}")
        print(f"Exact full-row duplicates: {exact_dup_extra:,} extra rows ({exact_dups:,} rows involved in dup groups)")
        print("Dtypes & Null counts:")
        summary = pd.DataFrame({
            "dtype": df.dtypes.astype(str),
            "nulls": df.isna().sum(),
            "null_pct": (df.isna().mean() * 100).round(2),
            "n_unique": df.nunique(dropna=False),
        })
        print(summary.to_string())

    print("\n--- orders.csv head(5) ---")
    print(orders.head(5).to_string())

    print("\n--- Deep-dive on orders duplicate breakdown ---")
    exact_dup_mask = orders.duplicated(keep="first")
    print(f"Exact full-row duplicate extra rows: {exact_dup_mask.sum():,}")
    print(f"Key-level (order_id) duplicate extra rows: {orders.duplicated(subset=['order_id'], keep='first').sum():,}")
    print(f"Key-level (order_id, status) duplicate extra rows: {orders.duplicated(subset=['order_id', 'status'], keep='first').sum():,}")
    print("\nDuplicate extra rows by status (exact full-row):")
    print(orders.loc[exact_dup_mask, "status"].value_counts(dropna=False).to_string())
    print("\nDuplicate extra rows by (order_id, status):")
    os_dup_mask = orders.duplicated(subset=["order_id", "status"], keep="first")
    print(orders.loc[os_dup_mask, "status"].value_counts(dropna=False).to_string())

    # Show difference between exact dup and (order_id, status) dup if any
    diff_mask = os_dup_mask & ~exact_dup_mask
    print(f"\nRows that share (order_id, status) but are NOT exact full-row duplicates: {diff_mask.sum():,}")
    if diff_mask.sum() > 0:
        sample_oids = orders.loc[diff_mask, "order_id"].unique()[:3]
        print("Sample (order_id, status) non-exact duplicate groups:")
        print(orders[orders["order_id"].isin(sample_oids)].sort_values(["order_id", "status"]).to_string())

    # Also check exact duplicate counts distribution (how many copies?)
    dup_grp_sizes = orders.groupby(list(orders.columns), dropna=False).size()
    print("\nFull-row copy-count distribution:")
    print(dup_grp_sizes.value_counts().sort_index().to_string())

    # Sample exact duplicate rows
    exact_any_mask = orders.duplicated(keep=False)
    sample_exact_oids = orders.loc[exact_any_mask, "order_id"].unique()[:3]
    print("\nSample exact duplicate groups (3 order_ids):")
    print(orders[orders["order_id"].isin(sample_exact_oids)].sort_values(["order_id", "status"]).to_string())

    # Check other non-exact order_id duplicates (same order_id, different status)
    oid_any = orders.duplicated(subset=["order_id"], keep=False)
    oid_status_counts = orders.loc[oid_any].groupby("order_id")["status"].nunique()
    print(f"\norder_ids appearing multiple times: {oid_status_counts.size:,}")
    print(f"  - with 1 distinct status: {(oid_status_counts == 1).sum():,}")
    print(f"  - with >1 distinct statuses: {(oid_status_counts > 1).sum():,}")
    if (oid_status_counts > 1).sum() > 0:
        multi_status_combos = (
            orders.loc[orders["order_id"].isin(oid_status_counts[oid_status_counts > 1].index)]
            .groupby("order_id")["status"]
            .apply(lambda s: " + ".join(sorted(s.unique())))
            .value_counts()
        )
        print("Status combinations for multi-status order_ids:")
        print(multi_status_combos.to_string())

    # ------------------------------------------------------------------
    # 2. CATEGORICAL HYGIENE
    # ------------------------------------------------------------------
    section("2. CATEGORICAL HYGIENE (value_counts dropna=False)")
    for name, df in [("orders", orders), ("customers", customers), ("stores", stores), ("riders", riders), ("experiment_assignment", exp)]:
        print(f"\n--- {name} ---")
        cat_cols = [c for c in df.columns if df[c].dtype == "object" or str(df[c].dtype) == "str" or df[c].dtype == "bool" or df[c].nunique(dropna=False) <= 20]
        for c in cat_cols:
            if c in {"order_id", "customer_id", "rider_id", "order_ts", "placed_ts", "created_at", "timestamp", "signup_date", "signup_ts", "join_date"}:
                continue
            if df[c].nunique(dropna=False) > 40:
                print(f"  [{c}] ({df[c].nunique(dropna=False)} unique) — top 10:")
                print(df[c].value_counts(dropna=False).head(10).to_string())
            else:
                print(f"  [{c}] ({df[c].nunique(dropna=False)} unique):")
                vc = df[c].value_counts(dropna=False)
                # repr shows leading/trailing whitespace
                for val, cnt in vc.items():
                    print(f"    {repr(val):25s}: {cnt:,}")

    # ------------------------------------------------------------------
    # 3. REFERENTIAL INTEGRITY
    # ------------------------------------------------------------------
    section("3. REFERENTIAL INTEGRITY & STATUS LINKAGE")
    for fk, dim_df, pk, dim_name in [
        ("customer_id", customers, "customer_id", "customers"),
        ("store_id", stores, "store_id", "stores"),
        ("rider_id", riders, "rider_id", "riders"),
        ("customer_id", exp, "customer_id", "experiment_assignment"),
    ]:
        if fk not in orders.columns:
            continue
        non_null = orders[fk].dropna()
        missing_in_dim = ~non_null.isin(dim_df[pk])
        n_miss_rows = missing_in_dim.sum()
        n_miss_ids = non_null[missing_in_dim].nunique()
        print(f"\norders.{fk} -> {dim_name}.{pk}:")
        print(f"  Null FK rows: {orders[fk].isna().sum():,}")
        print(f"  Orphan FK rows (non-null, not in dim): {n_miss_rows:,} ({n_miss_ids:,} distinct IDs)")
        if n_miss_rows > 0:
            print("  Orphan rows by status:", orders.loc[non_null.index[missing_in_dim], "status"].value_counts(dropna=False).to_dict())
            print("  Sample orphan rows:")
            print(orders.loc[non_null.index[missing_in_dim]].head(5).to_string())

    # Check customers <-> experiment_assignment
    cust_not_in_exp = ~customers["customer_id"].isin(exp["customer_id"])
    exp_not_in_cust = ~exp["customer_id"].isin(customers["customer_id"])
    print(f"\ncustomers not in experiment_assignment: {cust_not_in_exp.sum():,}")
    print(f"experiment_assignment not in customers: {exp_not_in_cust.sum():,}")

    # Check customer city vs store city vs order city mismatches (after basic strip/lower note? No, raw first!)
    if "city" in orders.columns and "city" in stores.columns:
        o_s = orders.merge(stores[["store_id", "city"]].rename(columns={"city": "store_city"}), on="store_id", how="left")
        print("\nRaw orders.city vs stores.city cross-tab (rows):")
        print(pd.crosstab(o_s["city"].fillna("<NA>"), o_s["store_city"].fillna("<NA>")).to_string())

    # Check REFUNDED linkage to DELIVERED / CANCELLED
    print("\n--- Order ID linkage across statuses ---")
    delivered_ids = set(orders.loc[orders["status"] == "DELIVERED", "order_id"])
    refunded_ids = set(orders.loc[orders["status"] == "REFUNDED", "order_id"])
    cancelled_ids = set(orders.loc[orders["status"] == "CANCELLED", "order_id"])
    print(f"Distinct order_ids: DELIVERED={len(delivered_ids):,}, REFUNDED={len(refunded_ids):,}, CANCELLED={len(cancelled_ids):,}")
    print(f"REFUNDED order_ids in DELIVERED: {len(refunded_ids & delivered_ids):,}")
    print(f"REFUNDED order_ids in CANCELLED: {len(refunded_ids & cancelled_ids):,}")
    print(f"REFUNDED order_ids NOT in DELIVERED: {len(refunded_ids - delivered_ids):,}")
    print(f"CANCELLED order_ids in DELIVERED: {len(cancelled_ids & delivered_ids):,}")
    if refunded_ids:
        sample_ref = sorted(refunded_ids & delivered_ids)[:3]
        print("\nSample DELIVERED + REFUNDED pairs:")
        print(orders[orders["order_id"].isin(sample_ref)].sort_values(["order_id", "status"]).to_string())
    if refunded_ids - delivered_ids:
        sample_orph_ref = sorted(refunded_ids - delivered_ids)[:5]
        print("\nSample orphan REFUNDED rows (not in DELIVERED):")
        print(orders[orders["order_id"].isin(sample_orph_ref)].to_string())

    # ------------------------------------------------------------------
    # 4. NUMERIC SANITY BY STATUS
    # ------------------------------------------------------------------
    section("4. NUMERIC SANITY BY STATUS")
    num_cols = orders.select_dtypes(include=[np.number]).columns.tolist()
    print(f"Numeric columns in orders: {num_cols}")
    for c in num_cols:
        print(f"\n--- {c} by status ---")
        grp = orders.groupby("status", dropna=False)[c].agg(
            count="count",
            nulls=lambda s: s.isna().sum(),
            min="min",
            p01=lambda s: s.quantile(0.01) if s.notna().any() else np.nan,
            median="median",
            p99=lambda s: s.quantile(0.99) if s.notna().any() else np.nan,
            max="max",
            neg_cnt=lambda s: (s < 0).sum(),
            zero_cnt=lambda s: (s == 0).sum(),
        )
        print(grp.to_string())

    # Check if is_test column exists or test customer/store patterns
    print("\n--- Check for potential test-order indicators ---")
    for col in orders.columns:
        if "test" in col.lower() or "flag" in col.lower() or "internal" in col.lower():
            print(f"orders.{col}: {orders[col].value_counts(dropna=False).to_dict()}")
    for col in customers.columns:
        if "test" in col.lower() or "flag" in col.lower() or "internal" in col.lower() or "email" in col.lower():
            print(f"customers.{col}: {customers[col].value_counts(dropna=False).head(10).to_dict()}")
    # Pattern checks on IDs and text
    for col in ["order_id", "customer_id", "store_id", "rider_id", "promo_code"]:
        if col in orders.columns:
            s = orders[col].astype(str)
            mask = s.str.contains("test|qa|dummy|demo|internal|debug|staff", case=False, na=False)
            print(f"orders.{col} matching test/qa/dummy/demo/internal/debug/staff: {mask.sum():,}")
            if mask.sum() > 0:
                print("  Sample values:", orders.loc[mask, col].value_counts().head(10).to_dict())

    # Check customers table columns and sample
    print("\n--- customers.csv head(5) ---")
    print(customers.head(5).to_string())
    print("\n--- riders.csv head(5) ---")
    print(riders.head(5).to_string())
    print("\n--- experiment_assignment.csv head(5) ---")
    print(exp.head(5).to_string())

    # ------------------------------------------------------------------
    # 5. TIMESTAMP & DOMAIN LOGIC CHECK
    # ------------------------------------------------------------------
    section("5. TIMESTAMP & DOMAIN LOGIC CHECK")
    ts_cols = [c for c in orders.columns if any(k in c.lower() for k in ["ts", "time", "date", "created", "placed"])]
    print(f"Timestamp-like columns in orders: {ts_cols}")
    for c in ts_cols:
        print(f"\n--- {c} raw format patterns ---")
        s = orders[c].dropna().astype(str)
        print("Sample values (first 10):", s.head(10).tolist())
        # Categorize regex patterns
        def fmt_pat(x: str) -> str:
            if x.endswith("Z"):
                return "ends_with_Z"
            if "+" in x[10:] or (x.count("-") > 2):
                return "has_offset"
            if "T" in x:
                return "ISO_T_naive"
            return "space_or_other_naive"
        pats = s.map(fmt_pat)
        print("Format counts:")
        print(pats.value_counts().to_string())
        if "source_system" in orders.columns:
            print(f"\nCross-tab of source_system x {c} format:")
            print(pd.crosstab(orders["source_system"].fillna("<NA>"), pats.reindex(orders.index).fillna("<NA>")).to_string())

    # Parse raw timestamp (without TZ conversion) to inspect raw hour distribution by source_system
    if ts_cols and "source_system" in orders.columns:
        tc = ts_cols[0]
        raw_dt = pd.to_datetime(orders[tc], errors="coerce")
        print(f"\nUnparseable {tc} count: {raw_dt.isna().sum():,} (raw nulls: {orders[tc].isna().sum():,})")
        print(f"\nRaw (unconverted) date range of {tc}: {raw_dt.min()} to {raw_dt.max()}")
        print(f"\nRaw (unconverted) date range by source_system:")
        print(orders.assign(_dt=raw_dt).groupby("source_system", dropna=False)["_dt"].agg(["count", "min", "max"]).to_string())

        # Hourly distribution (raw hour) by source_system and pre-launch vs post-launch
        tmp = orders.assign(_dt=raw_dt, _hr=raw_dt.dt.hour)
        print("\nRaw (unconverted) hour distribution by source_system (% within source_system):")
        ct_pct = pd.crosstab(tmp["_hr"], tmp["source_system"].fillna("<NA>"), normalize="columns") * 100
        print(ct_pct.round(2).to_string())

        print("\nRaw (unconverted) hour distribution by source_system (COUNTS):")
        ct_cnt = pd.crosstab(tmp["_hr"], tmp["source_system"].fillna("<NA>"))
        print(ct_cnt.to_string())

        # Check pre-launch (before 2026-09-28) vs post-launch (>= 2026-09-28) by source_system & raw hour
        cutoff = pd.Timestamp("2026-09-28", tz=raw_dt.dt.tz) if raw_dt.dt.tz is not None else pd.Timestamp("2026-09-28")
        tmp["_period"] = np.where(tmp["_dt"] < cutoff, "pre_launch", "post_launch")
        print("\nNote: naive pd.to_datetime coerced 'app' rows to NaT (see Unparseable count above).")
        print("See 01b_deep_diagnostics.py for full dual-format IST hourly profiles.")
        print("\nRaw (unconverted) hour distribution BEFORE 2026-09-28 by source_system (COUNTS):")
        pre = tmp[tmp["_period"] == "pre_launch"]
        print(pd.crosstab(pre["_hr"], pre["source_system"].fillna("<NA>")).to_string())

        print("\nRaw (unconverted) hour distribution ON/AFTER 2026-09-28 by source_system (COUNTS):")
        post = tmp[tmp["_period"] == "post_launch"]
        print(pd.crosstab(post["_hr"], post["source_system"].fillna("<NA>")).to_string())


if __name__ == "__main__":
    main()
