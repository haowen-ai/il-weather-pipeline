# Project Blueprint — Illinois Weather Pipeline

Topics in Data Engineering · Northwestern University · Fall 2026 · Final Project

**Status:** design, written before implementation. Sections that depend on
measured results (run times, memory use, findings) are filled in once the
pipeline has been run.

This document covers what we are building and why. The companion
[Technical Design](TECHNICAL_DESIGN.md) covers how.

## 1. Goal

We live in Illinois and talk about its weather constantly, usually without
data: that Chicago is the windiest place around, that the lake keeps Evanston
cooler in July, that "downstate" is a different climate. This project builds
the pipeline that lets us check those claims.

Each day, an Airflow DAG pulls hourly weather for ten Illinois cities from the
Open-Meteo API, stores it in PostgreSQL, builds daily summaries in SQL, checks
the data, and records how the run itself went. A Streamlit dashboard and an EDA
notebook read from the database.

## 2. Assignment requirements

| Requirement | Where it is met |
|---|---|
| Read data from an API | Three Open-Meteo endpoints: geocoding, historical archive, forecast |
| Store API data in a database | PostgreSQL, in raw, staging, and mart layers |
| A DAG that measures the pipeline from start to finish | One Airflow DAG handles both the daily load and the historical backfill. Each run stores its duration, per-task timings, row counts, and check results in an `ops` schema, which the dashboard displays |
| A repository new users can run easily | Docker Compose provides the whole runtime. Setup is three commands, and we verify them on a machine that has never seen the project |
| Key insights from EDA | A notebook that works through the six questions in section 6 |
| Runs now and in 5 years | Pinned versions, no API key, and a sample mode that replays saved API responses without network access. Section 9 states what this does and does not cover |

## 3. Scope

The pipeline covers ten cities, hourly data from 1 January 2021 to today
(about 516,000 city-hours at the time of writing), and a seven-day forecast.
It includes:

- a one-time backfill and a daily incremental run;
- SQL transformations from raw API responses to typed hourly rows to daily and
  monthly summaries;
- data quality checks whose results are stored, not just logged;
- run and task metrics for every execution;
- a four-page dashboard (explore, compare cities, forecast, pipeline health);
- an EDA notebook and the presentation;
- automated tests.

Cities are configuration rather than user input. A scheduled pipeline has no
one to type a city name, so the list lives in a YAML file and the dashboard
offers the choice among loaded cities. Adding a city means adding one entry and
re-running the backfill.

The dashboard is built in Streamlit so that it starts from the same Docker
Compose file as the database and Airflow.

Cloud deployment, user accounts, alerting, and our own forecasting models are
outside this project.

**Optional extension.** Keep each day's forecast instead of overwriting it,
then compare what was forecast for a given hour with the archive value for that
hour once it exists. This needs several weeks of accumulated runs to say
anything, so it does not gate the rest.

## 4. Data

### Why Open-Meteo

It serves hourly data for any coordinate through one consistent interface, goes
back decades, needs no API key, and is free for non-commercial use under
CC BY 4.0. One schema across ten locations and nearly six years lets us spend
our effort on incremental loading and SQL rather than on reconciling formats.
The README and the dashboard credit Open-Meteo.

### What the data is — and is not

Open-Meteo's historical archive is **weather-model output, not weather-station
measurements**. Each value is the model's estimate for the grid cell that
contains the requested coordinate. We request the ECMWF IFS model, which has a
grid of about 9 km and covers our whole date range. Our findings therefore
describe modeled conditions near each city, and we say so wherever we present
them.

### Cities

| City | Region | Why it is included |
|---|---|---|
| Chicago | Northeast, lakefront | Largest city |
| Evanston | Northeast, lakefront | Northwestern's campus |
| Rockford | North, inland | Same latitude band as Chicago, no lake |
| Moline | Northwest | Mississippi River |
| Peoria | Central | Illinois River valley |
| Bloomington | Central | |
| Champaign | East-central | |
| Springfield | Central | State capital |
| Quincy | West | Western edge of the state |
| Carbondale | South | About 500 km south of Chicago |

The list spans the state from north to south and pairs lakefront cities with an
inland one. We checked that the two closest cities, Chicago and Evanston, fall
in different model grid cells (41.863°N, 87.649°W and 42.074°N, 87.770°W), so
they are not the same series under two names.

### Variables

Eight hourly variables, stored in the API's default units.

| Variable | API name | Unit |
|---|---|---|
| Temperature at 2 m | `temperature_2m` | °C |
| Apparent temperature | `apparent_temperature` | °C |
| Relative humidity at 2 m | `relative_humidity_2m` | % |
| Total precipitation | `precipitation` | mm |
| Rain | `rain` | mm |
| Snowfall | `snowfall` | cm |
| Wind speed at 10 m | `wind_speed_10m` | km/h |
| Wind direction at 10 m | `wind_direction_10m` | ° |

`rain` counts liquid precipitation only and reads zero while it snows, so we
also store total precipitation and snowfall.

One hour, as returned by the archive API for Chicago (retrieved 20 Nov 2026):

