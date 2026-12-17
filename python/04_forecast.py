"""
04_forecast.py - Weekly KPI forecasting with an honest backtest
Olist analytics project

What this script does
1. Loads weekly delivered orders and revenue from PostgreSQL (fact_orders).
2. Forecasts the next 1-4 weeks with 5 methods:
     naive            - next week = this week
     seasonal_naive   - next week = the same week last year
     moving_avg_4     - next week = average of the last 4 weeks
     ets_damped       - exponential smoothing with a slowing (damped) trend
     sarimax_bf       - ARIMA model that knows when Black Friday happens
3. Backtests them "as if live": stand at a week in 2018, train only on the
   past, forecast 4 weeks ahead, compare with what really happened, move
   forward one week, repeat.
4. Scores each method (MAE, MAPE) and checks whether the 80% forecast
   ranges really contain the true value ~80% of the time (coverage).
5. Fits the best models on all data and forecasts the next 8 weeks.

Run from the main olist-analytics folder:
    python python\\04_forecast.py
Results are saved in the  outputs  folder.
"""

from pathlib import Path
import warnings

import numpy as np
import pandas as pd
from sqlalchemy import create_engine, text
from statsmodels.tsa.statespace.sarimax import SARIMAX
from statsmodels.tsa.exponential_smoothing.ets import ETSModel
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

import config  # your database settings (config.py, in the same folder)

warnings.filterwarnings("ignore")   # statsmodels prints many harmless fitting warnings

# ---------------------------------------------------------------- settings
PROJECT = Path(__file__).resolve().parent.parent
OUT = PROJECT / "outputs"
OUT.mkdir(exist_ok=True)

FIRST_WEEK = "2017-01-02"       # first full Monday-Sunday week with steady data
LAST_WEEK = "2018-08-13"        # last COMPLETE week (week of 20 Aug is cut short - DQ monitor flagged it)        # last full week before the data runs out
HORIZON = 4                     # forecast 1, 2, 3 and 4 weeks ahead
MIN_TRAIN = 52                  # backtest starts once a full year is available
FUTURE_WEEKS = 8                # final forecast length
INTERVAL = 0.80                 # 80% forecast range
BLACK_FRIDAYS = ["2017-11-24", "2018-11-23"]
TARGETS = ["orders", "revenue"]


# ---------------------------------------------------------------- step 1
def load_weekly():
    """One row per week: delivered orders and revenue (item prices, no freight)."""
    engine = create_engine(config.get_connection_url())
    sql = text("""
        SELECT purchase_week            AS week,
               COUNT(*)                 AS orders,
               SUM(items_value)         AS revenue
        FROM fact_orders
        WHERE is_delivered
          AND purchase_week BETWEEN :first AND :last
        GROUP BY purchase_week
        ORDER BY purchase_week
    """)
    w = pd.read_sql(sql, engine, params={"first": FIRST_WEEK, "last": LAST_WEEK})
    w["week"] = pd.to_datetime(w["week"])
    w = w.set_index("week").asfreq("W-MON")          # every Monday present, in order
    w = w.astype(float)
    return w


def black_friday_flag(index):
    """1 for the week that contains Black Friday, else 0."""
    bf_weeks = {pd.Timestamp(d) - pd.Timedelta(days=pd.Timestamp(d).weekday())
                for d in BLACK_FRIDAYS}
    return pd.Series([1.0 if d in bf_weeks else 0.0 for d in index],
                     index=index, name="black_friday")


# ---------------------------------------------------------------- step 2
def forecast_all(train, h, future_index):
    """Every method forecasts h weeks after the end of `train`.
    Returns {method: (forecast, lower, upper)}; baselines have no range."""
    out = {}
    last = train.iloc[-1]
    out["naive"] = (np.repeat(last, h), None, None)

    # same week one year (52 weeks) earlier
    if len(train) >= 52:
        out["seasonal_naive"] = (train.iloc[-52:-52 + h].to_numpy(), None, None)

    out["moving_avg_4"] = (np.repeat(train.iloc[-4:].mean(), h), None, None)

    # exponential smoothing: level + damped trend, with a forecast range
    ets = ETSModel(train, error="add", trend="add", damped_trend=True).fit(disp=False)
    pred = ets.get_prediction(start=len(train), end=len(train) + h - 1)
    frame = pred.summary_frame(alpha=1 - INTERVAL)
    out["ets_damped"] = (frame["mean"].to_numpy(),
                         frame["pi_lower"].to_numpy(), frame["pi_upper"].to_numpy())

    # SARIMAX: ARIMA(1,1,1) plus a Black Friday dummy as an outside ("exogenous") input
    exog_train = black_friday_flag(train.index)
    exog_future = black_friday_flag(future_index)
    sar = SARIMAX(train, exog=exog_train, order=(1, 1, 1)).fit(disp=False)
    fc = sar.get_forecast(steps=h, exog=exog_future)
    ci = fc.conf_int(alpha=1 - INTERVAL)
    out["sarimax_bf"] = (fc.predicted_mean.to_numpy(),
                         ci.iloc[:, 0].to_numpy(), ci.iloc[:, 1].to_numpy())
    return out


