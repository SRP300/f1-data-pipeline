[![dbt CI](https://github.com/SRP300/f1-data-pipeline/actions/workflows/dbt-ci.yml/badge.svg)](https://github.com/SRP300/f1-data-pipeline/actions/workflows/dbt-ci.yml)

# F1 Data Pipeline

An automated ELT pipeline that posts a data-driven recap to Discord after every Formula 1 Grand Prix — and a session-time preview before each race weekend — running unattended on a homelab at $0.

![Automated Belgian GP recap posted to Discord](docs/recap-example.png)
*A real unattended post from the pipeline, not a mockup.*

## Architecture

```
Jolpica API → Python extractors → DuckDB → dbt marts → templated story engine → Discord webhook
```

Orchestrated by cron. Monitored by a dead-man's switch.

## Design decisions

- **The dead-man's switch is inverted.** Success pings the monitor; failure stays silent. A crashed cron surfaces as a red alert instead of hiding as a green "nothing happened."

- **The pipeline's worst failure mode is succeeding at nothing** — a finished season runs clean and posts nothing forever. A calendar-based staleness check catches it; monitoring alone can't, because nothing is failing.

- **Facts and phrasing are separated.** Facts live in a tested dbt layer; phrasing lives in a separate Python layer. SQL owns judgment (what's newsworthy), Python owns expression (how it reads).

- **Derived standings are reconciled against official standings** with dbt tests on every run — the pipeline refuses to post on data that fails its own quality checks.

- **CI runs the real model DAG against committed fixtures from two seasons**, including a constructor points-tie that regression-guards a specific tiebreaker bug.

## Reliability

Everything is proven by execution, not by reading code. The monitor was tested by deliberately breaking it; the staleness check by injecting a fake overdue race; the cron by running under `env -i` to strip the shell environment it won't have at 6am.

## Stack

Python · DuckDB · dbt · GitHub Actions · Uptime Kuma · cron
