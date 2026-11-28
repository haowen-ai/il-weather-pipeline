"""Shared pieces for the dashboard pages: database access, units, and chart style.

The dashboard reads with the read-only ``weather_reader`` role (Technical
Design, section 10). Values are stored in the API's units (°C, %, mm, cm,
km/h, degrees) and converted here for display.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from decimal import Decimal

import pandas as pd
import plotly.graph_objects as go
import psycopg2
import streamlit as st

DATABASE_BY_SOURCE = {"api": "weather", "sample": "weather_sample"}
SOURCE_NOTE = (
    "Weather data by [Open-Meteo.com](https://open-meteo.com/) (CC BY 4.0). "
    "ECMWF IFS model output on a ~9 km grid, not weather-station readings."
)

# Categorical colors in fixed order. A chart never shows more series than this.
SERIES_COLORS = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac"]
MAX_SERIES = len(SERIES_COLORS)
NEUTRAL = "#8c8c8c"
WARM, COOL = "#ec4647", "#257de0"
# Sequential (one hue, light to dark) and diverging (blue - gray - red).
SEQUENTIAL = ["#cce3fd", "#84b9f3", "#338ced", "#2370cd", "#0f4a96", "#0e3d7e"]
DIVERGING = [[0, "#0e3d7e"], [0.25, "#519ced"], [0.5, "#e8e8e8"], [0.75, "#f6a3a3"], [1, "#8f1d1e"]]

# The question-2 caveat, shown wherever lakefront and inland cities are compared.
LAKEFRONT_CAVEAT = (
    "**This shows a difference, not that the lake causes it.** Chicago and Evanston also "
    "differ from inland cities in urban density and elevation, and Evanston's model grid "
    "cell is centred about 8 km west of the city."
)
LAKEFRONT = ["Chicago", "Evanston"]
INLAND_REFERENCE = ["Rockford", "Moline"]


# --------------------------------------------------------------------------- database

def _connect():
    source = os.environ.get("WEATHER_SOURCE", "api")
    return psycopg2.connect(
        host=os.environ.get("WEATHER_DB_HOST", "localhost"),
        port=int(os.environ.get("WEATHER_DB_PORT", "5432")),
        dbname=DATABASE_BY_SOURCE.get(source, "weather"),
        user="weather_reader",
        password=os.environ.get("WEATHER_READER_PASSWORD", ""),
        connect_timeout=5,
    )


@st.cache_data(ttl=300, show_spinner=False)
def query(sql: str, params: tuple = ()) -> pd.DataFrame:
    """Run a read-only query. Numeric (Decimal) columns come back as floats."""
    conn = _connect()
    try:
        conn.set_session(readonly=True)
        with conn.cursor() as cur:
            cur.execute(sql, params)
            columns = [c.name for c in cur.description]
            df = pd.DataFrame(cur.fetchall(), columns=columns)
    finally:
        conn.close()
    for col in df.columns:
        values = df[col].dropna()
        if len(values) and isinstance(values.iloc[0], Decimal):
            df[col] = df[col].astype(float)
    return df


def query_or_stop(sql: str, params: tuple = ()) -> pd.DataFrame:
    """Like query(), but shows the error on the page and stops it if the database is unreachable."""
    try:
        return query(sql, params)
    except psycopg2.Error as exc:
        st.error(f"Cannot read the database: {exc}")
        st.stop()


def locations() -> pd.DataFrame:
    """Loaded cities, north to south."""
    return query_or_stop(
        """
        SELECT location_id, name AS city, latitude, longitude, elevation_m, timezone
        FROM core.locations
        ORDER BY latitude DESC
        """
    )


# --------------------------------------------------------------------------- units

@dataclass(frozen=True)
class Kind:
    """A kind of quantity and how to show it in each unit system."""
    us_unit: str
    metric_unit: str
    to_us: callable
    us_digits: int
    metric_digits: int


KINDS = {
    "temp": Kind("°F", "°C", lambda c: c * 1.8 + 32, 0, 1),
    "temp_diff": Kind("°F", "°C", lambda c: c * 1.8, 1, 1),
    "precip": Kind("in", "mm", lambda mm: mm / 25.4, 2, 1),
    "snow": Kind("in", "cm", lambda cm: cm / 2.54, 1, 1),
    "speed": Kind("mph", "km/h", lambda kmh: kmh / 1.609344, 1, 1),
    "pct": Kind("%", "%", lambda x: x, 0, 0),
    "deg": Kind("°", "°", lambda x: x, 0, 0),
    "count": Kind("", "", lambda x: x, 0, 0),
}


def us_units() -> bool:
    return st.session_state.get("units", "US") == "US"


def convert(values, kind: str):
    """Convert stored (metric) values for display in the chosen units."""
    return KINDS[kind].to_us(values) if us_units() else values


def unit(kind: str) -> str:
    k = KINDS[kind]
    return k.us_unit if us_units() else k.metric_unit


def digits(kind: str) -> int:
    k = KINDS[kind]
    return k.us_digits if us_units() else k.metric_digits


def fmt(value, kind: str) -> str:
    if value is None or pd.isna(value):
        return "–"
    u = unit(kind)
    return f"{value:,.{digits(kind)}f}{'' if u in ('%', '°', '') else ' '}{u}"


# --------------------------------------------------------------------------- charts

def style(fig: go.Figure, height: int = 420, y_title: str | None = None) -> go.Figure:
    """Recessive axes, hairline grid, legend above the plot, unified hover."""
    fig.update_layout(
        height=height,
        margin=dict(l=10, r=10, t=40, b=10),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0, title=None),
        hovermode="x unified",
        font=dict(size=13),
    )
    fig.update_xaxes(showgrid=False, ticks="", showline=True, linewidth=1)
    fig.update_yaxes(gridwidth=1, zeroline=False, ticks="", title=y_title)
    return fig


def show(fig: go.Figure) -> None:
    st.plotly_chart(fig, width="stretch", theme="streamlit", config={"displaylogo": False})


def footer() -> None:
    st.caption(SOURCE_NOTE)
