# JetBrains Air / Junie Project Guidelines — SkyLine ValScouter

These guidelines govern all AI coding agents working on **SkyLine ValScouter** for the *Sky's The Limit 2026: Cloud9 × JetBrains Hackathon*.

## 1. Strict GRID Data Zero-Redistribution & Anti-Singleton Contract (P0 — Never Violate)
- Raw GRID match feeds (`*.jsonl.zst`, `*.zst`, `*.jsonl`), ability supplements, derived caches (`*.parquet`, `*.sqlite`, `*.duckdb`), and copies of `meta/*.csv` or `series.csv` are **proprietary** and **must NEVER be placed inside or committed to this repository**.
- Always read GRID data from the external local clone referenced by `STL_DATA_DIR` (default `../stl-hackathon-2026-grid-starter` or `../grid_data_do_not_commit/stl-hackathon-2026-grid-starter`).
- Bundled demo outputs in `web/data/demo_digest.json` must remain strictly `< 100 KB`, contain `0` NaN/Infinity values, contain `0` raw GRID event keys (`events`, `grid_event_id`, `seriesState`, `occurredAt`), suppress singleton sightline kills (`kills >= 2`, coarse `4×4` cell centers only), and omit all per-person stat rows and targeted individual briefs (`aggregation_scope == "team_map_only"`, `per_player_rows_published == 0`).
- Never load or commit Riot Games / VALORANT official logos, map textures, agent portraits, or Cloud9/JetBrains/GRID trademarked images. All map visuals must remain procedural canvas renderings from normalized `map.bounds`.

## 2. Five Mandatory GRID Streaming Invariants
1. **Partial State Merging**: When `includesFullState` is `false`, merge `seriesState` recursively by string `id` without deleting absent fields or list items (`pipeline/grid_stream.py`).
2. **Explicit `!` Rollbacks**: Drop games rolled back by `series-!started-game` before counting rounds, kills, or utility casts.
3. **Multi-Session Isolation**: Split feed sessions whenever `grid-started-feed` fires or `sequenceNumber` resets (e.g., series `2855006`).
4. **Validity Filtering**: Exclude `session_valid == false` sessions (e.g., series `2855902`) and maintain **0 mismatches** against `meta/games.csv`.
5. **`gap_exceeded` Nearest-Frame Fallback**: Never read or use `interpolated` coordinates for `quality == "gap_exceeded"` ability supplement casts; always fall back to whichever of `frame_before`/`frame_after` has smaller `abs(offset_ms)` (`pipeline/supplement.py`).

## 3. Cross-Tab Product & Verification Contract
- Counter-Strat Briefs (`_generate_counter_briefs`) must reference **only** clusters exported to Tab 1 (`exported_clusters_by_tm`), report utility win differences in percentage points (`pp`) vs team map baseline, and print Operator fielding ratios strictly as `op_fielded_when_eligible / op_eligible_rounds` ("fields an Operator when a player has 4,700+ credits or carries one").
- Before any commit, run both gates and require **100% PASS with 0 warnings**:
  ```bash
  python3 scripts/verify_bundle_no_raw_events.py
  pytest -v -W error
  ```
- Never commit secrets, OAuth tokens, API keys, HTTP cookies, or local `.env` files (including inside `.junie/` or `.air/`).
