# f1-data-pipeline — Agent Rules

## What this is
Production-style ELT pipeline: Jolpica F1 API → Python extractor → DuckDB → dbt models → nightly cron. Portfolio project — code quality and legibility matter as much as function.

## Environment (do not assume otherwise)
- Dev happens here (Mac). Execution happens on a remote Debian 13 LXC container ("datalab") that pulls from GitHub. You cannot see that machine.
- Python 3.13, venv at ./venv (gitignored). Dependencies ONLY via requirements.txt — if you need a new package, add it there and say so prominently.
- data/ is gitignored. Never commit .duckdb files, raw JSON dumps, or anything in data/.

## Settled architecture decisions — do not relitigate or "improve"
- API: https://api.jolpi.ca/ergast/f1/ — paths end in `/`. Rate limits: 4 req/sec burst, 500 req/hour sustained. ALL API access goes through extract/jolpica_client.py (JolpicaClient). Never make raw requests.get() calls to the API elsewhere.
- Pagination: default page size is 30; client uses limit=100 and walks offsets. Respect this.
- Warehouse: DuckDB single file at data/f1.duckdb. No Postgres, no cloud.
- Transform: dbt-duckdb. Staging models materialize as TABLES, not views.
- fct_events is a sport-agnostic spine (multi-sport is phase 2 — design for it, don't build it).
- Status handling: Jolpica's statusId enum is unstable upstream. Collapse to the 5 stable IDs (1 Finished, 2 Disqualified, 3 Accident, 31 Retired, 143 Lapped) + catch-all bucket, via dbt seed. Never hard-code the full status list.
- Timestamps: UTC canonical everywhere.
- Orchestration v1: python + cron + bash script. NO Dagster, NO Airflow, NO Docker — deferred to phase 2 explicitly.

## Guardrails
- Follow docs/PROJECT_PLAN.md phases in order. Do not build phase-N+1 features while phase N is incomplete. If a task seems to require jumping ahead, stop and flag it instead.
- Don't restructure the repo layout without being asked.
- Small, reviewable diffs. One logical change per commit. Descriptive commit messages.
- Logging module, not print() (except CLI smoke-test output).
- Type hints and docstrings on public functions. PEP 8.
- If an external fact matters (API shape, library behavior), verify against real docs/responses rather than assuming.

## Definition of done (v1)
Nightly cron on datalab runs extract → dbt build unattended; dbt tests pass; mart_championship_progression is current within 24h of a race; README makes the project legible to a stranger in 3 minutes.