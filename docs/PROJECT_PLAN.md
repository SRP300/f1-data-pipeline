---
project: F1 Post-Race Recap Pipeline
role: Automated data product + data-engineering portfolio piece
status: LIVE & AUTONOMOUS — pipeline runs unattended on cron against the live 2026 season, posts to Discord, and is monitored by a dead-man's switch verified end-to-end in both directions (success→green observed; failure→red→Discord observed). Phases 1, 2, 3, 3.5 complete. Remaining: weekend preview (session times un-extracted), then portfolio polish. FIRST FULLY UNATTENDED RACE: Belgian GP (round 10), Sunday 2026-07-19 → recap expected Monday 2026-07-20.
runs_on: LXC 107 "datalab" (.58), NVMe only
repo: github.com/SRP300/f1-data-pipeline (public)
last_updated: 2026-07-14
research: architecture validated 2026-07-11 — stack sound. Jolpica is batch (Monday-after), not real-time. Confirmed current 2026-07-14: Jolpica had round 9 within 9 days of the race.
---

# F1 Pipeline — Project Plan v6

## One-sentence pitch
Automated ELT pipeline posting a data-driven race recap to Discord after every Grand Prix: Jolpica API → Python extractors → DuckDB → dbt marts → templated 6-module story engine → webhook, unattended on homelab cron at $0, with a dead-man's-switch monitor.

## Where it stands (2026-07-14)
**It runs itself.** Every 6 hours: pull Jolpica → rebuild 9 dbt models → 36 tests → decide whether there's a story → post to Discord → ping Uptime Kuma. Failure kills the heartbeat and alerts. Nothing here needs a human.

Phase 3 (automation) and Phase 3.5 (staleness) both went from "next up" to shipped and proven in one session. The story engine was validated against **live 2026 data it had never seen** (round 9, British GP) and got every independently-checkable fact right. Both alarms — heartbeat lapse and staleness — were **deliberately fired and observed**, not assumed. What remains: the weekend preview (session times un-extracted), a rich-embed confirmation, and Sunday.

**The full failure chain is now verified link by link:**

| Link | How verified |
|---|---|
| `detector exit 1` | executed — Fake GP round 99 → `exit=1` |
| `\|\| fail` → `exit 1` | read — `run_pipeline.sh` L51–54 |
| unguarded extracts abort | read — `set -euo pipefail` L21 |
| heartbeat unreachable on failure | read — sits after detector, no trap/finally |
| Kuma goes red | observed |
| Discord alert lands | observed |

Nothing in the monitoring is taken on faith.

## ⚠️ Jolpica is batch (shapes Phase 3)
Data updates the Monday after a race ("ideally a few hours post-session, no promises"). So: recap SLA = "posts when results appear," detection = poll-until-present with a `last_posted_round` marker + fingerprint stability check (never post a podium a penalty then changes). Not real-time. **Confirmed accurate in practice** — round 9 (5 Jul) was present and complete when first polled 14 Jul.

## COMPLETED — Phase 1 (thin slice) ✅
`jolpica_client.py` (throttle, retry taxonomy, pagination) · `extract.py` → `raw.race_results` (idempotent) · dbt staging→`fct_race_results` · `mart_championship_progression` · matplotlib chart. Proved end-to-end.

## COMPLETED — Phase 2 DATA LAYER ✅
Extractors: `extract_standings.py` (driver+constructor official), `extract_sprint.py`.
Marts (all reconcile to official, tested):
- `mart_championship_progression` — sprint-aware, FIA countback tiebreak, no cross-join spine. Position asserted only for scoring drivers; 0-pt tiebreak documented as not-derivable.
- `mart_constructor_progression` — per-round team attribution (points by `constructor_id` ON each result row → mid-season swaps correct).
- `mart_race_changes` — the diff engine. Two-grain (driver/constructor). Per round: `position_delta`, `points_scored_this_round`, `gap_to_leader`(+delta), `is_new_leader`, grid/finish, `positions_gained_on_track`.
- `stg_drivers` — driver dimension (full_name, driver_code from raw JSON). Tested.

