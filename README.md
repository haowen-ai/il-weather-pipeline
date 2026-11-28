# Illinois Weather Pipeline

Final project for Topics in Data Engineering, Northwestern University,
Fall 2026.

A daily Airflow pipeline that pulls hourly weather for ten Illinois cities from
the [Open-Meteo](https://open-meteo.com/) API, stores it in PostgreSQL, builds
daily summaries in SQL, checks the data, and records how each run went. A
Streamlit dashboard and an EDA notebook read from the database.

**Status:** the pipeline loads real data end to end. A run geocodes the ten
cities, fetches their history and the seven-day forecast from Open-Meteo,
loads hourly rows into staging, and rebuilds the daily marts. Every run is
recorded in the `ops` schema. The dashboard, the EDA notebook and the slides
are done. The data quality checks are still being built: the checks step
currently passes without checking anything.

## Running it

You need git and Docker (with Docker Compose). Nothing else is installed on
your machine.

```
git clone https://github.com/haowen-ai/il-weather-pipeline.git
cd il-weather-pipeline
cp .env.example .env
docker compose up -d --build
```

The first start builds two images and takes a few minutes. After that:

| What | Where |
|---|---|
| Airflow | http://localhost:8080, login `admin` / `admin` |
| Dashboard | http://localhost:8501 |
| PostgreSQL | `localhost:5432`, database `weather`; roles and passwords are in `.env` |

The EDA notebook has its own container, which `docker compose up` does not
start. Once some history is loaded, run `make notebook` and open
http://localhost:8888/lab/tree/notebooks/eda.ipynb. The notebook is also
committed with its output, so it can be read on GitHub without running it.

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
run the project later without either, build once and save the three images to
a file (about 760 MB):

```
docker compose build
docker save il-weather-airflow:local il-weather-dashboard:local postgres:16.9-bookworm \
  | gzip > il-weather-images.tar.gz
```

To keep the notebook as well, run `make notebook` once and add
`il-weather-notebook:local` to the `docker save` line.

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
| `make test` | Run the test suite inside the Airflow image (about two minutes; the DAG tests call the live API) |
| `make run` | Trigger an ordinary run now |
| `make backfill` | Trigger a run from 2021-01-01 to today |
| `make psql` | Open `psql` on the `weather` database |
| `make notebook` | Start JupyterLab for the EDA notebook |
| `make notebook-run` | Re-run every cell of the notebook and save the output |
| `make reset` | Stop everything and delete the database |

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
