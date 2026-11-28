"""Pipeline health: recent runs, time per task, rows loaded per run, quality check results.

Backfill runs fetch years of data and scheduled runs fetch two weeks, so the two
are reported separately rather than averaged together (Technical Design, section 7).
"""

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from common import SERIES_COLORS, footer, query_or_stop, show, style

STATUS = {"success": "✅ success", "failed": "❌ failed", "running": "⏳ running"}
TASK_STATE = {"success": "#257de0", "failed": "#dc3c3d", "upstream_failed": "#f18a59", "skipped": "#8c8c8c"}

st.title("Pipeline health")
st.caption("Every run of the `illinois_weather` DAG, as recorded in the `ops` schema.")

runs = query_or_stop(
    """
    SELECT run_id, run_type, status, source_mode, window_start, window_end,
           started_at, ended_at, duration_s::float8 AS duration_s
    FROM ops.pipeline_runs
    ORDER BY started_at DESC
    """
)
if runs.empty:
    st.info("No runs recorded yet. Trigger the `illinois_weather` DAG to create one.")
    st.stop()

tasks = query_or_stop(
    """
    SELECT run_id, task_id, map_index, try_number, state, started_at, ended_at,
           duration_s::float8 AS duration_s, rows_in, rows_out, api_calls, error
    FROM ops.task_metrics
    """
)
checks = query_or_stop(
    """
    SELECT run_id, check_name, severity, passed, observed_value::float8 AS observed_value,
           threshold::float8 AS threshold, details, checked_at
    FROM ops.dq_results
    """
)
for col in ("started_at", "ended_at"):
    runs[col] = pd.to_datetime(runs[col], utc=True).dt.tz_convert("America/Chicago")
    tasks[col] = pd.to_datetime(tasks[col], utc=True).dt.tz_convert("America/Chicago")

# ---------------------------------------------------------------- headline tiles
latest = runs.iloc[0]
tiles = st.columns(4)
tiles[0].metric("Latest run", STATUS.get(latest.status, latest.status),
                help=f"{latest.run_type} run started {latest.started_at:%d %b %Y %I:%M %p}")
for tile, run_type in zip(tiles[1:3], ["scheduled", "backfill"]):
    of_type = runs[(runs.run_type == run_type) & runs.duration_s.notna()]
    if of_type.empty:
        tile.metric(f"Last {run_type} run", "none yet")
    else:
        last = of_type.iloc[0]
        tile.metric(f"Last {run_type} run", f"{last.duration_s:,.0f} s",
                    help=f"{last.window_start} to {last.window_end}, {STATUS.get(last.status, last.status)}")
failed = (runs.status == "failed").sum()
tiles[3].metric("Runs recorded", f"{len(runs)}", f"{failed} failed" if failed else "none failed",
                delta_color="inverse" if failed else "off")

# ---------------------------------------------------------------- recent runs
st.subheader("Recent runs", divider="gray")
api_calls = tasks.groupby("run_id").api_calls.sum(min_count=1)
hours_in = tasks[tasks.task_id == "extract_archive"].groupby("run_id").rows_in.sum(min_count=1)
rows_written = tasks[tasks.task_id == "transform"].set_index("run_id").rows_out
table = runs.assign(
    Status=runs.status.map(STATUS).fillna(runs.status),
    Window=runs.window_start.astype(str) + " to " + runs.window_end.astype(str),
    Started=runs.started_at.dt.strftime("%d %b %Y %I:%M %p"),
    api_calls=runs.run_id.map(api_calls),
    hours_received=runs.run_id.map(hours_in),
    rows_written=runs.run_id.map(rows_written),
)[["Started", "run_type", "Status", "Window", "duration_s", "api_calls", "hours_received", "rows_written",
   "source_mode", "run_id"]]
st.dataframe(
    table.head(30), hide_index=True,
    column_config={
        "run_type": "Type",
        "duration_s": st.column_config.NumberColumn("Duration (s)", format="%.1f"),
        "api_calls": st.column_config.NumberColumn("API calls", help="HTTP attempts, including retries"),
        "hours_received": st.column_config.NumberColumn("Hours received", format="localized",
                                                        help="City-hours in this run's archive responses"),
        "rows_written": st.column_config.NumberColumn("Rows written", format="localized",
                                                      help="Staging rows written plus daily rows rebuilt"),
        "source_mode": "Source",
        "run_id": "Run ID",
    },
)