## COMPLETED — Phase 2 STORY ENGINE ✅ (the content half)
`story_engine/` Python package. SQL returns facts + newsworthiness SCORE; Python owns templating (round-seeded `random.Random(round)` variation pools). Assembler runs all modules in try/except (failure isolation), keeps `fired=True`, sorts by score, takes top_n (default 3; `--all` shows all).
- `base.py` (StoryModule ABC, StoryResult) · `db.py` (read-only conn) · `assembler.py` · `furniture.py` (podium, standings snapshot — always-render) · `__main__.py` (CLI)

Six modules, each = SQL find+score + Python phrasing, all fire only when genuinely newsworthy:
1. `championship_mover` · 2. `race_day_climber` · 3. `notable_dnf` · 4. `constructor_battle` (gap-swing gated at ≤60) · 5. `gap_watch` (fires when title margin moved ≥3 pts) · 6. `teammate_h2h` (rewards closeness × championship profile)

Output: 🏁 header (race, round, podium) → ranked story lines → Championship footer (top 5 + points).

**36 dbt tests green, 9 models, clean raw/staging/marts lineage.**

## COMPLETED — Phase 3: AUTOMATION ✅ (2026-07-14)

### Detector — `story_engine/detector.py`
- **State:** `data/pipeline_state.json` — gitignored (double-covered: `data/` + explicit path). Shape:
  ```json
  {"last_posted_round": 9, "season": 2026, "pending_round": null,
   "pending_fingerprint": null, "pending_seen_count": 0}
  ```
- **Season-keyed** — changing season resets state fresh, so a prior year's `last_posted_round` cannot suppress round 1. Verified live during the 2025→2026 flip.
- **Fingerprint debounce — stronger than v5 specced.** Plan said "unchanged across two consecutive polls." A naive counter satisfies that wording and is wrong (it would post off a partial update seen twice). Implementation hashes the payload and requires two *identical* reads; the count resets when the fingerprint changes. Actually checks unchanged rather than assuming it.
- **Outcome taxonomy:** `ACTION_NO_DATA` is distinct from `ACTION_POST_FAILED`. Only the latter exits 1. This is what makes "nothing to do" and "tried and failed" different states — and it's why the Jan–Feb dead zone doesn't false-alarm.

### Orchestrator — `run_pipeline.sh` (repo root, cron entrypoint)
flock guard → tee to `logs/` → activate venv → source `.env` → extract ×3 → `dbt build` → detector → **Kuma heartbeat on full success only**.
- `SEASON="${SEASON:-$(date +%Y)}"` — auto-resolves to the current year. Inline `SEASON=2027 ./run_pipeline.sh` overrides for one run without touching disk (used for testing).
- dbt test failure = pipeline failure. No heartbeat, no post. **Never post a recap built on data that failed its quality tests.**
- Failure path does NOT ping Kuma — the entire dead-man's-switch design depends on this.

### Delivery
Discord webhook to Homelab HQ. URL in `.env`. Round 9 posted successfully.
- ⚠️ **OPEN:** v5 specced a rich embed + pre-send validator (6000-char total, 25 fields, per-field limits). Unconfirmed whether the shipped output is a rich embed or a plain message. One look at Discord settles it.

### Schedule
```
0 */6 * * * /opt/f1-data-pipeline/run_pipeline.sh >/dev/null 2>&1
```
Container clock is **EDT** (dbt logs UTC internally — ignore it; cron follows the container).

**Why every 6h, not weekly or daily:** (a) Kuma's heartbeat interval is 25h — a weekly run goes red 6 days out of 7. (b) The fingerprint debounce needs *two* sightings, so a daily run posts on Tuesday, not Monday. At `*/6` both sightings land inside 12 hours. (c) A no-op run costs ~27 seconds and 4 runs/day is noise against a ~500/hr rate limit. Brute-force polling made "race-weekend-aware cron" unnecessary.

## OPERATIONS & MONITORING ✅ (new — was never in the v5 plan)

