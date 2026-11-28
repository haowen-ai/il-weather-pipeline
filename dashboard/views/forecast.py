"""Forecast: the next seven days for one city, with the last two observed days for context."""

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

from common import (NEUTRAL, SERIES_COLORS, convert, digits, fmt, footer, locations, query_or_stop,
                    show, style, unit)

st.title("Forecast")

cities = locations()
city = st.selectbox("City", cities.city.tolist(),
                    index=cities.city.tolist().index("Chicago") if "Chicago" in cities.city.values else 0)

COLUMNS = """
    temperature_c::float8          AS temp_c,
    apparent_temperature_c::float8 AS apparent_c,
    precipitation_mm::float8       AS precip_mm,
    snowfall_cm::float8            AS snow_cm,
    wind_speed_kmh::float8         AS wind_kmh
"""
forecast = query_or_stop(
    f"""
    SELECT f.valid_at AT TIME ZONE l.timezone AS time, f.issued_at, {COLUMNS}
    FROM staging.weather_forecast_hourly f
    JOIN core.locations l USING (location_id)
    WHERE l.name = %s
    ORDER BY f.valid_at
    """,
    (city,),
)
if forecast.empty:
    st.info("No forecast loaded yet. Each pipeline run fetches one.")
    st.stop()

recent = query_or_stop(
    f"""
    SELECT h.observed_at AT TIME ZONE l.timezone AS time, {COLUMNS}
    FROM staging.weather_hourly h
    JOIN core.locations l USING (location_id)
    WHERE l.name = %s
      AND h.observed_at >= (SELECT max(observed_at) FROM staging.weather_hourly) - interval '48 hours'
    ORDER BY h.observed_at
    """,
    (city,),
)

# The archive's newest hours overlap the forecast's first ones; show each hour once.
if not recent.empty:
    recent = recent[recent.time < forecast.time.min()]

issued = pd.Timestamp(forecast.issued_at.max()).tz_convert("America/Chicago")
st.caption(f"Forecast fetched {issued:%a %d %b %Y, %I:%M %p} Chicago time, by the most recent pipeline run. "
           "Each run replaces it. Times are local. The gray lines are the last two days of observed "
           "(model archive) values, which are still provisional.")

for frame_ in (forecast, recent):
    frame_["temp"] = convert(frame_.temp_c, "temp")
    frame_["apparent"] = convert(frame_.apparent_c, "temp")
    frame_["precip"] = convert(frame_.precip_mm, "precip")
    frame_["snow"] = convert(frame_.snow_cm, "snow")
    frame_["wind"] = convert(frame_.wind_kmh, "speed")

# Daily outlook tiles.
forecast["day"] = forecast.time.dt.date
days = forecast.groupby("day").agg(high=("temp", "max"), low=("temp", "min"), precip=("precip", "sum"),
                                    snow=("snow", "sum"), wind=("wind", "max"), hours=("temp", "size"))
days = days[days.hours >= 20]  # leave out the partial first or last local day
tiles = st.columns(len(days)) if len(days) else []
for tile, (day, row) in zip(tiles, days.iterrows()):
    with tile.container(border=True):
        st.markdown(f"**{pd.Timestamp(day):%a %d}**")
        st.markdown(f"{fmt(row.high, 'temp')} / {fmt(row.low, 'temp')}")
        wet = fmt(row.precip, "precip") if row.precip >= (0.01 if unit("precip") == "in" else 0.25) else "dry"
        st.caption(f"{wet}" + (f" · {fmt(row.snow, 'snow')} snow" if row.snow > 0 else ""))

fig = make_subplots(rows=3, cols=1, shared_xaxes=True, vertical_spacing=0.07, row_heights=[0.45, 0.28, 0.27],
                    subplot_titles=(f"Temperature ({unit('temp')})", f"Precipitation per hour ({unit('precip')})",
                                    f"Wind speed ({unit('speed')})"))
hover = lambda kind: f"%{{y:.{digits(kind)}f}} {unit(kind)}"
fig.add_trace(go.Scatter(x=forecast.time, y=forecast.temp, name="Temperature", line=dict(color=SERIES_COLORS[0]),
                         hovertemplate=hover("temp")), row=1, col=1)
fig.add_trace(go.Scatter(x=forecast.time, y=forecast.apparent, name="Feels like",
                         line=dict(color=SERIES_COLORS[1], dash="dash"), hovertemplate=hover("temp")), row=1, col=1)
fig.add_trace(go.Bar(x=forecast.time, y=forecast.precip, name="Precipitation", marker_color=SERIES_COLORS[0],
                     hovertemplate=hover("precip"), showlegend=False), row=2, col=1)
fig.add_trace(go.Scatter(x=forecast.time, y=forecast.wind, name="Wind speed", line=dict(color=SERIES_COLORS[0]),
                         hovertemplate=hover("speed"), showlegend=False), row=3, col=1)
if not recent.empty:
    for row_, col_, kind in [(1, "temp", "temp"), (2, "precip", "precip"), (3, "wind", "speed")]:
        fig.add_trace(go.Scatter(x=recent.time, y=recent[col_], name="Observed (provisional)",
                                 line=dict(color=NEUTRAL, width=1.5), opacity=0.7, hovertemplate=hover(kind),
                                 showlegend=row_ == 1, legendgroup="observed"), row=row_, col=1)
    fig.add_vline(x=forecast.time.min(), line_width=1, line_dash="dot", line_color=NEUTRAL)
style(fig, height=640)
fig.update_annotations(font_size=13, x=0, xanchor="left")
fig.update_yaxes(rangemode="tozero", row=2, col=1)
fig.update_yaxes(rangemode="tozero", row=3, col=1)
show(fig)

st.subheader("All cities, next seven days", divider="gray")
everyone = query_or_stop(
    """
    SELECT l.name AS city, l.latitude,
           max(f.temperature_c)::float8    AS high_c,
           min(f.temperature_c)::float8    AS low_c,
           sum(f.precipitation_mm)::float8 AS precip_mm,
           sum(f.snowfall_cm)::float8      AS snow_cm,
           max(f.wind_speed_kmh)::float8   AS wind_kmh
    FROM staging.weather_forecast_hourly f
    JOIN core.locations l USING (location_id)
    GROUP BY l.name, l.latitude
    ORDER BY l.latitude DESC
    """
)
table = pd.DataFrame({
    "City": everyone.city,
    f"High ({unit('temp')})": convert(everyone.high_c, "temp").round(digits("temp")),
    f"Low ({unit('temp')})": convert(everyone.low_c, "temp").round(digits("temp")),
    f"Precipitation ({unit('precip')})": convert(everyone.precip_mm, "precip").round(digits("precip")),
    f"Snowfall ({unit('snow')})": convert(everyone.snow_cm, "snow").round(digits("snow")),
    f"Strongest hourly wind ({unit('speed')})": convert(everyone.wind_kmh, "speed").round(digits("speed")),
})
st.dataframe(table, hide_index=True)
st.caption("Listed north to south. Totals cover every forecast hour.")

footer()
