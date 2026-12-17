"""
05_prepare_powerbi.py - Reshape the forecast outputs into one Power BI-ready table
Olist analytics project

Power BI draws one line chart most easily from ONE table where each row is
a week and the columns are: actual, backtest forecast, future forecast and
the 80% range. Script 04 saved these pieces in separate files; this script
glues them together. It does not need the database - it only reads the
CSV files in the outputs folder, so run 04_forecast.py first.

Run from the main olist-analytics folder:
    python python\\05_prepare_powerbi.py
Creates:  outputs\\forecast_for_powerbi.csv
"""

from pathlib import Path
import pandas as pd

PROJECT = Path(__file__).resolve().parent.parent
OUT = PROJECT / "outputs"
MODEL = "ets_damped"     # the model we chose from the backtest

# 1. actual weekly history (one row per week, orders and revenue side by side)
weekly = pd.read_csv(OUT / "weekly_kpis.csv", parse_dates=["week"])

# 2. "long" format: one row per week per target (orders / revenue)
#    -> lets one Power BI slicer switch the chart between orders and revenue
history = weekly.melt(id_vars="week", value_vars=["orders", "revenue"],
                      var_name="target", value_name="actual")

# 3. the backtest's 1-week-ahead forecasts (what the model WOULD have said)
bt = pd.read_csv(OUT / "forecast_backtest_detail.csv", parse_dates=["week"])
bt = bt[(bt["method"] == MODEL) & (bt["horizon"] == 1)]
bt = bt[["target", "week", "forecast"]].rename(columns={"forecast": "backtest_forecast"})

# 4. the future forecast with its 80% range
fut = pd.read_csv(OUT / "forecast_next_weeks.csv", parse_dates=["week"])
fut = fut[["target", "week", f"{MODEL}_forecast", f"{MODEL}_lower80", f"{MODEL}_upper80"]]
fut.columns = ["target", "week", "future_forecast", "lower80", "upper80"]

# 5. stack history + future, then attach the backtest column
table = (pd.concat([history, fut], ignore_index=True)
           .merge(bt, on=["target", "week"], how="left")
           .sort_values(["target", "week"]))

# connect the lines: the future forecast starts from the last actual point
for target in table["target"].unique():
    last = table[(table["target"] == target) & table["actual"].notna()].iloc[-1]
    mask = (table["target"] == target) & (table["week"] == last["week"])
    table.loc[mask, ["future_forecast", "lower80", "upper80"]] = last["actual"]

table["period"] = table["actual"].notna().map({True: "Actual", False: "Forecast"})
table.to_csv(OUT / "forecast_for_powerbi.csv", index=False)
print(f"Saved outputs\\forecast_for_powerbi.csv ({len(table)} rows)")
print(table.groupby(["target", "period"]).size().to_string())
