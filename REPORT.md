# Zippto Night Owl — Analysis Report

**Dataset:** `zippto_night_owl_v1.1` (340,249 raw rows, 16 weeks: 3 Aug – 22 Nov 2026 IST; night launch: 28 Sep 2026, 00:00 IST)  
**Dashboard:** Single-page Streamlit app (`streamlit run app.py`, see `app.py`)  
**Companion Docs:** `CFO_MEMO.md` / `CFO_MEMO.pdf` (1-page executive memo) · `AI_JUDGMENT.md` (AI verification log) · `REPORT.pdf` (PDF copy of this report)  
**Executable SQL:** `clean_data/q12_business_questions.sql` (verified against `clean_data/zippto.db`)

---

## Executive Summary

Night delivery lost **₹6,31,513 (−₹21.52/order)** over its first 8 weeks across 29,343 delivered orders. The CFO is right that nights currently burn cash, and Growth is right that night orders repeat strongly (`85.72%` 2+ orders) — but **neither shutting down all nights nor keeping free delivery is the right move**.

- **Why nights lose money:** Variable unit economics are positive (**+₹48.71/order** before fixed store cost). The loss comes from **₹20.61 lakh** of fixed store cost (`₹2,300 × 896` store-nights) spread over **32.75 orders/store-night** vs **47.2** needed to break even at blended fees (**37.1** at ₹25 fee).
- **Where the loss sits:** Hyderabad (`−₹52.14/ord`) and Gurugram (`−₹50.65/ord`) generate **83.8%** of total losses on **35.1%** of orders. At 100% ₹25 fee, **Bengaluru flips profitable (+₹75.4k)** and **Mumbai is ~break-even (−₹6.1k)**.
- **Why free delivery should end:** The pooled **+14.85%** order lift fades from **+36.6%** in Week 1 to **−0.03%** (`p = 0.994`) in Week 8. Over 8 weeks it paid **₹193.29** in waived fees per incremental order earning **₹61.99** of variable margin, did not lift conversion (`p = 0.377`), did not improve cohort retention (`78.9%` vs `78.6%`), and did not prove a day-order halo (`p = 0.275`).

---

## M1 — Data Quality Audit & Cleaning

All profiling checks ran read-only in `01_data_audit.py` and `01b_deep_diagnostics.py` before writing the assertion-verified pipeline `02_clean_data.py`.

### Issues Found & Fixed