**Uptime Kuma push monitor**, `F1 Pipeline`, on the existing homelab Kuma (`192.168.1.54:3001`).
- Type: **Push** (passive — Kuma waits, the job calls in). Interval **89995s (~25h)**. Retries 1. Discord notification bound.
- `UPTIME_KUMA_PUSH_URL` in `.env`, **single-quoted**, base URL through the token only (no query string).
- Semantics: success → ping → green. Failure → no ping → red after 25h → Discord.

**Proven by execution, not by reading code:**
- `env -i HOME=/root PATH=/usr/bin:/bin SHELL=/bin/sh ./run_pipeline.sh` → success. Strips the environment to what cron actually provides; proves the script activates its own venv rather than inheriting an active one. **This is the test that catches silent 6am cron death.**
- `SEASON=2027 ./run_pipeline.sh` → `No race results found for season 2027.` + exit 0 + heartbeat fired. The Jan–Feb dead zone (year rolls over, season starts in March) is a quiet no-op, not a two-month alert storm.
- `./run_pipeline.sh` with no prefix → round 9. Confirms cron's actual view of the world.

**✅ VERIFIED: the alarm fires (2026-07-14).** Deliberately broke it — interval → 60s, ran nothing, let the heartbeat lapse. Kuma went red; the Discord alert landed in the monitoring channel. Restored to 89995, re-ran to green. This tests the thing that actually matters: not "do notifications exist" but "is the notification bound to *this* monitor" — different questions, and only one of them saves you at 6am. A monitor never seen firing is decoration.

## VALIDATION RECORD — first live data (2026-07-14)
Round 9, **British GP** (Silverstone, 5 Jul 2026) — the story engine's first contact with data it had never seen. Also the **4th sprint round of 2026**, so it exercised sprint extraction and the UNION ALL into the mart on first contact.

Every independently-checkable fact correct:
| Claim | Verified |
|---|---|
| Podium: Leclerc / Russell / Hamilton | ✅ exact order |
| Standings 179 / 154 / 147 / 108 / 97 | ✅ line-for-line vs external source |
| "leads by 25 points" | ✅ 179 − 154 |
| "the gap shrinking" | ✅ was 40 after Austria → 25 after Silverstone |
| Teammate H2H 5–4 | ✅ sums to 9 = round 9; no fabricated rows |
| Verstappen DNF from P7 start | ✅ |

**The one that matters:** "shrinking" is not in the round 9 payload. The engine derived it by comparing the gap across rounds and made a judgment call about direction. That's `mart_championship_progression`'s window functions surfacing as plain English, unattended.

**2026 grid change absorbed cleanly:** 11 teams / 22 drivers (Cadillac new entry, Audi ex-Sauber) vs 2025's 10/20. No crash, no wrong-looking constructor line. The no-cross-join-spine rule paid off here.

## Banked lessons / conventions

**Data / modeling (carried from v5):**
- Points scales hard-coded era-aware: race 25-18-15-12-10-8-6-4-2-1, sprint 8-7-6-5-4-3-2-1, NO fastest-lap point 2025+.
- No cross-join spines (fabricate rows for non-participants). Cumulative sums carry forward naturally.
- Reconcile derived vs official with dbt tests; official `/standings` is the CHECK, not the source.
- SQL = judgment (scoring/filtering), Python = expression (phrasing).
- Story modules stay SILENT on dull weeks (`fired=False`); furniture always renders.

