"""
Phase 3: M4 Experiment Readout + Deep Interviewer Insights
Unit of randomization: customer_id (N = 42,000 in experiment_assignment.csv).
Evaluates SRM, pre-launch balance, ITT outcomes (conversion, frequency, AOV with selection bias note,
variable CM, refunds, cancellations, day halo/cannibalization), weekly novelty decay vs habit formation,
city/tenure heterogeneity, night-hour trimming, store consolidation, and naive-vs-causal halo comparison.
"""

from pathlib import Path
import pandas as pd
import numpy as np
from math import erf, sqrt

ROOT = Path(__file__).resolve().parent
CLEAN_DIR = ROOT / "clean_data"

pd.set_option("display.max_columns", 30)
pd.set_option("display.width", 180)
pd.set_option("display.float_format", lambda x: f"{x:,.4f}")


def norm_cdf(z: float) -> float:
    return 0.5 * (1.0 + erf(z / sqrt(2.0)))


def welch_test(t: np.ndarray, c: np.ndarray) -> dict:
    mt, mc = float(np.mean(t)), float(np.mean(c))
    vt, vc = float(np.var(t, ddof=1)), float(np.var(c, ddof=1))
    nt, nc = len(t), len(c)
    diff = mt - mc
    se = sqrt(vt / nt + vc / nc)
    z = diff / se if se > 0 else 0.0
    p = 2.0 * (1.0 - norm_cdf(abs(z)))
    # Large N (21k per arm): normal approx == Welch t to 4+ decimals
    ci_lo, ci_hi = diff - 1.96 * se, diff + 1.96 * se
    lift_pct = (diff / mc * 100.0) if mc != 0 else np.nan
    return {
        "treat_mean": mt,
        "ctrl_mean": mc,
        "diff": diff,
        "se": se,
        "ci_lo": ci_lo,
        "ci_hi": ci_hi,
        "lift_pct": lift_pct,
        "z_stat": z,
        "p_value": p,
    }


def chi2_srm(n_t: int, n_c: int) -> dict:
    tot = n_t + n_c
    exp = tot / 2.0
    chi2 = ((n_t - exp) ** 2 + (n_c - exp) ** 2) / exp
    # df=1: p = 2*(1 - Phi(sqrt(chi2)))
    p = 2.0 * (1.0 - norm_cdf(sqrt(chi2)))
    return {"n_treat": n_t, "n_ctrl": n_c, "pct_treat": n_t / tot * 100, "chi2": chi2, "p_value": p}


def two_prop_test(k_t: int, n_t: int, k_c: int, n_c: int) -> dict:
    pt, pc = k_t / n_t, k_c / n_c
    diff = pt - pc
    se = sqrt(pt * (1 - pt) / n_t + pc * (1 - pc) / n_c)
    p_pool = (k_t + k_c) / (n_t + n_c)
    se_pool = sqrt(p_pool * (1 - p_pool) * (1 / n_t + 1 / n_c))
    z = diff / se_pool if se_pool > 0 else 0.0
    p = 2.0 * (1.0 - norm_cdf(abs(z)))
    return {
        "treat_pct": pt * 100,
        "ctrl_pct": pc * 100,
        "diff_pp": diff * 100,
        "ci_lo_pp": (diff - 1.96 * se) * 100,
        "ci_hi_pp": (diff + 1.96 * se) * 100,
        "rel_lift_pct": (pt / pc - 1) * 100 if pc > 0 else np.nan,
        "z_stat": z,
        "p_value": p,
    }


def section(title: str) -> None:
    print("\n" + "=" * 96)
    print(title)
    print("=" * 96)


def print_metric(name: str, res: dict, fmt: str = "float") -> None:
    if fmt == "pct":
        print(f"  {name:34s}: T={res['treat_pct']:7.3f}% | C={res['ctrl_pct']:7.3f}% | diff={res['diff_pp']:+7.3f} pp [{res['ci_lo_pp']:+7.3f}, {res['ci_hi_pp']:+7.3f}] | rel={res['rel_lift_pct']:+6.2f}% | z={res['z_stat']:+6.2f} | p={res['p_value']:.2e}")
    else:
        print(f"  {name:34s}: T={res['treat_mean']:8.4f} | C={res['ctrl_mean']:8.4f} | diff={res['diff']:+8.4f} [{res['ci_lo']:+8.4f}, {res['ci_hi']:+8.4f}] | lift={res['lift_pct']:+6.2f}% | z={res['z_stat']:+6.2f} | p={res['p_value']:.2e}")


