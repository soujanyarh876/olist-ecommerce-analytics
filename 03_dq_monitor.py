"""
03_dq_monitor.py - Daily data-quality monitoring with anomaly detection
Olist analytics project

What this script does
1. Loads every order from the fact_orders view in PostgreSQL.
2. Works out 5 health metrics for each day (number of orders, duplicate
   rate, missing delivery dates, payment mismatches, average item value).
3. Replays the days in order "as if live": each day is compared only with
   the 28 days BEFORE it, never with the future.
4. Raises alerts in two ways:
     a) robust z-score (rolling median + MAD) on each metric separately
     b) Isolation Forest, which looks at all 5 metrics together
5. Plants fake problems on 30 random days in 2018 - once LARGE, once
   SMALL - and measures how many each method catches (detection rate)
   and how many alerts were raised on normal days (false alerts).

Run from the main olist-analytics folder:
    python python\\03_dq_monitor.py
Results are saved in the  outputs  folder.
"""

from pathlib import Path

import numpy as np
import pandas as pd
from sqlalchemy import create_engine, text
from sklearn.ensemble import IsolationForest
import matplotlib
matplotlib.use("Agg")              # draw charts straight to a file, no window
import matplotlib.pyplot as plt

import config  # your database settings (config.py, in the same folder)

# ---------------------------------------------------------------- settings
PROJECT = Path(__file__).resolve().parent.parent
OUT = PROJECT / "outputs"
OUT.mkdir(exist_ok=True)

START = "2017-01-01"        # first day used (2016 is too sparse)
TRAIN_END = "2017-12-31"    # Isolation Forest learns "normal" from 2017
TEST_START = "2018-01-01"   # fake problems are planted in 2018 only
END = "2018-08-28"          # last day with near-complete data

WINDOW = 28                 # days of history each day is compared with
Z_LIMIT = 4.0               # |robust z| above this = alert
N_INJECT = 30               # how many days get a fake problem
SEED = 42                   # fixed seed = same "random" results every run

# Each metric and its minimum scale ("floor"). When a metric is almost
# always 0, its MAD is 0 and any tiny change would look infinitely unusual.
# The floor stops that: a change must be bigger than ~4 x floor to alert.
METRICS = {
    "log_orders": 0.10,
    "dup_rate": 0.002,
    "missing_delivery_rate": 0.01,
    "payment_mismatch_rate": 0.01,
    "avg_item_value": 5.0,
}

ANOMALY_TYPES = ["duplicate_rows", "missing_delivery_dates", "payment_mismatch",
                 "volume_drop", "price_unit_error"]

# How hard each problem hits, in two sizes. "large" = obvious pipeline
# failure, "small" = subtle problem. Testing both shows WHERE detection breaks.
SIZES = {
    "large": {"duplicate_rows": 0.30,          # share of the day's orders loaded twice
              "missing_delivery_dates": 0.40,  # share of delivered orders losing their date
              "payment_mismatch": 0.30,        # share of payments inflated by 50%
              "volume_drop": 0.70,             # share of the day's orders that never arrive
              "price_unit_error": 100.0},      # prices multiplied by this (cents vs reais)
    "small": {"duplicate_rows": 0.03,
              "missing_delivery_dates": 0.05,
              "payment_mismatch": 0.05,
              "volume_drop": 0.30,
              "price_unit_error": 1.30},
}


# ---------------------------------------------------------------- step 1
def load_orders():
    """Read one row per order from PostgreSQL."""
    engine = create_engine(config.get_connection_url())
    sql = text("""
        SELECT order_id, purchase_date, is_delivered,
               order_delivered_customer_date,
               items_value, freight_value, total_paid
        FROM fact_orders
        WHERE purchase_date BETWEEN :start AND :end
    """)
    df = pd.read_sql(sql, engine, params={"start": START, "end": END})
    df["purchase_date"] = pd.to_datetime(df["purchase_date"])
    df["is_delivered"] = df["is_delivered"].astype(bool)
    return df


