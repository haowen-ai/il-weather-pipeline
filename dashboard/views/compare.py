"""Compare: monthly figures side by side, grouped north to south or lakefront against inland."""

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from common import (INLAND_REFERENCE, LAKEFRONT, LAKEFRONT_CAVEAT, SEQUENTIAL, SERIES_COLORS, convert,
                    digits, fmt, footer, locations, query_or_stop, show, style, unit)

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

# label: (column in mart.city_comparison_monthly, kind, year-round summary: "mean" or "sum")
METRICS = {
    "Mean temperature": ("temp_mean_c", "temp", "mean"),
    "Lowest temperature of the month": ("temp_min_c", "temp", "mean"),
    "Highest temperature of the month": ("temp_max_c", "temp", "mean"),
    "Mean apparent temperature": ("apparent_temp_mean_c", "temp", "mean"),
    "Mean relative humidity": ("humidity_mean_pct", "pct", "mean"),
    "Precipitation total": ("precipitation_total_mm", "precip", "sum"),
    "Snowfall total": ("snowfall_total_cm", "snow", "sum"),
    "Mean wind speed": ("wind_speed_mean_kmh", "speed", "mean"),
    "Highest hourly wind speed": ("wind_speed_max_kmh", "speed", "mean"),
    "Wet days (1 mm or more)": ("wet_days", "count", "sum"),
}

st.title("Compare cities")
st.caption("Monthly figures from complete calendar months only, so totals are never short a few days.")

cities = locations()
monthly = query_or_stop(
    """
    SELECT city, year, month, complete_days, days_in_month,
           temp_mean_c, temp_min_c, temp_max_c, apparent_temp_mean_c, humidity_mean_pct,
           precipitation_total_mm, snowfall_total_cm, wind_speed_mean_kmh, wind_speed_max_kmh,
           wet_days
    FROM mart.city_comparison_monthly
    WHERE complete_days = days_in_month
    """
)
if monthly.empty:
    st.info("No complete months loaded yet.")
    st.stop()

left, middle, right = st.columns([1.6, 1.2, 1.4])
metric = left.selectbox("Measure", list(METRICS))
years = sorted(monthly.year.unique())
period = middle.selectbox("Years", ["Average of all years", *years],
                          help="Averages use every complete month from 2021 to now.")
grouping = right.segmented_control("Grouping", ["North to south", "Lakefront vs inland"],
                                   default="North to south", required=True)

column, kind, year_round = METRICS[metric]
data = monthly if period == "Average of all years" else monthly[monthly.year == period]
data = data.assign(shown=convert(data[column], kind))
by_month = data.groupby(["city", "month"]).shown.mean().unstack("month").reindex(columns=range(1, 13))
label = f"{metric} ({unit(kind)})" if unit(kind) else metric

if grouping == "North to south":
    order = [c for c in cities.city if c in by_month.index]
    grid = by_month.loc[order]
    lat = cities.set_index("city").latitude
    st.subheader(f"{metric} by month, north (top) to south", divider="gray")
    fig = go.Figure(go.Heatmap(
        z=grid.values, x=MONTHS, y=[f"{c} ({lat[c]:.1f}°N)" for c in order],
        colorscale=[[i / (len(SEQUENTIAL) - 1), c] for i, c in enumerate(SEQUENTIAL)],
        text=grid.round(digits(kind)).values, texttemplate="%{text}", textfont=dict(size=11),
        hovertemplate="%{y}, %{x}: %{z:.2f}<extra></extra>", xgap=2, ygap=2,
        colorbar=dict(title=dict(text=unit(kind) or "days"), thickness=12),
    ))
    style(fig, height=470)
    fig.update_layout(hovermode="closest")
    fig.update_yaxes(autorange="reversed", showgrid=False)
    show(fig)

    st.subheader("Year-round", divider="gray")
    whole_year = grid.mean(axis=1) if year_round == "mean" else grid.sum(axis=1, min_count=12)
    word = "Average month" if year_round == "mean" else "Year total (all twelve months needed)"
    labels = [fmt(v, kind) for v in whole_year.values]
    if kind == "temp":
        # Temperature has no true zero, so a bar length would mislead: show dots on a fitted scale.
        fig = go.Figure(go.Scatter(
            x=whole_year.values, y=order, mode="markers+text", marker=dict(color=SERIES_COLORS[0], size=11),
            text=labels, textposition="middle right", hovertemplate="%{y}: %{x:.1f}<extra></extra>",
        ))
        spread = whole_year.max() - whole_year.min()
        fig.update_xaxes(range=[whole_year.min() - spread * 0.25 - 1, whole_year.max() + spread * 0.35 + 1])
    else:
        fig = go.Figure(go.Bar(
            x=whole_year.values, y=order, orientation="h", marker_color=SERIES_COLORS[0],
            text=labels, textposition="outside", cliponaxis=False,
            hovertemplate="%{y}: %{x:.2f}<extra></extra>",
        ))
    style(fig, height=380)
    fig.update_layout(hovermode="closest")
    fig.update_yaxes(autorange="reversed", showgrid=False)
    fig.update_xaxes(title=f"{word}, {unit(kind) or 'days'}", showgrid=True)
    show(fig)
    if whole_year.isna().any():
        st.caption("Blank bars: that year has fewer than twelve complete months for the city.")

else:
    st.warning(LAKEFRONT_CAVEAT, icon=":material/info:")
    shown_cities = [c for c in LAKEFRONT + INLAND_REFERENCE if c in by_month.index]
    st.subheader(f"{metric} by month", divider="gray")
    fig = go.Figure()
    for color, city in zip(SERIES_COLORS, shown_cities):
        inland = city in INLAND_REFERENCE
        fig.add_trace(go.Scatter(
            x=MONTHS, y=by_month.loc[city].values, name=f"{city} ({'inland' if inland else 'lakefront'})",
            mode="lines+markers", line=dict(color=color, width=2, dash="dash" if inland else "solid"),
            marker=dict(size=6), hovertemplate=f"%{{y:.{digits(kind)}f}} {unit(kind)}",
        ))
    show(style(fig, height=420, y_title=unit(kind) or "days"))

    if "Rockford" in by_month.index:
        st.subheader("Difference from Rockford, the northern inland city", divider="gray")
        diff_kind = "temp_diff" if kind == "temp" else kind
        fig = go.Figure()
        for color, city in zip(SERIES_COLORS, [c for c in shown_cities if c != "Rockford"]):
            diff = by_month.loc[city] - by_month.loc["Rockford"]
            fig.add_trace(go.Bar(x=MONTHS, y=diff.values, name=city, marker_color=color,
                                 hovertemplate=f"%{{y:+.{digits(kind)}f}} {unit(diff_kind)}"))
        fig.add_hline(y=0, line_width=1, line_color="#8c8c8c")
        style(fig, height=380, y_title=f"Minus Rockford ({unit(diff_kind) or 'days'})")
        fig.update_layout(barmode="group", bargap=0.25, bargroupgap=0.08)
        show(fig)
        st.caption("Moline is a second inland reference: further south than Chicago and Evanston, "
                   "so latitude alone would make it warmer than Rockford too.")

with st.expander("Data table"):
    table = by_month.copy()
    table.columns = MONTHS
    table = table.loc[[c for c in cities.city if c in table.index]].round(digits(kind))
    st.dataframe(table)
    counts = data.groupby("city").size().reindex(table.index)
    st.caption(f"Complete months used per city: {', '.join(f'{c} {n}' for c, n in counts.items())}.")

footer()
