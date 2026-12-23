# Zippto Night Owl — Analysis Report

**Dataset:** `zippto_night_owl_v1.1` (340,249 raw rows, 16 weeks: 3 Aug – 22 Nov 2026 IST; night launch: 28 Sep 2026, 00:00 IST)  
**Dashboard:** Run `streamlit run app.py` (see [app.py](file:///c:/zippto/app.py))  
**Executive Memo:** [CFO_MEMO.md](file:///c:/zippto/CFO_MEMO.md) | **AI Judgment:** [AI_JUDGMENT.md](file:///c:/zippto/AI_JUDGMENT.md)  
**Executable SQL:** [q12_business_questions.sql](file:///c:/zippto/clean_data/q12_business_questions.sql) (against `clean_data/zippto.db`)

---

## Executive Summary

Night delivery lost **₹6,31,513 (−₹21.52/order)** over its first 8 weeks across 29,343 delivered orders. The CFO is right that nights currently burn cash, and Growth is right that night orders repeat strongly (`85.72%` 2+ orders)—but **neither shutting down all nights nor keeping free delivery is the right move**.

- **Why nights lose money:** Variable unit economics are positive (**+₹48.71/order** before fixed store cost). The loss comes from **₹20.61 lakh** of fixed store cost (`₹2,300 × 896` store-nights) spread over **32.75 orders/store-night** vs **47.2** needed to break even at blended fees (**37.1** at ₹25 fee).
- **Where the loss sits:** Hyderabad (`−₹52.14/ord`) and Gurugram (`−₹50.65/ord`) generate **83.8%** of total losses on **35.1%** of orders. At 100% ₹25 fee, **Bengaluru flips profitable (+₹75.4k)** and **Mumbai is ~break-even (−₹6.1k)**.
- **Why free delivery should end:** The pooled **+14.85%** order lift fades from **+36.6%** in Week 1 to **−0.03%** (`p = 0.994`) in Week 8. Over 8 weeks it paid **₹193.29** in waived fees per incremental order earning **₹61.99** of variable margin, did not lift conversion (`p = 0.377`), did not improve cohort retention (`78.9%` vs `78.6%`), and did not prove a day-order halo (`p = 0.275`).

---

## M1 — Data Quality Audit & Cleaning

All profiling checks ran read-only in [01_data_audit.py](file:///c:/zippto/01_data_audit.py) and [01b_deep_diagnostics.py](file:///c:/zippto/01b_deep_diagnostics.py) before writing the assertion-verified pipeline [02_clean_data.py](file:///c:/zippto/02_clean_data.py).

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

**Store highlight:** `SBEN01` (46.2 ord/sn) is already positive at **+₹0.25/order** (`+₹637`). Full store-level breakdown and hourly curve (`06–21` ₹34 rider, `22–23` ₹42, `00–03` ₹58) are in `03_unit_economics_and_q12.py` and `app.py`.

---

## M3 — The 12 Business Questions (Pandas & SQL Verified)

Full SQL queries are in [q12_business_questions.sql](file:///c:/zippto/clean_data/q12_business_questions.sql).

| # | Question | Answer | SQL |
|---|---|---|---|
| 1 | Delivered orders after cleaning (all 16 weeks) | **316,981** | `SELECT COUNT(*) FROM orders_clean;` |
| 2 | Net GMV by city since launch, ranked | **1. Bengaluru:** ₹32,123,771.74<br>**2. Mumbai:** ₹29,164,027.49<br>**3. Gurugram:** ₹17,017,372.66<br>**4. Hyderabad:** ₹16,815,852.52 | `SELECT city, ROUND(SUM(gmv - refund_amount), 2) AS net_gmv, RANK() OVER (ORDER BY SUM(gmv - refund_amount) DESC) FROM orders_clean WHERE since_launch=1 GROUP BY city;` |
| 3 | Share of orders since launch that are night (%) | **16.89%** (`29,343 / 173,726`) | `SELECT ROUND(100.0*SUM(is_night)/COUNT(*), 4) FROM orders_clean WHERE since_launch=1;` |
| 4 | AOV (GMV) of night and day orders since launch | **Night:** ₹475.08 \| **Day:** ₹575.30 | `SELECT hour_band, ROUND(AVG(gmv), 2) FROM orders_clean WHERE since_launch=1 GROUP BY hour_band;` |
| 5 | On-time % night and day since launch | **Night:** 80.31% (15m SLA) \| **Day:** 66.58% (10m SLA) | `SELECT hour_band, ROUND(100.0*SUM(on_time)/COUNT(*), 4) FROM orders_clean WHERE since_launch=1 GROUP BY hour_band;` |
| 6 | Contribution margin / order night and day | **Night:** **−₹21.52** \| **Day:** **+₹97.17** | CTE joining `orders_clean` with `store_nights` (`Q6` in SQL file) |
| 7 | City with most negative CM per night order | **Hyderabad (−₹52.14/order)** | CTE joining `orders_clean` with `store_nights` (`Q7` in SQL file; Gurugram is −₹50.65, worst total rupees at −₹2,65,380) |
| 8 | Night repeat rate (2+ night orders since launch) | **85.72%** (`7,687 / 8,968`) | `WITH u AS (SELECT customer_id, COUNT(*) n FROM orders_clean WHERE since_launch=1 AND is_night=1 GROUP BY customer_id) SELECT ROUND(100.0*SUM(n>=2)/COUNT(*), 4) FROM u;` |
| 9 | Refund rate (refunded GMV / GMV) night and day | **Night:** 2.72% \| **Day:** 1.81% | `SELECT hour_band, ROUND(100.0*SUM(refund_amount)/SUM(gmv), 4) FROM orders_clean WHERE since_launch=1 GROUP BY hour_band;` |
| 10 | Duplicate order rows removed | **3,702** (`3,685` non-test + `17` test) | `SELECT dup_rows_removed FROM cleaning_audit_log;` |
| 11 | Raw rows with timestamps in UTC | **102,224** (`30.04%`) | `SELECT raw_utc_rows FROM cleaning_audit_log;` |
| 12 | Night orders/assigned user (free vs control) & lift | **Free:** `0.7467` \| **Control:** `0.6501` \| **+14.85% lift** | CTE joining `experiment_assignment` and `orders_clean` (`Q12` in SQL file) |

*(Caveat on Q5: at an apples-to-apples 10-minute SLA, night on-time is **28.35%** — median 13 min vs 9 min day.)*

---

## M4 — Experiment Readout (`free_delivery` vs `control`)

Randomization unit: `customer_id` (`21,098` free delivery vs `20,902` control). Script: [04_experiment_and_deep_insights.py](file:///c:/zippto/04_experiment_and_deep_insights.py).

- **Randomization checks:** SRM passes (`50.23%`, `χ² = 0.915`, `p = 0.339`). City mix (`χ² = 2.41`), pre-launch orders (`p = 0.826`), GMV (`p = 0.534`), CM (`p = 0.484`), AOV (`p = 0.138`), and on-time (`p = 0.082`) pass. Modest drift on `pre_active` (`+1.05 pp`, `p = 0.0017`) and tenure (`−2.95 d`, `p = 0.0088`) does not bias treatment effects under HC1 covariate-adjusted OLS (`night_orders`: `+0.0970` vs `+0.0966` unadjusted; `night_cm`: `−₹12.49` vs `−₹12.48`; `W8`: `+0.00007`, `p = 0.983`).
- **Pooled ITT effects (8 weeks):**
  - Night conversion (≥1): `21.53%` vs `21.18%` (`+0.35 pp`, 95% CI `[−0.43, +1.14]`, `p = 0.377`)
  - Night orders / user: `0.7467` vs `0.6501` (`+0.0966`, 95% CI `[+0.0670, +0.1262]`, **+14.85%**, `p = 1.6e-10`)
  - Night variable CM / user: `₹27.82` vs `₹40.30` (**−₹12.48**, 95% CI `[−14.16, −10.80]`, `p < 1e-16`)
  - Order-level AOV (selection-bias caveat noted): `₹475.54` vs `₹474.54` (`+₹0.99`, `p = 0.707`)
  - Day orders / user: `3.4539` vs `3.4213` (`+0.0326`, 95% CI `[−0.0260, +0.0912]`, `p = 0.275`)
  - Total (D+N) variable CM / user: `₹364.37` vs `₹371.84` (**−₹7.47**, `p = 0.020`)
- **Weekly novelty decay:** Lift falls monotonically from **+36.6%** (W1, `p < 0.0001`) → **+27.2%** (W2) → **+12.0%** (W3) → **+7.5%** (W7, `p = 0.062`) → **−0.03%** (W8, `p = 0.994`), at **`−4.26 pp/week`**. W1–W2 cohorts retain identically in W5–W8 (`78.90%` vs `78.57%`).
- **Counterfactual 8-week CM at 100% Control (₹25 fee):** Bengaluru `+₹75,430` (4 stores) | Mumbai `−₹6,086` (4 stores) | Gurugram `−₹2,26,502` (4 stores; `+₹31,098` upper-bound 2-hub) | Hyderabad `−₹2,10,871` (4 stores; `+₹46,729` upper-bound 2-hub).

---

## Bonus Analysis
- **Day-order halo:** No statistically proven halo (`+0.033` ord/user, `p = 0.275`; DiD `+0.039`, `p = 0.125`) and no cannibalization. Observational comparison is also flat (`3.439` night users vs `3.437` non-night users).
- **4-week night demand forecast (23 Nov – 20 Dec 2026):** 14-day holdout backtest (`W7–W8`) ranked damped Holt-Winters best (**MAPE `3.1%`**, MAE `15.5`). Both damped Holt-Winters (**505.6/day**, `14,157` orders, 95% PI `[12,763, 15,564]`) and 100%-control steady-state OLS+DoW (**504.4/day**, `14,123` orders, 95% PI `[12,030, 16,216]`) converge to ~31.6 orders/store-night across 16 stores. Script: [05_bonus_forecast_and_halo.py](file:///c:/zippto/05_bonus_forecast_and_halo.py).
- **Ask the Data:** Built into Tab 5 of [app.py](file:///c:/zippto/app.py) using strict read-only SQLite URI (`mode=ro`, `SELECT`/`WITH` only).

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
