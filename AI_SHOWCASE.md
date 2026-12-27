# AI Workflow Story — Building SkyLine ValScouter with JetBrains Air

> **Bonus Prize Target**: *Best AI-Powered Workflow Story* (`$1,000`)
> **Primary Tooling**: **JetBrains Air (macOS desktop app)** + **Agent Client Protocol (ACP)** (`Antigravity ACP` via `acp.json`) + **`.junie/guidelines.md`** + **Cross-Model Independent Blind Audits**

---

## 1. Chronological Engineering Workflow & Contract-First Guardrails

Our engineering workflow progressed in four clear phases — combining deterministic Python/Canvas engineering, cross-model blind audits, and a live **JetBrains Air** agent session:

1. **Hour-0 Feasibility Audit & Initial Build**: Before writing code, we reviewed the official Devpost rules and `cloud9esports/stl-hackathon-2026-grid-starter` (`AGENTS.md`, `README.md`, `LICENSE.md`, `val-ability-supplements/README.md`). We then built the streaming `.jsonl.zst` parser, 3D raycast clusterer, Operator profiler, pure-static web studio, and the initial 12 automated tests.
2. **First Cross-Model Blind Audit (P1 Fixes)**: An independent read-only audit (`Gemini Carbon`) caught three P1 issues — orphaned Tab 3 cluster references, an Operator ratio denominator mismatch, and Lotus canvas/viewport collisions. We resolved all three and added automated cross-tab parity and Playwright bounding-box regression tests (reaching 13 tests).
3. **JetBrains Air + Antigravity ACP Hardening Session**: With the parser, web studio, and 13 tests in place, we opened `skyline-valscouter` in **JetBrains Air (macOS desktop app)**, connected our local **Antigravity ACP** agent via Air's native Agent Client Protocol (`acp.json`), codified all five GRID data invariants and zero-redistribution rules into [`.junie/guidelines.md`](.junie/guidelines.md), and ran a live Air Agent Session to harden `scripts/verify_bundle_no_raw_events.py` (Stage 1 submission checks + OAuth/cookie secret scanning across tracked files including `.junie/` and `.air/`) and add two dedicated compliance tests (15 tests).
4. **Final Blind Audits (P0 & P1 Hardening + Clean Publication History)**: Independent blind audits (`GPT-6.3-Astra`) caught singleton (`n = 1`) sightline corridors, carrier cash-tier classification, pre-cap singleton & dynamic residual reconciliation, and public per-person player profiling scope. We enforced `4×4` `min_observations >= 2` corridors, cash-only pre-buy bank tiers, strictly team/map-only public real exports (`0` per-person rows and `0` targeted individual briefs, moving the per-player table preview solely to the synthetic fixture), dynamic `candidate_casts` reconciliation, git-tracked `.junie/` checks, and rebuilt a **clean publication Git history** (archiving pre-sanitize history locally outside the public repository) so no pre-sanitization singleton or per-person blobs remain reachable.

| GRID / Hackathon Trap | Silent Failure Without Guardrails | Mechanical Contract Enforced |
|---|---|---|
| **1. Partial `seriesState` (`includesFullState: false`)** | Overwriting full state erases unmentioned players, economy, or map metadata | Recursive ID-keyed merge (`pipeline/grid_stream.py`) + unit test `test_partial_state_merge_preserves_unmentioned_fields` |
| **2. Explicit `!` Rollback Events (`series-!started-game`)** | Abandoned/replayed maps pollute team scores and round counts | Track `rolled_back_game_ids` and prune abandoned maps + `test_rollback_event_drops_abandoned_game_and_events` |
| **3. Multi-Session Feeds (`2855006`) & Invalid Feeds (`2855902`)** | Mixing two feed sessions or counting `session_valid == false` corrupts match records | Partition on `grid-started-feed` / `sequenceNumber` resets; verify **84 / 84 games (0 mismatches)** against `meta/games.csv` |
| **4. `gap_exceeded` 3D Supplement Casts** | Using `interpolated` on death-boundary casts draws phantom cross-round ghost coordinates | Hard invariant: never reads or uses `interpolated` coordinates for `gap_exceeded`; selects nearest `abs(offset_ms)` frame (**81 safe fallbacks** across 31,319 real 3D casts) |
| **5. Zero Redistribution, Anti-Singleton & Trademarks** | Committing raw GRID files, exposing single-kill endpoints, or loading Riot/Cloud9 assets risks disqualification | External `STL_DATA_DIR`, fail-closed `git rev-list --all --objects` raw & singleton scanner (`kills >= 2`, coarse `4×4` cell centers), `<100 KB` digest budget, procedural `map.bounds` canvas |

