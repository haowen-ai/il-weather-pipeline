"""Explore: one or more cities, one variable, a date range, hourly or daily."""

from datetime import timedelta

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from common import (MAX_SERIES, SERIES_COLORS, convert, digits, fmt, footer, locations,
                    query_or_stop, show, style, unit)

# label: (hourly column, daily column, kind, daily aggregate described)
VARIABLES = {
    "Temperature": ("temperature_c", "temp_mean_c", "temp", "daily mean"),
    "Apparent temperature": ("apparent_temperature_c", "apparent_temp_mean_c", "temp", "daily mean"),
    "Relative humidity": ("relative_humidity_pct", "humidity_mean_pct", "pct", "daily mean"),
    "Precipitation": ("precipitation_mm", "precipitation_sum_mm", "precip", "daily total"),
    "Rain": ("rain_mm", "rain_sum_mm", "precip", "daily total"),
    "Snowfall": ("snowfall_cm", "snowfall_sum_cm", "snow", "daily total"),
    "Wind speed": ("wind_speed_kmh", "wind_speed_mean_kmh", "speed", "daily mean"),
    "Wind direction": ("wind_direction_deg", None, "deg", None),
}
TOTALS = {"precip", "snow"}
HOURLY_MAX_DAYS = 62

st.title("Explore")
st.caption("Hourly and daily weather for the ten cities. Times are local (America/Chicago).")

cities = locations()
bounds = query_or_stop(
    """
    SELECT min(local_date) AS first_day, max(local_date) AS last_day
    FROM mart.weather_daily
    """
)
first_day, last_day = bounds.first_day.iloc[0], bounds.last_day.iloc[0]
if pd.isna(last_day):
    st.info("No data loaded yet. Trigger the `illinois_weather` DAG, then reload this page.")
    st.stop()

left, middle, right = st.columns([2.2, 1.3, 1.5])
chosen = left.multiselect(
    "Cities",
    cities.city.tolist(),
    default=[c for c in ["Chicago", "Rockford", "Carbondale"] if c in cities.city.values],
    max_selections=MAX_SERIES,
    help=f"Up to {MAX_SERIES} cities at a time, listed north to south.",
)
variable = middle.selectbox("Variable", list(VARIABLES))
hourly_col, daily_col, kind, daily_label = VARIABLES[variable]
picked = right.date_input(
    "Dates",
    value=(max(first_day, last_day - timedelta(days=13)), last_day),
    min_value=first_day,
    max_value=last_day,
)
resolution = st.segmented_control("View", ["Hourly", "Daily"], default="Hourly", required=True)

if not chosen:
    st.info("Pick at least one city.")
    st.stop()
if not isinstance(picked, tuple) or len(picked) != 2:
    st.info("Pick an end date.")
    st.stop()
start, end = picked
span_days = (end - start).days + 1

if resolution == "Daily" and daily_col is None:
    st.info("Wind direction has no daily summary (an average of compass bearings is not meaningful). "
            "Showing hourly values.")
    resolution = "Hourly"
if resolution == "Hourly" and span_days > HOURLY_MAX_DAYS:
    st.info(f"{span_days} days is too many hours to draw clearly. Showing daily values; "
            f"pick {HOURLY_MAX_DAYS} days or fewer for hourly.")
    resolution = "Daily" if daily_col else "Hourly"
    if daily_col is None:
        start = end - timedelta(days=HOURLY_MAX_DAYS - 1)

if resolution == "Hourly":
    # Column names come from the fixed VARIABLES table above, never from user input.
    data = query_or_stop(
        f"""
        SELECT l.name AS city,
               h.observed_at AT TIME ZONE l.timezone AS time,
               h.{hourly_col}::float8 AS value,
               h.is_provisional AS unsettled
        FROM staging.weather_hourly h
        JOIN core.locations l USING (location_id)
        WHERE l.name = ANY(%s)
          AND h.observed_at >= %s::date::timestamp AT TIME ZONE l.timezone
          AND h.observed_at <  (%s::date + 1)::timestamp AT TIME ZONE l.timezone
        ORDER BY l.name, h.observed_at
        """,
        (list(chosen), start, end),
    )
    unsettled_note = ("Lighter, dotted segments are **provisional hours**: less than 48 hours old when "
                      "fetched, so the model may still revise them.")