**New — automation & ops (2026-07-14):**
- **Silent success is the worst failure mode.** A pipeline pointed at a finished season runs daily, correctly finds nothing, pings green, and posts nothing — forever. Monitoring cannot see it, because nothing is failing. This is the bug that motivates Phase 3.5.
- **`.env` values containing `&` get parsed as background-job operators by `source`.** An unquoted Kuma push URL with `?status=up&msg=OK` splits into three commands; the assignment runs in a forked subshell and dies with it. Symptom: `[1]- Done` job notices and an empty variable. **Quote every `.env` value.**
- **Push monitors are passive.** Creating one in the UI does nothing. Every other Kuma monitor is a poll (Kuma reaches out); Push is inverted (Kuma waits). A never-armed Push monitor sits **gray/pending**, not red.
- **Heartbeat interval must exceed run cadence** or the monitor flaps and spams. Default 60s + daily job = red 23h59m/day.
- **`env -i` is the real cron test.** Every hand-run inherits an active venv and a cwd; cron gets neither.
- **Don't use Jolpica's `current` alias for season.** Detector state is season-keyed; `current` never changes the key, so 2027 would inherit 2026's `last_posted_round` and post nothing all year. Same silent-success bug in a different hat. **Keep SEASON a real year.**
- **Don't let an agent wrap the empty-season path in try/except.** Swallowing it means exit 0 on every failure, which kills the dead-man's switch entirely — strictly worse than the bug being fixed.
- **The January mental model is subtle — get it right.** It is tempting to say "January is safe because no races are scheduled, so the table is empty." **False.** F1 calendars publish a year ahead; Jolpica will have ~24 rows for 2027 by January 2027. Staleness doesn't fire because every `race_date` is in the **future**, not because the table is empty. Right outcome, wrong reason — and that wrong model is how someone later "optimizes" the query and breaks it. (The `SEASON=2027` test run in July 2026 passed against an *unpublished* season, which is a genuinely different case than the one that recurs every January.)
- **`set -euo pipefail` is what guards the unguarded steps.** dbt and the detector call `fail()` explicitly; the extracts rely on `set -e`. Without it a failed extract wouldn't abort — dbt would build on yesterday's data, 36 tests would pass (stale data is still *valid* data), the detector would say "already posted," and the heartbeat would fire **green**. Silent success in the last place you'd look.
- **`set -a` / `set +a` around the `.env` source** is what auto-exports `$UPTIME_KUMA_PUSH_URL` and `$SEASON` into the subprocess environment. Without it the quoting fix wouldn't reach curl.
- **Agents drift on reasoning even when the code is right.** Over one session the agent: dropped session times it had itself verified were in the payload, got the January reasoning wrong twice after being corrected once, and answered "Open Questions: None" to a question that was explicitly asked. Read the *reasoning*, not just the diff.
- **Test the alarm, never just the silence.** Both the Kuma monitor and the staleness check were initially "verified" by proving they *don't* false-fire. That proves nothing. An alarm never seen firing is decoration — break it on purpose.

- Config (`SEASON`) belongs in the script; secrets (webhooks, push URL) belong in `.env`.
- Edits go Mac → IDE → push → `git pull` in datalab. Never edit in datalab or the next pull fights you.

**Workflow (carried):**
- `__pycache__` must never be tracked (blocked pulls 5×) — untracked permanently.
- Multi-line pastes into the datalab shell mangle; use single-line `python3 -c` or heredocs pasted whole.
- IDE-agnostic: Antigravity ↔ Cursor swap is seamless (repo is the source of truth).
- Re-entry: `pct enter 107` → `cd /opt/f1-data-pipeline` → `source venv/bin/activate`.

## REMAINING — Phase 3 (short list)
- [x] ~~**Extract `/races` schedule**~~ — done 2026-07-14. See Phase 3.5.
- [x] ~~**Test the alarm**~~ — done 2026-07-14. Red → Discord confirmed by observation.
- [ ] **Session times → weekend preview.** ⚠️ The `/races` payload carries `time`, `FirstPractice`, `Qualifying`, `Sprint` sub-objects — verified present, then **not extracted**. The extractor takes only `date`. Needs a second trip. Three decisions already settled:
  - **`last_previewed_round` MUST be its own state key.** If the preview writes `last_posted_round`, Thursday's preview sets it to 10 and Monday `latest > last_posted` → `10 > 10` → false → **the recap silently never posts**. Staleness breaks the same way (`round > last_posted_round`). This is the one bug in the feature that can kill everything built today.
  - **`ZoneInfo("America/New_York")`, never a hardcoded `-04:00`.** Stdlib on 3.13. Store UTC, render local at template time. DST ends the first Sunday in November and the season runs to December — a hardcoded offset shifts every session by an hour for the final races, and renders *plausibly* wrong.
  - Sprint weekends drop FP2/FP3 — schema must tolerate nulls. Both shapes are already in your data (round 9 sprint, round 10 normal).
  - **The test that matters:** run the preview for round 10, then confirm the detector still posts the recap for round 10. That's the collision.