---

## 2. Live JetBrains Air Hardening Session (Authentic Captures)

After building the core parser, static web studio, and 13 baseline tests, we opened `skyline-valscouter` in **JetBrains Air (macOS desktop app)** with [`.junie/guidelines.md`](.junie/guidelines.md) and **Antigravity ACP** configured via Air's native `Add ACP Agent...` workflow (`acp.json`).

### Step A — Dispatching the Stage 1 Compliance & Secret-Scan Task in JetBrains Air
In JetBrains Air's task workspace (`skyline-valscouter` on `main`), we prompted the connected `Antigravity ACP` agent to read `.junie/guidelines.md`, extend `scripts/verify_bundle_no_raw_events.py` with Stage 1 documentation/config checks and OAuth/cookie secret scanning across `.junie/` and `.air/`, and run the verification suite:

![JetBrains Air Task Prompt on skyline-valscouter](docs/images/air_01_task_prompt.png)

### Step B — Live Agent Execution & Workspace Inspection
JetBrains Air streamed the agent's repository inspection alongside the live project file tree:

![JetBrains Air Live Agent Session Analyzing Repository](docs/images/air_02_agent_execution.png)

### Step C — Built-In Unified Diff Review & Agent Test Summary
Inside JetBrains Air's **Task Changes** panel, we inspected the unified diff (`scripts/verify_bundle_no_raw_events.py` `+162 -29`, `tests/test_zero_leak_and_hygiene.py` `+74 -3`) right beside the agent's test summary on the left pane (originally committed on the pre-sanitize local branch as `9348101` before final publication history sanitization removed early singleton digest blobs):

![JetBrains Air Unified Diff Review and Agent Test Summary](docs/images/air_03_diff_and_tests.png)

> **English Translation of the Chinese Agent Summary Visible in the Left Pane of `air_03_diff_and_tests.png`**:
> - *`tests/test_zero_leak_and_hygiene.py`: Added `test_stage1_compliance_enforces_docs_and_jetbrains_config` and `test_oauth_and_cookie_scanner_detects_leaks_and_covers_agent_dirs` to verify Stage 1 failure on missing docs/empty config, OAuth token & HTTP cookie detection, and scan coverage of `.junie/` and `.air/`.*
> - *Verification Results: (1) `../.venv/bin/python scripts/verify_bundle_no_raw_events.py` — EXIT 0 (PASS): `ZERO-LEAK / HYGIENE / STAGE 1 GATE PASSED`; (2) `../.venv/bin/pytest -v -W error` — EXIT 0 (`15 passed in 6.92s, 0 warnings`: `test_analytics_and_fuzz.py` 4/4, `test_e2e_browser.py` 1/1, `test_grid_invariants.py` 6/6, `test_zero_leak_and_hygiene.py` 4/4).*

*(Disclosure: JetBrains Air connected to our local Antigravity ACP agent over Air's native ACP support rather than JetBrains cloud Junie sessions. Screenshots show the local Air workspace UI, task summary, and unified diff; they do not independently prove external account state or billing.)*

---

## 3. End-to-End Mechanical Verification Summary

| Verification Gate | Command / Tool | Verified Result |
|---|---|---|
| Real GRID `meta/games.csv` Parity | `python3 -m pipeline.build_scouting_digest` | **84 games checked (0 mismatches), 78 valid across 12 maps; demo displays 9 maps covering 69 games** across 36 streamed `.jsonl.zst` series (33 valid: 18 `5Hz` / 15 `1Hz`, 31,319 joined 3D casts of 31,355 candidates, 36 excluded missing supplement entries, 81 `gap_exceeded` fallbacks, 3 `missing_after`, 0 residual) |
| Fail-Closed Zero-Leak, Anti-Singleton & Stage 1 Gate | `python3 scripts/verify_bundle_no_raw_events.py` | **PASS** (`0` raw GRID files, `0` singleton `n=1` sightline corridors, & `0` per-person stat rows or targeted individual briefs across working tree and full sanitized git history, `<100 KB` bundle, `0` OAuth/cookie/API secrets, full Riot legal notice, git-tracked `.junie/guidelines.md`) |
| Full Unit, Fuzz & Headless Chrome E2E Suite | `pytest -v -W error` | **18 / 18 PASSED (0 warnings)** — includes cash-poor carrier tier, carry/holdover/transfer, saturated pre-cap singleton & dynamic cast reconciliation tests, `n >= 2` coarse `4×4` corridor & `0` per-person row assertions, and incognito Chrome E2E (`HTTP 200`, `0` console/page/request errors, `0` canvas collisions, `0` clipped rows) |
