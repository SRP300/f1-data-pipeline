---
project: F1 Post-Race Recap Pipeline
role: Automated data product + data-engineering portfolio piece
status: Phase 2 DATA LAYER COMPLETE — both championships derived & reconciled, diff engine live. 32 dbt tests green. Next: story engine.
runs_on: LXC 107 "datalab" (.58), NVMe only
repo: github.com/SRP300/f1-data-pipeline (public)
last_updated: 2026-07-13
research: architecture validated 2026-07-11 — stack sound. Jolpica is batch (Monday-after), not real-time.
---

# F1 Pipeline — Project Plan v4

## One-sentence pitch
Automated ELT pipeline posting a data-driven race recap to Discord after every Grand Prix: Jolpica API → Python extractors → DuckDB → dbt marts → templated story engine → webhook, unattended on homelab cron at $0.

## ⚠️ Jolpica is batch (shapes Phase 3)
Data updates the Monday after a race ("ideally a few hours post-session, no promises"). So: recap SLA = "posts when results appear," detection = poll-until-present with a last_posted_round marker + two-poll stability check (never post a podium a penalty then changes). Not real-time.

## End product (v1 recap)
One Discord post, auto-triggered on a new race's results: header (race, round N/24) · podium + fastest lap · 3-4 templated story lines (chosen by newsworthiness) · championship snapshot (top 5 + movement arrows, both championships) · attached progression chart · footer (next race). Webhook + rich embed, no bot. Pre-send validator enforces Discord limits (6000-char total, 25 fields, etc.). Webhook URL in env/Doppler.

## Story-module architecture (the pattern for Phase 2 story half)
Each narrative line = one SQL query (over mart_race_changes) + one text template + a newsworthiness score. Assembler runs all modules, keeps those that fire, posts top N. Refinements: variation pools (2-4 phrasings, seeded by round) · lead-angle selection (top story = headline) · graceful degradation (nothing notable = emit nothing) · numbers-with-context · failure isolation (a broken module is skipped, never kills the post). Facts live in the mart; phrasing lives in the modules (data/presentation split).

## COMPLETED — Phase 1 (thin slice) ✅
jolpica_client.py (throttle, retry taxonomy, pagination) · extract.py → raw.race_results (479 rows, idempotent) · dbt staging→fct_race_results · mart_championship_progression (window functions) · matplotlib chart committed. Proved end-to-end.

## COMPLETED — Phase 2 DATA LAYER ✅ (2026-07-13)
Extractors: extract_standings.py (driver+constructor official standings), extract_sprint.py (120 rows, 6 sprint rounds). 
Marts + reconciliation (all reconcile to official, tested):
- mart_championship_progression — sprint-aware (race+sprint points), FIA countback tiebreak, no cross-join spine (rows=real participation). Reconciliation test PASSES (Norris 423/Verstappen 421/Piastri 410). Position asserted only for scoring drivers; 0-pt administrative tiebreak documented as not-derivable.
- mart_constructor_progression — per-round team attribution (points summed by constructor_id ON each result row, so mid-season swaps attribute correctly). Reconciliation PASSES, all 10 constructors (McLaren 833 … Alpine 22). Simple points-then-wins tiebreak sufficed.
- mart_race_changes — the diff engine. Two-grain (row_type driver/constructor). Per round: position_delta, points_scored_this_round, gap_to_leader(+delta), is_new_leader, grid/finish, positions_gained_on_track. LAG windows, no self-join. VALIDATED against real 2025 China (Piastri win +5 spots; Ferrari DSQ shows finish 18-19, on-track −12/−14; Ocon recovery +6).
32 dbt tests green, 8 models, clean raw/staging/marts lineage.

Known conventions/lessons banked:
- Points scales hard-coded era-aware: race 25-18-15-12-10-8-6-4-2-1, sprint 8-7-6-5-4-3-2-1, NO fastest-lap point 2025+.
- No cross-join spines (fabricates rows for non-participants). Cumulative sums carry forward naturally.
- Reconcile derived vs official with dbt tests; official /standings is the check, not the source (it has data-quality quirks).
- __pycache__ must never be tracked (blocked pulls 5×) — untracked permanently.
- Multi-line pastes into the datalab shell mangle; use single-line python3 -c or heredocs pasted whole.

## REMAINING — Phase 2 story half
- [ ] Extract /qualifying + /races schedule (needed for quali-vs-race + next-race modules)
- [ ] Story engine skeleton: module pattern (SQL + template + priority), the assembler, failure isolation
- [ ] First modules over mart_race_changes: championship mover, race-day climber, notable DNF/disaster, fastest lap, teammate H2H
- [ ] Variation pools + newsworthiness scoring + lead-angle selection
- [ ] Refine ACCIDENT status bucketing from real 2025 text (crash DNFs currently in RETIRED catch-all)

## Phase 3 — the product goes live
Poll-until-present detector (race-weekend-aware) + last_posted_round marker + two-poll stability · recap assembler → embed builder → pre-send validator → webhook (Homelab HQ) · failures ping #alerts, never post garbage · flock sequential guard · run live across real weekends.

## Phase 4 — portfolio hardening (what student portfolios lack)
GitHub Actions CI (dbt build+test+sqlfluff on push, README badge) — HIGH ROI, can slot in anytime · dbt docs → GitHub Pages (hosted lineage) · README (architecture diagram, design-decisions section, real recap screenshot/GIF) · observability (run-history table) · data-quality → ops channel.

## Phase 5 — parked
Clinch/elimination math (LAST — fiddly, late-season) · quali-vs-race, form/streaks, pit-stop superlatives modules · OpenF1 tyre/pace as isolated module (post-session free; real-time paid; radio mostly gone 2026) · LLM rewrite layer via LiteLLM · SQLMesh PoC · historical backfill (era-aware points; 1950s shared-drive PK caveat) · multi-sport spine · Dagster.

## NOT adding (research-confirmed)
Dagster/Airflow now · discord.py bot · DuckLake · MotherDuck · LLM narrative in v1 · OpenF1 telemetry in v1 · pandas · FastF1.

## Guardrails
NVMe only · $0 hard constraint · client is the only door to the API · ship the loop before the content library · strictly sequential DB writes · verify endpoints at build time · post nothing rather than post wrong things · reconcile derived data against official sources with tests.