# ---------------------------------------------------------------- step 2
def daily_metrics(df):
    """Turn order rows into one row of health metrics per day."""
    d = df.copy()
    d["missing_delivery"] = d["is_delivered"] & d["order_delivered_customer_date"].isna()
    gap = (d["total_paid"] - d["items_value"] - d["freight_value"]).abs()
    d["mismatch"] = d["is_delivered"] & d["total_paid"].notna() & (gap > 1)

    g = d.groupby("purchase_date")
    delivered = g["is_delivered"].sum().clip(lower=1)   # avoid dividing by 0
    m = pd.DataFrame({
        "orders": g.size(),
        "dup_rate": 1 - g["order_id"].nunique() / g.size(),
        "missing_delivery_rate": g["missing_delivery"].sum() / delivered,
        "payment_mismatch_rate": g["mismatch"].sum() / delivered,
        "avg_item_value": g["items_value"].mean(),
    })

    # make sure every calendar day exists - a day with 0 orders is itself a problem
    m = m.reindex(pd.date_range(START, END, freq="D")).fillna(0)
    m["log_orders"] = np.log1p(m["orders"])
    m.index.name = "date"
    return m


# ---------------------------------------------------------------- step 3
def robust_z(series, floor):
    """How unusual is today compared with the previous WINDOW days?"""
    history = series.shift(1)                       # yesterday and before only
    roll = history.rolling(WINDOW, min_periods=14)
    median = roll.median()
    mad = roll.apply(lambda x: np.median(np.abs(x - np.median(x))), raw=True)
    scale = np.maximum(1.4826 * mad, floor)         # 1.4826 makes MAD comparable to std
    return (series - median) / scale


def run_monitor(df):
    """Full monitor: metrics -> z-scores -> MAD alerts -> Isolation Forest alerts."""
    m = daily_metrics(df)
    zcols = []
    for metric, floor in METRICS.items():
        m[f"z_{metric}"] = robust_z(m[metric], floor)
        zcols.append(f"z_{metric}")

    too_big = m[zcols].abs() > Z_LIMIT
    m["flag_mad"] = too_big.any(axis=1)
    m["mad_reason"] = too_big.apply(
        lambda row: ", ".join(c[2:] for c in row.index[row]), axis=1)

    # Isolation Forest: learns what a normal COMBINATION of z-scores looks like
    X = m[zcols].fillna(0)
    model = IsolationForest(n_estimators=300, contamination=0.02, random_state=SEED)
    model.fit(X.loc[START:TRAIN_END])
    m["if_score"] = -model.score_samples(X)         # higher = stranger
    m["flag_if"] = model.predict(X) == -1

    m["flag_any"] = m["flag_mad"] | m["flag_if"]
    return m


# ---------------------------------------------------------------- step 4
def inject_anomalies(df, rng, size):
    """Copy the data and plant known problems on random 2018 days."""
    k = SIZES[size]
    bad = df.copy()
    days = rng.choice(pd.date_range(TEST_START, END, freq="D"), size=N_INJECT, replace=False)
    kinds = np.resize(ANOMALY_TYPES, N_INJECT)      # equal number of each type
    rng.shuffle(kinds)

    truth = []
    for day, kind in zip(pd.to_datetime(days), kinds):
        rows = bad.index[bad["purchase_date"] == day]
        if len(rows) == 0:
            continue
        if kind == "duplicate_rows":
            pick = rng.choice(rows, size=max(1, int(k["duplicate_rows"] * len(rows))), replace=False)
            bad = pd.concat([bad, bad.loc[pick]], ignore_index=True)
        elif kind == "missing_delivery_dates":
            delivered = bad.index[(bad["purchase_date"] == day) & bad["is_delivered"]]
            pick = rng.choice(delivered, size=max(1, int(k["missing_delivery_dates"] * len(delivered))), replace=False)
            bad.loc[pick, "order_delivered_customer_date"] = pd.NaT
        elif kind == "payment_mismatch":
            pick = rng.choice(rows, size=max(1, int(k["payment_mismatch"] * len(rows))), replace=False)
            bad.loc[pick, "total_paid"] = bad.loc[pick, "total_paid"] * 1.5
        elif kind == "volume_drop":
            pick = rng.choice(rows, size=int(k["volume_drop"] * len(rows)), replace=False)
            bad = bad.drop(index=pick)
        elif kind == "price_unit_error":
            bad.loc[rows, "items_value"] = bad.loc[rows, "items_value"] * k["price_unit_error"]
        truth.append({"date": day, "anomaly_type": kind})

    truth = pd.DataFrame(truth).set_index("date").sort_index()
    return bad, truth


