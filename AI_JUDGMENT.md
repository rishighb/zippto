# AI Judgment Log (M7)

This note documents where AI assistance was used during the Zippto Night Owl analysis, how outputs were independently verified, and concrete mistakes caught during the workflow.

---

## 1. Where AI Helped
- **Structuring the read-only audit checklist:** Quickly generated boilerplate Pandas profiling scripts ([01_data_audit.py](file:///c:/zippto/01_data_audit.py), [01b_deep_diagnostics.py](file:///c:/zippto/01b_deep_diagnostics.py)) to test grain, categorical hygiene, anti-joins, numeric ranges by status, and timestamp distributions across `source_system`.
- **Scaling repetitive statistical & SQL scaffolding:** Produced the HC1 robust OLS helper, weekly ITT CI loops, SQLite schema/index setup, and Streamlit/Plotly layout ([app.py](file:///c:/zippto/app.py)), letting more time go into interpreting the business trade-offs (e.g. Week 8 novelty decay, ₹193 subsidy per incremental order, 2-hub vs 4-store counterfactuals).
- **Drafting dual-implementation checks:** Helped write parallel Pandas and SQLite queries ([q12_business_questions.sql](file:///c:/zippto/clean_data/q12_business_questions.sql)) so every headline number could be verified independently.

---

## 2. How Every Key Number Was Checked
1. **Pandas-to-SQL reconciliation:** All 12 business questions in `03_unit_economics_and_q12.py` were computed twice—once in Pandas and once via executable SQLite queries against `clean_data/zippto.db`—with `assert` tolerances (`0` on counts, `0.01`–`0.05` on currency/percentages).
2. **Hard assertions in the cleaning pipeline (`02_clean_data.py`):** Verified `0` unmapped cities, `0` `NaT` timestamps, `0` duplicate `order_id`s, `0` conflicting business columns inside duplicate pairs, `10,005 / 10,005` refund-to-parent matches with exact `+360.0 min` offset, `0` pre-launch night orders, `0` night orders at `night_enabled=False` stores, and exact fee compliance (`₹0` free_delivery, `₹25` control at night; `₹15` day).
3. **Sample-row inspection before trusting aggregates:** Printed concrete raw duplicate groups (`O0032111`, `O0146072`, `O0244777`) and orphan `-R` refund rows (`O0216594-R`, `O0186296-R`) instead of blindly running `drop_duplicates()` or timestamp filters.
4. **Covariate-adjusted check on the experiment:** Did not stop at the passing SRM p-value (`0.339`). Checked pre-launch balance, spotted the `pre_active` (`+1.05 pp`, `p = 0.0017`) and `signup_date` (`−2.95 d`, `p = 0.0088`) drift, and re-estimated effects with HC1 robust OLS to verify conclusions didn't move.
5. **Holdout backtesting on the forecast:** Backtested 4 models on Weeks 7–8 (14-day holdout) before selecting damped Holt-Winters (`MAPE 3.1%`) instead of extrapolating a linear novelty-decay trend downward indefinitely.
6. **Dashboard reconciliation check:** Imported `app.py`'s calculation functions directly in a Python test script to verify unfiltered post-launch, night, and day KPIs match M3 to two decimals (`−₹21.52`, `+₹97.17`, `85.72%`, `80.31%`, `66.58%`).

---

## 3. Concrete Mistakes Caught (Where Code/AI Was Wrong)

### Primary Pitfall — Silent Date-Index Mismatch Zeroed Out the Control Forecast (`05_bonus_forecast_and_halo.py`)
- **What went wrong:** When building the 100%-control steady-state forecast series, the code ran `pn.groupby("order_date").size().reindex(full_idx, fill_value=0)`. Because `order_date` in `orders_clean.csv` is stored as ISO strings (`"2026-09-28"`) while `full_idx` was a Pandas `DatetimeIndex`, `.reindex()` silently matched **zero keys** and filled every day with `0.0`—producing no exception and outputting `slope=+0.00 orders/day | sigma=0.0 | total=0 orders`.
- **How it was caught:** Sanity-checking the printed stdout metrics immediately flagged `0 orders` as impossible.
- **Fix:** Converted the grouped index with `pd.to_datetime(ctrl_s.index)` before `.reindex(full_idx)` and added `assert ctrl_scaled.sum() > 20000`. That revealed the true steady-state control forecast: **`504.4 orders/day` (`14,123` over 28 days)**, matching the damped Holt-Winters forecast (`505.6/day`).

### Additional Script & Parsing Errors Caught Along the Way
1. **Naive `pd.to_datetime(..., errors="coerce")` wiped out 70% of rows (`01_data_audit.py`):** On mixed formats (`2026-08-24T13:17:47Z` and `2026-11-10 18:02:19`), Pandas inferred the first ISO-`Z` format and silently turned all **238,025 `app` rows** into `NaT`, then crashed comparing tz-aware UTC to naive `pd.Timestamp("2026-09-28")`. Fixed by splitting explicitly on `created_at.str.endswith("Z")`, parsing UTC and naive IST separately, and asserting `ts_ist.isna().sum() == 0`.
2. **Naive `format` inference on stripped `Z` strings:** In a follow-up check testing what happens without UTC conversion, `pd.to_datetime(s.str.replace("Z", ""))` threw a `ValueError` on `T`-separated timestamps after encountering space-separated rows. Fixed with `format="mixed"`.
3. **Empty `groupby` key in `waterfall_table` (`03_unit_economics_and_q12.py`):** When grouping only by `["hour_band"]`, `sn_grp_cols` was empty and Pandas threw `ValueError: No group keys passed!`. Fixed by adding an explicit whole-table aggregation branch when `sn_grp_cols` is empty.
4. **Data-trap judgment calls that a generic prompt misses:**
   - Raw `drop_duplicates()` would have removed `1,133` duplicates instead of **`3,702`** (`69%` hidden by city casing and UTC/IST format).
   - Attributing `REFUNDED` rows using their own `created_at` instead of the parent order's timestamp (`+360 min` offset) would have mislabeled **all `1,357` true night refunds as day** and pulled `1,459` evening refunds into night.
   - Comparing headline `80.31%` night on-time % to `66.58%` day without flagging the **15-min vs 10-min** SLA difference would have inverted the operational story (`28.35%` night at 10 min).
   - Stopping at the pooled `Q12` lift (`+14.85%`) without checking weekly decay would have missed that the lift collapsed to **`−0.03%` by Week 8**.
