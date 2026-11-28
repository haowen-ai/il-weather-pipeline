# Technical Design — Illinois Weather Pipeline

**Status:** design, written before implementation. It describes how we plan to
build the system; version numbers and resource figures marked "to be measured"
are filled in after the first verified run.

Goals, scope, and acceptance criteria are in the
[Project Blueprint](PROJECT_BLUEPRINT.md).

## 1. Architecture

![Architecture](img/architecture.svg)

Everything inside the box starts from one Docker Compose file. Airflow decides
when things run; the work itself is done by a Python package,
`weather_pipeline`, which Airflow tasks call. We split it this way so each step
can also be run from the command line and tested without starting Airflow.

Python is used to fetch API responses and store them unchanged. From that point
on, the data is shaped by SQL files kept in the repository: raw JSON becomes
typed hourly rows, and hourly rows become daily summaries.

A run can be repeated for the same dates without duplicating or losing
city-hours: the raw and `ops` tables grow, because they are a history, while
the staging and mart tables keep one row per key. This matters because the daily run deliberately re-reads recent days (section 5),
and because a failed run needs to be safe to retry.

Cities, variables, date ranges, and check thresholds are read from YAML files
in `config/`. The `.env` file holds only what differs between machines:
credentials, ports, and whether to call the API or replay sample data.

## 2. Technology

| Component | Choice | Why |
|---|---|---|
| Orchestration | Apache Airflow 2.10, LocalExecutor | Scheduling, retries, and task history are built in. LocalExecutor needs no Celery or Redis. We stay on 2.10 because Airflow 3 changes the web server and several interfaces |
| Database | PostgreSQL 16 | JSONB keeps the raw API payload next to the relational tables, and `ON CONFLICT` gives us upserts |
| Transformation | SQL files run by a small Python runner | The SQL is readable on its own and needs no extra tool |
| Dashboard | Streamlit with Plotly | Runs as one more Compose service |
| EDA | Jupyter, pandas, matplotlib | |
| Tests | pytest | |
| Language | Python 3.11 | |

Images are referenced by full version tag and Python packages by exact version.
The specific patch versions are recorded once the stack has been built and
tested together.

## 3. Repository layout

```
il-weather-pipeline/
├── README.md
├── Makefile                    # shortcuts for the commands in the README
├── docker-compose.yml
├── .env.example
├── config/
│   ├── locations.yaml          # the ten cities
│   └── pipeline.yaml           # variables, dates, pacing, check thresholds
├── dags/
│   └── illinois_weather.py
├── docker/
│   ├── airflow/Dockerfile
│   └── dashboard/Dockerfile
├── sql/
│   ├── ddl/                    # schemas, tables, views, roles
│   ├── staging/                # raw -> staging
│   └── marts/                  # staging -> marts
├── src/weather_pipeline/
│   ├── config.py
│   ├── db.py
│   ├── ingestion/              # HTTP client, three endpoints, sample source
│   ├── load/
│   ├── transform/
│   ├── quality/
│   ├── metrics/
│   └── cli.py
├── dashboard/app.py
├── notebooks/eda.ipynb
├── data/sample/                # saved API responses and their manifest
├── tests/
├── slides/
└── docs/
```

## 4. Configuration

A city is one entry in `config/locations.yaml`:

```yaml
locations:
  - name: Springfield
    admin1: Illinois
    country_code: US
```

`config/pipeline.yaml` holds the rest:

| Key | Meaning | Initial value |
|---|---|---|
| `variables` | Hourly variables to request | the eight listed in the blueprint |
| `archive.model` | Weather model for history | `ecmwf_ifs` |
| `archive.settle_hours` | Age at which an archive hour is treated as final | 48 |
| `backfill.start_date` | First day of history | `2021-01-01` |
| `daily.archive_refresh_days` | How far back each daily run re-reads | 14 |
| `daily.forecast_days` | Forecast horizon | 7 |
| `http.timeout_s`, `http.max_retries`, `http.backoff_s` | HTTP client | 30, 5, 2 |
| `http.min_interval_s` | Minimum gap between requests | 2 |
| `quality.freshness_max_lag_hours` | Freshness: how far the newest hour may trail "now" | 6 |
| `quality.null_rate_max` | Null rate: largest share of nulls allowed in any one measure | 0.01 |
| `quality.temperature_c`, `quality.humidity_pct`, `quality.wind_direction_deg` | Range checks, as `[low, high]` | `[-50, 55]`, `[0, 100]`, `[0, 360]` |

