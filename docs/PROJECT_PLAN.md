---
project: F1 Post-Race Recap Pipeline
role: Automated data product + data-engineering portfolio piece
status: RECAP ENGINE COMPLETE — 6-module story engine producing correct, polished recaps end-to-end on real data. 36 dbt tests green. Next: Phase 3 (Discord delivery).
runs_on: LXC 107 "datalab" (.58), NVMe only
repo: github.com/SRP300/f1-data-pipeline (public)
last_updated: 2026-07-13
research: architecture validated 2026-07-11 — stack sound. Jolpica is batch (Monday-after), not real-time.
---

# F1 Pipeline — Project Plan v5

## One-sentence pitch
Automated ELT pipeline posting a data-driven race recap to Discord after every Grand Prix: Jolpica API → Python extractors → DuckDB → dbt marts → templated 6-module story engine → webhook, unattended on homelab cron at $0.

## Where it stands (2026-07-13)
The ENTIRE recap-generation spine is built and validated on real 2025 data. Raw API → reconciled marts → diff engine → 6-module story engine → complete, correctly-phrased, human-readable recaps (podium + ranked stories + standings footer, real driver names). Verified correct across 3 very different races (China Ferrari DSQ, Silverstone Hülkenberg podium, Vegas Norris DSQ). What remains: make it POST itself (Phase 3), then portfolio polish (Phase 4).

## ⚠️ Jolpica is batch (shapes Phase 3)
Data updates the Monday after a race ("ideally a few hours post-session, no promises"). So: recap SLA = "posts when results appear," detection = poll-until-present with a last_posted_round marker + two-poll stability check (never post a podium a penalty then changes). Not real-time.

## COMPLETED — Phase 1 (thin slice) ✅
jolpica_client.py (throttle, retry taxonomy, pagination) · extract.py → raw.race_results (479 rows, idempotent) · dbt staging→fct_race_results · mart_championship_progression · matplotlib chart. Proved end-to-end.

## COMPLETED — Phase 2 DATA LAYER ✅
Extractors: extract_standings.py (driver+constructor official), extract_sprint.py (120 rows, 6 rounds).
Marts (all reconcile to official, tested):
- mart_championship_progression — sprint-aware, FIA countback tiebreak, no cross-join spine. Reconciles (Norris 423/Verstappen 421/Piastri 410). Position asserted only for scoring drivers; 0-pt tiebreak documented as not-derivable.
- mart_constructor_progression — per-round team attribution (points by constructor_id ON each result row → mid-season swaps correct). Reconciles, all 10 constructors (McLaren 833…Alpine 22).
- mart_race_changes — the diff engine. Two-grain (driver/constructor). Per round: position_delta, points_scored_this_round, gap_to_leader(+delta), is_new_leader, grid/finish, positions_gained_on_track. Validated vs real China.
- stg_drivers — driver dimension (full_name, driver_code from raw JSON). Tested.

## COMPLETED — Phase 2 STORY ENGINE ✅ (the content half)
story_engine/ Python package. Architecture: SQL returns facts + newsworthiness SCORE; Python owns templating (round-seeded random.Random(round) variation pools). Assembler runs all modules in try/except (failure isolation — one broken module never kills the recap), keeps fired=True, sorts by score, takes top_n (default 3; --all shows all).
- base.py (StoryModule ABC, StoryResult dataclass) · db.py (read-only conn) · assembler.py (build_recap, render) · furniture.py (get_podium, get_standings_snapshot — always-render, NOT modules) · __main__.py (CLI: --season --round --all)
SIX story modules, each = SQL find+score + Python phrasing, all fire only when genuinely newsworthy (graceful degradation):
1. championship_mover — biggest driver title-standings move
2. race_day_climber — biggest grid→finish on-track gain
3. notable_dnf — DNF/DSQ/accident, weighted by prominence (front-runner DSQ >> backmarker retirement)
4. constructor_battle — constructor position change OR competitive gap swing (gated: gap-swing only fires when gap_to_leader ≤ 60, so a runaway leader produces no bogus "closed to within 325" story)
5. gap_watch — drivers' title-fight margin P1 vs P2, fires when the gap moved ≥3 pts (detects tightening/widening)
6. teammate_h2h — season-long teammate race H2H tally; scoring rewards CLOSENESS × championship profile (a 6-6 between front-runners > an 11-1 blowout); handles >2-driver constructors (mid-season swap) without crashing
Output: 🏁 header (race, round, podium with real names) → ranked story lines → Championship footer (top 5 + points). Reads like a human wrote it.