# ---------------------------------------------------------------- duration and rows by type
st.subheader("Duration and rows loaded, by run type", divider="gray")
st.caption("A backfill fetches years and a scheduled run two weeks, so each type gets its own chart.")
by_type = st.columns(2)
for column, run_type in zip(by_type, ["scheduled", "backfill"]):
    of_type = runs[runs.run_type == run_type].sort_values("started_at")
    with column:
        st.markdown(f"**{run_type.capitalize()} runs**")
        if of_type.empty:
            st.info(f"No {run_type} runs yet.")
            continue
        fig = go.Figure(go.Bar(
            x=of_type.started_at.dt.strftime("%d %b %H:%M"), y=of_type.duration_s,
            marker_color=[TASK_STATE["failed"] if s == "failed" else SERIES_COLORS[0] for s in of_type.status],
            customdata=of_type.run_id.map(rows_written).fillna(0),
            hovertemplate="%{y:.1f} s<br>%{customdata:,.0f} rows written<extra></extra>",
        ))
        style(fig, height=260, y_title="Duration (s)")
        fig.update_layout(hovermode="closest")
        fig.update_traces(width=min(0.6, 0.12 * len(of_type)))
        fig.update_xaxes(type="category")
        show(fig)
        fig = go.Figure(go.Bar(
            x=of_type.started_at.dt.strftime("%d %b %H:%M"), y=of_type.run_id.map(rows_written),
            marker_color=SERIES_COLORS[0], hovertemplate="%{y:,.0f} rows<extra></extra>",
        ))
        style(fig, height=220, y_title="Rows written")
        fig.update_layout(hovermode="closest")
        fig.update_traces(width=min(0.6, 0.12 * len(of_type)))
        fig.update_xaxes(type="category")
        show(fig)

# ---------------------------------------------------------------- one run in detail
st.subheader("One run in detail", divider="gray")
run_by_label = {f"{r.started_at:%d %b %Y %I:%M %p} · {r.run_type} · {r.status}": r.run_id
                for r in runs.itertuples()}
run_id = run_by_label[st.selectbox("Run", list(run_by_label))]
run_tasks = tasks[tasks.run_id == run_id].copy()

if run_tasks.empty:
    st.info("No task metrics recorded for this run.")
else:
    run_tasks["task"] = run_tasks.task_id + run_tasks.map_index.map(lambda i: f" [{i}]" if i >= 0 else "")
    run_tasks = run_tasks.sort_values(["started_at", "task"])
    timed = run_tasks.dropna(subset=["started_at", "ended_at"])
    if not timed.empty:
        st.markdown("**Time per task**")
        fig = px.timeline(timed, x_start="started_at", x_end="ended_at", y="task", color="state",
                          color_discrete_map=TASK_STATE,
                          hover_data={"duration_s": ":.1f", "try_number": True, "state": True, "task": False})
        style(fig, height=max(260, 26 * len(timed) + 80))
        fig.update_layout(hovermode="closest")
        fig.update_yaxes(autorange="reversed", title=None, showgrid=False)
        fig.update_xaxes(title=None)
        show(fig)
        st.caption("Mapped tasks show their map index in brackets, one per city. "
                   "At most two archive extractions run at a time.")
    st.dataframe(
        run_tasks[["task", "state", "try_number", "duration_s", "rows_in", "rows_out", "api_calls", "error"]],
        hide_index=True,
        column_config={"duration_s": st.column_config.NumberColumn("duration (s)", format="%.2f"),
                       "rows_in": st.column_config.NumberColumn(format="localized"),
                       "rows_out": st.column_config.NumberColumn(format="localized")},
    )

st.markdown("**Quality checks**")
run_checks = checks[checks.run_id == run_id]
if run_checks.empty:
    st.info("No quality check results recorded for this run. The checks step is still being built; "
            "results will appear here once it writes to `ops.dq_results`.")
else:
    failed_blocking = run_checks[(~run_checks.passed) & (run_checks.severity == "blocking")]
    failed_warning = run_checks[(~run_checks.passed) & (run_checks.severity == "warning")]
    if len(failed_blocking):
        st.error(f"{len(failed_blocking)} blocking check(s) failed.", icon=":material/error:")
    elif len(failed_warning):
        st.warning(f"All blocking checks passed; {len(failed_warning)} warning(s).", icon=":material/warning:")
    else:
        st.success(f"All {len(run_checks)} checks passed.", icon=":material/check_circle:")
    st.dataframe(
        run_checks.assign(result=run_checks.passed.map({True: "✅ passed", False: "❌ failed"}))
        [["check_name", "severity", "result", "observed_value", "threshold", "details"]],
        hide_index=True,
    )

footer()