`.env` is copied from `.env.example` and contains the PostgreSQL credentials,
host ports, and `WEATHER_SOURCE` (`api` or `sample`).

## 5. API ingestion

### Endpoints

| Purpose | URL | Parameters we send |
|---|---|---|
| Geocoding | `https://geocoding-api.open-meteo.com/v1/search` | `name`, `count`, `language=en`, `format=json` |
| History | `https://archive-api.open-meteo.com/v1/archive` | `latitude`, `longitude`, `start_date`, `end_date`, `hourly`, `models`, `timezone=GMT` |
| Forecast | `https://api.open-meteo.com/v1/forecast` | `latitude`, `longitude`, `hourly`, `forecast_days`, `timezone=GMT` |

Timestamps are requested and stored in UTC. Units stay as the API returns them;
the dashboard converts for display.

### Geocoding

City names are ambiguous. A search for "Springfield" returns Springfield,
Missouri first, then Illinois, Massachusetts, Ohio, and Tennessee. The
geocoding step therefore takes the first result whose `admin1` and
`country_code` match the config entry, and fails if none does. Once a city is
stored it is never geocoded again, so its coordinates cannot drift between
runs.

### History: which model, and when an hour is final

We request `ecmwf_ifs` explicitly instead of the API's default "best match", so
that every row in the table comes from the same model. In a test request it
returned complete data for 1 January 2021 and separate grid cells for Chicago
and Evanston. Each response reports the grid cell it actually used, and we
store those coordinates with the city.

The same test showed that a request ending today returns values through 23:00
UTC today, including hours that have not happened yet. The archive's newest
hours are therefore model output that will be revised. Our rule:

- An hour later than the moment the response was fetched is discarded.
- An hour within `archive.settle_hours` of the fetch time is stored as
  **provisional**.
- Anything older is stored as **final**.

Each daily run re-reads the last 14 days, so a provisional hour is overwritten
and marked final by the first run that fetches it after it is 48 hours old. Daily summaries count their
provisional hours, and the analysis uses only days with none.

Future hours come from the forecast endpoint and go to a separate table, so
forecasts and history are never mixed.

### Request pacing

The backfill is split by city and calendar year, about 60 requests. Open-Meteo
weights a request by its length and number of variables, which puts the
backfill at roughly 1,500–1,600 weighted calls. That is inside the free tier's
10,000 per day and 5,000 per hour, but could exceed 600 per minute if sent
together. The HTTP client enforces a minimum interval between requests, at most
two cities are fetched at a time, and a 429 or 5xx response is retried with
exponential backoff. We record the real request count per run in the metrics.

### Sample mode

With `WEATHER_SOURCE=sample`, the ingestion layer reads saved responses from
`data/sample/` instead of calling the network, and everything downstream runs
unchanged.

The sample set covers all ten cities for a fixed window and includes a
manifest: which responses exist, when each was originally fetched, and an
`as_of` timestamp. In sample mode the pipeline treats `as_of` as "now" and
requests only the dates the manifest covers. Without
this, a replay years later would see every sample hour as ancient, the
freshness check would fail, and the dashboard would open on an empty date
range. Sample runs write to their own database (`weather_sample`), so they
cannot overwrite live data.

## 6. Data model

The pipeline's tables live in five schemas in one database. Airflow keeps its
own metadata in a second database on the same PostgreSQL server.

### `core.locations`

One row per city: `location_id`, `name`, `admin1`, `country_code` (unique
together), the geocoded `latitude` and `longitude`, the model grid cell's
`grid_latitude` and `grid_longitude`, `elevation_m`, `timezone`, and
`geocoded_at`.

### `raw.api_responses`

One row per API response, stored exactly as received. This table is
append-only: fetching the same window again adds a row and never edits an old
one.