36 dbt tests green, 8 models, clean raw/staging/marts lineage.

## Banked lessons / conventions
- Points scales hard-coded era-aware: race 25-18-15-12-10-8-6-4-2-1, sprint 8-7-6-5-4-3-2-1, NO fastest-lap point 2025+.
- No cross-join spines (fabricate rows for non-participants). Cumulative sums carry forward naturally.
- Reconcile derived vs official with dbt tests; official /standings is the CHECK, not the source (has data-quality quirks).
- SQL = judgment (scoring/filtering), Python = expression (phrasing). Facts in tested layer, words in flexible layer.
- Story modules stay SILENT on dull weeks (fired=False); furniture (podium/standings) always renders.
- __pycache__ must never be tracked (blocked pulls 5×) — untracked permanently; global .gitignore covers new packages.
- Multi-line pastes into the datalab shell mangle; use single-line python3 -c or heredocs pasted whole.
- IDE-agnostic: Antigravity → Cursor swap was seamless (repo is the source of truth). Cursor reads .cursor/rules or pasted context, not AGENTS.md.

## REMAINING — Phase 3: make it POST itself (the automation payoff)
- [ ] Extract /qualifying + /races schedule (schedule needed for race detection + "next race" footer; quali enables a future quali-vs-race module)
- [ ] Poll-until-present detector: cron poll (race-weekend-aware), detect when a NEW round's results appear on Jolpica
- [ ] last_posted_round marker (state table/file) — post only when latest_available_round > last_posted; re-runs safe (idempotent)
- [ ] Two-poll stability check: only post when results are unchanged across two consecutive polls (never post a podium a late penalty then changes)
- [ ] Discord webhook delivery: assemble recap into a rich EMBED, pre-send validator (6000-char total, 25 fields, per-field limits), post to Homelab HQ. Webhook URL in env/Doppler.
- [ ] Failure path: errors ping #alerts, never post garbage. flock guard for sequential runs.
- [ ] Run live across real race weekends.

## Phase 4 — portfolio hardening (what student portfolios lack)
- [ ] GitHub Actions CI (dbt build + tests + sqlfluff on push, README badge) — HIGH ROI, can slot in anytime
- [ ] dbt docs → GitHub Pages (hosted lineage DAG)
- [ ] README: architecture diagram, design-decisions section, REAL recap screenshot (the money shot), demo GIF
- [ ] Observability: structured run logs + run-history table
- [ ] Commit v5 plan over docs/PROJECT_PLAN.md so the IDE builds against current state

## Phase 5 — parked
More story modules (fastest lap — needs data extraction first; biggest-gap-closer) · clinch/elimination math (LAST — fiddly, late-season) · OpenF1 tyre/pace as isolated module (post-session free; real-time paid; radio mostly gone 2026) · LLM rewrite layer via LiteLLM (facts stay templated, LLM only rephrases) · SQLMesh PoC · historical backfill (era-aware points; 1950s shared-drive PK caveat) · multi-sport spine · Dagster.

## Small cleanups filed (none urgent)
- Refactor duplicated constructor-prettify dict + _format_points into story_engine/formatting.py (touch when next editing modules)
- Light same-driver de-duplication (don't feature one driver in >2 lines — mild repetition seen at round 12)
- requirements.txt now pins duckdb==1.5.4 (Cursor added it; fine/good, just noted)

## NOT adding (research-confirmed)
Dagster/Airflow now · discord.py bot (webhook suffices for post-only) · DuckLake · MotherDuck · LLM narrative in v1 · OpenF1 telemetry in v1 · pandas · FastF1.

## Guardrails
NVMe only · $0 hard constraint · client is the only door to the API · ship the loop before more content · strictly sequential DB writes · verify endpoints at build time · post nothing rather than post wrong things · reconcile derived data against official sources with tests.