- [ ] Confirm Discord output is a rich embed w/ pre-send validator, or build it.
- [ ] **Run live across a real race weekend** — Spa (round 10), Sun 2026-07-19 → recap Mon 2026-07-20. Round 9 was retroactive (9 days stale, posted by hand with an inline override); this is the real thing.

## COMPLETED — Phase 3.5: STALENESS CHECK ✅ (2026-07-14)
**The problem it solves:** the pipeline can succeed at doing nothing forever while Kuma glows green. A hardcoded 2025 did this today. Results data structurally cannot detect it — if the data never arrives, there is nothing to look at. Only the calendar knows what *should* exist.

**Built:**
- `extract/extract_schedule.py` → `raw.race_schedule`. Paginates `{season}/races` via the existing `JolpicaClient` (the only door to the API). Idempotent DELETE+INSERT, PK `(season, round)`. Raw JSON to `data/raw/f1_race_schedule_{season}.json`.
- `stg_race_schedule` — source → staged CTE, `schedule_key` surrogate. Tests: not_null on season/round/race_date, unique+not_null on `schedule_key`.
- `detector.py`: `STALENESS_DAYS = 3` (module constant, not env), `ACTION_STALE`, `_STALE_ROUND_QUERY`, `check_staleness()`.
- `run_pipeline.sh`: schedule extract added to the extract block, before dbt build.

**Fires when:** a scheduled race for the season has `race_date < CURRENT_DATE - 3` AND `round > last_posted_round`. N=3 exceeds Jolpica's observed batch lag (~1–2 days), so a Sunday race alerts Wednesday.

**Wired into exactly two paths** — `no_data` and `already_posted`. **NOT** the pending/debounce path: stale means results never came, not that they came late and are being verified. A catch-all at the end of `detect_and_post()` would break this.