| Column | Type | Note |
|---|---|---|
| `response_id` | bigserial, primary key | |
| `source` | text | `geocoding`, `archive`, or `forecast` |
| `request_key` | text | e.g. `archive:Chicago,Illinois,US:2023-01-01:2023-12-31`; forecasts use the same form, `forecast:<city>:<start>:<end>` |
| `location_id` | int | null for geocoding |
| `request_url` | text | |
| `payload` | jsonb | |
| `fetched_at` | timestamptz | used by the provisional/final rule |
| `run_id` | text | the pipeline run that fetched it |

The daily run adds about 20 rows a day, so keeping every response costs little
and leaves a full record of what the API said and when.

### `staging.weather_hourly`

One row per city and hour.

| Column | Type |
|---|---|
| `location_id` | int |
| `observed_at` | timestamptz, UTC |
| `temperature_c`, `apparent_temperature_c` | numeric |
| `relative_humidity_pct` | numeric |
| `precipitation_mm`, `rain_mm`, `snowfall_cm` | numeric |
| `wind_speed_kmh`, `wind_direction_deg` | numeric |
| `is_provisional` | boolean |
| `source_fetched_at` | timestamptz |
| `source_response_id` | bigint, the raw response the row came from |
| `loaded_at` | timestamptz |

Primary key: (`location_id`, `observed_at`).

The same city-hour reaches us many times: the 14-day refresh overlaps
yesterday's refresh, and both overlap the backfill. A single
`INSERT ... ON CONFLICT` statement fails if its input contains the same key
twice, so the load runs in two steps:

1. Unnest the hourly arrays from this run's archive responses and keep one
   candidate per city-hour: the one with the greatest
   (`fetched_at`, `response_id`).
2. Upsert the candidates. An existing row is overwritten only if the
   candidate's (`source_fetched_at`, `source_response_id`) is greater than or
   equal to the stored pair.

Both steps order responses by the same pair, so the outcome does not depend on
the order in which responses are processed, and re-processing an old response
can never undo a newer value.

### `staging.weather_forecast_hourly`

Forecast hours for the next seven days, keyed by (`location_id`, `valid_at`)
with the same measure columns plus `issued_at`. Each run replaces its
contents once forecasts for all ten cities have been fetched; if any city's
forecast is missing, the table is left as it was.

### Marts

`mart.weather_daily` is a table with one row per city and **local** calendar
date: minimum, maximum, and mean temperature; mean apparent temperature; mean
humidity; total precipitation, rain, and snowfall; mean and maximum wind speed;
and three bookkeeping columns — `hours_expected`, `hours_present`, and
`provisional_hours`.

A resident's day runs midnight to midnight in Chicago time, not UTC, so each
hour is assigned to a date with `observed_at AT TIME ZONE timezone`. Two
consequences shape the SQL:

- 00:00 UTC on 1 January 2021 is still 31 December in Illinois, so the first
  and last local dates in any window are incomplete.
- A local day has 23 hours when clocks go forward and 25 when they go back, so
  `hours_expected` is computed per date rather than assumed to be 24.

When new hours arrive, the transform works out which local dates they touch and
recomputes each of those dates from all of its staging rows, not just the new
ones. A day counts as complete when `hours_present = hours_expected` and
`provisional_hours = 0`.

The remaining marts are views over `mart.weather_daily`, restricted to complete
days:

| View | Grain | Content |
|---|---|---|
| `mart.monthly_baseline` | city, calendar month | Mean and standard deviation of daily values, 2021 to present |
| `mart.weather_daily_anomaly` | city, date | Daily mean temperature minus the city's baseline for that month, and the z-score |
| `mart.city_comparison_monthly` | city, year, month | Monthly means and totals |

Making these views means a newly loaded day changes the baseline and every
anomaly that depends on it at once, with nothing to keep in sync. We call it a
baseline, not a climate normal, because six years is too short for one.

### `ops` schema

| Table | One row per | Columns |
|---|---|---|
| `ops.pipeline_runs` | DAG run | `dag_id`, `run_id`, `run_type`, `window_start`, `window_end`, `logical_date`, `source_mode`, `started_at`, `ended_at`, `duration_s`, `status` |
| `ops.task_metrics` | task instance: (`dag_id`, `run_id`, `task_id`, `map_index`) | `try_number`, `state`, `started_at`, `ended_at`, `duration_s`, `rows_in`, `rows_out`, `api_calls`, `error` |
| `ops.dq_results` | check per run | `run_id`, `check_name`, `severity`, `passed`, `observed_value`, `threshold`, `details`, `checked_at` |

