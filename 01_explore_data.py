"""
Day 1 - Explore the Olist dataset and test the PostgreSQL connection.

How to run (from the project folder, in a terminal / Anaconda Prompt):
    python 01_explore_data.py

What it does:
  1. Reads all 9 Olist CSV files from the data/raw folder
  2. Prints rows, columns, data types, missing values and duplicates for each
  3. Checks that the "key" columns used for joins are really unique
  4. Shows the date range of the orders
  5. Saves everything to data_profile.txt (you will use this in your README)
  6. Tests the connection to your PostgreSQL database
"""

import os
import pandas as pd

# ---------------------------------------------------------------
# 1. SETTINGS - change PG_PASSWORD to the password you set when
#    installing PostgreSQL
# ---------------------------------------------------------------
RAW_FOLDER = os.path.join("data", "raw")
PG_USER = "postgres"
PG_PASSWORD = "YOUR_PASSWORD_HERE"
PG_HOST = "localhost"
PG_PORT = "5432"
PG_DB = "olist"

FILES = {
    "customers": "olist_customers_dataset.csv",
    "geolocation": "olist_geolocation_dataset.csv",
    "order_items": "olist_order_items_dataset.csv",
    "payments": "olist_order_payments_dataset.csv",
    "reviews": "olist_order_reviews_dataset.csv",
    "orders": "olist_orders_dataset.csv",
    "products": "olist_products_dataset.csv",
    "sellers": "olist_sellers_dataset.csv",
    "category_translation": "product_category_name_translation.csv",
}

# Columns that should uniquely identify a row in each table
EXPECTED_KEYS = {
    "customers": ["customer_id"],
    "orders": ["order_id"],
    "order_items": ["order_id", "order_item_id"],
    "payments": ["order_id", "payment_sequential"],
    "products": ["product_id"],
    "sellers": ["seller_id"],
    "category_translation": ["product_category_name"],
    "reviews": ["review_id"],  # we expect this one to FAIL - interesting finding!
}

report_lines = []


def log(text=""):
    print(text)
    report_lines.append(str(text))


# ---------------------------------------------------------------
# 2. LOAD AND PROFILE EACH FILE
# ---------------------------------------------------------------
tables = {}
for name, filename in FILES.items():
    path = os.path.join(RAW_FOLDER, filename)
    if not os.path.exists(path):
        log(f"!! MISSING FILE: {path}  -> check the file name / folder")
        continue

    df = pd.read_csv(path)
    tables[name] = df

    log("=" * 70)
    log(f"TABLE: {name}   ({filename})")
    log(f"Rows: {len(df):,}   Columns: {df.shape[1]}")
    log(f"Fully duplicated rows: {df.duplicated().sum():,}")
    log("")
    log(f"{'column':40s} {'dtype':10s} {'missing':>10s} {'missing %':>10s}")
    for col in df.columns:
        n_missing = df[col].isna().sum()
        pct = 100 * n_missing / len(df) if len(df) else 0
        log(f"{col:40s} {str(df[col].dtype):10s} {n_missing:>10,} {pct:>9.1f}%")
    log("")
    log("First 3 rows:")
    log(df.head(3).to_string())
    log("")

# ---------------------------------------------------------------
# 3. KEY CHECKS - are the join columns really unique?
# ---------------------------------------------------------------
log("=" * 70)
log("KEY UNIQUENESS CHECKS")
for name, keys in EXPECTED_KEYS.items():
    if name not in tables:
        continue
    dupes = tables[name].duplicated(subset=keys).sum()
    status = "OK (unique)" if dupes == 0 else f"NOT UNIQUE - {dupes:,} duplicate keys"
    log(f"{name:22s} key {keys}: {status}")

# ---------------------------------------------------------------
# 4. A FEW IMPORTANT FACTS FOR THE BUSINESS QUESTIONS
# ---------------------------------------------------------------
if "orders" in tables:
    o = tables["orders"]
    o_dates = pd.to_datetime(o["order_purchase_timestamp"])
    log("=" * 70)
    log("ORDERS")
    log(f"Date range: {o_dates.min()}  to  {o_dates.max()}")
    log("Order status counts:")
    log(o["order_status"].value_counts().to_string())

if "customers" in tables:
    c = tables["customers"]
    log("")
    log("CUSTOMERS")
    log(f"customer_id values (one per ORDER): {c['customer_id'].nunique():,}")
    log(f"customer_unique_id values (real PEOPLE): {c['customer_unique_id'].nunique():,}")
    log("-> Use customer_unique_id for repeat-purchase / retention analysis!")

# ---------------------------------------------------------------
# 5. SAVE THE REPORT
# ---------------------------------------------------------------
with open("data_profile.txt", "w", encoding="utf-8") as f:
    f.write("\n".join(report_lines))
print("\nSaved full report to data_profile.txt")

# ---------------------------------------------------------------
# 6. TEST THE POSTGRESQL CONNECTION
# ---------------------------------------------------------------
try:
    from sqlalchemy import create_engine, text

    engine = create_engine(
        f"postgresql+psycopg2://{PG_USER}:{PG_PASSWORD}@{PG_HOST}:{PG_PORT}/{PG_DB}"
    )
    with engine.connect() as conn:
        version = conn.execute(text("SELECT version();")).scalar()
    print(f"\nPostgreSQL connection OK: {version[:60]}...")
except Exception as e:
    print("\nPostgreSQL connection FAILED. Check password / that the 'olist' database exists.")
    print("Error:", e)
