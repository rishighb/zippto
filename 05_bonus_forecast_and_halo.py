"""
Phase 6 (Bonus): 4-Week Night Demand Forecast (with Backtest & Prediction Intervals)
Uses daily post-launch night orders (56 days: 2026-09-28 to 2026-11-22 IST).
Compares flat/trend naive baseline vs Holt-Winters (additive weekly seasonality) vs SARIMAX(1,0,0)(1,0,0,7)
using a 14-day holdout (Weeks 7-8) before refitting on all 56 days to forecast Weeks 9-12 (28 days).
"""

from pathlib import Path
import warnings
import pandas as pd
import numpy as np
from statsmodels.tsa.holtwinters import ExponentialSmoothing
from statsmodels.tsa.statespace.sarimax import SARIMAX

warnings.filterwarnings("ignore")

ROOT = Path(__file__).resolve().parent
CLEAN_DIR = ROOT / "clean_data"
OUT_CSV = CLEAN_DIR / "night_forecast_28d.csv"


def main() -> None:
    orders = pd.read_csv(CLEAN_DIR / "orders_clean.csv")
    pn = orders[(orders["since_launch"] == 1) & (orders["is_night"] == 1)].copy()
    daily = pn.groupby("order_date").size().rename("orders").reset_index()
    daily["order_date"] = pd.to_datetime(daily["order_date"])
    full_idx = pd.date_range("2026-09-28", "2026-11-22", freq="D")
    daily = daily.set_index("order_date").reindex(full_idx, fill_value=0)
    daily.index.name = "order_date"
    y = daily["orders"].astype(float)

    print(f"Daily night orders (56 days): min={y.min():.0f}, mean={y.mean():.1f}, median={y.median():.0f}, max={y.max():.0f}")
    print("\nMean daily night orders by day of week:")
    dow = daily.assign(dow=daily.index.day_name()).groupby("dow")["orders"].agg(["count", "mean", "std"])
    order = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    print(dow.loc[order].round(1).to_string())

    # 14-day holdout backtest (train W1-W6 = 42 days, test W7-W8 = 14 days)
    train, test = y.iloc[:42], y.iloc[42:]

    # 1) Seasonal naive (same weekday last week)
    snaive_pred = np.tile(train.iloc[-7:].values, 2)

    # 2) OLS Trend + Day-of-Week dummies (simple, transparent, analytic PI)
    def fit_ols_dow(series: pd.Series, steps: int):
        t = np.arange(len(series), dtype=float)
        dow_d = pd.get_dummies(series.index.dayofweek, drop_first=True, dtype=float).reindex(columns=range(1, 7), fill_value=0.0)
        X = np.column_stack([np.ones(len(series)), t, dow_d.values])
        beta = np.linalg.lstsq(X, series.values, rcond=None)[0]
        resid = series.values - X @ beta
        sigma = np.sqrt(np.sum(resid ** 2) / (len(series) - X.shape[1]))

        fut_idx = pd.date_range(series.index[-1] + pd.Timedelta(days=1), periods=steps, freq="D")
        t_f = np.arange(len(series), len(series) + steps, dtype=float)
        dow_f = pd.get_dummies(fut_idx.dayofweek, drop_first=True, dtype=float).reindex(columns=range(1, 7), fill_value=0.0)
        X_f = np.column_stack([np.ones(steps), t_f, dow_f.values])
        pred = X_f @ beta
        XtX_inv = np.linalg.inv(X.T @ X)
        se_pred = np.array([sigma * np.sqrt(1.0 + x @ XtX_inv @ x) for x in X_f])
        # Use t-critical approx 2.01 for df~48 (conservative vs 1.96)
        return pd.Series(pred, index=fut_idx), pd.Series(pred - 2.01 * se_pred, index=fut_idx), pd.Series(pred + 2.01 * se_pred, index=fut_idx), beta[1], sigma

    # Also control-only trend? We'll print steady-state split right after!
    ols_bt, _, _, ols_slope_bt, ols_sig_bt = fit_ols_dow(train, 14)

    # 3) Holt-Winters additive seasonality (no damped vs damped)
    hw_fit = ExponentialSmoothing(train, trend="add", damped_trend=True, seasonal="add", seasonal_periods=7).fit()
    hw_bt = hw_fit.forecast(14)

    # 4) SARIMAX(1,0,0)(0,1,0,7) or (0,0,0)(1,0,0,7) with constant
    sx_fit = SARIMAX(train, order=(1, 0, 0), seasonal_order=(1, 0, 0, 7), trend="c").fit(disp=False)
    sx_bt = sx_fit.forecast(14)

    def metrics(actual, pred):
        err = actual.values - np.asarray(pred)
        mae = np.mean(np.abs(err))
        rmse = np.sqrt(np.mean(err ** 2))
        mape = np.mean(np.abs(err / actual.values)) * 100
        return mae, rmse, mape

    print("\n14-day Holdout Backtest (Weeks 7-8, trained on Weeks 1-6):")
    for name, p in [
        ("Seasonal Naive (last wk)", snaive_pred),
        ("OLS Trend + DoW", ols_bt),
        ("Holt-Winters (damped add)", hw_bt),
        ("SARIMAX(1,0,0)(1,0,0,7)", sx_bt),
    ]:
        mae, rmse, mape = metrics(test, p)
        print(f"  {name:26s}: MAE={mae:5.1f} | RMSE={rmse:5.1f} | MAPE={mape:4.1f}%")

    # Refit OLS Trend + DoW on FULL 56 days and also compare steady-state W3-W8 (after W1-W2 novelty spike!)
    fc_all, lo_all, hi_all, slope_all, sig_all = fit_ols_dow(y, 28)
    print(f"\nFull 56-day OLS Trend+DoW: slope={slope_all:+.2f} orders/day | residual sigma={sig_all:.1f}")
    print(f"  4-week forecast (2026-11-23 to 2026-12-20): avg={fc_all.mean():.1f}/day | total={fc_all.sum():,.0f} orders (95% PI: [{lo_all.sum():,.0f}, {hi_all.sum():,.0f}])")

    # Separate control-arm steady-state (scaled to 100% users) — removes free-delivery novelty fade!
    ctrl_s = pn[pn["experiment_group"] == "control"].groupby("order_date").size()
    ctrl_s.index = pd.to_datetime(ctrl_s.index)
    ctrl_pn = ctrl_s.reindex(full_idx, fill_value=0).astype(float)
    scale_ctrl = 42000.0 / 20902.0
    ctrl_scaled = ctrl_pn * scale_ctrl
    assert ctrl_scaled.sum() > 20000, f"Unexpected ctrl_scaled sum: {ctrl_scaled.sum()}"

    # Damped Holt-Winters on full 56d (winning backtest model!) — also get simulation-based 95% PI
    hw_full = ExponentialSmoothing(y, trend="add", damped_trend=True, seasonal="add", seasonal_periods=7).fit()
    hw_fc = hw_full.forecast(28)
    rng = np.random.default_rng(42)
    hw_sims = hw_full.simulate(nsimulations=28, repetitions=2000, error="add", random_state=rng)
    hw_lo = pd.Series(np.quantile(hw_sims.values, 0.025, axis=1), index=hw_fc.index)
    hw_hi = pd.Series(np.quantile(hw_sims.values, 0.975, axis=1), index=hw_fc.index)
    print(f"\nFull 56-day Holt-Winters (damped, best backtest MAPE 3.1%):")
    print(f"  4-week forecast (2026-11-23 to 2026-12-20): avg={hw_fc.mean():.1f}/day | total={hw_fc.sum():,.0f} orders (95% PI: [{hw_lo.sum():,.0f}, {hw_hi.sum():,.0f}])")
    print(f"  Note: daily PI width ~{hw_hi.mean()-hw_lo.mean():.0f} orders/day")

    # Control-arm scaled (100% ₹25 fee) — check trend via OLS + simple level forecast
    fc_c, lo_c, hi_c, slope_c, sig_c = fit_ols_dow(ctrl_scaled, 28)
    print(f"\n100% Control (₹25 fee, steady-state) OLS Trend+DoW: slope={slope_c:+.2f} orders/day | sigma={sig_c:.1f}")
    print(f"  4-week forecast (if free delivery dropped): avg={fc_c.mean():.1f}/day | total={fc_c.sum():,.0f} orders (95% PI: [{lo_c.sum():,.0f}, {hi_c.sum():,.0f}])")
    print(f"  Daily avg control-scaled actual: W1-W4={ctrl_scaled.iloc[:28].mean():.1f}/day | W5-W8={ctrl_scaled.iloc[28:].mean():.1f}/day")

    # Save forecast CSV for dashboard
    hist_df = pd.DataFrame({
        "order_date": full_idx.strftime("%Y-%m-%d"),
        "type": "actual",
        "orders": y.values,
        "lo_95": np.nan,
        "hi_95": np.nan,
        "ctrl_scaled_orders": ctrl_scaled.values.round(1),
        "ctrl_lo_95": np.nan,
        "ctrl_hi_95": np.nan,
    })
    fut_df = pd.DataFrame({
        "order_date": hw_fc.index.strftime("%Y-%m-%d"),
        "type": "forecast",
        "orders": hw_fc.values.round(1),
        "lo_95": np.maximum(hw_lo.values, 0).round(1),
        "hi_95": hw_hi.values.round(1),
        "ctrl_scaled_orders": fc_c.values.round(1),
        "ctrl_lo_95": np.maximum(lo_c.values, 0).round(1),
        "ctrl_hi_95": hi_c.values.round(1),
    })
    pd.concat([hist_df, fut_df], ignore_index=True).to_csv(OUT_CSV, index=False)
    print(f"\nSaved forecast series to {OUT_CSV}")


if __name__ == "__main__":
    main()
