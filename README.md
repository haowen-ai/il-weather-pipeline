# Illinois Weather Pipeline

Final project for Topics in Data Engineering, Northwestern University,
Fall 2026.

A daily Airflow pipeline that pulls hourly weather for ten Illinois cities from
the [Open-Meteo](https://open-meteo.com/) API, stores it in PostgreSQL, builds
daily summaries in SQL, checks the data, and records how each run went. A
Streamlit dashboard and an EDA notebook read from the database.

**Status:** the runtime is in place. Docker Compose starts PostgreSQL, Airflow,
and the dashboard; the `illinois_weather` DAG runs on schedule and on demand
and records every run in the `ops` schema. The pipeline steps themselves
(fetching, transforming, checking) are placeholders that are being filled in,
so a run currently finishes in seconds and loads no weather data.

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

The DAG starts unpaused and runs once a day over the last 14 days. To load
history, trigger it with a start date:

```
docker compose exec airflow-scheduler airflow dags trigger illinois_weather \
  --conf '{"start_date": "2021-01-01"}'
```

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
| `make test` | Run the test suite inside the Airflow image |
| `make run` | Trigger an ordinary run now |
| `make backfill` | Trigger a run from 2021-01-01 to today |
| `make psql` | Open `psql` on the `weather` database |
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

![Architecture](docs/img/architecture.svg)

## Data source

Weather data by [Open-Meteo.com](https://open-meteo.com/), licensed under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