**Exit semantics:** `ACTION_STALE` joins `ACTION_POST_FAILED` in `sys.exit(1)` → `|| fail` → no heartbeat → Kuma red → existing Discord alert. No second notification channel. This feels wrong at first (Jolpica being late isn't *your* bug) but the pipeline's job is not "run a script," it's "post a recap after every race." If Silverstone was 4 days ago and nothing posted, the product is failing regardless of fault. **The dead-man's switch measures the product, not the script.**

**✅ PROVEN TO FIRE (2026-07-14).** Injected a fake past race into staging (raw would be wiped by the extractor's DELETE+INSERT):
```sql
INSERT INTO staging.stg_race_schedule VALUES ('2026-99', 2026, 99, 'Fake GP', DATE '2026-07-01');
```
```
STALE: Fake GP (round 99) was 13 days ago and has not been posted (last_posted_round=9).
exit=1
```
Cleanup is self-healing — `dbt build` rebuilds staging from raw and the row evaporates. State verified intact after.

**Known tradeoff:** `check_staleness()` catches `CatalogException` if `stg_race_schedule` is missing → returns `None` → **fail-open**. If the model is ever renamed or dropped, staleness silently never fires and stays green forever — the exact bug class this fixes, hiding inside the fix. Defensible because `dbt build` always precedes the detector, but it is a known hole.

## Phase 4 — portfolio hardening
- [ ] GitHub Actions CI (dbt build + tests + sqlfluff on push, README badge) — HIGH ROI, can slot in anytime
- [ ] dbt docs → GitHub Pages (hosted lineage DAG)
- [ ] README: architecture diagram, design-decisions section, **REAL recap screenshot** (the money shot — round 9 output is now a genuine artifact), demo GIF
- [ ] Observability: structured run logs (`logs/` exists) + run-history table
- [x] ~~Commit plan over `docs/PROJECT_PLAN.md`~~ → this v6 supersedes v5; commit it

**Interview lines now earned (all true, all tested):**
- "The dead-man's switch is inverted — success pings, failure stays silent, so a crashed cron surfaces instead of hiding."
- "I tested it under `env -i` because a cron job that only works in my shell is a cron job that dies at 6am."
- "The stability check fingerprints the payload rather than counting sightings — otherwise a partial update seen twice would post."
- "The pipeline's worst failure mode was succeeding at nothing. Monitoring couldn't see it. That's what the staleness check is for."

## Phase 5 — parked
More story modules (fastest lap — needs data extraction; biggest-gap-closer) · clinch/elimination math (LAST — fiddly, late-season) · OpenF1 tyre/pace as isolated module · LLM rewrite layer via LiteLLM (facts stay templated, LLM only rephrases) · SQLMesh PoC · historical backfill (era-aware points; 1950s shared-drive PK caveat) · multi-sport spine · Dagster.

## Small cleanups filed (none urgent)
- Refactor duplicated constructor-prettify dict + `_format_points` into `story_engine/formatting.py`
- Light same-driver de-duplication (don't feature one driver in >2 lines)
- `requirements.txt` pins `duckdb==1.5.4`
- Add the same Discord notifier to the Proxmox backup job (homelab-side, unrelated)

## NOT adding (research-confirmed)
Dagster/Airflow now · discord.py bot (webhook suffices for post-only) · DuckLake · MotherDuck · LLM narrative in v1 · OpenF1 telemetry in v1 · pandas · FastF1.

## Guardrails
NVMe only · $0 hard constraint · client is the only door to the API · ship the loop before more content · strictly sequential DB writes · verify endpoints at build time · **post nothing rather than post wrong things** · reconcile derived data against official sources with tests · **failure must never ping the heartbeat** · **prove it under `env -i`, not by reading the code**.

---

## Live system reference

| Thing | Value |
|---|---|
| Host | LXC 107 `datalab`, `192.168.1.58`, Debian 13, clock **EDT** |
| Project root | `/opt/f1-data-pipeline` |
| Re-entry | `pct enter 107` → `cd /opt/f1-data-pipeline` → `source venv/bin/activate` |
| Warehouse | `data/f1.duckdb` (gitignored, NVMe only) |
| Detector state | `data/pipeline_state.json` (gitignored ×2) |
| Logs | `logs/` (gitignored) |
| Cron | `0 */6 * * * /opt/f1-data-pipeline/run_pipeline.sh >/dev/null 2>&1` |
| Season | `SEASON="${SEASON:-$(date +%Y)}"` in `run_pipeline.sh`. Override: `SEASON=2027 ./run_pipeline.sh` |
| Staleness | `STALENESS_DAYS = 3` (module constant in `detector.py`). Source: `staging.stg_race_schedule` |
| Staleness test | Inject into **staging**, not raw (extractor DELETE+INSERT wipes raw): `INSERT INTO staging.stg_race_schedule VALUES ('2026-99', 2026, 99, 'Fake GP', DATE '2026-07-01')` → `python3 -m story_engine.detector --season 2026; echo "exit=$?"` → want `exit=1`. Cleanup: `./run_pipeline.sh` (dbt rebuilds staging) |
| Secrets | `.env` — Discord webhook + `UPTIME_KUMA_PUSH_URL` (**single-quoted**) |
| Monitor | Uptime Kuma `192.168.1.54:3001` → `F1 Pipeline`, type **Push**, interval **89995s**, Discord notification bound |
| Manual run | `./run_pipeline.sh 2>&1 \| tail -20` |
| Cron-fidelity test | `env -i HOME=/root PATH=/usr/bin:/bin SHELL=/bin/sh /opt/f1-data-pipeline/run_pipeline.sh` |
| Next milestone | **Spa, round 10, Sun 2026-07-19 → unattended recap Mon 2026-07-20** |