# ---------------------------------------------------------------- step 3
def backtest(series):
    """Rolling-origin backtest: train on the past, forecast, compare, step forward."""
    rows = []
    for cut in range(MIN_TRAIN, len(series) - HORIZON + 1):
        train = series.iloc[:cut]
        actual = series.iloc[cut:cut + HORIZON]
        for method, (fc, lo, hi) in forecast_all(train, HORIZON, actual.index).items():
            for step in range(HORIZON):
                rows.append({
                    "origin": train.index[-1],
                    "week": actual.index[step],
                    "horizon": step + 1,
                    "method": method,
                    "actual": actual.iloc[step],
                    "forecast": fc[step],
                    "lower": None if lo is None else lo[step],
                    "upper": None if hi is None else hi[step],
                })
    bt = pd.DataFrame(rows)
    bt["abs_error"] = (bt["actual"] - bt["forecast"]).abs()
    bt["pct_error"] = 100 * bt["abs_error"] / bt["actual"]
    bt["inside_range"] = np.where(bt["lower"].isna(), np.nan,
                                  (bt["actual"] >= bt["lower"]) & (bt["actual"] <= bt["upper"]))
    return bt


def score(bt):
    """Average the errors per method; best (lowest MAPE) first."""
    s = bt.groupby("method").agg(
        forecasts=("abs_error", "size"),
        MAE=("abs_error", "mean"),
        MAPE_pct=("pct_error", "mean"),
        coverage_pct=("inside_range", "mean"),
    )
    s["coverage_pct"] = s["coverage_pct"] * 100
    by_h = bt.pivot_table(index="method", columns="horizon", values="pct_error", aggfunc="mean")
    by_h.columns = [f"MAPE_h{c}" for c in by_h.columns]
    return s.join(by_h).sort_values("MAPE_pct").round(1)


# ---------------------------------------------------------------- step 4
def final_forecast(series, target):
    """Fit on ALL data and forecast the next FUTURE_WEEKS weeks."""
    future_index = pd.date_range(series.index[-1] + pd.Timedelta(weeks=1),
                                 periods=FUTURE_WEEKS, freq="W-MON")
    res = forecast_all(series, FUTURE_WEEKS, future_index)
    df = pd.DataFrame({"week": future_index, "target": target})
    for m in ["ets_damped", "sarimax_bf", "moving_avg_4"]:
        fc, lo, hi = res[m]
        df[f"{m}_forecast"] = fc
        if lo is not None:
            df[f"{m}_lower80"] = lo
            df[f"{m}_upper80"] = hi
    return df


def draw_chart(series, bt, future, target, best, path):
    fig, ax = plt.subplots(figsize=(13, 5))
    ax.plot(series.index, series, color="#333333", linewidth=1.5, label="Actual")
    one_ahead = bt[(bt["method"] == best) & (bt["horizon"] == 1)]
    ax.plot(one_ahead["week"], one_ahead["forecast"], color="#4a6fa5", linewidth=1.2,
            linestyle="--", label=f"Backtest, 1 week ahead ({best})")
    ax.plot(future["week"], future[f"{best}_forecast"], color="#d1495b", linewidth=2,
            label=f"Next {FUTURE_WEEKS} weeks ({best})")
    if f"{best}_lower80" in future:
        ax.fill_between(future["week"], future[f"{best}_lower80"], future[f"{best}_upper80"],
                        color="#d1495b", alpha=0.15, label="80% range")
    ax.set_title(f"Weekly {target}: actual, backtest and forecast")
    ax.set_ylabel(target)
    ax.spines[["top", "right"]].set_visible(False)
    ax.legend(frameon=False, loc="upper left")
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


# ---------------------------------------------------------------- main
def main():
    print("Loading weekly data from PostgreSQL...")
    weekly = load_weekly()
    print(f"  {len(weekly)} weeks, {weekly.index[0].date()} to {weekly.index[-1].date()}")
    if weekly.isna().any().any():
        print("  WARNING: some weeks are missing - check the data")

    all_scores, all_future, all_bt = [], [], []
    for target in TARGETS:
        series = weekly[target]
        print(f"\nBacktesting {target} ({len(series) - MIN_TRAIN - HORIZON + 1} forecast origins)...")
        bt = backtest(series)
        sc = score(bt)
        print(sc.to_string())

        # best model WITH a forecast range (baselines have no range)
        best = sc[sc["coverage_pct"].notna()].index[0]
        print(f"  Best model with a forecast range: {best}")

        future = final_forecast(series, target)
        draw_chart(series, bt, future, target, best, OUT / f"forecast_{target}.png")

        bt.insert(0, "target", target)
        sc.insert(0, "target", target)
        all_bt.append(bt)
        all_scores.append(sc.reset_index())
        all_future.append(future)

    pd.concat(all_bt).to_csv(OUT / "forecast_backtest_detail.csv", index=False)
    pd.concat(all_scores).to_csv(OUT / "forecast_accuracy.csv", index=False)
    pd.concat(all_future).to_csv(OUT / "forecast_next_weeks.csv", index=False)
    weekly.assign(black_friday=black_friday_flag(weekly.index)).to_csv(OUT / "weekly_kpis.csv")
    print("\nSaved in the outputs folder: forecast_accuracy.csv, forecast_backtest_detail.csv,")
    print("  forecast_next_weeks.csv, weekly_kpis.csv, forecast_orders.png, forecast_revenue.png")


if __name__ == "__main__":
    main()
