"""Placeholder dashboard.

It proves that the service starts and can read the database with the read-only
role. The four pages described in section 10 of the Technical Design replace
this file.
"""

import os

import psycopg2
import streamlit as st

DATABASE_BY_SOURCE = {"api": "weather", "sample": "weather_sample"}

st.set_page_config(page_title="Illinois Weather Pipeline", layout="wide")
st.title("Illinois Weather Pipeline")
st.caption("Weather data by Open-Meteo.com (CC BY 4.0)")

source = os.environ.get("WEATHER_SOURCE", "api")
database = DATABASE_BY_SOURCE.get(source, "weather")

try:
    conn = psycopg2.connect(
        host=os.environ.get("WEATHER_DB_HOST", "localhost"),
        port=int(os.environ.get("WEATHER_DB_PORT", "5432")),
        dbname=database,
        user="weather_reader",
        password=os.environ.get("WEATHER_READER_PASSWORD", ""),
        connect_timeout=5,
    )
except psycopg2.Error as exc:
    st.error(f"Cannot reach the database: {exc}")
    st.stop()

with conn, conn.cursor() as cur:
    cur.execute(
        """
        SELECT run_id, run_type, status, window_start, window_end,
               started_at, duration_s
        FROM ops.pipeline_runs
        ORDER BY started_at DESC
        LIMIT 20
        """
    )
    columns = [c.name for c in cur.description]
    rows = cur.fetchall()
conn.close()

st.success(f"Connected to `{database}` as the read-only role.")
st.subheader("Recent pipeline runs")
if rows:
    st.dataframe([dict(zip(columns, row)) for row in rows], use_container_width=True)
else:
    st.info("No runs yet. Trigger the `illinois_weather` DAG to create one.")
