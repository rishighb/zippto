"""
Zippto Night Owl — Single-Page Story & Analytics Dashboard (M5 + Bonus)
Run: streamlit run app.py

Everything lives on one scrollable page from raw data audit to final CFO decision:
  - Top live KPI strip, Unit Economics, and City/Store sections respond to sidebar filters.
  - Narrative proof sections (Cleaning Audit, Full 8-Week Experiment, Counterfactual Decision)
    stay anchored to the full verified post-launch dataset so comparisons remain unbiased.
  - Default filters (Since Launch, All cities, All hours, All weeks, All groups)
    reconcile directly to M2/M3 SQL outputs in clean_data/q12_business_questions.sql.
"""

from pathlib import Path
from math import erf, sqrt
import sqlite3
import subprocess
import sys
import pandas as pd
import numpy as np
import plotly.graph_objects as go
import plotly.express as px
import streamlit as st

ROOT = Path(__file__).resolve().parent
CLEAN_DIR = ROOT / "clean_data"
DB_PATH = CLEAN_DIR / "zippto.db"

st.set_page_config(page_title="Zippto Night Owl", layout="wide")


# ------------------------------------------------------------------
# DATA LOADING (cached)
# ------------------------------------------------------------------
def ensure_clean_data() -> None:
    """Build clean CSVs and SQLite DB on first boot if excluded from Git."""
    needed = [CLEAN_DIR / "orders_clean.csv", CLEAN_DIR / "zippto.db"]
    if all(p.exists() for p in needed):
        return
    with st.spinner("First boot: running data-cleaning pipeline (~30s)..."):
        subprocess.run([sys.executable, str(ROOT / "02_clean_data.py")], check=True)


@st.cache_data
def load_data():
    ensure_clean_data()
    orders = pd.read_csv(CLEAN_DIR / "orders_clean.csv")
    store_nights = pd.read_csv(CLEAN_DIR / "store_nights.csv")
    cancelled = pd.read_csv(CLEAN_DIR / "orders_cancelled.csv")
    exp = pd.read_csv(ROOT / "experiment_assignment.csv")
    customers = pd.read_csv(ROOT / "customers.csv")
    forecast = pd.read_csv(CLEAN_DIR / "night_forecast_28d.csv")
    with sqlite3.connect(f"file:{DB_PATH.as_posix()}?mode=ro", uri=True) as conn:
        audit_log = pd.read_sql_query("SELECT * FROM cleaning_audit_log", conn).iloc[0].to_dict()
    return orders, store_nights, cancelled, exp, customers, forecast, audit_log


def norm_cdf(z: float) -> float:
    return 0.5 * (1.0 + erf(z / sqrt(2.0)))


def fmt_inr(val: float, decimals: int = 0) -> str:
    sign = "-" if val < 0 else ""
    av = abs(val)
    if av >= 1e7:
        return f"{sign}₹{av/1e7:.2f} Cr"
    if av >= 1e5:
        return f"{sign}₹{av/1e5:.2f} L"
    return f"{sign}₹{av:,.{decimals}f}"


def compute_cm_waterfall(df_filt: pd.DataFrame, sn_filt: pd.DataFrame, include_fixed: bool) -> dict:
    n = len(df_filt)
    if n == 0:
        return {}
    gmv = df_filt["gmv"].sum()
    disc = df_filt["discount"].sum()
    gm_goods = 0.22 * (gmv - disc)
    del_fee = df_filt["delivery_fee"].sum()
    net_rev = df_filt["net_revenue"].sum()
    rider = df_filt["rider_cost_per_order"].sum()
    pkg = df_filt["packaging_cost"].sum()
    cm_pre = df_filt["cm_before_store"].sum()
    fixed = sn_filt["fixed_store_cost"].sum() if include_fixed else 0.0
    cm_net = cm_pre - fixed
    refunds = df_filt["refund_amount"].sum()
    return {
        "orders": n,
        "gmv": gmv,
        "net_gmv": gmv - refunds,
        "refunds": refunds,
        "refund_rate": refunds / gmv * 100,
        "aov": gmv / n,
        "disc_po": disc / n,
        "gm_goods_po": gm_goods / n,
        "del_fee_po": del_fee / n,
        "net_rev_po": net_rev / n,
        "rider_po": rider / n,
        "pkg_po": pkg / n,
        "cm_pre_po": cm_pre / n,
        "fixed_total": fixed,
        "fixed_po": fixed / n,
        "cm_po": cm_net / n,
        "cm_total": cm_net,
        "ontime_pct": df_filt["on_time"].mean() * 100,
        "repeat_rate": (df_filt.groupby("customer_id").size() >= 2).mean() * 100,
    }


def compute_weekly_itt(post_n: pd.DataFrame, t_ids: pd.Series, c_ids: pd.Series) -> pd.DataFrame:
    rows = []
    for wk in range(1, 9):
        sub = post_n[post_n["launch_week"] == wk]
        tc = sub[sub["experiment_group"] == "free_delivery"].groupby("customer_id").size().reindex(t_ids, fill_value=0).values
        cc = sub[sub["experiment_group"] == "control"].groupby("customer_id").size().reindex(c_ids, fill_value=0).values
        t_cm = sub[sub["experiment_group"] == "free_delivery"].groupby("customer_id")["cm_before_store"].sum().reindex(t_ids, fill_value=0.0).values
        c_cm = sub[sub["experiment_group"] == "control"].groupby("customer_id")["cm_before_store"].sum().reindex(c_ids, fill_value=0.0).values
        diff = tc.mean() - cc.mean()
        se = sqrt(tc.var(ddof=1) / len(tc) + cc.var(ddof=1) / len(cc))
        p = 2.0 * (1.0 - norm_cdf(abs(diff / se))) if se > 0 else 1.0
        rows.append({
            "Launch Week": f"W{wk}",
            "Free Delivery": tc.mean(),
            "Control": cc.mean(),
            "Abs Diff": diff,
            "CI Lo": diff - 1.96 * se,
            "CI Hi": diff + 1.96 * se,
            "Lift %": (tc.mean() / cc.mean() - 1) * 100 if cc.mean() > 0 else np.nan,
            "CM Diff / User (₹)": t_cm.mean() - c_cm.mean(),
            "p-value": p,
        })
    return pd.DataFrame(rows)