| # | Issue | Detection & Proof | Fix | Before → After |
|---|---|---|---|---|
| 1 | **City spelling, casing, whitespace** | `orders.city` had 13 strings (`BLR`, `Bangalore`, `bengaluru `, `Bombay`, `mumbai`, `Gurgaon`, `gurugram`, `Hyd`, `hyderabad `). Cross-tab vs `stores.city`: 0 mismatches. | Strip, lowercase, map to 4 canonical names | `13` values → **`4`** |
| 2 | **Mixed UTC & IST timestamps** | `102,224` rows (`30.04%`, 100% `legacy_pos`) end in `Z` (UTC); `238,025` (`app`) are naive IST. Naive `to_datetime(..., errors='coerce')` silently nulled all `app` rows. Ignoring UTC misclassifies `8,835` night→day, `3,329` day→night, and `171` post-launch→pre-launch. | Split on `endsWith('Z')`, parse dual formats, convert UTC → `Asia/Kolkata` | `2` formats → **`1` tz-aware IST** (`0` NaT) |
| 3 | **Hidden duplicate rows** | Raw full-row `duplicated()` found only `1,133`, while `order_id` had **`3,702`** extra rows (`1,022` city spelling only, `775` UTC/IST+source only, `772` both, `1,133` exact). Zero financial/key conflicts inside pairs. | Deduplicate on `order_id` **after** city & IST standardization (prefer `app`) | `340,249` → **`336,547`** (`-3,702`: `3,477` DEL, `123` REF, `102` CAN; incl. `17` test dups) |
| 4 | **Internal QA / test orders** | Anti-join flagged `917` orphan `customer_id` rows (`C_TEST_QA`), matching `is_test=True`, `order_id` prefix `T`, and `gmv=1.0` 1-to-1. | Drop `is_test=True` after dedup (`900` unique: `870` DEL, `30` CAN) | `336,547` → **`335,647`** (`-900` unique; `-917` raw) |
| 5 | **Negative refund rows (`-R` suffix)** | `10,128` raw (`10,005` unique) `REFUNDED` rows had `order_id` ending in `-R` and negative `gmv`. After stripping `-R`, `10,005 / 10,005` match a unique non-test `DELIVERED` parent (same customer & store, 20–100% of GMV). | Join `-R` to parent `order_id`, store positive `refund_amount` column | `335,647` → **`325,642`** order rows |
| 6 | **Refund `+6 hr` timestamp shift** | All `10,005` refunds were stamped exactly `+360.0 min` (`std = 0.0`) after the parent order, creating `1,473` fake pre-launch night rows, `640` closed-store night rows, and `36` Week-17 rows. Using refund timestamps misclassifies **all `1,357` true night refunds as day** and dumps `1,459` evening refunds into night. | Inherit parent order's IST timestamp, date, and hour band | `0` pre-launch night / `0` closed-store / `0` Week-17 rows |
| 7 | **Cancelled status filter** | `8,661` unique non-test `CANCELLED` rows (stored in `orders_cancelled.csv` for cancel-rate checks). | Filter analytical table to `DELIVERED` | `325,642` → **`316,981`** clean delivered orders |

### Baseline Checks That Passed Clean
- Dimension keys unique and null-free: `customers` (42,000), `stores` (28), `riders` (240), `experiment_assignment` (42,000), `cost_rider_by_hour` (24).
- `0` city mismatches across `orders`, `stores`, `riders`, and `customers` post-normalization.
- `0` missing `experiment_group` tags; `0` orders before `signup_date`; `0` null `delivered_minutes` on delivered rows.
- `SAVE15` (day) and `NIGHT15` (night) follow `min(15% * gmv, 75)` with `₹0.00` max error.
- Zero fee contamination: day 100% `₹15`; night 100% `₹0` (`free_delivery`) and `₹25` (`control`).
- `legacy_pos` share is stable at `29.6%–30.5%` across all 16 weeks.
- `0` zero-order store-nights among `16 × 56 = 896` store-nights (`min 10`, `median 31`, `max 66`).

---

## M2 — Unit Economics (Since Launch: 28 Sep – 22 Nov 2026)

### Per-Order Contribution Margin Waterfall (`cost_sheet.json` Formula)

| Line Item | Pre-Launch Day (Wk 1–8) | Post-Launch Day (Wk 9–16) | Post-Launch Night (00–04 IST) |
|---|---:|---:|---:|
| Delivered Orders | 143,255 | 144,383 | 29,343 |
| AOV (Gross GMV) | ₹576.79 | ₹575.30 | ₹475.08 |
| Avg Discount | −₹11.84 | −₹11.73 | −₹10.84 |
| Gross Margin on Goods (22%) | ₹124.29 | ₹123.99 | ₹102.13 |
| Delivery Fee | +₹15.00 | +₹15.00 | +₹11.58 |
| **Net Revenue** | **₹139.29** | **₹138.99** | **₹113.71** |
| Rider Cost | −₹34.81 | −₹34.81 | −₹58.00 |
| Packaging Cost | −₹7.00 | −₹7.00 | −₹7.00 |
| **Variable CM (pre-store)** | **+₹97.48** | **+₹97.17** | **+₹48.71** |
| Fixed Night Store Cost (`₹2,300 × 896 / orders`) | ₹0.00 | ₹0.00 | −₹70.23 |
| **Contribution Margin / Order** | **+₹97.48** | **+₹97.17** | **−₹21.52** |
| Total CM (₹) | +₹1,39,64,104 | +₹1,40,30,314 | **−₹6,31,513** |
| *Sensitivity: −22% of refund* | — | *+₹94.88* | *−₹24.36* |
| *Sensitivity: −100% of refund* | — | *+₹86.76* | *−₹34.44* |