## 7. Orchestration

![DAG task order](img/dag.svg)

One DAG, `illinois_weather`, does both the daily load and the historical
backfill. The only difference between the two is the date window, so they share
every task.

| How the run starts | `run_type` | Archive window |
|---|---|---|
| On schedule, once a day | `scheduled` | The last 14 days (`daily.archive_refresh_days`) |
| Triggered by hand with `start_date`, and optionally `end_date` | `backfill` | The dates given; `end_date` defaults to today |

The first load of history is a backfill run with `start_date` set to
`2021-01-01`. Every run, of either type, also fetches the seven-day forecast.

`run_type` is our own label, stored in `ops.pipeline_runs`; Airflow itself only
distinguishes scheduled from manual runs. The first task reads the trigger
parameters, works out the window once from the time the run actually starts,
and saves both, so every later task uses the same dates. A manual trigger
without `start_date` is treated like a scheduled run. If the pipeline is off
for more than 14 days, the gap is filled with a backfill run.

We considered a separate backfill DAG and decided against it. Two DAGs could
run at the same moment and rewrite the same rows, which would need a database
lock to prevent. With one DAG, `max_active_runs = 1` is enough: a backfill
triggered while the daily run is in progress waits its turn. The command-line
entry points used during development are not covered by that limit and should
not be run while a DAG run is writing. We also do not use
Airflow's catch-up to load history, because replaying one run per day would
mean more than two thousand runs and far more API calls than fetching a year
per request.

`extract_archive` is a mapped task, one instance per city, limited to two at a
time; in a backfill each instance fetches its city one calendar year per
request. `transform` loads staging and rebuilds the affected daily rows in a
single transaction.

**How the run is measured.** Airflow already records the state, start, end, and
attempt number of every task instance. Each task additionally returns its own
counts: rows read, rows written, API calls made. The last task, `finish_run`,
reads both and writes one row per task instance to `ops.task_metrics`. Reading
states from Airflow, rather than timing tasks ourselves, means tasks that never
started because something upstream failed are still recorded. For a retried
task we keep the final attempt and its `try_number`.

`finish_run` cannot record its own end time while it is still running. A
DAG-level completion callback, registered for both success and failure, adds
the row for `finish_run` and writes the run's final status, end time, and
duration to `ops.pipeline_runs`.

Each run's `run_type` and date window are stored with it. A backfill fetches
years of data and a scheduled run fetches two weeks, so the pipeline health
page reports the two separately instead of averaging them together.

**Failures stay visible.** `finish_run` must run even when an earlier task
fails, so it uses the `all_done` trigger rule. That rule only looks at direct
upstream tasks, so `finish_run` is made directly downstream of every other
task, including each mapped extraction; otherwise it could start while some
cities were still being fetched. Airflow decides a run's overall state from its
final tasks, which would make a broken run look successful, so after committing
the metrics `finish_run` raises an error if any other task failed.

Other settings: two retries per task and `catchup = False`. A blocking quality
check fails the run; a warning is recorded and the run continues.

## 8. Transformation SQL

Schema files in `sql/ddl/` are numbered and applied in order at start-up. The
runner records which files it has applied, so restarting the stack against an
existing database does nothing.

The transform does the cleaning this data needs: API arrays become typed
columns, future hours are discarded, hours with every measure null are dropped,
and each city-hour is reduced to one row. Values that look wrong are not
corrected or removed. They stay in the table and are reported by the quality
checks, because silently altering a value would hide a problem with the source.

Order within the `transform` transaction: upsert staging (section 6), replace
the forecast table, find the affected local dates, delete and re-insert those
dates in `mart.weather_daily`.

## 9. Data quality checks

| Check | Rule | On failure |
|---|---|---|
| Completeness | 24 rows per city for every completed UTC day in the run's window | Fail the run |
| Uniqueness | No repeated (`location_id`, `observed_at`) | Fail the run |
| All cities present | Every configured city has rows in the window | Fail the run |
| Freshness (scheduled runs) | Newest hour is within the configured lag of "now" (`as_of` in sample mode) | Fail the run |
| Coverage (backfill runs) | Every city has rows through the end date the run requested | Fail the run |
| Reconciliation | `hours_present` summed over `mart.weather_daily` equals the staging row count for the same dates | Fail the run |
| Null rate | Share of nulls per measure is under its threshold | Warn |
| Temperature range | −50 to 55 °C | Warn |
| Humidity range | 0 to 100 % | Warn |
| Wind direction range | 0 to 360° | Warn |
| Non-negative | Precipitation, rain, snowfall, wind speed ≥ 0 | Warn |

