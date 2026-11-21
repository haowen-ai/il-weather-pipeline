# Illinois Weather Pipeline

Final project for Topics in Data Engineering, Northwestern University,
Fall 2026.

A daily Airflow pipeline that pulls hourly weather for ten Illinois cities from
the [Open-Meteo](https://open-meteo.com/) API, stores it in PostgreSQL, builds
daily summaries in SQL, checks the data, and records how each run went. A
Streamlit dashboard and an EDA notebook read from the database.

**Status:** design complete, implementation not started. Run instructions will
be added here once the pipeline runs end to end.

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
