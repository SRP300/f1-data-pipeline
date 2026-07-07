---
project: F1 Data Engineering Pipeline
role: Data engineering portfolio piece (fills the gap the homelab infra story doesn't cover)
status: Phase 0 nearly done (datalab container built, toolchain installed). Next: GitHub repo + extractor.
runs_on: LXC 107 "datalab" (.58) on the ProDesk — NVMe only (DuckDB never touches the SMR 8TB)
repo: f1-data-pipeline (GitHub, public)
last_updated: 2026-07-06
---

# F1 Data Pipeline — Project Outline

## The one-sentence pitch
A production-style ELT pipeline: **Jolpica F1 API → Python extractor → DuckDB → dbt models → nightly cron**, ending in a championship-progression visualization — small enough to finish, real enough to hire off.

## Settled architecture decisions (don't relitigate)
- **Source:** Jolpica API (Ergast successor). Free, no key, ~500 req/hr — rate-limit aware client required.
- **Warehouse:** DuckDB, single file on NVMe. No Postgres, no cloud warehouse for v1.
- **Transform:** dbt-duckdb. **Staging models materialize as tables, not views** (cheap in DuckDB, faster downstream).
- **Spine:** sport-agnostic **`fct_events`** table — designed so phase-2 sports (NBA, soccer) slot in without remodeling.
- **Conformed status enum** via dbt seed file (maps Jolpica's messy finish statuses → clean categories).
- **Timestamps:** UTC canonical everywhere; localize only at display time.
- **Orchestration v1:** plain **Python + cron**. Dagster explicitly deferred to phase 2.
- **Showpiece:** `mart_championship_progression` — cumulative points per driver per round, one chart that instantly reads as "this person can model data."

## Dev workflow
Code on the Mac in your IDE → commit/push to GitHub → `git pull` inside datalab → run there. Container = execution environment, Mac = dev environment. venv lives **inside the repo folder** on datalab (gitignored).

## Repo structure (target)
```
f1-data-pipeline/
├── README.md              ← architecture diagram + screenshots (the portfolio front door)
├── requirements.txt
├── .gitignore             ← Python template (excludes venv/, data/, *.duckdb)
├── extract/
│   ├── jolpica_client.py  ← rate-limited HTTP client w/ retry+backoff
│   └── extract.py         ← pulls seasons/races/results → raw JSON
├── data/                  ← gitignored: raw JSON + f1.duckdb live here
├── dbt/
│   ├── dbt_project.yml
│   ├── seeds/status_mapping.csv
│   └── models/
│       ├── staging/       ← stg_races, stg_results, stg_drivers, stg_constructors
│       └── marts/         ← fct_events, fct_race_results, mart_championship_progression
├── scripts/run_pipeline.sh ← extract → dbt build → log (what cron calls)
└── logs/
```

## Build phases

**Phase 0 — Infrastructure** *(≈ done)*
- [x] datalab LXC (.58), Debian 13, 4 cores / 4 GB, NVMe
- [x] Python 3.13 + pip + venv + git + build tools
- [ ] GitHub repo created (public, Python .gitignore, MIT)
- [ ] Repo cloned to Mac + datalab; venv created inside project

**Phase 1 — Thin slice end-to-end** ⟵ *the critical milestone*
One season (2025) all the way through: extract results → land in DuckDB → one staging model → one mart → one chart. Proves every layer before scaling any layer. *Failure mode being avoided: "build everything, ship nothing."*
- [ ] jolpica_client.py (requests + backoff, honors 500 req/hr)
- [ ] Extract 2025 race results → raw JSON → DuckDB raw schema
- [ ] dbt init: stg_results → fct_race_results
- [ ] First championship-progression query returns sane numbers

**Phase 2 — Real data model**
- [ ] Full staging layer (races, drivers, constructors, results, standings)
- [ ] `fct_events` sport-agnostic spine
- [ ] Status seed file + conformed enum
- [ ] dbt tests (unique keys, not-null, accepted values on status)
- [ ] `mart_championship_progression`

**Phase 3 — History + automation**
- [ ] Backfill historical seasons (rate-limit-respecting loop; 1950→present is ~large, decide cutoff)
- [ ] Incremental extraction (only fetch new/changed rounds)
- [ ] `run_pipeline.sh` + nightly cron on datalab
- [ ] Failure notifications → Discord "Homelab HQ" webhook (reuse existing pattern)

**Phase 4 — The showpiece + portfolio polish**
- [ ] Championship progression chart (start simple: matplotlib/plotly PNG committed to repo; upgrade later if wanted)
- [ ] README: architecture diagram, model lineage (dbt docs), 2–3 screenshots, "decisions & tradeoffs" section
- [ ] Clean commit history telling the build story

**Phase 5 — v2 (PARKED — do not start until v1 is cron-stable)**
- Dagster orchestration (replaces cron)
- Multi-sport expansion onto the `fct_events` spine — the schema-reconciliation story
- Optional: Metabase/Evidence dashboard, Oracle ARM hosting

## Definition of done (v1)
Nightly cron runs unattended on datalab; dbt tests pass; `mart_championship_progression` current within 24h of a race; repo README makes the whole thing legible to a stranger in 3 minutes.

## Guardrails
- **NVMe only** — the DuckDB file and raw JSON never live on the SMR 8TB.
- **Thin slice first** — no phase-2 features until phase-1 works end to end.
- **Respect the rate limit** — a backfill that hammers Jolpica gets the free API taken away from everyone.
- **Verify endpoints at build time** — Jolpica's API surface can change; check docs when writing the client, not from memory.
