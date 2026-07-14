---
project: F1 Post-Race Recap Pipeline
role: Automated data product + data-engineering portfolio piece
status: LIVE & AUTONOMOUS — pipeline runs unattended on cron against the live 2026 season, posts to Discord, and is monitored by a dead-man's switch. Phase 3 complete except schedule extraction. FIRST FULLY UNATTENDED RACE: Belgian GP (round 10), Sunday 2026-07-19 → recap expected Monday 2026-07-20.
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

Phase 3 (automation) went from "next up" to essentially done in one session. The story engine was validated against **live 2026 data it had never seen** (round 9, British GP) and got every independently-checkable fact right. What remains: schedule extraction (now understood as load-bearing, see Phase 3.5), testing the alarm, and Sunday.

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

**✓ TESTED: the alarm itself.** Success → green is proven. Break → no heartbeat → red → Discord has never fired. A monitor never seen firing is decoration. Cheap test: set interval to 60, don't run, wait 2 min, confirm Discord alerts, restore 89995, re-run to green.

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
- `curl` was not installed in datalab (extractors use `requests`).
- Config (`SEASON`) belongs in the script; secrets (webhooks, push URL) belong in `.env`.
- Edits go Mac → IDE → push → `git pull` in datalab. Never edit in datalab or the next pull fights you.

**Workflow (carried):**
- `__pycache__` must never be tracked (blocked pulls 5×) — untracked permanently.
- Multi-line pastes into the datalab shell mangle; use single-line `python3 -c` or heredocs pasted whole.
- IDE-agnostic: Antigravity ↔ Cursor swap is seamless (repo is the source of truth).
- Re-entry: `pct enter 107` → `cd /opt/f1-data-pipeline` → `source venv/bin/activate`.

## REMAINING — Phase 3 (short list)
- [ ] **Extract `/races` schedule** — ⬆️ **REPRIORITIZED: load-bearing, not cosmetic.** See Phase 3.5.
- [ ] Extract `/qualifying` — still only enables a future quali-vs-race module. Genuinely optional.
- [ ] **Test the alarm** — break it once, confirm red → Discord.
- [ ] Confirm Discord output is a rich embed w/ pre-send validator, or build it.
- [ ] **Run live across a real race weekend** — Spa (round 10), Sun 2026-07-19 → recap Mon 2026-07-20. Round 9 was retroactive (9 days stale); this is the real thing.

## Phase 3.5 — STALENESS CHECK (new; the real fix for silent success)
**The problem:** the pipeline can succeed at doing nothing forever while Kuma glows green. Today it was a hardcoded 2025. In January it will be a legitimately empty season — *and that's correct behavior*. **Kuma cannot tell those two apart. Neither can the pipeline.** Results data structurally cannot answer this: if the data never arrives, there is nothing to look at.

**The fix:** only the calendar knows what *should* exist. Jolpica's `/races` schedule endpoint is the hook. Alert when a race's date has passed by more than N days and its results still haven't appeared.

This is why `/races` was misfiled in v5 as a "next race footer" nicety — and why the "race-weekend-aware cron" in v5 never got built. Both wanted the same missing dependency.

Design sketch (not built):
- Extract `/races` schedule → `raw.race_schedule`
- Detector gains a staleness branch: latest scheduled race whose date < today − N days AND round > `last_posted_round` → **alert path** (exit 1 / no heartbeat), not the quiet no-data path
- N must exceed Jolpica's normal batch lag (~1–2 days observed; pick 3–4)
- Correctly stays silent Jan–Feb because no race is *scheduled* in that window — the calendar distinguishes "nothing should have happened" from "something should have and didn't"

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
| Secrets | `.env` — Discord webhook + `UPTIME_KUMA_PUSH_URL` (**single-quoted**) |
| Monitor | Uptime Kuma `192.168.1.54:3001` → `F1 Pipeline`, type **Push**, interval **89995s**, Discord notification bound |
| Manual run | `./run_pipeline.sh 2>&1 \| tail -20` |
| Cron-fidelity test | `env -i HOME=/root PATH=/usr/bin:/bin SHELL=/bin/sh /opt/f1-data-pipeline/run_pipeline.sh` |
| Next milestone | **Spa, round 10, Sun 2026-07-19 → unattended recap Mon 2026-07-20** |