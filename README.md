# Illinois Weather Pipeline

Final project for Topics in Data Engineering, Northwestern University,
Fall 2026.

A daily Airflow pipeline that pulls hourly weather for ten Illinois cities from
the [Open-Meteo](https://open-meteo.com/) API, stores it in PostgreSQL, builds
daily summaries in SQL, checks the data, and records how each run went. A
Streamlit dashboard and an EDA notebook read from the database.

**Status:** the pipeline loads real data end to end. A run geocodes the ten
cities, fetches their history and the seven-day forecast from Open-Meteo,
loads hourly rows into staging, rebuilds the daily marts, and runs the data
quality checks. Every run and every check result is recorded in the `ops`
schema. The dashboard, the EDA notebook and the slides are done.

## Running it

You need git and Docker (with Docker Compose). Nothing else is installed on
your machine.

```
git clone https://github.com/haowen-ai/il-weather-pipeline.git
cd il-weather-pipeline
cp .env.example .env
docker compose up -d --build
```

The first start builds three images and takes a few minutes. After that:

| What | Where |
|---|---|
| Airflow | http://localhost:8080, login `admin` / `admin` |
| Dashboard | http://localhost:8501 |
| EDA notebook | http://localhost:8888/lab/tree/notebooks/eda.ipynb |
| PostgreSQL | `localhost:5432`, database `weather`; roles and passwords are in `.env` |

The notebook needs the history loaded (below) before its cells will run; it
expects at least a full year. It is also committed with its output, so it can
be read on GitHub without running anything.

The DAG starts unpaused and runs once a day over the last 14 days. To load
history, trigger it with a start date:

```
docker compose exec airflow-scheduler airflow dags trigger illinois_weather \
  --conf '{"start_date": "2021-01-01"}'
```

For reference, a backfill from 2021-01-01 on a 2-vCPU, 8 GB machine took about
two and a half minutes. It loaded about 518,000 hourly rows and 21,600 daily
rows, and the database came to 100 MB. The whole stack used about 1.6 GB of
memory at its peak.

Without network access, start in sample mode instead. It replays the saved
responses in `data/sample/` into a separate `weather_sample` database:

```
WEATHER_SOURCE=sample docker compose up -d --build
```

### Keeping a copy of the images

Building the images downloads packages from Docker Hub and PyPI. To be able to
run the project later without either, build once and save the four images to
a file (about 950 MB):

```
docker compose build
docker save il-weather-airflow:local il-weather-dashboard:local il-weather-notebook:local \
  postgres:16.9-bookworm | gzip > il-weather-images.tar.gz
```

On another machine, or after the images have been removed, load the file and
start in sample mode. No network access is needed:

```
docker load -i il-weather-images.tar.gz
WEATHER_SOURCE=sample docker compose up -d
```

Leave out `--build` here; otherwise Compose tries to rebuild the images and
needs the network again.

To stop, run `docker compose down`. Add `--volumes` to delete the database as
well.

If a port is already in use on your machine, change it in `.env`. The
passwords in `.env` are read only when the database is first created; the
comment at the top of `.env.example` explains how to change one later.

### Shortcuts

The Makefile wraps the same commands. `make help` lists them all.

| Command | Does |
|---|---|
| `make up` / `make down` | Start or stop everything |
| `make sample` | Start in sample mode, with no network calls |
| `make test` | Run the test suite inside the Airflow image (two to three minutes; the DAG tests call the live API) |
| `make run` | Trigger an ordinary run now |
| `make backfill` | Trigger a run from 2021-01-01 to today |
| `make psql` | Open `psql` on the `weather` database |
| `make notebook-run` | Re-run every cell of the EDA notebook and save the output |
| `make reset` | Stop everything and delete the database |

## Data quality checks

After each transform, the run checks the hours in its date window: eleven
checks in all, defined in section 9 of the
[Technical Design](docs/TECHNICAL_DESIGN.md).

- **Blocking**: completeness (24 hours per city for every finished UTC day),
  no duplicate city-hours, all ten cities present, freshness (scheduled runs)
  or coverage through the requested end date (backfill runs), and daily totals
  that reconcile with the hourly rows. If one fails, the run fails.
- **Warnings**: null rate per measure, and values outside the expected ranges
  for temperature, humidity, wind direction, and the measures that cannot be
  negative. These are recorded and the run carries on.

Every result, passed or not, is stored in `ops.dq_results`, including for a
run that fails. The dashboard's Pipeline health page shows them, or query them
directly with `make psql`:

```
SELECT run_id, check_name, severity, passed, observed_value, threshold
FROM ops.dq_results
ORDER BY checked_at DESC
LIMIT 11;
```

The thresholds are in the `quality` block of `config/pipeline.yaml`.

## Working on it

The repository is mounted into the containers, so edits to `dags/`, `src/`,
`sql/`, and `dashboard/` take effect without rebuilding. Rebuild
(`make build`) only after changing `pyproject.toml` or a Dockerfile.

The DAG calls one function per pipeline step, all in
[`src/weather_pipeline/tasks.py`](src/weather_pipeline/tasks.py). The file
says which area owns each function. Replacing a function's body with a call
into your own package is all it takes to put your step into the DAG.

New tables go in a new numbered file in `sql/ddl/`; they are applied the next
time the stack starts.

## Documents

| Document | What it covers |
|---|---|
| [Project Blueprint](docs/PROJECT_BLUEPRINT.md) | What we are building and why: scope, data, EDA questions, acceptance criteria |
| [Technical Design](docs/TECHNICAL_DESIGN.md) | How it is built: architecture, data model, the DAG, quality checks, build order |
| [Team Roles](docs/TEAM_ROLES.md) | Who owns what |
| [Contributing](CONTRIBUTING.md) | Branches, pull requests, commits |
| [EDA notebook](notebooks/eda.ipynb) | The six questions from the blueprint, one chart each |
| [Slides](slides/README.md) | The presentation deck and how it is built |

![Architecture](docs/img/architecture.svg)

## Data source

Weather data by [Open-Meteo.com](https://open-meteo.com/), licensed under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
