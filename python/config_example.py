"""
config_example.py - template for your database settings.

Copy this file to  config.py  (same folder) and put your real password there.
config.py is listed in .gitignore, so your password never goes to GitHub.
"""

PG_USER = "postgres"
PG_PASSWORD = "YOUR_PASSWORD_HERE"
PG_HOST = "localhost"
PG_PORT = "5432"
PG_DB = "olist"


def get_connection_url():
    return f"postgresql+psycopg2://{PG_USER}:{PG_PASSWORD}@{PG_HOST}:{PG_PORT}/{PG_DB}"