else:
    data = query_or_stop(
        f"""
        SELECT l.name AS city,
               d.local_date AS time,
               d.{daily_col}::float8 AS value,
               NOT d.is_complete AS unsettled
        FROM mart.weather_daily d
        JOIN core.locations l USING (location_id)
        WHERE l.name = ANY(%s) AND d.local_date BETWEEN %s AND %s
        ORDER BY l.name, d.local_date
        """,
        (list(chosen), start, end),
    )
    unsettled_note = ("Lighter, dotted segments are **incomplete days**: missing hours or still "
                      "provisional. Summaries below use complete days only.")

if data.empty:
    st.info("No data for these cities and dates.")
    st.stop()

data["shown"] = convert(data.value, kind)
y_title = f"{variable} ({unit(kind)})" if resolution == "Hourly" else f"{variable}, {daily_label} ({unit(kind)})"

fig = go.Figure()
for color, city in zip(SERIES_COLORS, chosen):
    rows = data[data.city == city].reset_index(drop=True)
    if rows.empty:
        continue
    unsettled = rows.unsettled.fillna(False).astype(bool)
    # Draw settled values solid and unsettled values dotted; the dotted trace also takes the
    # neighbouring settled point so the two segments join up.
    joined = unsettled | unsettled.shift(-1, fill_value=False) | unsettled.shift(1, fill_value=False)
    mode = "markers" if kind == "deg" else "lines"
    fig.add_trace(go.Scatter(
        x=rows.time, y=rows.shown.where(~unsettled), name=city, mode=mode, legendgroup=city,
        line=dict(color=color, width=2), marker=dict(color=color, size=5),
        hovertemplate=f"%{{y:.{digits(kind)}f}} {unit(kind)}",
    ))
    if unsettled.any():
        fig.add_trace(go.Scatter(
            x=rows.time, y=rows.shown.where(joined), name=f"{city} (provisional)", mode=mode,
            legendgroup=city, showlegend=False, opacity=0.45,
            line=dict(color=color, width=2, dash="dot"), marker=dict(color=color, size=5),
            hovertemplate=f"%{{y:.{digits(kind)}f}} {unit(kind)} (provisional)",
        ))
style(fig, height=460, y_title=y_title)
if kind == "deg":
    fig.update_yaxes(range=[0, 360], tickvals=[0, 90, 180, 270, 360], ticktext=["N", "E", "S", "W", "N"])
show(fig)
if data.unsettled.any():
    st.caption(unsettled_note)

# Summary per city, settled values only.
settled = data[~data.unsettled.fillna(False).astype(bool)]
if kind != "deg" and not settled.empty:
    agg = settled.groupby("city").shown
    summary = pd.DataFrame(index=pd.Index(chosen, name="City"))
    summary["Average"] = agg.mean().reindex(chosen).map(lambda v: fmt(v, kind))
    summary["Lowest"] = agg.min().reindex(chosen).map(lambda v: fmt(v, kind))
    summary["Highest"] = agg.max().reindex(chosen).map(lambda v: fmt(v, kind))
    if kind in TOTALS:
        summary["Total"] = agg.sum().reindex(chosen).map(lambda v: fmt(v, kind))
    summary["Hours" if resolution == "Hourly" else "Complete days"] = (
        agg.size().reindex(chosen).fillna(0).astype(int))
    st.subheader("Summary", divider="gray")
    st.dataframe(summary)

with st.expander("Data table"):
    table = data.rename(columns={"time": "Time", "city": "City", "shown": f"{variable} ({unit(kind)})",
                                 "unsettled": "Provisional" if resolution == "Hourly" else "Incomplete"})
    table = table.drop(columns="value")
    st.dataframe(table, hide_index=True)
    st.download_button("Download CSV", table.to_csv(index=False), file_name="illinois_weather.csv",
                       mime="text/csv")

footer()
