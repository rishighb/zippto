# Memo: Night Delivery & Free-Delivery Experiment Decision

**To:** CFO, Zippto  
**From:** Data Analytics  
**Date:** 23 December 2026  
**Subject:** End the ₹25 delivery-fee waiver immediately; keep nights on in Bengaluru and Mumbai, consolidate Hyderabad and Gurugram to 2 hub stores (or pause)

---

## Decision

**Do not shut down night delivery everywhere, and do not keep subsidizing it with free delivery.**

1. **End the free-delivery waiver immediately** and charge the standard **₹25** night delivery fee to all users.
2. **Keep all 4 night stores open in Bengaluru and Mumbai** (break-even to profitable at ₹25 fee).
3. **Cut Hyderabad and Gurugram night burn** by piloting **2 hub stores per city** for 4 weeks (instead of 4 stores each). If delivered SLA or rider cost prevents 2-hub economics from breaking even, pause night delivery in those two cities.

Overall, night orders lost **₹6.32 lakh (−₹21.52/order)** over the first 8 weeks—about **4.5% of the ₹1.40 crore** day contribution margin. Switching to 100% ₹25 fees cuts that loss roughly in half (**−₹3.46 lakh** at W5–W8 pace), and consolidating Hyderabad/Gurugram moves the program toward break-even or modestly positive cash flow.

---

## Three Pieces of Evidence

### 1. Night losses are a store-utilization problem, not broken variable economics
Every night order earns **+₹48.71** before fixed store cost (`₹113.71` net revenue − `₹58.00` rider − `₹7.00` packaging). That variable margin is nearly identical across all 4 cities (`₹47.68`–`₹49.65`). What flips nights negative is the **₹2,300/store-night** fixed cost (`₹20.61 lakh` across 896 store-nights), which depends on order density:

- **Bengaluru:** `45.0` orders/store-night → **−₹1.77/order** (`−₹17.8k` total). Store `SBEN01` is already profitable (`+₹0.25/order`). At 100% ₹25 fee, Bengaluru turns **+₹75.4k positive** over 8 weeks (`+₹7.90/order`).
- **Mumbai:** `40.1` orders/store-night → **−₹9.41/order** (`−₹84.4k` total). At 100% ₹25 fee, Mumbai is essentially break-even (**−₹6.1k**, `−₹0.74/order`).
- **Gurugram & Hyderabad:** `23.4` and `22.6` orders/store-night → **−₹50.65** and **−₹52.14/order**. Together they drive **83.8% of total night losses** (`−₹5.29 lakh`) on only **35.1% of orders**.

### 2. Free delivery fails economically and its lift vanished by Week 8
The pooled 8-week lift of **+14.85%** (`0.7467` vs `0.6501` night orders/user, `p = 1.6e-10`) hides a sharp novelty decay:

- **Lift trajectory:** **+36.6%** (W1) → **+27.2%** (W2) → **+12.0%** (W3) → **+7.5%** (W7, NS) → **−0.03%** (**W8**, `p = 0.994`).
- **Cost per incremental order:** To buy `+2,038` extra night orders in the treated arm, Zippto gave away `₹3,93,850` in delivery fees — **₹193.29 per incremental order** vs **₹61.99** of variable margin at control pricing (**−₹12.48/user** net, 95% CI `[−₹14.16, −₹10.80]`).
- **Conversion did not move:** `21.53%` vs `21.18%` (`+0.35 pp`, `p = 0.377`). Early W1–W2 cohorts retained identically in W5–W8 (`78.9%` vs `78.6%`). The product retains ~79% of night buyers; the ₹25 subsidy did not create the habit.

### 3. Growth's day-order halo is not supported by the experiment
Day orders per user showed `+0.033` (`+0.95%`, 95% CI `[−0.026, +0.091]`, `p = 0.275`) — indistinguishable from zero (pre-to-post DiD `+0.039`, `p = 0.125`). Even crediting that noisy `+₹5.01` day-margin point estimate, total Day+Night variable margin is still **−₹7.47/user** (`p = 0.020`).

---

## Risks, Caveats & Mitigations

| Risk / Blind Spot | Evidence / Exposure | Mitigation |
|---|---|---|
| **Refunds excluded from `cost_sheet.json` margin formula** | Night refund rate is **2.72%** vs **1.81%** day (1.5×). If refunds are a 100% COGS write-off, night CM worsens from `−₹21.52` to `−₹34.44/order` (Bengaluru at ₹25 fee would shrink from `+₹7.90` to `−₹5.39`). | Confirm finance treatment of salvage/vendor credits and audit why night refunds and cancellations (`4.10%` vs `2.49%` day) run higher. |
| **2-hub consolidation assumes zero demand/SLA loss** | Hub math (`+₹31k` Gurugram, `+₹47k` Hyderabad over 8 weeks) assumes full order transfer with unchanged ₹58 rider cost. Longer distances will erode margin and stretch delivery times. | Run as a 4-week test in one city first; track delivery time, cancel rate, and order drop-off before permanently closing 2 stores. |
| **Night on-time % looks better only due to relaxed SLA** | Headline `80.31%` night vs `66.58%` day compares a **15-min** night promise to a **10-min** day promise. At 10 min, night is **28.35%** (median 13 min vs 9 min day). | Report SLA attainment alongside median/p90 minutes so ops doesn't under-invest in night speed. |
| **Untested fee points & hour-window lever** | Test only compared ₹0 vs ₹25. Hour `03:00–04:00` is 25% of night hours but only **10.1%** of orders (`2,963`). | After reverting to ₹25, optionally test a `00:00–02:00` window (only saves cash if ₹2,300/store-night scales with shift hours) and a free-delivery threshold (e.g., ≥₹600 AOV) rather than blanket waivers. |
| **Small covariate imbalance in experiment assignment** | `pre_active` (`+1.05 pp`, `p = 0.002`) and signup tenure (`−2.95 d`, `p = 0.009`) drifted slightly despite passing SRM (`p = 0.339`). | Verified via HC1 covariate-adjusted OLS: estimates unchanged (`+0.0970` ord/u, `−₹12.49` CM/u, W8 `+0.0001`). Re-check randomization pipeline before next test. |

## Next 30–60 Days
- **Week 1:** Revert `free_delivery` arm to ₹25; confirm forecast run-rate (~505 night orders/day, 95% PI `[12.8k, 15.6k]` over 28 days) holds.
- **Weeks 2–5:** Keep 4 stores in Bengaluru & Mumbai; test 2-hub model in Hyderabad and Gurugram (or cut `03:00–04:00` if store cost is hourly).
- **Week 6:** Re-evaluate refund/write-off accounting and decide permanent night footprint.