### Night Economics by City (224 Store-Nights / City, ₹5,15,200 Fixed / City)

| City | Night Orders | Orders / SN | AOV | Var CM / Ord | Fixed / Ord | **CM / Ord** | Total Night CM | Refund % |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **Hyderabad** | 5,061 | 22.6 | ₹478.21 | +₹49.65 | −₹101.80 | **−₹52.14** | −₹2,63,896 | 2.40% |
| **Gurugram** | 5,239 | 23.4 | ₹471.39 | +₹47.68 | −₹98.34 | **−₹50.65** | −₹2,65,380 | 2.73% |
| **Mumbai** | 8,973 | 40.1 | ₹472.94 | +₹48.01 | −₹57.42 | **−₹9.41** | −₹84,422 | 2.82% |
| **Bengaluru** | 10,070 | 45.0 | ₹477.32 | +₹49.39 | −₹51.16 | **−₹1.77** | −₹17,816 | 2.78% |

### Day Economics by City (Since Launch, 04:00–24:00 IST)

| City | Day Orders | AOV | Avg Discount | Net Revenue / Ord | Rider / Ord | Packaging | **CM / Ord** | Total Day CM | Refund % |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **Bengaluru** | 48,679 | ₹574.42 | −₹11.70 | ₹138.80 | −₹34.81 | −₹7.00 | **+₹96.98** | +₹47,21,095 | 1.83% |
| **Hyderabad** | 25,581 | ₹575.15 | −₹11.80 | ₹138.94 | −₹34.80 | −₹7.00 | **+₹97.14** | +₹24,84,849 | 1.76% |
| **Mumbai** | 44,353 | ₹575.08 | −₹11.62 | ₹138.96 | −₹34.82 | −₹7.00 | **+₹97.14** | +₹43,08,567 | 1.83% |
| **Gurugram** | 25,770 | ₹577.50 | −₹11.88 | ₹139.44 | −₹34.81 | −₹7.00 | **+₹97.63** | +₹25,15,802 | 1.79% |

**Store highlight:** `SBEN01` (46.2 ord/sn) is already positive at **+₹0.25/order** (`+₹637`). Full store-level breakdown and hourly curve (`06–21` ₹34 rider, `22–23` ₹42, `00–03` ₹58) are in `03_unit_economics_and_q12.py` and `app.py`.

---

## M3 — The 12 Business Questions (Pandas & SQL Verified)

All 12 queries below execute identically against `clean_data/zippto.db` (also saved in `clean_data/q12_business_questions.sql`).

