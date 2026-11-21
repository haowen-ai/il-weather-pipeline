# Team Roles

Five people, five roles. Each role owns a set of directories and a list of
deliverables, so everyone can work on their own branch without waiting on the
others. The designs these roles implement are in the
[Project Blueprint](PROJECT_BLUEPRINT.md) and the
[Technical Design](TECHNICAL_DESIGN.md); section numbers below refer to the
Technical Design.

| Role | Owner | In one line |
|---|---|---|
| Project lead and QA | _to be assigned_ | Keeps scope and schedule, reviews and merges, owns checks, tests, and the README |
| Ingestion engineer | _to be assigned_ | Gets data from Open-Meteo into the raw table |
| Database and SQL engineer | _to be assigned_ | Schema, staging load, marts |
| Platform engineer | _to be assigned_ | Docker Compose, the Airflow DAG, run metrics |
| Analyst and presentation lead | _to be assigned_ | EDA notebook, dashboard, slides |

## Project lead and QA

Owns: `README.md`, `docs/`, `src/weather_pipeline/quality/`, `tests/`

- Keeps the blueprint and technical design current when a decision changes.
- Breaks the build order (§13) into GitHub issues and keeps the board honest.
- Reviews and merges pull requests.
- Writes the data quality checks (§9) and the shared test fixtures (§12).
- Writes the README and runs the clean-clone test on a machine that has never
  seen the project, recording time and memory.
- Runs the live demo in the presentation.

## Ingestion engineer

Owns: `src/weather_pipeline/ingestion/`, `config/`, `data/sample/`

- HTTP client with timeout, pacing, retry, and backoff (§5).
- Geocoding with the state-and-country match rule.
- Archive and forecast extraction, storing each response unchanged in
  `raw.api_responses`.
- Sample mode: the saved responses, their manifest, and the `as_of` clock.
- Unit tests for URL building, parsing, the match rule, and date chunking.

## Database and SQL engineer

Owns: `sql/`, `src/weather_pipeline/db.py`, `src/weather_pipeline/load/`,
`src/weather_pipeline/transform/`

- Schema files for `core`, `raw`, `staging`, `mart`, and `ops`, plus the
  read-only role (§6).
- The SQL runner that applies numbered files once.
- Staging load: one winner per city-hour, provisional versus final (§6).
- `mart.weather_daily` on local dates with daylight-saving handling, and the
  three views built on it.
- SQL tests for repeat loads and the daylight-saving days.

## Platform engineer

Owns: `docker-compose.yml`, `docker/`, `dags/`,
`src/weather_pipeline/metrics/`, `Makefile`, `.env.example`

- Compose services, health checks, and start-up order (§11).
- Pinned image tags and Python package versions.
- The DAG with its scheduled and backfill run types, and the mapped extraction
  task (§7).
- `finish_run`, the completion callback, and the `ops` metrics they write.
- DAG tests, including the case where an upstream task fails.

## Analyst and presentation lead

Owns: `notebooks/`, `dashboard/`, `slides/`

- EDA notebook answering the six questions in the blueprint (§6 there), one
  chart each, using complete days only.
- The four dashboard pages (§10).
- The slide deck. Each teammate supplies the content for the slide covering
  their own part; this role owns the storyline, design, and findings.

## How the roles depend on each other

The first week's risk is everyone waiting on everyone else. Two agreements
remove most of it:

1. **The table definitions in §6 are the contract.** The SQL engineer merges
   the schema files first. After that, ingestion writes to
   `raw.api_responses`, the platform engineer writes to `ops`, and the analyst
   reads `mart` and `staging`, all without needing each other's code.
2. **Sample data comes early.** As soon as the ingestion engineer commits a
   small set of saved responses, the SQL engineer and the analyst can work
   against real-shaped data without calling the API.

| Milestone | What exists | Who is unblocked |
|---|---|---|
| 1 | Compose with PostgreSQL, schema applied, sample responses committed | Everyone |
| 2 | One city flows raw → staging → daily mart from the command line | Analyst starts EDA and dashboard on real tables |
| 3 | Full backfill, quality checks, the DAG, metrics | Pipeline health page, slides on pipeline metrics |
| 4 | Dashboard, notebook, README, clean-clone test | Presentation rehearsal |

Working conventions — branches, pull requests, commit messages — are in
[CONTRIBUTING.md](../CONTRIBUTING.md).