def main():
    orders, store_nights, cancelled, exp, customers, forecast, audit_log = load_data()

    all_cities = sorted(orders["city"].unique().tolist())
    post_all = orders[orders["since_launch"] == 1]
    post_n_all = post_all[post_all["is_night"] == 1]
    post_d_all = post_all[post_all["is_night"] == 0]
    t_ids_all = exp.loc[exp["experiment_group"] == "free_delivery", "customer_id"]
    c_ids_all = exp.loc[exp["experiment_group"] == "control", "customer_id"]

    # ------------------------------------------------------------------
    # CLEAR, PLAIN-ENGLISH SIDEBAR (Filters + Page Guide)
    # ------------------------------------------------------------------
    st.sidebar.title("Zippto Night Owl")
    st.sidebar.markdown("**Navigate this page:**")
    st.sidebar.markdown(
        "- [Summary & Live KPIs](#summary)\n"
        "- [1. Cleaning the Data](#sec-1)\n"
        "- [2. Unit Economics](#sec-2)\n"
        "- [3. Cities & Stores](#sec-3)\n"
        "- [4. Free-Delivery Test](#sec-4)\n"
        "- [5. Halo, Ops & Forecast](#sec-5)\n"
        "- [6. Ask the Data (SQL)](#sec-6)\n"
        "- [7. Conclusions & Plan](#sec-7)"
    )

    st.sidebar.divider()
    st.sidebar.subheader("Slice the Numbers")
    st.sidebar.caption("These controls update the **Live KPI Strip**, **Section 2 (Unit Economics)**, and **Section 3 (Cities & Stores)**. Full-dataset proof sections stay fixed.")

    period_label = st.sidebar.radio(
        "Time period",
        [
            "After night launch (Wk 9–16)",
            "All 16 weeks (Wk 1–16)",
            "Before night launch (Wk 1–8)",
        ],
        index=0,
        help="Night delivery launched on Monday, 28 Sep 2026 (Week 9). Default matches the 12 business questions.",
    )

    if period_label.startswith("After"):
        base = orders[orders["since_launch"] == 1]
        short_period = "Post-launch (28 Sep–22 Nov)"
    elif period_label.startswith("Before"):
        base = orders[orders["since_launch"] == 0]
        short_period = "Pre-launch (3 Aug–27 Sep)"
    else:
        base = orders
        short_period = "All 16 weeks (3 Aug–22 Nov)"

    avail_weeks = sorted(base["week_num"].unique().tolist())

    sel_cities = st.sidebar.multiselect(
        "Cities",
        all_cities,
        default=all_cities,
        help="Choose one or more cities to compare order volume, margins, and delivery speed.",
    )

    band_map = {
        "All hours (Day + Night)": "All",
        "Night only (00:00–04:00 IST)": "night",
        "Day only (04:00–24:00 IST)": "day",
    }
    band_choice = st.sidebar.selectbox(
        "Time of day",
        list(band_map.keys()),
        index=0,
        help="Night orders are placed between midnight and 4 AM IST. Everything else is Day.",
    )
    sel_band = band_map[band_choice]

    week_labels = {w: (f"Wk {w} (Launch W{w-8})" if w >= 9 else f"Wk {w} (Pre-launch)") for w in avail_weeks}
    sel_weeks = st.sidebar.multiselect(
        "Weeks included",
        avail_weeks,
        default=avail_weeks,
        format_func=lambda w: week_labels[w],
        help="Weeks 9–16 correspond to the 8 weeks after night delivery launched.",
    )

    exp_map = {
        "All customers": "All",
        "Free delivery group (₹0 night fee)": "free_delivery",
        "Control group (₹25 night fee)": "control",
    }
    exp_choice = st.sidebar.selectbox(
        "Experiment group",
        list(exp_map.keys()),
        index=0,
        help="When viewing a single group, fixed night store cost (₹2,300/store-night) is excluded because both groups share the same stores.",
    )
    sel_exp = exp_map[exp_choice]

    if not sel_cities or not sel_weeks:
        st.warning("Please select at least one city and one week in the sidebar to display metrics.")
        st.stop()

    st.sidebar.divider()
    st.sidebar.markdown("**Key Definitions**")
    st.sidebar.caption(
        "- **Net GMV** = GMV − refunds\n"
        "- **Net Revenue** = 22% × (GMV − discount) + delivery fee\n"
        "- **CM / Order** = Net Rev − rider − ₹7 packaging − fixed store cost\n"
        "- **Fixed night store cost** = ₹2,300 per store-night across all 16 night-enabled stores"
    )

    # Apply filters
    df_f = base[base["city"].isin(sel_cities) & base["week_num"].isin(sel_weeks)].copy()
    if sel_band != "All":
        df_f = df_f[df_f["hour_band"] == sel_band]
    if sel_exp != "All":
        df_f = df_f[df_f["experiment_group"] == sel_exp]

    include_fixed = (sel_exp == "All") and (sel_band in ("All", "night")) and (not period_label.startswith("Before"))
    sn_f = (
        store_nights[store_nights["city"].isin(sel_cities) & store_nights["week_num"].isin(sel_weeks)].copy()
        if include_fixed
        else store_nights.iloc[0:0].copy()
    )

    kpi = compute_cm_waterfall(df_f, sn_f, include_fixed=include_fixed)
    if not kpi:
        st.info("No delivered orders match your current sidebar filters.")
        st.stop()

    # ==================================================================
    # HEADER, EXECUTIVE SUMMARY & LIVE KPI STRIP
    # ==================================================================
    st.markdown('<a id="summary"></a>', unsafe_allow_html=True)
    st.title("Zippto Night Owl: Do Midnight Deliveries Build a Habit or Burn Cash?")
    st.markdown(
        "Eight weeks ago (28 Sep 2026), Zippto launched **00:00–04:00 IST** delivery in 4 cities and waived the **₹25** night delivery fee "
        "for a random half of customers. Finance thinks nights burn cash; Growth thinks they build a lasting habit. "
        "Scroll down to follow the investigation step by step—from raw data cleanup to the final decision."
    )

    st.info(
        "**Short answer:** Both sides are partly right, and the fix is clear. **End free night delivery immediately** and revert to the ₹25 fee. "
        "Keep **Bengaluru and Mumbai** open (profitable to break-even at ₹25), and consolidate **Hyderabad and Gurugram** to a 2-hub pilot (or pause nights there). "
        "The **+14.85%** free-delivery lift faded to **−0.03%** by Week 8—so Zippto is now waiving ₹25 for zero extra orders."
    )

    # Filter summary bar
    city_txt = "All 4 cities" if len(sel_cities) == 4 else ", ".join(sel_cities)
    wk_txt = f"All {len(avail_weeks)} weeks" if len(sel_weeks) == len(avail_weeks) else f"{len(sel_weeks)} selected week(s)"
    st.caption(f"**Live KPI filter:** {short_period}  ·  {city_txt}  ·  {band_choice}  ·  {wk_txt}  ·  {exp_choice}")

    c1, c2, c3, c4, c5, c6 = st.columns(6)
    c1.metric("Delivered Orders", f"{kpi['orders']:,}")
    c2.metric("Net GMV", fmt_inr(kpi["net_gmv"]))
    c3.metric("AOV (Gross GMV)", f"₹{kpi['aov']:,.2f}")
    cm_label = "CM / Order" if sel_exp == "All" else "Var CM / Order*"
    c4.metric(cm_label, f"₹{kpi['cm_po']:,.2f}")
    c5.metric("Repeat Rate (2+)", f"{kpi['repeat_rate']:.2f}%")
    c6.metric("On-Time %", f"{kpi['ontime_pct']:.2f}%")

    if sel_exp != "All":
        st.caption("*Single experiment group view shows variable CM before the shared ₹2,300/store-night fixed cost.")
    elif sel_band == "night" and period_label.startswith("After"):
        st.caption(
            f"Includes {len(sn_f):,} store-nights ({fmt_inr(kpi['fixed_total'])} fixed, {int((sn_f['night_order_count']==0).sum())} zero-order). "
            f"Night promises **15 min** vs **10 min** during the day — measured at 10 min, night on-time is {(df_f['delivered_minutes']<=10).mean()*100:.2f}%."
        )

    st.divider()

    # ==================================================================
    # SECTION 1: CLEANING THE DATA
    # ==================================================================
    st.markdown('<a id="sec-1"></a>', unsafe_allow_html=True)
    st.header("1. First, We Cleaned the Raw Data — Because Raw Numbers Mislead")
    st.markdown(
        "Before calculating a single business metric, we profiled all 6 raw extracts (read-only) for duplicates, timestamp zones, "
        "city spellings, internal test orders, and refund linkage. Fixing those issues changed `340,249` raw rows into **`316,981` clean delivered orders**."
    )

    s1_l, s1_r = st.columns([1.25, 1])
    with s1_l:
        raw_n = int(audit_log["raw_rows"])
        dups_n = int(audit_log["dup_rows_removed"])
        test_n = int(audit_log["test_rows_removed_after_dedup"])
        ref_n = int(audit_log["refund_rows_linked"])
        can_n = int(audit_log["cancelled_rows_excluded"])
        clean_n = int(audit_log["clean_delivered_rows"])

        fig_clean = go.Figure(go.Waterfall(
            orientation="v",
            measure=["absolute", "relative", "relative", "relative", "relative", "total"],
            x=["Raw rows", "− Duplicates<br>(city + TZ)", "− Test/QA<br>(C_TEST_QA)", "Fold −R refunds<br>into parent", "− Cancelled", "Clean delivered"],
            y=[raw_n, -dups_n, -test_n, -ref_n, -can_n, 0],
            text=[f"{raw_n:,}", f"−{dups_n:,}", f"−{test_n:,}", f"−{ref_n:,}", f"−{can_n:,}", f"{clean_n:,}"],
            textposition="outside",
            increasing={"marker": {"color": "#1565C0"}},
            decreasing={"marker": {"color": "#78909C"}},
            totals={"marker": {"color": "#2E7D32"}},
        ))
        fig_clean.update_layout(
            title="Row Reconciliation: 340,249 Raw Rows → 316,981 Clean Delivered Orders",
            height=330, margin=dict(t=40, b=20, l=20, r=20), yaxis_title="Rows",
        )
        st.plotly_chart(fig_clean, use_container_width=True)
    with s1_r:
        st.markdown(
            "**Four data traps that would break a naive analysis:**\n"
            "- **Hidden duplicates (`3,702`, not `1,133`):** `2,569` duplicates were masked by city aliases (`Bombay`, `BLR`, `Hyd`, trailing spaces) or UTC/IST formatting.\n"
            "- **Mixed UTC & IST (`102,224` raw rows, `30.0%`):** `legacy_pos` stores UTC (`Z`). Skipping conversion mislabels `8,835` night orders as day, `3,329` day orders as night, and `171` post-launch orders as pre-launch.\n"
            "- **Refund `+6 hr` timestamp shift (`10,005` rows):** Every `-R` refund row is stamped exactly 6 hours after delivery. Using the refund's timestamp mislabels **all `1,357` true night refunds as day** and pushes `1,459` evening refunds into night.\n"
            "- **QA test orders (`917` raw, `900` unique):** Internal `C_TEST_QA` orders (`₹1` GMV, `₹75` promo).\n\n"
            "**What came back clean:** All dimension keys, zero city mismatches after mapping, zero missing experiment tags, zero fee contamination (`₹0` / `₹25` night, `₹15` day), and `0` zero-order store-nights."
        )

    st.success("**Takeaway:** Only after standardizing cities, converting UTC→IST, deduplicating, removing QA rows, and joining `-R` refunds back to parent order timestamps can night metrics be trusted.")
    st.divider()

    # ==================================================================
    # SECTION 2: UNIT ECONOMICS (LIVE FILTERED)
    # ==================================================================
    st.markdown('<a id="sec-2"></a>', unsafe_allow_html=True)
    st.header("2. Unit Economics: Nights Lose Money — But Only After Fixed Store Costs")
    st.markdown(
        "The left chart builds per-order contribution margin for your **current sidebar filter**. "
        "The right chart shows how order volume and variable margin shift across all 24 hours (note rider cost jumps from **₹34** daytime → **₹42** at 22:00–23:59 → **₹58** at 00:00–03:59 IST)."
    )

    k_day_full = compute_cm_waterfall(post_d_all, store_nights.iloc[0:0], False)
    k_night_full = compute_cm_waterfall(post_n_all, store_nights, True)
    ctrl_var_cm = post_n_all.loc[post_n_all["experiment_group"] == "control", "cm_before_store"].mean()

    left, right = st.columns([1.15, 1])
    with left:
        wf_labels = ["GM on Goods", "+ Delivery Fee", "= Net Revenue", "− Rider Cost", "− Packaging"]
        wf_vals = [kpi["gm_goods_po"], kpi["del_fee_po"], 0, -kpi["rider_po"], -kpi["pkg_po"]]
        wf_meas = ["absolute", "relative", "total", "relative", "relative"]
        wf_txt = [
            f"₹{kpi['gm_goods_po']:.1f}", f"+₹{kpi['del_fee_po']:.1f}", f"₹{kpi['net_rev_po']:.1f}",
            f"−₹{kpi['rider_po']:.1f}", f"−₹{kpi['pkg_po']:.1f}",
        ]
        if include_fixed and kpi["fixed_po"] > 0:
            wf_labels += ["− Night Store Cost", "= CM / Order"]
            wf_vals += [-kpi["fixed_po"], 0]
            wf_meas += ["relative", "total"]
            wf_txt += [f"−₹{kpi['fixed_po']:.1f}", f"₹{kpi['cm_po']:.1f}"]
        else:
            wf_labels += ["= CM / Order"]
            wf_vals += [0]
            wf_meas += ["total"]
            wf_txt += [f"₹{kpi['cm_po']:.1f}"]

        fig_wf = go.Figure(go.Waterfall(
            orientation="v", measure=wf_meas, x=wf_labels, y=wf_vals,
            textposition="outside", text=wf_txt,
            increasing={"marker": {"color": "#2E7D32"}},
            decreasing={"marker": {"color": "#C62828"}},
            totals={"marker": {"color": "#1565C0"}},
        ))
        fig_wf.update_layout(title="Contribution Margin Waterfall (Filtered, ₹/Order)", height=360, margin=dict(t=40, b=20, l=20, r=20), yaxis_title="₹ per order")
        st.plotly_chart(fig_wf, use_container_width=True)

    with right:
        hr = df_f.groupby(["hour_ist", "hour_band"], as_index=False).agg(
            orders=("order_id", "count"), cm_pre=("cm_before_store", "mean"),
        )
        hr["color"] = np.where(hr["hour_band"] == "night", "#C62828", "#1565C0")
        fig_hr = go.Figure()
        fig_hr.add_bar(x=hr["hour_ist"], y=hr["orders"], name="Orders", marker_color=hr["color"], opacity=0.45, yaxis="y")
        fig_hr.add_scatter(x=hr["hour_ist"], y=hr["cm_pre"], name="Var CM / Ord (₹)", mode="lines+markers", line=dict(color="#212121", width=2), yaxis="y2")
        fig_hr.update_layout(
            title="Hourly Orders & Variable CM Before Store Cost (IST)",
            height=360, margin=dict(t=40, b=20, l=20, r=20),
            xaxis=dict(title="Hour of Day (IST)", dtick=2),
            yaxis=dict(title="Orders"),
            yaxis2=dict(title="Var CM / Order (₹)", overlaying="y", side="right", rangemode="tozero"),
            legend=dict(orientation="h", y=1.1),
        )
        st.plotly_chart(fig_hr, use_container_width=True)

    # Side-by-side comparison table within current city/week/arm filters
    comp_rows = []
    for b in ["day", "night"]:
        sub = base[base["city"].isin(sel_cities) & base["week_num"].isin(sel_weeks) & (base["hour_band"] == b)]
        if sel_exp != "All":
            sub = sub[sub["experiment_group"] == sel_exp]
        if len(sub) == 0:
            continue
        sn_b = (
            store_nights[store_nights["city"].isin(sel_cities) & store_nights["week_num"].isin(sel_weeks)]
            if (b == "night" and sel_exp == "All" and not period_label.startswith("Before"))
            else store_nights.iloc[0:0]
        )
        kk = compute_cm_waterfall(sub, sn_b, include_fixed=len(sn_b) > 0)
        comp_rows.append({
            "Hour Band": b, "Orders": kk["orders"], "Net GMV (₹)": round(kk["net_gmv"], 0),
            "AOV (₹)": round(kk["aov"], 2), "Net Rev / Ord (₹)": round(kk["net_rev_po"], 2),
            "Rider / Ord (₹)": round(kk["rider_po"], 2), "Store Cost / Ord (₹)": round(kk["fixed_po"], 2),
            "CM / Ord (₹)": round(kk["cm_po"], 2), "Total CM (₹)": round(kk["cm_total"], 0),
            "Refund %": round(kk["refund_rate"], 2), "On-Time %": round(kk["ontime_pct"], 2),
            "Repeat 2+ %": round(kk["repeat_rate"], 2),
        })
    st.dataframe(pd.DataFrame(comp_rows), use_container_width=True, hide_index=True)

    st.caption(
        f"**Refund sensitivity (current filter):** Baseline = ₹{kpi['cm_po']:.2f}/order | "
        f"Subtracting 22% of refunds (lost margin) = ₹{kpi['cm_po'] - 0.22 * kpi['refunds'] / kpi['orders']:.2f} | "
        f"Subtracting 100% of refunds (full COGS write-off) = ₹{kpi['cm_po'] - kpi['refunds'] / kpi['orders']:.2f}."
    )
    st.success(
        f"**Takeaway (full post-launch):** Every night order earns **+₹{k_night_full['cm_pre_po']:.2f}** before fixed store cost, "
        f"so variable economics work. Nights flip negative (**−₹{abs(k_night_full['cm_po']):.2f}/order**, **{fmt_inr(k_night_full['cm_total'])}** total) "
        f"because **₹20.61 L** of fixed store cost is spread over **32.75 orders/store-night** instead of **47.2** to break even (**{2300/ctrl_var_cm:.1f}** if everyone paid ₹25)."
    )
    st.divider()

    # ==================================================================
    # SECTION 3: CITY & STORE DRILL-DOWN
    # ==================================================================
    st.markdown('<a id="sec-3"></a>', unsafe_allow_html=True)
    st.header("3. Cities & Stores: Hyderabad and Gurugram Drive 83.8% of Night Losses")
    st.markdown(
        "Variable margin before store cost is nearly identical across all 4 cities (**₹47.7–₹49.7/order**). "
        "The gap between profit and loss comes almost entirely from **orders per store-night**."
    )

    post_w = post_all[post_all["week_num"].isin(sel_weeks)] if not period_label.startswith("Before") else post_all
    city_rows = []
    for c in all_cities:
        sub_n = post_w[(post_w["city"] == c) & (post_w["is_night"] == 1)]
        sn_c = store_nights[(store_nights["city"] == c) & (store_nights["week_num"].isin(post_w["week_num"].unique()))]
        if len(sub_n) == 0 or len(sn_c) == 0:
            continue
        kk = compute_cm_waterfall(sub_n, sn_c, include_fixed=True)
        city_rows.append({
            "City": c, "Night Orders": kk["orders"], "Store-Nights": len(sn_c),
            "Orders / SN": round(kk["orders"] / len(sn_c), 1), "AOV (₹)": round(kk["aov"], 2),
            "Var CM / Ord (₹)": round(kk["cm_pre_po"], 2), "Store Cost / Ord (₹)": round(kk["fixed_po"], 2),
            "CM / Ord (₹)": round(kk["cm_po"], 2), "Total CM (₹)": round(kk["cm_total"], 0),
            "Refund %": round(kk["refund_rate"], 2),
        })
    city_df = pd.DataFrame(city_rows).sort_values("CM / Ord (₹)")

    col_a, col_b = st.columns([1.2, 1])
    with col_a:
        st.dataframe(city_df, use_container_width=True, hide_index=True)
    with col_b:
        fig_c = px.bar(
            city_df, x="City", y="Orders / SN", color="CM / Ord (₹)",
            color_continuous_scale=["#C62828", "#FDD835", "#2E7D32"], color_continuous_midpoint=0,
            text="Orders / SN", title="Night Orders per Store-Night vs Break-Even",
        )
        fig_c.add_hline(y=47.2, line_dash="dash", line_color="#C62828", annotation_text="Break-even (blended: 47.2)")
        fig_c.add_hline(y=37.1, line_dash="dot", line_color="#1565C0", annotation_text="Break-even (@₹25 fee: 37.1)")
        fig_c.update_layout(height=320, margin=dict(t=40, b=20, l=20, r=20))
        st.plotly_chart(fig_c, use_container_width=True)

    drill_city = st.selectbox("Drill down into individual night-enabled stores:", ["All Cities"] + all_cities, index=0)
    sn_drill = store_nights[store_nights["week_num"].isin(post_w["week_num"].unique())].copy()
    ord_drill = post_w[post_w["is_night"] == 1].copy()
    if drill_city != "All Cities":
        sn_drill = sn_drill[sn_drill["city"] == drill_city]
        ord_drill = ord_drill[ord_drill["city"] == drill_city]

    store_rows = []
    for sid, gsn in sn_drill.groupby("store_id"):
        gs_ord = ord_drill[ord_drill["store_id"] == sid]
        n_sn, n_o = len(gsn), len(gs_ord)
        fixed_s = gsn["fixed_store_cost"].sum()
        var_cm = gs_ord["cm_before_store"].sum()
        tot_cm = var_cm - fixed_s
        store_rows.append({
            "City": gsn["city"].iloc[0], "Store": sid, "Night Orders": n_o,
            "Orders / SN": round(n_o / n_sn, 1), "Var CM / Ord (₹)": round(var_cm / n_o, 2) if n_o else 0.0,
            "Store Cost / Ord (₹)": round(fixed_s / n_o, 2) if n_o else np.nan,
            "CM / Ord (₹)": round(tot_cm / n_o, 2) if n_o else np.nan, "Total CM (₹)": round(tot_cm, 0),
        })
    sdf = pd.DataFrame(store_rows).sort_values("CM / Ord (₹)")

    sd_l, sd_r = st.columns([1.1, 1.2])
    with sd_l:
        st.dataframe(sdf, use_container_width=True, hide_index=True, height=290)
    with sd_r:
        fig_s = px.bar(
            sdf, x="Store", y="CM / Ord (₹)", color="City",
            title="Fully-Loaded Night CM / Order by Store (₹)",
            text=sdf["CM / Ord (₹)"].map(lambda x: f"₹{x:.1f}"),
        )
        fig_s.add_hline(y=0, line_color="#212121")
        fig_s.update_layout(height=290, margin=dict(t=40, b=20, l=20, r=20))
        st.plotly_chart(fig_s, use_container_width=True)

    st.success(
        "**Takeaway:** **Bengaluru** (`45.0` ord/sn, `−₹1.77/ord`; store `SBEN01` already `+₹0.25/ord`) and **Mumbai** (`40.1` ord/sn, `−₹9.41/ord`) "
        "are already close to profitable. **Hyderabad** (`−₹52.14/ord`) and **Gurugram** (`−₹50.65/ord`) drive **83.8%** of total night losses on **35.1%** of orders."
    )
    st.divider()

    # ==================================================================
    # SECTION 4: WHAT HAPPENED AFTER INTRODUCING FREE DELIVERY?
    # ==================================================================
    st.markdown('<a id="sec-4"></a>', unsafe_allow_html=True)
    st.header("4. What Happened After Introducing Free Delivery? (Novelty Spike → Zero Lift)")
    st.markdown(
        "42,000 customers were randomly assigned 50/50 to **Free Delivery (₹0 fee, n=21,098)** or **Control (₹25 fee, n=20,902)**. "
        "Looking only at the 8-week average (**+14.85%** more night orders/user) makes the waiver look like a win—until you check **week by week** and **rupees spent**."
    )

    wk_df = compute_weekly_itt(post_n_all, t_ids_all, c_ids_all)
    t_ord_tot = int((post_n_all["experiment_group"] == "free_delivery").sum())
    c_ord_tot = int((post_n_all["experiment_group"] == "control").sum())
    inc_orders = (t_ord_tot / len(t_ids_all) - c_ord_tot / len(c_ids_all)) * len(t_ids_all)
    fees_waived = 25.0 * t_ord_tot
    sub_per_inc = fees_waived / inc_orders
    t_cm_pu = post_n_all[post_n_all["experiment_group"] == "free_delivery"]["cm_before_store"].sum() / len(t_ids_all)
    c_cm_pu = post_n_all[post_n_all["experiment_group"] == "control"]["cm_before_store"].sum() / len(c_ids_all)

    ex_l, ex_r = st.columns(2)
    with ex_l:
        fig_w = go.Figure()
        fig_w.add_scatter(x=wk_df["Launch Week"], y=wk_df["Free Delivery"], name="Free Delivery (₹0)", mode="lines+markers", line=dict(color="#2E7D32", width=3))
        fig_w.add_scatter(x=wk_df["Launch Week"], y=wk_df["Control"], name="Control (₹25)", mode="lines+markers", line=dict(color="#1565C0", width=3))
        fig_w.add_annotation(x="W1", y=wk_df.loc[0, "Free Delivery"], text=f"W1: +{wk_df.loc[0, 'Lift %']:.1f}%", showarrow=True, ay=-26, font=dict(color="#2E7D32"))
        fig_w.add_annotation(x="W8", y=wk_df.loc[7, "Free Delivery"], text=f"W8: {wk_df.loc[7, 'Lift %']:+.2f}% (p=0.99)", showarrow=True, ay=-30, font=dict(color="#C62828"))
        fig_w.update_layout(title="Night Orders per Assigned User (W1 → W8)", height=340, margin=dict(t=40, b=20, l=20, r=20), yaxis_title="Orders / user", legend=dict(orientation="h", y=1.1))
        st.plotly_chart(fig_w, use_container_width=True)
    with ex_r:
        fig_ci = go.Figure()
        fig_ci.add_scatter(
            x=wk_df["Launch Week"], y=wk_df["Abs Diff"], mode="markers+lines",
            error_y=dict(type="data", array=wk_df["CI Hi"] - wk_df["Abs Diff"], arrayminus=wk_df["Abs Diff"] - wk_df["CI Lo"], visible=True),
            marker=dict(size=8, color="#C62828"), line=dict(color="#C62828"), name="Diff (T − C)",
        )
        fig_ci.add_hline(y=0, line_dash="dash", line_color="#212121")
        fig_ci.update_layout(title="Weekly Lift (Free − Control) With 95% CI", height=340, margin=dict(t=40, b=20, l=20, r=20), yaxis_title="Orders / user (T − C)")
        st.plotly_chart(fig_ci, use_container_width=True)

    em1, em2, em3, em4 = st.columns(4)
    em1.metric("Pooled 8-Wk Order Lift", "+14.85%", "0.7467 vs 0.6501 (p=1.6e-10)", delta_color="off")
    em2.metric("Week 8 Order Lift", f"{wk_df.loc[7, 'Lift %']:+.2f}%", "p = 0.994 (statistically zero)", delta_color="off")
    em3.metric("Subsidy / Incremental Order", f"₹{sub_per_inc:,.2f}", f"vs ₹{ctrl_var_cm:.2f} control var CM", delta_color="off")
    em4.metric("Night Var CM / User (T − C)", f"₹{t_cm_pu - c_cm_pu:+.2f}", "95% CI [−₹14.16, −₹10.80]", delta_color="off")

    with st.expander("View weekly numbers & randomization / balance checks"):
        st.dataframe(wk_df.round(4), use_container_width=True, hide_index=True)
        st.markdown(
            "- **SRM check:** `21,098` (50.23%) vs `20,902` (49.77%), `χ² = 0.915`, `p = 0.339` — pass.\n"
            "- **Pre-launch balance:** Orders/user (`p = 0.826`), GMV (`p = 0.534`), CM (`p = 0.484`), AOV (`p = 0.138`), city mix (`χ² = 2.41`) all pass. "
            "Small drift on `pre_active` (`+1.05 pp`, `p = 0.0017`) and tenure (`−2.95 d`, `p = 0.0088`) was checked via HC1 covariate-adjusted OLS: estimates are unchanged "
            "(`night_orders`: `+0.0970` vs `+0.0966`, `night_cm`: `−₹12.49` vs `−₹12.48`, `W8`: `+0.00007`, `p = 0.983`).\n"
            "- **Conversion & habit test:** Conversion was flat (`21.53%` vs `21.18%`, `p = 0.377`). Early W1–W2 night buyers retained identically in W5–W8 "
            "(`78.90%` free delivery vs `78.57%` control)."
        )

    st.success(
        f"**Takeaway:** Free delivery acted like a short-term coupon for existing night buyers—lifting orders **+36.6%** in Week 1, "
        f"decaying **−4.26 pp/week**, and hitting **zero by Week 8**. Over 8 weeks it paid **₹{sub_per_inc:.0f}** per extra order worth **₹{ctrl_var_cm:.0f}**, "
        f"and did not create a habit (W1–W2 retention is ~79% in both groups)."
    )
    st.divider()

    # ==================================================================
    # SECTION 5: HALO, OPERATIONAL CHECKS & 4-WEEK FORECAST
    # ==================================================================
    st.markdown('<a id="sec-5"></a>', unsafe_allow_html=True)
    st.header("5. Halo Effect, Operational Checks & 4-Week Demand Forecast")

    d_t = post_d_all[post_d_all["experiment_group"] == "free_delivery"].shape[0] / len(t_ids_all)
    d_c = post_d_all[post_d_all["experiment_group"] == "control"].shape[0] / len(c_ids_all)
    day_cm_diff = (
        post_d_all[post_d_all["experiment_group"] == "free_delivery"]["cm_before_store"].sum() / len(t_ids_all)
        - post_d_all[post_d_all["experiment_group"] == "control"]["cm_before_store"].sum() / len(c_ids_all)
    )
    tot_cm_diff = (t_cm_pu - c_cm_pu) + day_cm_diff
    can_n = len(cancelled[(cancelled["since_launch"] == True) & (cancelled["hour_band"] == "night")])
    can_d = len(cancelled[(cancelled["since_launch"] == True) & (cancelled["hour_band"] == "day")])
    can_n_rate = can_n / (can_n + len(post_n_all)) * 100
    can_d_rate = can_d / (can_d + len(post_d_all)) * 100

    om1, om2, om3, om4 = st.columns(4)
    om1.metric("Day Orders / User (T − C)", f"{d_t - d_c:+.3f}", "p = 0.275 (no proven halo)", delta_color="off")
    om2.metric("Total D+N Var CM (T − C)", f"₹{tot_cm_diff:+.2f}/user", "p = 0.020 (still negative)", delta_color="off")
    om3.metric("Night On-Time @ 10m SLA", f"{(post_n_all['delivered_minutes']<=10).mean()*100:.1f}%", f"Headline {k_night_full['ontime_pct']:.1f}% uses 15m SLA", delta_color="off")
    om4.metric("Night Cancel / Refund %", f"{can_n_rate:.2f}% / {k_night_full['refund_rate']:.2f}%", f"vs {can_d_rate:.2f}% / {k_day_full['refund_rate']:.2f}% day", delta_color="off")

    hist = forecast[forecast["type"] == "actual"]
    fut = forecast[forecast["type"] == "forecast"]
    mode = st.radio(
        "4-week night demand forecast (23 Nov – 20 Dec 2026):",
        ["Damped Holt-Winters (best 14-day backtest, MAPE 3.1%)", "100% Control Steady-State (₹25 fee, OLS + DoW)"],
        horizontal=True,
    )
    fig_fc = go.Figure()
    if "Holt" in mode:
        fig_fc.add_scatter(x=hist["order_date"], y=hist["orders"], name="Actual (All)", line=dict(color="#1565C0", width=2))
        fig_fc.add_scatter(x=fut["order_date"], y=fut["hi_95"], mode="lines", line=dict(width=0), showlegend=False)
        fig_fc.add_scatter(x=fut["order_date"], y=fut["lo_95"], mode="lines", line=dict(width=0), fill="tonexty", fillcolor="rgba(46,125,50,0.18)", name="95% PI")
        fig_fc.add_scatter(x=fut["order_date"], y=fut["orders"], name="Forecast", line=dict(color="#2E7D32", width=2.5, dash="dash"))
        tot_fc, lo_fc, hi_fc = fut["orders"].sum(), fut["lo_95"].sum(), fut["hi_95"].sum()
    else:
        fig_fc.add_scatter(x=hist["order_date"], y=hist["ctrl_scaled_orders"], name="Control Scaled (100%)", line=dict(color="#1565C0", width=2))
        fig_fc.add_scatter(x=fut["order_date"], y=fut["ctrl_hi_95"], mode="lines", line=dict(width=0), showlegend=False)
        fig_fc.add_scatter(x=fut["order_date"], y=fut["ctrl_lo_95"], mode="lines", line=dict(width=0), fill="tonexty", fillcolor="rgba(230,81,0,0.18)", name="95% PI")
        fig_fc.add_scatter(x=fut["order_date"], y=fut["ctrl_scaled_orders"], name="Forecast (₹25 fee)", line=dict(color="#E65100", width=2.5, dash="dash"))
        tot_fc, lo_fc, hi_fc = fut["ctrl_scaled_orders"].sum(), fut["ctrl_lo_95"].sum(), fut["ctrl_hi_95"].sum()

    fig_fc.update_layout(height=320, margin=dict(t=20, b=20, l=20, r=20), yaxis_title="Daily night orders")
    st.plotly_chart(fig_fc, use_container_width=True)
    st.success(
        f"**Takeaway:** No statistically proven day-order halo (`+0.033`, `p = 0.275`; DiD `+0.039`, `p = 0.125`), and night ops carry higher friction "
        f"(1.65× cancels, 1.50× refunds, median delivery 13 min vs 9 min day). Both forecast models converge to **~{tot_fc/28:.0f} night orders/day** "
        f"(**{tot_fc:,.0f}** over 28 days, conservative 95% PI `[{lo_fc:,.0f}, {hi_fc:,.0f}]`) — ~31.6 orders/store-night across 16 stores, confirming demand won't break even on its own without fixing pricing and store footprint."
    )
    st.divider()

    # ==================================================================
    # SECTION 6: ASK THE DATA (READ-ONLY SQL)
    # ==================================================================
    st.markdown('<a id="sec-6"></a>', unsafe_allow_html=True)
    st.header("6. Ask the Data — Read-Only SQL Explorer (Bonus)")
    with st.expander("Open interactive SQL box (includes all 12 verified business questions)", expanded=False):
        presets = {
            "Q1 — Delivered orders (all 16 weeks)": "SELECT COUNT(*) AS delivered_orders FROM orders_clean;",
            "Q2 — Net GMV by city since launch": "SELECT city, ROUND(SUM(net_gmv), 2) AS net_gmv, RANK() OVER (ORDER BY SUM(net_gmv) DESC) AS rnk FROM orders_clean WHERE since_launch=1 GROUP BY city ORDER BY net_gmv DESC;",
            "Q3 — Night share % since launch": "SELECT SUM(is_night) AS night_orders, COUNT(*) AS total_orders, ROUND(100.0*SUM(is_night)/COUNT(*), 2) AS night_share_pct FROM orders_clean WHERE since_launch=1;",
            "Q4 — AOV night vs day": "SELECT hour_band, COUNT(*) AS orders, ROUND(AVG(gmv), 2) AS aov FROM orders_clean WHERE since_launch=1 GROUP BY hour_band;",
            "Q5 — On-time % night vs day": "SELECT hour_band, ROUND(100.0*AVG(on_time), 2) AS on_time_pct, ROUND(AVG(promised_minutes), 1) AS avg_sla_min FROM orders_clean WHERE since_launch=1 GROUP BY hour_band;",
            "Q6 — CM / order night vs day": "WITH b AS (SELECT hour_band, COUNT(*) n, SUM(net_revenue-rider_cost_per_order-packaging_cost) cm_pre FROM orders_clean WHERE since_launch=1 GROUP BY hour_band), f AS (SELECT 'night' hour_band, SUM(fixed_store_cost) fc FROM store_nights) SELECT b.hour_band, b.n, ROUND((b.cm_pre-COALESCE(f.fc,0))/b.n, 2) cm_per_order FROM b LEFT JOIN f ON b.hour_band=f.hour_band;",
            "Q7 — Worst city CM / night order": "WITH c AS (SELECT city, COUNT(*) n, SUM(cm_before_store) cm_pre FROM orders_clean WHERE since_launch=1 AND is_night=1 GROUP BY city), f AS (SELECT city, SUM(fixed_store_cost) fc FROM store_nights GROUP BY city) SELECT c.city, c.n, ROUND((c.cm_pre-f.fc)/c.n, 2) cm_per_night_order FROM c JOIN f ON c.city=f.city ORDER BY 3 ASC;",
            "Q8 — Night repeat rate (2+)": "WITH u AS (SELECT customer_id, COUNT(*) n FROM orders_clean WHERE since_launch=1 AND is_night=1 GROUP BY customer_id) SELECT COUNT(*) night_users, SUM(n>=2) repeat_2p, ROUND(100.0*SUM(n>=2)/COUNT(*), 2) repeat_pct FROM u;",
            "Q9 — Refund rate night vs day": "SELECT hour_band, ROUND(100.0*SUM(refund_amount)/SUM(gmv), 2) AS refund_rate_pct FROM orders_clean WHERE since_launch=1 GROUP BY hour_band;",
            "Q10/Q11 — Cleaning audit log": "SELECT * FROM cleaning_audit_log;",
            "Q12 — Experiment night orders / user": "WITH a AS (SELECT experiment_group, COUNT(*) u FROM experiment_assignment GROUP BY experiment_group), n AS (SELECT experiment_group, COUNT(*) o FROM orders_clean WHERE since_launch=1 AND is_night=1 GROUP BY experiment_group) SELECT a.experiment_group, a.u, n.o, ROUND(1.0*n.o/a.u, 6) orders_per_user FROM a JOIN n ON a.experiment_group=n.experiment_group;",
            "Top 5 most profitable night stores": "WITH s AS (SELECT store_id, city, COUNT(*) n, SUM(cm_before_store) cm_pre FROM orders_clean WHERE since_launch=1 AND is_night=1 GROUP BY store_id, city), f AS (SELECT store_id, SUM(fixed_store_cost) fc FROM store_nights GROUP BY store_id) SELECT s.city, s.store_id, s.n, ROUND((s.cm_pre-f.fc)/s.n, 2) cm_po, ROUND(s.cm_pre-f.fc, 0) cm_total FROM s JOIN f ON s.store_id=f.store_id ORDER BY cm_po DESC LIMIT 5;",
        }
        preset_choice = st.selectbox("Quick questions (verified SQL):", list(presets.keys()))
        nl_q = st.text_input("Or type a plain-English keyword (e.g., 'refund', 'worst city', 'experiment lift', 'profit store'):")
        default_sql = presets[preset_choice]
        if nl_q.strip():
            q_low = nl_q.lower()
            if "refund" in q_low:
                default_sql = presets["Q9 — Refund rate night vs day"]
            elif "repeat" in q_low:
                default_sql = presets["Q8 — Night repeat rate (2+)"]
            elif "city" in q_low and ("worst" in q_low or "margin" in q_low or "loss" in q_low):
                default_sql = presets["Q7 — Worst city CM / night order"]
            elif "gmv" in q_low:
                default_sql = presets["Q2 — Net GMV by city since launch"]
            elif "time" in q_low or "sla" in q_low:
                default_sql = presets["Q5 — On-time % night vs day"]
            elif "experiment" in q_low or "free" in q_low or "lift" in q_low:
                default_sql = presets["Q12 — Experiment night orders / user"]
            elif "store" in q_low or "profit" in q_low:
                default_sql = presets["Top 5 most profitable night stores"]
            elif "aov" in q_low or "basket" in q_low:
                default_sql = presets["Q4 — AOV night vs day"]
            elif "dup" in q_low or "utc" in q_low or "clean" in q_low:
                default_sql = presets["Q10/Q11 — Cleaning audit log"]
            elif "share" in q_low:
                default_sql = presets["Q3 — Night share % since launch"]
            else:
                default_sql = presets["Q6 — CM / order night vs day"]

        sql_text = st.text_area("SQL (read-only SELECT / WITH only):", value=default_sql, height=100)
        if st.button("Run Query", type="primary"):
            cleaned = sql_text.strip().lstrip(";").strip()
            first_word = cleaned.split()[0].upper() if cleaned else ""
            if first_word not in {"SELECT", "WITH"}:
                st.error("Only read-only SELECT or WITH queries are permitted.")
            else:
                try:
                    with sqlite3.connect(f"file:{DB_PATH.as_posix()}?mode=ro", uri=True) as conn:
                        res = pd.read_sql_query(cleaned, conn)
                    st.dataframe(res, use_container_width=True, hide_index=True)
                    st.caption(f"Returned {len(res):,} row(s).")
                except Exception as exc:
                    st.error(f"Query error: {exc}")

    st.divider()

    # ==================================================================
    # SECTION 7: FINAL CONCLUSIONS & ACTION PLAN
    # ==================================================================
    st.markdown('<a id="sec-7"></a>', unsafe_allow_html=True)
    st.header("7. Conclusions & Recommended Decision")

    fixed_all = len(store_nights) * 2300.0
    scale_t = len(exp) / len(t_ids_all)
    scale_c = len(exp) / len(c_ids_all)
    cm_100_free = post_n_all[post_n_all["experiment_group"] == "free_delivery"]["cm_before_store"].sum() * scale_t - fixed_all
    cm_100_ctrl = post_n_all[post_n_all["experiment_group"] == "control"]["cm_before_store"].sum() * scale_c - fixed_all
    late_n = post_n_all[post_n_all["launch_week"] >= 5]
    cm_late_free = late_n[late_n["experiment_group"] == "free_delivery"]["cm_before_store"].sum() * scale_t * 2.0 - fixed_all

    city_ctrl_net = {}
    for c in all_cities:
        gc_u = customers[customers["city"] == c].merge(exp, on="customer_id")
        sc = len(gc_u) / (gc_u["experiment_group"] == "control").sum()
        var_c = post_n_all[(post_n_all["city"] == c) & (post_n_all["experiment_group"] == "control")]["cm_before_store"].sum() * sc
        city_ctrl_net[c] = var_c - (4 * 56 * 2300.0)

    cm_blr_mum = city_ctrl_net["Bengaluru"] + city_ctrl_net["Mumbai"]
    cm_2hub_all = sum(city_ctrl_net.values()) + 2 * (2 * 56 * 2300.0)

    scen_df = pd.DataFrame([
        {"Scenario": "100% Free Delivery<br>(W5–W8 pace)", "Net CM (₹)": cm_late_free},
        {"Scenario": "100% Free Delivery<br>(8-wk avg)", "Net CM (₹)": cm_100_free},
        {"Scenario": "Actual 50/50 Mix<br>(last 8 weeks)", "Net CM (₹)": k_night_full["cm_total"]},
        {"Scenario": "100% ₹25 Fee<br>(all 16 stores)", "Net CM (₹)": cm_100_ctrl},
        {"Scenario": "₹25 Fee: BLR + MUM<br>only (8 stores)", "Net CM (₹)": cm_blr_mum},
        {"Scenario": "₹25 Fee: 2-Hub Pilot<br>HYD/GUR (upper bound*)", "Net CM (₹)": cm_2hub_all},
    ])
    scen_df["Color"] = np.where(scen_df["Net CM (₹)"] >= 0, "#2E7D32", "#C62828")

    fc_l, fc_r = st.columns([1.25, 1])
    with fc_l:
        fig_sc = go.Figure(go.Bar(
            x=scen_df["Scenario"], y=scen_df["Net CM (₹)"], marker_color=scen_df["Color"],
            text=[fmt_inr(v) for v in scen_df["Net CM (₹)"]], textposition="outside",
        ))
        fig_sc.add_hline(y=0, line_color="#212121")
        fig_sc.update_layout(
            title="8-Week Night Contribution Margin by Policy Choice (₹)",
            height=350, margin=dict(t=40, b=30, l=20, r=20), yaxis_title="Net CM (₹)",
        )
        st.plotly_chart(fig_sc, use_container_width=True)
    with fc_r:
        st.markdown(
            "### Final Verdict\n"
            "1. **Stop subsidizing nights (Week 1):** End the ₹25 fee waiver immediately. It costs ~₹193 per incremental order worth ~₹62 and gave zero lift by Week 8 (`p = 0.994`).\n"
            "2. **Keep Bengaluru & Mumbai at 4 stores each:** Under ₹25 fees, Bengaluru generates **+₹75.4k** over 8 weeks and Mumbai is essentially break-even (**−₹6.1k**).\n"
            "3. **Right-size Hyderabad & Gurugram (Weeks 2–5):** Pilot **2 hub stores per city** for 4 weeks. If longer rider trips or SLAs break the math, pause nights in those cities.\n"
            "4. **Do not rely on Growth's halo argument:** Day orders moved `+0.033` (`p = 0.275`). The real retention comes from the night service itself (~79% W5–W8 retention in both arms).\n"
            "5. **Check refund & shift-hour costs (Week 6):** Confirm whether night refunds (`2.72%`) are full write-offs (`−₹12.9/ord` extra hit) and whether `03:00–04:00` (`10.1%` of volume) can be trimmed."
        )
    st.caption(
        "*2-hub upper bound assumes full demand transfers from 2 closed stores to 2 remaining hub stores with unchanged ₹58 rider cost. "
        "See CFO_MEMO.md and REPORT.md in the repo for the full written brief and SQL proof."
    )


if __name__ == "__main__":
    main()
