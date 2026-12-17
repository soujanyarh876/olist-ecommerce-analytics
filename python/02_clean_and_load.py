"""
Day 2 - Clean the Olist data and load it into PostgreSQL.

Run it from the main project folder:
    python python\\02_clean_and_load.py

What this script does, in order:
  1. Reads the 9 raw CSV files
  2. Cleans each table (fixes dates, names, duplicates, missing values)
  3. Adds useful new columns to orders (delivery days, late flag, month)
  4. Runs data-quality checks and saves them to data_quality_log.csv
  5. Loads every clean table into the 'olist' PostgreSQL database
  6. Adds primary keys so the database knows what makes each row unique
"""

from pathlib import Path
import pandas as pd
from sqlalchemy import create_engine, text

import config  # your database settings (config.py, in the same folder)

# Folder locations, worked out from where this file is saved
PROJECT = Path(__file__).resolve().parent.parent
RAW = PROJECT / "data" / "raw"
CLEAN = PROJECT / "data" / "clean"
CLEAN.mkdir(parents=True, exist_ok=True)

# Every data-quality check we run is recorded here
dq_log = []


def check(table, check_name, rows_affected, action):
    """Record one data-quality check and print it."""
    dq_log.append(
        {"table": table, "check": check_name, "rows_affected": int(rows_affected), "action": action}
    )
    print(f"  [{table}] {check_name}: {rows_affected:,} rows -> {action}")


def read(name):
    return pd.read_csv(RAW / name)


print("Step 1: reading raw files...")
customers = read("olist_customers_dataset.csv")
geolocation = read("olist_geolocation_dataset.csv")
order_items = read("olist_order_items_dataset.csv")
payments = read("olist_order_payments_dataset.csv")
reviews = read("olist_order_reviews_dataset.csv")
orders = read("olist_orders_dataset.csv")
products = read("olist_products_dataset.csv")
sellers = read("olist_sellers_dataset.csv")
translation = read("product_category_name_translation.csv")
print("  done.\n")

print("Step 2: cleaning tables and running data-quality checks...")

# ---------------- ORDERS ----------------
date_cols = [
    "order_purchase_timestamp",
    "order_approved_at",
    "order_delivered_carrier_date",
    "order_delivered_customer_date",
    "order_estimated_delivery_date",
]
for col in date_cols:
    # Text like "2017-10-02 10:56:33" becomes a real date-time
    orders[col] = pd.to_datetime(orders[col], errors="coerce")

check("orders", "missing delivered date",
      orders["order_delivered_customer_date"].isna().sum(),
      "kept - mostly orders not delivered yet / canceled")

delivered_mask = orders["order_status"] == "delivered"
check("orders", "status 'delivered' but no delivery date",
      (delivered_mask & orders["order_delivered_customer_date"].isna()).sum(),
      "flagged - excluded from delivery-time analysis")

bad_dates = orders["order_delivered_customer_date"] < orders["order_purchase_timestamp"]
check("orders", "delivered BEFORE purchase (impossible)", bad_dates.sum(),
      "delivery date set to empty")
orders.loc[bad_dates, "order_delivered_customer_date"] = pd.NaT

# New helpful columns
orders["purchase_date"] = orders["order_purchase_timestamp"].dt.date
orders["purchase_month"] = orders["order_purchase_timestamp"].dt.to_period("M").astype(str)
orders["delivery_days"] = (
    orders["order_delivered_customer_date"] - orders["order_purchase_timestamp"]
).dt.total_seconds() / 86400
orders["delivery_days"] = orders["delivery_days"].round(1)
orders["is_late"] = (
    orders["order_delivered_customer_date"].dt.normalize()
    > orders["order_estimated_delivery_date"].dt.normalize()
).astype("boolean")  # "boolean" allows True / False / empty
# Only meaningful for delivered orders; leave empty otherwise
orders.loc[orders["order_delivered_customer_date"].isna(), "is_late"] = pd.NA

# ---------------- ORDER ITEMS ----------------
order_items["shipping_limit_date"] = pd.to_datetime(order_items["shipping_limit_date"], errors="coerce")
check("order_items", "price <= 0", (order_items["price"] <= 0).sum(), "checked (expect 0)")
check("order_items", "freight_value < 0", (order_items["freight_value"] < 0).sum(), "checked (expect 0)")

# ---------------- PAYMENTS ----------------
check("payments", "payment_value = 0", (payments["payment_value"] == 0).sum(),
      "kept - usually vouchers; noted")
