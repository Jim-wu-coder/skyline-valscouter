# SkyLine ValScouter — Analytical & Engineering Methodology

## 1. GRID Feed State Reconstruction (`pipeline/grid_stream.py`)

GRID VALORANT event feeds are Zstandard-compressed JSON Lines (`events_{seriesId}_grid.jsonl.zst`) that expand 50–150× uncompressed. Our parser streams line-by-line without writing decompressed files to disk and enforces four formal invariants:

1. **Multi-Session Partitioning**: Every `grid-started-feed` envelope (or monotonic `sequenceNumber` reset) opens an isolated `SeriesSessionResult` so dual-session files (e.g. `2855006`) never leak state across sessions.
2. **ID-Keyed Partial State Merging**: When `includesFullState` is `false`, `seriesState` contains only mutated subtrees. Lists of objects containing `"id"` keys are merged by string ID while preserving absent fields and players.
3. **Explicit `!` Rollback Isolation**: Encountering `series-!started-game` records the rolled-back `game_id` and prunes all rounds, kills, abilities, and plants associated with abandoned/replayed maps.
4. **Validity & Parity Verification**: Only sessions ending with `seriesState.valid == true` enter downstream analytics. Our CLI verifies **0 score or `session_valid` mismatches** against official `meta/games.csv` across every parsed series.

---

## 2. 3D Spatial Ability Supplement & Raycast Projection (`pipeline/supplement.py`, `pipeline/analytics.py`)

GRID `player-used-ability` events join to `val-ability-supplements/{seriesId}.jsonl.zst` on `grid_event_id == events[].id`.

### Quality-Safe Coordinate Resolution
- `quality == "ok"`: uses `interpolated.position`, unit-normalized `interpolated.view`, and `interpolated.velocity`.
- `quality == "gap_exceeded"`: **never reads or uses `interpolated` coordinates** (which bridge a caster's death frame to the next round's spawn). Instead, it deterministically selects whichever of `frame_before` or `frame_after` has the smaller `|offset_ms|`.
- `quality == "missing_after"` / `"missing_before"`: uses the extrapolated/copied `interpolated` state with frame fallback.
- `quality == "missing_both"` or `in_grid == false`: excluded cleanly.
- **Sampling Cadence Detection**: Computes median `frame_after.offset_ms - frame_before.offset_ms` across `ok` casts per series, labeling `>= 600 ms` as `1Hz` (VCT Americas 2025) and `< 600 ms` as `5Hz` (Game Changers NA Split 2 2026 & Masters Toronto). Any fallback to default cadence or default economy tier is explicitly counted in `summary.audit_counters`.

### 3D Raycast & Ballistic Impact Estimation
Because landing coordinates are not present in raw feeds, SkyLine classifies abilities into physical archetypes and projects a 3D target point `(tx, ty, tz)` alongside elevation pitch `asin(view_z)`:
- **Projectile / Recon / Flash / Molly**: combines throw speed (`1,850 cm/s`) along unit `view` with caster momentum (`0.35 × velocity`) under gravity (`980 cm/s²`), clamped to realistic flight time `[0.45s, 2.1s]`.
- **Vision Control (Smokes / Walls)**: projects a horizontal-weighted directional ray (`1,350 cm`).
- **Mobility / Self Utility**: projects a short directional footprint (`550 cm`).

Casts are clustered over `(team, map, side, agent, ability, economy_tier, 9×9 spatial cell, 8-sector azimuth bin)` and scored for:
- **Round-Win Difference (`pp`)**: `(P(win | cluster cast) − P(win | team on map)) × 100` in percentage points above the team's map baseline.
- **15-Second Combat & Opening-Pick Conversion**: fraction of casts followed within `15.0s` by a team kill or opening pick.

---

## 3. Operator Economy & Fielding Profiler

To avoid post-buy accounting distortion (where remaining cash after buying a 4,700-credit Operator looks low), SkyLine snapshots each player's **pre-buy credits and carried inventory** at `round-started-freezetime`, then pairs it with freeze-end `inventory.items` at `round-ended-freezetime`:
- **Operator Fielding Rate (Eligible Rounds)**: `P(team fields >=1 Operator at freeze-end | >=1 player has >= 4,700 credits or carries an Operator)`. Because freeze-end possession includes new purchases, holdovers, and teammate transfers, all UI labels and briefs describe this metric as **Operator fielding / possession** rather than net new purchases, and report `op_carry_rounds` alongside `op_fielded_when_eligible / op_eligible_rounds`.
- **Cash-Only Pre-Buy Bank Tiers**: Each player-round is bucketed strictly by pre-buy cash (`pre_money`) at freezetime start — never net worth — so a cash-poor carrier (`pre_money < 3,900`, `carried_operator = True`) remains in the `< 3,900` cash tier while counting as an eligible Operator round.
- **Strictly Team & Map Public Aggregation (Zero Per-Person Rows)**: By default (`include_player_breakdown=False`), public real-data digests omit all per-person stat rows (`top_snipers = []`, `per_player_rows_published = 0`) and emit strictly team/map-level Counter-Briefs (zero individual player or agent targeting), aligning with Riot's aggregate-without-specific-players boundary. The clearly badged synthetic fixture (`web/data/synthetic_fixture.json`) demonstrates the per-player breakdown table schema (`op_fielded_when_eligible / eligible_rounds`, tracking transfers separately in `op_transfer_rounds`), and private local coaching runs may opt in via `--include-player-breakdown`.
- **Anti-Singleton Repeated Sightline Corridors (`n >= 2`) & Full Population Reconciliation**: Operator kills are grouped onto a coarse `4×4` origin-to-target cell grid. All singleton buckets (`< 2` kills) are counted across all valid focus-team profiles **before** applying per-profile display caps (`dropped_singleton_corridors: 86` corpus-wide; `displayed_profile_dropped_singletons: 62` across the 16 displayed profiles). Every post-focus-filter ability cast (`candidate_casts`) is dynamically reconciled against `joined_casts` (`joined_ok` + `gap_exceeded_fallbacks` + `missing_after_fallbacks` + `missing_before_fallbacks`) plus explicitly counted `excluded_no_supplement_casts` (`excluded_by_reason`), computing `unhandled_silent_fallbacks` dynamically rather than hardcoding zero.

---

## 4. Zero-Trademark Procedural Map Rendering

To honor `LICENSE.md` §7 (prohibiting Riot Games map textures and team logos), `web/canvas_renderer.js` renders every map procedurally from two compact, non-reconstructible aggregate layers:
1. A quantized `16×16` integer (`0..9`) engagement contour grid derived from normalized `map.bounds`.
2. Coarse bomb-plant site centroids (`Site A`, `Site B`, `Site C`) clustered via `6×6` peak merging.
