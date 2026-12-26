# Zippto Night Owl — Data Analyst Case Study

Analysis of Zippto's 8-week midnight-to-4 AM delivery launch and free-delivery experiment across 4 cities (`340,249` raw rows → `316,981` clean delivered orders).

**Verdict:** End the ₹25 free-delivery waiver immediately (lift fell from **+36.6%** in Week 1 to **−0.03%** in Week 8, `p = 0.994`; cost **₹193** per incremental order worth **₹62**). Keep 4 night stores open in **Bengaluru** (`+₹75.4k` at ₹25 fee) and **Mumbai** (`−₹6.1k`, ~break-even); pilot 2 hub stores in **Hyderabad** and **Gurugram** (currently **83.8%** of total night losses).

## Key Deliverables
- **Report (full M1–M7 + Bonus):** [REPORT.pdf](REPORT.pdf) · [REPORT.md](REPORT.md)
- **1-Page CFO Memo (M6):** [CFO_MEMO.pdf](CFO_MEMO.pdf) · [CFO_MEMO.md](CFO_MEMO.md)
- **AI Judgment Log (M7):** [AI_JUDGMENT.md](AI_JUDGMENT.md)
- **Interactive Single-Page Dashboard (M5 + Bonus):** [app.py](app.py) — deploy on Streamlit Community Cloud (`main` / `app.py`)
- **Executable SQL (M3, all 12 questions):** [clean_data/q12_business_questions.sql](clean_data/q12_business_questions.sql)

## Scripts (Reproducible End-to-End)
1. `01_data_audit.py` — Initial read-only profiling (grain, categorical hygiene, referential integrity, numeric sanity, timestamp formats)
2. `01b_deep_diagnostics.py` — Quantitative root-cause checks on hidden duplicates, UTC/IST shift, test rows, and `+6 hr` refund offset
3. `02_clean_data.py` — Assertion-verified cleaning pipeline (`clean_data/orders_clean.csv`, `store_nights.csv`, `orders_cancelled.csv`, `zippto.db`)
4. `03_unit_economics_and_q12.py` — Contribution margin waterfalls & Pandas ↔ SQL verification for all 12 business questions
5. `04_experiment_and_deep_insights.py` — SRM, covariate balance + HC1 OLS, ITT outcomes, W1–W8 novelty decay, cohort retention, halo & counterfactuals
6. `05_bonus_forecast_and_halo.py` — 14-day holdout backtest & 28-day night demand forecast with 95% PIs

```powershell
pip install -r requirements.txt
python 02_clean_data.py
streamlit run app.py
```

*(Note: `app.py` auto-runs `02_clean_data.py` on first boot if `clean_data/orders_clean.csv` and `clean_data/zippto.db` are absent.)*

---

# Zippto Night Owl dataset (v1.1)

India AI Open, Round 2, Data Analyst (Build).

- `orders.csv`: about 340,000 raw order rows over 16 weeks (from 3 August 2026), with promo codes, delivery fees, promised and delivered minutes, refunds (negative rows, status REFUNDED) and real-world mess: duplicates, city spellings, UTC and IST timestamps mixed (`source_system`), test orders.
- `customers.csv`, `stores.csv`, `riders.csv`: dimensions.
- `experiment_assignment.csv`: each customer's group (`free_delivery` or `control`) for the night free-delivery experiment.
- `cost_sheet.json`, `cost_rider_by_hour.csv`: margin, packaging, night store and rider costs.
- `questions.md`: the 12 business questions and the definitions to use.

v1.1 adds `questions.md` and this README. The data files are unchanged from v1.