check("payments", "payment_type 'not_defined'", (payments["payment_type"] == "not_defined").sum(),
      "kept - noted as unknown type")

# ---------------- REVIEWS ----------------
reviews["review_creation_date"] = pd.to_datetime(reviews["review_creation_date"], errors="coerce")
reviews["review_answer_timestamp"] = pd.to_datetime(reviews["review_answer_timestamp"], errors="coerce")

check("reviews", "duplicate review_id",
      reviews.duplicated(subset=["review_id"]).sum(),
      "kept; table key = review_id + order_id")
exact_pair_dupes = reviews.duplicated(subset=["review_id", "order_id"])
check("reviews", "duplicate (review_id, order_id) pairs", exact_pair_dupes.sum(), "removed")
reviews = reviews[~exact_pair_dupes]
check("reviews", "orders with more than one review",
      reviews["order_id"].duplicated().sum(),
      "kept here; analysis uses the latest review per order")

# ---------------- PRODUCTS ----------------
# Fix the spelling mistakes in the original column names
products = products.rename(columns={
    "product_name_lenght": "product_name_length",
    "product_description_lenght": "product_description_length",
})
check("products", "missing category", products["product_category_name"].isna().sum(),
      "filled with 'unknown'")
products["product_category_name"] = products["product_category_name"].fillna("unknown")

# Add the English category name
products = products.merge(translation, on="product_category_name", how="left")
untranslated = products["product_category_name_english"].isna()
check("products", "category with no English translation", untranslated.sum(),
      "used the Portuguese name instead")
products.loc[untranslated, "product_category_name_english"] = products.loc[untranslated, "product_category_name"]

# ---------------- GEOLOCATION ----------------
before = len(geolocation)
# Many rows per zip code -> keep one row per zip (average position, most common city)
geolocation = (
    geolocation.groupby("geolocation_zip_code_prefix")
    .agg(
        lat=("geolocation_lat", "mean"),
        lng=("geolocation_lng", "mean"),
        city=("geolocation_city", lambda s: s.mode().iloc[0]),
        state=("geolocation_state", lambda s: s.mode().iloc[0]),
    )
    .reset_index()
    .rename(columns={"geolocation_zip_code_prefix": "zip_code_prefix"})
)
check("geolocation", "rows collapsed to one per zip code", before - len(geolocation),
      "aggregated (mean lat/lng)")

# ---------------- CUSTOMERS / SELLERS ----------------
check("customers", "customer_id vs real people (customer_unique_id)",
      customers["customer_id"].nunique() - customers["customer_unique_id"].nunique(),
      "use customer_unique_id for repeat-customer analysis")
for df in (customers, sellers):
    city_col = [c for c in df.columns if c.endswith("_city")][0]
    df[city_col] = df[city_col].str.strip().str.lower()

print("  done.\n")

# ---------------- SAVE CLEAN CSVs + DQ LOG ----------------
print("Step 3: saving clean CSV files and the data-quality log...")
clean_tables = {
    "customers": customers,
    "orders": orders,
    "order_items": order_items,
    "payments": payments,
    "reviews": reviews,
    "products": products,
    "sellers": sellers,
    "geolocation": geolocation,
}
for name, df in clean_tables.items():
    df.to_csv(CLEAN / f"{name}.csv", index=False)
pd.DataFrame(dq_log).to_csv(PROJECT / "data_quality_log.csv", index=False)
print(f"  saved to {CLEAN} and data_quality_log.csv\n")

# ---------------- LOAD INTO POSTGRESQL ----------------
print("Step 4: loading tables into PostgreSQL (takes 1-2 minutes)...")
engine = create_engine(config.get_connection_url())

for name, df in clean_tables.items():
    df.to_sql(name, engine, if_exists="replace", index=False, chunksize=5000, method="multi")
    print(f"  loaded {name:12s} {len(df):>8,} rows")

primary_keys = {
    "customers": "customer_id",
    "orders": "order_id",
    "order_items": "order_id, order_item_id",
    "payments": "order_id, payment_sequential",
    "reviews": "review_id, order_id",
    "products": "product_id",
    "sellers": "seller_id",
    "geolocation": "zip_code_prefix",
}
with engine.begin() as conn:
    for table, key in primary_keys.items():
        conn.execute(text(f"ALTER TABLE {table} ADD PRIMARY KEY ({key});"))
print("  primary keys added.\n")

print("ALL DONE. Open pgAdmin and check the 'olist' database -> Schemas -> public -> Tables.")