| # | Question | Answer | SQL Query |
|---|---|---|---|
| 1 | Delivered orders after cleaning (all 16 weeks) | **316,981** | `SELECT COUNT(*) AS delivered_orders_all_16w FROM orders_clean;` |
| 2 | Net GMV by city since launch, ranked | **1. Bengaluru:** ₹32,123,771.74<br>**2. Mumbai:** ₹29,164,027.49<br>**3. Gurugram:** ₹17,017,372.66<br>**4. Hyderabad:** ₹16,815,852.52 | `SELECT city, ROUND(SUM(gmv - refund_amount), 2) AS net_gmv, RANK() OVER (ORDER BY SUM(gmv - refund_amount) DESC) AS city_rank FROM orders_clean WHERE since_launch = 1 GROUP BY city ORDER BY net_gmv DESC;` |
| 3 | Share of orders since launch that are night (%) | **16.89%** (`29,343 / 173,726`) | `SELECT COUNT(*) AS total_orders, SUM(is_night) AS night_orders, ROUND(100.0 * SUM(is_night) / COUNT(*), 4) AS night_share_pct FROM orders_clean WHERE since_launch = 1;` |
| 4 | AOV (GMV) of night and day orders since launch | **Night:** ₹475.08<br>**Day:** ₹575.30 | `SELECT hour_band, COUNT(*) AS orders, ROUND(AVG(gmv), 2) AS aov_gmv FROM orders_clean WHERE since_launch = 1 GROUP BY hour_band ORDER BY hour_band DESC;` |
| 5 | On-time % night and day since launch | **Night:** 80.31% (15m SLA)<br>**Day:** 66.58% (10m SLA) | `SELECT hour_band, COUNT(*) AS orders, SUM(on_time) AS on_time_orders, ROUND(100.0 * SUM(on_time) / COUNT(*), 4) AS on_time_pct FROM orders_clean WHERE since_launch = 1 GROUP BY hour_band ORDER BY hour_band DESC;` |
| 6 | Contribution margin / order night and day | **Night:** **−₹21.52**<br>**Day:** **+₹97.17** | `WITH band_agg AS (SELECT hour_band, COUNT(*) AS orders, SUM(net_revenue) AS net_revenue, SUM(rider_cost_per_order) AS rider_cost, SUM(packaging_cost) AS packaging_cost FROM orders_clean WHERE since_launch = 1 GROUP BY hour_band), night_fixed AS (SELECT 'night' AS hour_band, SUM(fixed_store_cost) AS store_cost FROM store_nights) SELECT b.hour_band, ROUND((b.net_revenue - b.rider_cost - b.packaging_cost - COALESCE(n.store_cost, 0)) / b.orders, 2) AS cm_per_order FROM band_agg b LEFT JOIN night_fixed n ON b.hour_band = n.hour_band ORDER BY b.hour_band DESC;` |
| 7 | City with most negative CM per night order | **Hyderabad (−₹52.14/order)**<br>*(Gurugram: −₹50.65/ord, worst total ₹ at −₹2,65,380)* | `WITH city_night AS (SELECT city, COUNT(*) AS night_orders, SUM(net_revenue - rider_cost_per_order - packaging_cost) AS cm_before_store FROM orders_clean WHERE since_launch = 1 AND is_night = 1 GROUP BY city), city_fixed AS (SELECT city, SUM(fixed_store_cost) AS fixed_store_cost FROM store_nights GROUP BY city) SELECT c.city, c.night_orders, ROUND((c.cm_before_store - f.fixed_store_cost) / c.night_orders, 2) AS cm_per_night_order FROM city_night c JOIN city_fixed f ON c.city = f.city ORDER BY cm_per_night_order ASC;` |
| 8 | Night repeat rate (2+ night orders since launch) | **85.72%** (`7,687 / 8,968`) | `WITH cust_night AS (SELECT customer_id, COUNT(*) AS night_orders FROM orders_clean WHERE since_launch = 1 AND is_night = 1 GROUP BY customer_id) SELECT COUNT(*) AS night_customers, SUM(CASE WHEN night_orders >= 2 THEN 1 ELSE 0 END) AS repeat_customers, ROUND(100.0 * SUM(CASE WHEN night_orders >= 2 THEN 1 ELSE 0 END) / COUNT(*), 4) AS night_repeat_rate_pct FROM cust_night;` |
| 9 | Refund rate (refunded GMV / GMV) night and day | **Night:** 2.72%<br>**Day:** 1.81% | `SELECT hour_band, ROUND(SUM(gmv), 2) AS gross_gmv, ROUND(SUM(refund_amount), 2) AS refunded_gmv, ROUND(100.0 * SUM(refund_amount) / SUM(gmv), 4) AS refund_rate_pct FROM orders_clean WHERE since_launch = 1 GROUP BY hour_band ORDER BY hour_band DESC;` |
| 10 | Duplicate order rows removed | **3,702** (`3,685` non-test + `17` test) | `SELECT raw_rows, raw_exact_dups, dup_rows_removed FROM cleaning_audit_log;` |
| 11 | Raw rows with timestamps in UTC | **102,224** (`30.04%`) | `SELECT raw_rows, raw_utc_rows, ROUND(100.0 * raw_utc_rows / raw_rows, 2) AS pct_raw_utc FROM cleaning_audit_log;` |
| 12 | Night orders/assigned user (free vs control) & lift | **Free:** `0.746706` (`15,754 / 21,098`)<br>**Control:** `0.650129` (`13,589 / 20,902`)<br>**Lift:** **+14.85%** | `WITH assigned AS (SELECT experiment_group, COUNT(*) AS assigned_users FROM experiment_assignment GROUP BY experiment_group), night_orders AS (SELECT experiment_group, COUNT(*) AS night_orders FROM orders_clean WHERE since_launch = 1 AND is_night = 1 GROUP BY experiment_group) SELECT a.experiment_group, a.assigned_users, COALESCE(n.night_orders, 0) AS night_orders, ROUND(1.0 * COALESCE(n.night_orders, 0) / a.assigned_users, 6) AS orders_per_user FROM assigned a LEFT JOIN night_orders n ON a.experiment_group = n.experiment_group ORDER BY a.experiment_group DESC;` |