| City | Hour (UTC) | Temp | Apparent | Humidity | Precip. | Rain | Snow | Wind | Direction |
|---|---|---|---|---|---|---|---|---|---|
| Chicago | 2026-01-15 18:00 | −6.6 °C | −11.4 °C | 64 % | 0.0 mm | 0.0 mm | 0.0 cm | 9.7 km/h | 267° |

### Endpoints

| Endpoint | What we use it for |
|---|---|
| Geocoding | Turn a city name into coordinates and a timezone, once per city |
| Historical Archive | All past hours |
| Forecast | The next seven days |

## 5. Deliverables

- **GitHub repository** with the code, the Docker setup, a README with run
  instructions, and these two documents.
- **Dashboard**, started by Docker Compose.
- **EDA notebook**, committed with its output so the charts are readable on
  GitHub without running anything.
- **Presentation** covering the API, the architecture, the pipeline's own
  metrics, the findings, and a live demo.

## 6. EDA questions

1. How large is the north–south temperature difference between Rockford and
   Carbondale, and is it larger in winter than in summer?
2. Are the lakefront cities cooler on summer afternoons and milder on winter
   nights than Rockford?
3. Is Chicago the windiest of the ten cities?
4. When is the gap between actual and apparent temperature widest — humid
   summer afternoons or windy winter mornings — and in which cities?
5. Which months and which hours of the day get the most precipitation, and how
   does snowfall change from north to south?
6. Which days since 2021 were furthest from each city's usual conditions for
   that month?

Two limits apply to every answer. First, question 2 can show a difference
between lakefront and inland cities, but not prove the lake causes it; the
cities also differ in urban density and elevation. Second, "usual conditions"
in question 6 means the 2021–present average. Climatologists use 30-year
normals, and six years is too short to call one.

## 7. Workstreams

The work divides into five roles that own different directories, so they can
proceed in parallel. [Team Roles](TEAM_ROLES.md) lists each role's deliverables
and how the roles depend on each other.

| Role | Directories |
|---|---|
| Project lead and QA | `README.md`, `docs/`, `src/weather_pipeline/quality/`, `tests/` |
| Ingestion engineer | `src/weather_pipeline/ingestion/`, `config/`, `data/sample/` |
| Database and SQL engineer | `sql/`, `src/weather_pipeline/load/`, `src/weather_pipeline/transform/` |
| Platform engineer | `docker-compose.yml`, `docker/`, `dags/`, `src/weather_pipeline/metrics/` |
| Analyst and presentation lead | `notebooks/`, `dashboard/`, `slides/` |

## 8. Acceptance criteria

We consider the project finished when all of these hold:

- A fresh clone on a machine with only git and Docker runs end to end by
  following the README.
- With images already built, the same clone runs in sample mode with the
  network disconnected.
- The backfill loads every hour from 2021-01-01 for all ten cities. Running it
  a second time over the same dates leaves the hourly and daily tables with the
  same keys and row counts; only the raw-response and run-history tables grow.
  Replaying identical responses in sample mode reproduces identical values.
- The scheduled run succeeds on two consecutive days and creates no duplicate
  city-hours.
- Every blocking quality check passes, and the results are in `ops.dq_results`.
- Every run has one row in `ops.pipeline_runs` and one row per task instance in
  `ops.task_metrics`; a run with a failed task is marked failed in both Airflow
  and `ops`.
- The dashboard shows all ten cities and all eight variables, the forecast, and
  the pipeline health page.
- The notebook answers the six questions, each with a chart.
- The tests pass. They cover response parsing, the geocoding match rule, which
  version of an hour wins when it is fetched twice, repeat loads, and daily
  aggregation across a daylight-saving change.

## 9. Risks and limitations

**Airflow is the heaviest part to run.** We use the LocalExecutor with a single
PostgreSQL instance and keep all logic in a plain Python package, so every step
can be run and debugged from the command line first. Airflow's own Docker guide
recommends at least 4 GB of memory; we report what our stack uses after
measuring it.

**Rate limits.** The backfill is about 60 requests (ten cities, six calendar
years). Open-Meteo counts a long, multi-variable request as several calls, and
we estimate the backfill at roughly 1,500–1,600 weighted calls: within the free
tier's hourly and daily limits, but enough to hit the per-minute limit if sent
at once. Requests are therefore paced and retried with backoff.

**The most recent hours are not final.** The archive returns values for the
last day or two that the model later revises, and even for hours that have not
happened yet. We mark recent hours as provisional, re-read them on later runs,
and leave them out of the analysis until they settle.

**"Runs in 5 years" has limits.** Sample mode removes the dependency on
Open-Meteo's servers, and pinned versions remove the dependency on future
releases. Building the images still needs Docker Hub and PyPI to serve those
pinned versions. The README explains how to export the built images to a file
for anyone who wants an archive that needs no registry at all. Two tests back
this up: a build from a clean clone, and a sample-mode run with the network
disconnected.

**The data is modeled.** See section 4. A 9 km grid cell averages over
everything inside it, so effects at the scale of a neighbourhood or a
shoreline are smoothed out, and small differences between nearby cities should
be read with caution.
