"""Illinois Weather Pipeline dashboard: four pages (Technical Design, section 10).

Explore, Compare, Forecast, and Pipeline health. Each page is a file in
``views/``; shared database access, units, and chart style are in
``common.py``.
"""

import streamlit as st

st.set_page_config(page_title="Illinois Weather Pipeline", page_icon="🌦️", layout="wide")

pages = st.navigation(
    [
        st.Page("views/explore.py", title="Explore", icon=":material/show_chart:", default=True),
        st.Page("views/compare.py", title="Compare cities", icon=":material/compare_arrows:"),
        st.Page("views/forecast.py", title="Forecast", icon=":material/partly_cloudy_day:"),
        st.Page("views/health.py", title="Pipeline health", icon=":material/monitor_heart:"),
    ]
)

with st.sidebar:
    st.segmented_control(
        "Units",
        ["US", "Metric"],
        default="US",
        required=True,
        key="units",
        help="US: °F, mph, inches. Metric: °C, km/h, mm (snowfall in cm), as stored.",
    )

pages.run()