*(Caveat on Q5: at an apples-to-apples 10-minute SLA, night on-time is **28.35%** — median 13 min vs 9 min day.)*

---

## M4 — Experiment Readout (`free_delivery` vs `control`)

Randomization unit: `customer_id` (`21,098` free delivery vs `20,902` control). Script: `04_experiment_and_deep_insights.py`.

### Randomization & Covariate Balance Checks
- **SRM check:** `50.23%` vs `49.77%` (`χ² = 0.915`, `p = 0.339`) — pass.
- **Balanced pre-launch covariates:** City mix (`χ² = 2.41`, df=3), pre-launch orders/user (`p = 0.826`), GMV/user (`p = 0.534`), CM/user (`p = 0.484`), AOV (`p = 0.138`), on-time % (`p = 0.082`).
- **Modest drift flagged & controlled:** `pre_active` (`+1.05 pp`, `p = 0.0017`) and account tenure (`−2.95 d`, `p = 0.0088`). Re-estimated with HC1 covariate-adjusted OLS controlling for `pre_active`, `pre_orders`, `tenure`, and `city`: treatment effects are unchanged (`night_orders`: `+0.0970` vs `+0.0966`; `night_cm`: `−₹12.49` vs `−₹12.48`; `W8`: `+0.00007`, `p = 0.983`).

### Pooled 8-Week Treatment Effects

| Metric | Basis | Free Delivery (₹0) | Control (₹25) | Diff (95% CI) | Rel Lift | p-value |
|---|---|---:|---:|---|---:|---:|
| Night conversion (≥1 ord) | ITT | 21.53% | 21.18% | `+0.35 pp` `[−0.43, +1.14]` | +1.67% | `0.377` (NS) |
| Night orders / user | ITT | `0.7467` | `0.6501` | **`+0.0966`** `[+0.0670, +0.1262]` | **+14.85%** | `1.6e-10` |
| Night GMV / user | ITT | ₹355.09 | ₹308.51 | `+₹46.57` `[+32.03, +61.11]` | +15.10% | `3.4e-10` |
| Night variable CM / user | ITT | ₹27.82 | ₹40.30 | **`−₹12.48`** `[−14.16, −10.80]` | **−30.96%** | `<1e-16` |
| Day orders / user (halo) | ITT | `3.4539` | `3.4213` | `+0.0326` `[−0.0260, +0.0912]` | +0.95% | `0.275` (NS) |
| Total (D+N) var CM / user | ITT | ₹364.37 | ₹371.84 | **`−₹7.47`** `[−13.77, −1.16]` | −2.01% | `0.020` |
| *Night orders / converter* | *Conditional\** | `3.4685` | `3.0703` | `+0.3982` `[+0.3291, +0.4674]` | +12.97% | `<1e-16` |
| *Night AOV (order-level)* | *Conditional\** | ₹475.54 | ₹474.54 | `+₹0.99` `[−4.19, +6.18]` | +0.21% | `0.707` (NS) |