The completeness check counts UTC days because those always have 24 hours;
local days, with their 23- and 25-hour exceptions, are handled by
`hours_expected` in the mart. Every result is written to `ops.dq_results`
whether it passes or not.

The window is the run's UTC dates, the same ones the archive was requested
for. A UTC day counts as completed once its last hour is at or before the
run's `as_of`, so today's partial day is not held to 24 rows. Freshness runs
only for scheduled runs and coverage only for backfill runs; a check that does
not apply writes no row. Results are committed before a blocking failure
raises, so a failed run still shows what failed, and a retried run replaces
its earlier results.

## 10. Dashboard

| Page | What it shows |
|---|---|
| Explore | One or more cities, one variable, a date range, hourly or daily view |
| Compare | Monthly figures side by side, with north–south and lakefront–inland groupings |
| Forecast | The next seven days for one city |
| Pipeline health | Recent runs, time per task, rows loaded per run, quality check results |

The dashboard connects with a read-only database role. It reads the daily table
and views in `mart`, hourly rows from `staging.weather_hourly`, forecasts from
`staging.weather_forecast_hourly`, and the `ops` tables. Provisional hours are
drawn in a lighter style so recent, unsettled values are not mistaken for final
ones.

## 11. Running the project

```
git clone <repository-url>
cd il-weather-pipeline
cp .env.example .env
docker compose up -d
docker compose exec airflow-scheduler airflow dags trigger illinois_weather \
  --conf '{"start_date": "2021-01-01"}'
```

`docker compose up` starts PostgreSQL, applies the schema, initialises
Airflow's metadata database, creates the Airflow login, and starts the
scheduler, the web UI (port 8080), and the dashboard (port 8501). Services wait
on health checks, so no step has to be timed by hand. To run without network
access, set `WEATHER_SOURCE=sample` in `.env` before starting.

The Makefile wraps the same commands (`make up`, `make backfill`,
`make sample`, `make test`, `make down`) for convenience; nothing requires it.

Airflow's Docker guide recommends at least 4 GB of memory for Docker. The
memory and time our stack needs are to be measured during the clean-clone test
and stated in the README.

## 12. Testing

| Level | What it covers |
|---|---|
| Unit | Config validation, URL building, response parsing, the geocoding match rule, date chunking, the provisional/final rule |
| SQL | Against a temporary PostgreSQL container with a small fixture: one winner per city-hour, an older response not overwriting a newer one, repeat loads, daily aggregation across both daylight-saving changes |
| DAG | The DAG imports and has the expected task order; a run with no parameters uses the 14-day window and one with `start_date` uses the given dates; `finish_run` fails when an upstream task fails |
| End to end | A sample-mode run on a fresh clone, followed by assertions on row counts and check results |

## 13. Build order

1. Repository skeleton; Compose with PostgreSQL only; schema applied.
2. Ingestion from the command line: geocode one city and store one month of raw
   responses.
3. Staging and daily-mart SQL for that city, validated against the expected
   hour counts.
4. Sample data and its manifest; sample mode end to end; first unit and SQL
   tests.
5. Full backfill for ten cities from the command line, run twice to confirm
   the second run adds no city-hours.
6. Quality checks and the `ops` tables.
7. Airflow added to Compose; the DAG with both run types; `finish_run` and the
   failure test.
8. Dashboard, all four pages.
9. README, then a clean-clone run on a second machine with time and memory
   measured.
10. EDA notebook and slides.
11. Optional extension: forecast accuracy.

## 14. Repository conventions

`.env` is git-ignored and `.env.example` holds placeholder values, so no
credentials are committed. `.gitignore` also covers editor and OS files,
virtual environments, and database volumes. Schema changes are made by adding a
new numbered file in `sql/ddl/`, never by editing one that has already been
applied.