# ---------------------------------------------------------------- step 5
def evaluate(m, truth):
    """Compare alerts with the days we know we broke."""
    test = m.loc[TEST_START:END]
    planted = test.index.isin(truth.index)
    rows = []
    for method, name in [("flag_mad", "Robust z (median/MAD)"),
                         ("flag_if", "Isolation Forest"),
                         ("flag_any", "Combined (either)")]:
        flagged = test[method].to_numpy()
        caught = int((flagged & planted).sum())
        false_alerts = int((flagged & ~planted).sum())
        rows.append({
            "method": name,
            "planted_days": int(planted.sum()),
            "caught": caught,
            "detection_rate_pct": round(100 * caught / planted.sum(), 1),
            "alerts_on_normal_days": false_alerts,
            "normal_days": int((~planted).sum()),
            "precision_pct": round(100 * caught / max(caught + false_alerts, 1), 1),
        })
    summary = pd.DataFrame(rows)

    by_type = truth.join(test[["flag_mad", "flag_if", "flag_any", "mad_reason"]])
    per_type = by_type.groupby("anomaly_type")[["flag_mad", "flag_if", "flag_any"]].mean().mul(100).round(0)
    return summary, by_type, per_type


def draw_chart(m, truth, path):
    test = m.loc[TEST_START:END]
    fig, ax = plt.subplots(figsize=(13, 5))
    ax.plot(test.index, test["orders"], color="#4a6fa5", linewidth=1, label="Orders per day")
    planted = test.loc[test.index.isin(truth.index)]
    ax.scatter(planted.index, planted["orders"], s=90, facecolors="none",
               edgecolors="#d1495b", linewidths=1.5, label="Planted problem")
    alerts = test.loc[test["flag_any"]]
    ax.scatter(alerts.index, alerts["orders"], s=18, color="#222222", label="Alert raised")
    ax.set_title("Data-quality monitor, 2018: planted problems vs alerts")
    ax.set_ylabel("Orders per day")
    ax.spines[["top", "right"]].set_visible(False)
    ax.legend(frameon=False, loc="upper left")
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


# ---------------------------------------------------------------- main
def main():
    rng = np.random.default_rng(SEED)
    print("Loading orders from PostgreSQL...")
    orders = load_orders()
    print(f"  {len(orders):,} orders, {orders['purchase_date'].min().date()} to {orders['purchase_date'].max().date()}")

    # A) the REAL data: which days look unusual on their own?
    print("\nRun A - monitoring the real data")
    clean = run_monitor(orders)
    real_alerts = clean.loc[clean["flag_any"],
                            ["orders", "dup_rate", "missing_delivery_rate",
                             "payment_mismatch_rate", "avg_item_value",
                             "flag_mad", "flag_if", "mad_reason"]]
    clean.to_csv(OUT / "dq_daily_metrics.csv")
    real_alerts.to_csv(OUT / "dq_alerts_real_data.csv")
    print(f"  {len(real_alerts)} days raised an alert (saved to outputs/dq_alerts_real_data.csv)")
    print(real_alerts[["orders", "mad_reason", "flag_if"]].head(15).to_string())

    # B) planted problems: does the monitor catch them? Large first, then small.
    report = []
    all_summaries = []
    for size in SIZES:
        print(f"\nRun B ({size}) - planting {N_INJECT} {size} problems in 2018 and re-running")
        broken, truth = inject_anomalies(orders, rng, size)
        monitored = run_monitor(broken)
        summary, by_type, per_type = evaluate(monitored, truth)
        summary.insert(0, "size", size)
        all_summaries.append(summary)
        by_type.to_csv(OUT / f"dq_injection_results_{size}.csv")
        draw_chart(monitored, truth, OUT / f"dq_monitor_chart_{size}.png")

        print(summary.drop(columns="size").to_string(index=False))
        print(f"\nDetection rate (%) by problem type ({size}):")
        print(per_type.to_string())
        report.append(f"=== {size.upper()} problems ===\n"
                      + summary.drop(columns="size").to_string(index=False)
                      + "\n\nDetection rate (%) by problem type:\n"
                      + per_type.to_string() + "\n")

    pd.concat(all_summaries).to_csv(OUT / "dq_evaluation_summary.csv", index=False)
    with open(OUT / "dq_evaluation.txt", "w") as f:
        f.write("Data-quality monitor evaluation\n")
        f.write(f"Test period {TEST_START} to {END}, {N_INJECT} planted problems per size, seed {SEED}\n\n")
        f.write("\n".join(report))
    print("\nSaved in the outputs folder: dq_daily_metrics.csv, dq_alerts_real_data.csv,")
    print("  dq_injection_results_large/small.csv, dq_evaluation.txt,")
    print("  dq_evaluation_summary.csv, dq_monitor_chart_large/small.png")


if __name__ == "__main__":
    main()