*\*Conditional metrics carry theoretical selection-bias risk; here conversion barely moved (`p = 0.377`), so composition shift is minimal.*

### Weekly Novelty Decay (Launch Weeks 1–8, Night Orders / Assigned User)

| Launch Week | Free Delivery | Control | Abs Diff (95% CI) | Lift % | p-value | Var CM Diff / User |
|---|---:|---:|---|---:|---:|---:|
| **W1** | 0.1084 | 0.0794 | `+0.0290` `[+0.0222, +0.0358]` | **+36.57%** | `<1e-16` | −₹0.77 |
| **W2** | 0.1003 | 0.0789 | `+0.0214` `[+0.0149, +0.0280]` | **+27.19%** | `1.3e-10` | −₹1.18 |
| **W3** | 0.0954 | 0.0851 | `+0.0103` `[+0.0037, +0.0169]` | +12.05% | `0.0023` | −₹1.76 |
| **W4** | 0.0904 | 0.0790 | `+0.0114` `[+0.0051, +0.0177]` | +14.42% | `0.0004` | −₹1.50 |
| **W5** | 0.0883 | 0.0801 | `+0.0082` `[+0.0019, +0.0145]` | +10.19% | `0.0112` | −₹1.65 |
| **W6** | 0.0917 | 0.0815 | `+0.0102` `[+0.0038, +0.0166]` | +12.51% | `0.0017` | −₹1.63 |
| **W7** | 0.0880 | 0.0819 | `+0.0061` `[−0.0003, +0.0125]` | +7.47% | `0.0620` (NS) | −₹1.83 |
| **W8** | 0.0842 | 0.0843 | **`−0.0000`** `[−0.0063, +0.0063]` | **−0.03%** | **`0.9940` (NS)** | **−₹2.17** |

- **Novelty decay slope:** `−4.26 pp/week`. W1–W2 cohorts retain identically in W5–W8 (`78.90%` free delivery vs `78.57%` control).
- **Counterfactual 8-week CM at 100% Control (₹25 fee):** Bengaluru `+₹75,430` (4 stores) | Mumbai `−₹6,086` (4 stores) | Gurugram `−₹2,26,502` (4 stores; `+₹31,098` upper-bound 2-hub) | Hyderabad `−₹2,10,871` (4 stores; `+₹46,729` upper-bound 2-hub).

---

## Bonus Analysis
- **Day-order halo:** No statistically proven halo (`+0.033` ord/user, `p = 0.275`; DiD `+0.039`, `p = 0.125`) and no cannibalization. Observational comparison is also flat (`3.439` night users vs `3.437` non-night users).
- **4-week night demand forecast (23 Nov – 20 Dec 2026):** 14-day holdout backtest (`W7–W8`) ranked damped Holt-Winters best (**MAPE `3.1%`**, MAE `15.5`). Both damped Holt-Winters (**505.6/day**, `14,157` orders, 95% PI `[12,763, 15,564]`) and 100%-control steady-state OLS+DoW (**504.4/day**, `14,123` orders, 95% PI `[12,030, 16,216]`) converge to ~31.6 orders/store-night across 16 stores. Script: `05_bonus_forecast_and_halo.py`.
- **Ask the Data (deterministic SQL explorer):** Built into **Section 6** of `app.py` using a strict read-only SQLite URI (`mode=ro`, `SELECT`/`WITH` only) with 12 preset queries and plain-English keyword routing (no LLM hallucination risk).

---

## Reproducing Everything

```powershell
pip install -r requirements.txt
python 01_data_audit.py
python 01b_deep_diagnostics.py
python 02_clean_data.py
python 03_unit_economics_and_q12.py
python 04_experiment_and_deep_insights.py
python 05_bonus_forecast_and_halo.py
streamlit run app.py
```