def main() -> None:
    orders = pd.read_csv(CLEAN_DIR / "orders_clean.csv")
    canc = pd.read_csv(CLEAN_DIR / "orders_cancelled.csv")
    customers = pd.read_csv(ROOT / "customers.csv")
    exp = pd.read_csv(ROOT / "experiment_assignment.csv")
    store_nights = pd.read_csv(CLEAN_DIR / "store_nights.csv")

    # Build customer-level base (ALL 42,000 assigned users)
    base = exp[["customer_id", "experiment_group"]].merge(customers, on="customer_id", how="left")
    assert len(base) == 42000

    pre = orders[orders["since_launch"] == 0].copy()
    post = orders[orders["since_launch"] == 1].copy()
    post_night = post[post["is_night"] == 1].copy()
    post_day = post[post["is_night"] == 0].copy()

    # Pre-launch customer metrics
    pre_agg = pre.groupby("customer_id").agg(
        pre_orders=("order_id", "count"),
        pre_gmv=("gmv", "sum"),
        pre_refunds=("refund_amount", "sum"),
        pre_cm=("cm_before_store", "sum"),
        pre_ontime_cnt=("on_time", "sum"),
    ).reset_index()

    # Post-launch night customer metrics
    pn_agg = post_night.groupby("customer_id").agg(
        night_orders=("order_id", "count"),
        night_gmv=("gmv", "sum"),
        night_discount=("discount", "sum"),
        night_delivery_fee=("delivery_fee", "sum"),
        night_refunds=("refund_amount", "sum"),
        night_net_rev=("net_revenue", "sum"),
        night_cm_pre_store=("cm_before_store", "sum"),
        night_ontime_cnt=("on_time", "sum"),
        night_promo_cnt=("promo_code", lambda s: int((s == "NIGHT15").sum())),
    ).reset_index()

    # Post-launch day customer metrics
    pd_agg = post_day.groupby("customer_id").agg(
        day_orders=("order_id", "count"),
        day_gmv=("gmv", "sum"),
        day_cm=("cm_before_store", "sum"),
        day_refunds=("refund_amount", "sum"),
    ).reset_index()

    # Cancellations post-launch
    canc_pn = canc[(canc["since_launch"] == True) & (canc["hour_band"] == "night")].groupby("customer_id").size().rename("night_cancelled").reset_index()

    df_u = (
        base.merge(pre_agg, on="customer_id", how="left")
        .merge(pn_agg, on="customer_id", how="left")
        .merge(pd_agg, on="customer_id", how="left")
        .merge(canc_pn, on="customer_id", how="left")
    )
    fill_cols = [c for c in df_u.columns if c not in {"customer_id", "experiment_group", "city", "signup_date"}]
    df_u[fill_cols] = df_u[fill_cols].fillna(0.0)
    df_u["night_converted"] = (df_u["night_orders"] >= 1).astype(int)
    df_u["night_repeat_2p"] = (df_u["night_orders"] >= 2).astype(int)
    df_u["pre_active"] = (df_u["pre_orders"] >= 1).astype(int)
    df_u["total_post_orders"] = df_u["night_orders"] + df_u["day_orders"]
    df_u["total_post_cm_pre_store"] = df_u["night_cm_pre_store"] + df_u["day_cm"]
    df_u["night_cm_if_100ref"] = df_u["night_cm_pre_store"] - df_u["night_refunds"]
    df_u["tenure_days"] = (pd.Timestamp("2026-09-28") - pd.to_datetime(df_u["signup_date"])).dt.days

    T = df_u[df_u["experiment_group"] == "free_delivery"]
    C = df_u[df_u["experiment_group"] == "control"]

    # ------------------------------------------------------------------
    # 1. SRM & PRE-LAUNCH COVARIATE BALANCE
    # ------------------------------------------------------------------
    section("1. RANDOMISATION CHECK: SRM & PRE-LAUNCH BALANCE (WEEKS 1-8)")
    srm = chi2_srm(len(T), len(C))
    print(f"SRM (50/50 split): free_delivery={srm['n_treat']:,} ({srm['pct_treat']:.3f}%) | control={srm['n_ctrl']:,} | chi2={srm['chi2']:.4f} | p={srm['p_value']:.4f}")

    # City mix chi-square
    ct_city = pd.crosstab(df_u["city"], df_u["experiment_group"])
    obs = ct_city.values
    expected = np.outer(obs.sum(axis=1), obs.sum(axis=0)) / obs.sum()
    chi2_city = ((obs - expected) ** 2 / expected).sum()
    print("\nCity balance across arms:")
    ct_city["treat_share_%"] = ct_city["free_delivery"] / (ct_city["free_delivery"] + ct_city["control"]) * 100
    print(ct_city.to_string())
    print(f"City mix chi2 (df=3) = {chi2_city:.4f} (critical @0.05 = 7.815)")

    print("\nPre-launch covariate balance (Weeks 1-8, all 42,000 users):")
    for col, label in [
        ("pre_orders", "Pre-launch orders / user"),
        ("pre_gmv", "Pre-launch GMV / user (INR)"),
        ("pre_cm", "Pre-launch CM / user (INR)"),
        ("tenure_days", "Account tenure at launch (days)"),
    ]:
        print_metric(label, welch_test(T[col].values, C[col].values))
    print_metric("Pre-launch active (>=1 ord)", two_prop_test(int(T["pre_active"].sum()), len(T), int(C["pre_active"].sum()), len(C)), fmt="pct")

    # Pre-launch order-level AOV & on-time
    pre_t = pre[pre["experiment_group"] == "free_delivery"]
    pre_c = pre[pre["experiment_group"] == "control"]
    print_metric("Pre-launch AOV (order-level)", welch_test(pre_t["gmv"].values, pre_c["gmv"].values))
    print_metric("Pre-launch On-time %", two_prop_test(int(pre_t["on_time"].sum()), len(pre_t), int(pre_c["on_time"].sum()), len(pre_c)), fmt="pct")

    # ------------------------------------------------------------------
    # 2. PRIMARY & SECONDARY EXPERIMENT OUTCOMES (ITT & CONDITIONAL)
    # ------------------------------------------------------------------
    section("2. PRIMARY EXPERIMENT READOUT: FREE DELIVERY vs CONTROL (POST-LAUNCH, N=42,000)")
    print("A. Intent-to-Treat (ALL assigned users — unbiased causal estimates):")
    print_metric("Night conversion (>=1 ord)", two_prop_test(int(T["night_converted"].sum()), len(T), int(C["night_converted"].sum()), len(C)), fmt="pct")
    print_metric("Night repeat (2+ of ALL users)", two_prop_test(int(T["night_repeat_2p"].sum()), len(T), int(C["night_repeat_2p"].sum()), len(C)), fmt="pct")
    print_metric("Night orders / assigned user", welch_test(T["night_orders"].values, C["night_orders"].values))
    print_metric("Night GMV / assigned user (INR)", welch_test(T["night_gmv"].values, C["night_gmv"].values))
    print_metric("Night Net Rev / user (INR)", welch_test(T["night_net_rev"].values, C["night_net_rev"].values))
    print_metric("Night CM pre-store / user (INR)", welch_test(T["night_cm_pre_store"].values, C["night_cm_pre_store"].values))
    print_metric("Night CM (100% ref) / user (INR)", welch_test(T["night_cm_if_100ref"].values, C["night_cm_if_100ref"].values))
    print_metric("Night cancelled / user", welch_test(T["night_cancelled"].values, C["night_cancelled"].values))
    print_metric("Day orders / user (HALO test!)", welch_test(T["day_orders"].values, C["day_orders"].values))
    print_metric("Day GMV / user (INR)", welch_test(T["day_gmv"].values, C["day_gmv"].values))
    print_metric("Day CM / user (INR)", welch_test(T["day_cm"].values, C["day_cm"].values))
    print_metric("TOTAL (Day+Night) orders / user", welch_test(T["total_post_orders"].values, C["total_post_orders"].values))
    print_metric("TOTAL CM pre-store / user (INR)", welch_test(T["total_post_cm_pre_store"].values, C["total_post_cm_pre_store"].values))

    print("\nB. Conditional / Order-Level (CAVEAT: subject to selection bias if arms convert different users!):")
    T_conv = T[T["night_converted"] == 1]
    C_conv = C[C["night_converted"] == 1]
    print_metric("Night orders / converter", welch_test(T_conv["night_orders"].values, C_conv["night_orders"].values))
    print_metric("Repeat 2+ / converter", two_prop_test(int(T_conv["night_repeat_2p"].sum()), len(T_conv), int(C_conv["night_repeat_2p"].sum()), len(C_conv)), fmt="pct")

    pn_t = post_night[post_night["experiment_group"] == "free_delivery"]
    pn_c = post_night[post_night["experiment_group"] == "control"]
    print_metric("Night AOV (order-level, INR)", welch_test(pn_t["gmv"].values, pn_c["gmv"].values))
    print_metric("Night discount / order (INR)", welch_test(pn_t["discount"].values, pn_c["discount"].values))
    print_metric("Night CM pre-store / order", welch_test(pn_t["cm_before_store"].values, pn_c["cm_before_store"].values))
    print_metric("Night on-time % (order-level)", two_prop_test(int(pn_t["on_time"].sum()), len(pn_t), int(pn_c["on_time"].sum()), len(pn_c)), fmt="pct")
    print_metric("NIGHT15 promo usage %", two_prop_test(int((pn_t["promo_code"] == "NIGHT15").sum()), len(pn_t), int((pn_c["promo_code"] == "NIGHT15").sum()), len(pn_c)), fmt="pct")
    print_metric("Night order refunded %", two_prop_test(int(pn_t["is_refunded"].sum()), len(pn_t), int(pn_c["is_refunded"].sum()), len(pn_c)), fmt="pct")

    # Total rupee impact of free delivery (scaled to treated arm over 8 weeks)
    inc_orders = (T["night_orders"].mean() - C["night_orders"].mean()) * len(T)
    inc_cm = (T["night_cm_pre_store"].mean() - C["night_cm_pre_store"].mean()) * len(T)
    fee_given_away = 25.0 * len(pn_t)
    margin_from_extra_orders = (T["night_orders"].mean() - C["night_orders"].mean()) * len(T) * C_conv["night_cm_pre_store"].sum() / C["night_orders"].sum()
    print(f"\n8-Week Treated-Arm Rupee Bridge (N_treat = {len(T):,}):")
    print(f"  Incremental night orders generated: +{inc_orders:,.0f}")
    print(f"  Incremental variable CM generated (T - C scaled to 21,098 users): INR {inc_cm:+,.0f}")
    print(f"  Fee revenue given up on treated orders (25 x {len(pn_t):,}): INR -{fee_given_away:,.0f}")
    print(f"  Net revenue per incremental order? {inc_cm / inc_orders:,.2f} INR/incremental order!")
    print(f"  Check: fee subsidy cost per incremental order = INR {fee_given_away / inc_orders:,.2f} vs control var CM INR {pn_c['cm_before_store'].mean():.2f}")

    # ------------------------------------------------------------------
    # 3. NOVELTY EFFECT vs HABIT FORMATION (LAUNCH WEEKS 1 TO 8)
    # ------------------------------------------------------------------
    section("3. WEEKLY TREATMENT EFFECT: NOVELTY DECAY vs HABIT FORMATION (LAUNCH WEEKS 1-8)")
    wk_rows = []
    for wk in range(1, 9):
        sub = post_night[post_night["launch_week"] == wk]
        t_cnt = sub[sub["experiment_group"] == "free_delivery"].groupby("customer_id").size().reindex(T["customer_id"], fill_value=0).values
        c_cnt = sub[sub["experiment_group"] == "control"].groupby("customer_id").size().reindex(C["customer_id"], fill_value=0).values
        t_cm = sub[sub["experiment_group"] == "free_delivery"].groupby("customer_id")["cm_before_store"].sum().reindex(T["customer_id"], fill_value=0.0).values
        c_cm = sub[sub["experiment_group"] == "control"].groupby("customer_id")["cm_before_store"].sum().reindex(C["customer_id"], fill_value=0.0).values
        r_ord = welch_test(t_cnt, c_cnt)
        r_cm = welch_test(t_cm, c_cm)
        wk_rows.append({
            "wk": wk,
            "T_orders": int(t_cnt.sum()),
            "C_orders": int(c_cnt.sum()),
            "T_ord_pu": r_ord["treat_mean"],
            "C_ord_pu": r_ord["ctrl_mean"],
            "abs_diff": r_ord["diff"],
            "ci_lo": r_ord["ci_lo"],
            "ci_hi": r_ord["ci_hi"],
            "lift_pct": r_ord["lift_pct"],
            "p_ord": r_ord["p_value"],
            "cm_diff_pu": r_cm["diff"],
            "p_cm": r_cm["p_value"],
            "T_conv_pct": (t_cnt > 0).mean() * 100,
            "C_conv_pct": (c_cnt > 0).mean() * 100,
        })
    wk_df = pd.DataFrame(wk_rows)
    print(wk_df.to_string(index=False))

    # Linear trend test on weekly treatment lift (OLS slope on weekly diffs vs week 1..8)
    x = wk_df["wk"].values
    y = wk_df["lift_pct"].values
    slope_lift = np.polyfit(x, y, 1)[0]
    y_abs = wk_df["abs_diff"].values
    slope_abs = np.polyfit(x, y_abs, 1)[0]
    y_t = wk_df["T_ord_pu"].values
    y_c = wk_df["C_ord_pu"].values
    print(f"\nWeekly trend (W1 -> W8):")
    print(f"  Control orders/user:       W1={y_c[0]:.4f} -> W8={y_c[-1]:.4f} (slope={np.polyfit(x, y_c, 1)[0]:+.5f}/wk)")
    print(f"  Free delivery orders/user: W1={y_t[0]:.4f} -> W8={y_t[-1]:.4f} (slope={np.polyfit(x, y_t, 1)[0]:+.5f}/wk)")
    print(f"  Absolute diff slope:       {slope_abs:+.5f} orders/user per week")
    print(f"  Relative lift % slope:     {slope_lift:+.2f} pp/week (W1={y[0]:+.2f}% -> W8={y[-1]:+.2f}%)")

    # Early vs late half (W1-W4 vs W5-W8)
    for label, wks in [("W1-W4 (Early)", [1, 2, 3, 4]), ("W5-W8 (Late)", [5, 6, 7, 8])]:
        sub = post_night[post_night["launch_week"].isin(wks)]
        t_cnt = sub[sub["experiment_group"] == "free_delivery"].groupby("customer_id").size().reindex(T["customer_id"], fill_value=0).values
        c_cnt = sub[sub["experiment_group"] == "control"].groupby("customer_id").size().reindex(C["customer_id"], fill_value=0).values
        t_cm = sub[sub["experiment_group"] == "free_delivery"].groupby("customer_id")["cm_before_store"].sum().reindex(T["customer_id"], fill_value=0.0).values
        c_cm = sub[sub["experiment_group"] == "control"].groupby("customer_id")["cm_before_store"].sum().reindex(C["customer_id"], fill_value=0.0).values
        ro = welch_test(t_cnt, c_cnt)
        rc = welch_test(t_cm, c_cm)
        print(f"  {label}: Orders T={ro['treat_mean']:.4f} C={ro['ctrl_mean']:.4f} lift={ro['lift_pct']:+.2f}% (p={ro['p_value']:.2e}) | CM/user diff={rc['diff']:+.2f} INR (p={rc['p_value']:.2e})")

    # ------------------------------------------------------------------
    # 4. DEEP INTERVIEWER CHECKS!
    # ------------------------------------------------------------------
    section("4. DEEP CHECK: DAY-ORDER HALO (NAIVE CORRELATION vs CAUSAL EXPERIMENT!)")
    # Naive comparison (night users vs non-night users) — THIS IS THE TRAP!
    nu = df_u[df_u["night_converted"] == 1]
    nnu = df_u[df_u["night_converted"] == 0]
    print("TRAP — Naive observational comparison (Night Users vs Non-Night Users):")
    print(f"  Post-launch DAY orders/user: Night={nu['day_orders'].mean():.3f} vs Non-Night={nnu['day_orders'].mean():.3f} ({(nu['day_orders'].mean()/nnu['day_orders'].mean()-1)*100:+.1f}%)")
    print(f"  PRE-launch  DAY orders/user: Night={nu['pre_orders'].mean():.3f} vs Non-Night={nnu['pre_orders'].mean():.3f} ({(nu['pre_orders'].mean()/nnu['pre_orders'].mean()-1)*100:+.1f}%)")
    print("  --> DiD (Post - Pre day orders/user):")
    did_nu = nu["day_orders"].mean() - nu["pre_orders"].mean()
    did_nnu = nnu["day_orders"].mean() - nnu["pre_orders"].mean()
    print(f"      Night Users Δ={did_nu:+.4f} vs Non-Night Users Δ={did_nnu:+.4f} | DiD={did_nu - did_nnu:+.4f}")
    print("  (And test formal DiD on randomized arms: Δ_day_T vs Δ_day_C):")
    print_metric("DiD (day_post - day_pre) T vs C", welch_test((T["day_orders"] - T["pre_orders"]).values, (C["day_orders"] - C["pre_orders"]).values))

    section("5. DEEP CHECK: WHY IS NIGHT REPEAT RATE 85.72%?")
    cn = post_night.groupby("customer_id").size()
    print(f"Total night users: {len(cn):,} ({len(cn)/42000*100:.2f}% of all 42,000 customers)")
    print("Night orders per night-active customer distribution:")
    print(cn.describe(percentiles=[0.1, 0.25, 0.5, 0.75, 0.9, 0.99]).round(2).to_string())
    print("\nBucketed night order counts:")
    bins = pd.cut(cn, bins=[0, 1, 2, 3, 5, 10, 100], labels=["1", "2", "3", "4-5", "6-10", "11+"])
    print(pd.crosstab(bins, post_night.drop_duplicates("customer_id").set_index("customer_id").loc[cn.index, "experiment_group"], margins=True).to_string())
    print("\nNight repeat rate (2+) by city:")
    for city, g in post_night.groupby("city"):
        cc = g.groupby("customer_id").size()
        print(f"  {city:12s}: {int((cc>=2).sum()):,}/{len(cc):,} ({(cc>=2).mean()*100:.2f}%) | mean orders/user={cc.mean():.2f}")

    # Night user pre-launch activity tier!
    df_u["pre_tier"] = pd.cut(df_u["pre_orders"], bins=[-1, 0, 2, 5, 10, 1000], labels=["0 (dormant)", "1-2", "3-5", "6-10", "11+"])
    print("\nNight conversion & free_delivery lift by PRE-LAUNCH order tier:")
    for tier, g in df_u.groupby("pre_tier", observed=False):
        gt = g[g["experiment_group"] == "free_delivery"]
        gc = g[g["experiment_group"] == "control"]
        print(f"  Tier {str(tier):12s} (n={len(g):5,}): conv T={gt['night_converted'].mean()*100:5.2f}% C={gc['night_converted'].mean()*100:5.2f}% | ord/u T={gt['night_orders'].mean():.3f} C={gc['night_orders'].mean():.3f} (lift={(gt['night_orders'].mean()/gc['night_orders'].mean()-1)*100 if gc['night_orders'].mean()>0 else np.nan:+6.1f}%) | night_share={g['night_orders'].sum()/df_u['night_orders'].sum()*100:5.1f}%")

    # Treatment effect by city
    print("\nTreatment effect on night orders/user & CM pre-store/user by CITY:")
    for city, g in df_u.groupby("city"):
        gt = g[g["experiment_group"] == "free_delivery"]
        gc = g[g["experiment_group"] == "control"]
        ro = welch_test(gt["night_orders"].values, gc["night_orders"].values)
        rc = welch_test(gt["night_cm_pre_store"].values, gc["night_cm_pre_store"].values)
        print(f"  {city:12s}: ord/u T={ro['treat_mean']:.3f} C={ro['ctrl_mean']:.3f} lift={ro['lift_pct']:+6.2f}% (p={ro['p_value']:.2e}) | CM/u diff={rc['diff']:+6.2f} INR (p={rc['p_value']:.2e})")

    # ------------------------------------------------------------------
    # 6. STRATEGIC COUNTERFACTUAL SCENARIOS FOR THE CFO
    # ------------------------------------------------------------------
    section("6. COUNTERFACTUAL SCENARIOS (8-WEEK EQUIVALENT, INR)")
    # Using exact causal arms scaled to 100% of assigned users (42,000)
    fixed_all = 16 * 56 * 2300.0
    for arm_name, g_arm in [("100% Free Delivery (₹0 fee)", T), ("100% Control (₹25 fee)", C)]:
        scale = len(df_u) / len(g_arm)
        est_orders = g_arm["night_orders"].sum() * scale
        est_var_cm = g_arm["night_cm_pre_store"].sum() * scale
        est_cm_all = est_var_cm - fixed_all
        print(f"  {arm_name:32s}: ~{est_orders:7,.0f} orders | var CM={est_var_cm:11,.0f} | fixed={fixed_all:10,.0f} | net CM={est_cm_all:+11,.0f} ({est_cm_all/est_orders:+6.2f}/ord) | orders/sn={est_orders/(16*56):.1f}")

    print("\n  City-level 100% CONTROL (₹25 fee) counterfactual (keep 4 stores/city vs 2 hub stores/city):")
    for city in ["Bengaluru", "Mumbai", "Gurugram", "Hyderabad"]:
        gc = df_u[(df_u["city"] == city) & (df_u["experiment_group"] == "control")]
        n_city = (df_u["city"] == city).sum()
        scale = n_city / len(gc)
        est_orders = gc["night_orders"].sum() * scale
        est_var_cm = gc["night_cm_pre_store"].sum() * scale
        fixed_4 = 4 * 56 * 2300.0
        fixed_2 = 2 * 56 * 2300.0
        print(f"    {city:10s}: ~{est_orders:6,.0f} ord ({est_orders/224:4.1f}/sn@4) | varCM={est_var_cm:9,.0f} | Net@4stores={est_var_cm-fixed_4:+10,.0f} ({(est_var_cm-fixed_4)/est_orders:+6.2f}/ord) | Net@2hubs*={est_var_cm-fixed_2:+10,.0f}")
    print("    (*2-hub calculation assumes full demand transfers to 2 remaining hub stores with unchanged rider cost.)")

    # Late-period (W5-W8 annualized to 8 wks) 100% Control vs 100% Free Delivery
    print("\n  Late steady-state (W5-W8 scaled to 8 weeks, if novelty decay persists):")
    late = post_night[post_night["launch_week"] >= 5]
    for arm_name, arm_key, n_arm in [("100% Free Delivery (W5-W8 pace)", "free_delivery", len(T)), ("100% Control (W5-W8 pace)", "control", len(C))]:
        sub = late[late["experiment_group"] == arm_key]
        scale = (len(df_u) / n_arm) * 2.0  # 4 wks -> 8 wks
        est_orders = len(sub) * scale
        est_var_cm = sub["cm_before_store"].sum() * scale
        est_cm_all = est_var_cm - fixed_all
        print(f"    {arm_name:34s}: ~{est_orders:7,.0f} orders | net CM={est_cm_all:+11,.0f} ({est_cm_all/est_orders:+6.2f}/ord)")

    # Night SLA counterfactual (what if night promised 10 min like day?)
    print("\n  SLA Apples-to-Apples Check:")
    d_day = post_day["delivered_minutes"]
    d_night = post_night["delivered_minutes"]
    print(f"    Day   (promised 10 min): on-time@10m={(d_day<=10).mean()*100:.2f}% | median={d_day.median():.0f}m | p90={d_day.quantile(0.9):.0f}m")
    print(f"    Night (promised 15 min): on-time@15m={(d_night<=15).mean()*100:.2f}% | on-time@10m={(d_night<=10).mean()*100:.2f}% | median={d_night.median():.0f}m | p90={d_night.quantile(0.9):.0f}m")

    # Cancellation rate check (night vs day, and free_delivery vs control)
    print("\n  Cancellation rate check (delivered + cancelled):")
    canc_post = canc[canc["since_launch"] == True]
    for band in ["day", "night"]:
        n_del = len(post[post["hour_band"] == band])
        n_can = len(canc_post[canc_post["hour_band"] == band])
        print(f"    Post-launch {band:5s}: {n_can:,} cancelled / {n_del+n_can:,} placed ({n_can/(n_del+n_can)*100:.2f}%)")
    for arm in ["free_delivery", "control"]:
        n_del = len(post_night[post_night["experiment_group"] == arm])
        n_can = len(canc_post[(canc_post["hour_band"] == "night") & (canc_post["experiment_group"] == arm)])
        print(f"    Night {arm:14s}: {n_can:,} cancelled / {n_del+n_can:,} placed ({n_can/(n_del+n_can)*100:.2f}%)")

    # Night hour breakdown (00-03 IST) share of orders & variable CM
    print("\n  Night window trimming check (orders & share by hour):")
    for hr in [0, 1, 2, 3]:
        sub = post_night[post_night["hour_ist"] == hr]
        print(f"    Hour {hr:02d}:00-{hr+1:02d}:00 IST: {len(sub):6,} orders ({len(sub)/len(post_night)*100:5.1f}%) | var CM={sub['cm_before_store'].sum():10,.0f} | pro-rata 25% fixed={fixed_all*0.25:9,.0f} | net={sub['cm_before_store'].sum()-fixed_all*0.25:+10,.0f}")


if __name__ == "__main__":
    main()
