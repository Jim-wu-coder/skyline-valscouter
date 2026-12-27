# SkyLine ValScouter

**3D Utility Raycast Clustering, Operator Economy & Fielding Profiling, and 60-Second Counter-Strat Briefings for VALORANT & Game Changers**

Built for **Cloud9 × JetBrains: Sky's The Limit Hackathon 2026** (Category 1: VALORANT & Game Changers + Best AI-Powered Workflow Story).

---

## Core Capabilities

1. **Streaming GRID `.jsonl.zst` Engine (`pipeline/grid_stream.py`, `pipeline/supplement.py`)**
   - Streams Zstandard-compressed GRID feeds directly via Python 3.14+ `compression.zstd` (with `zstandard` fallback) without decompressing ~160 GB of raw JSONL to disk.
   - Enforces all five GRID data invariants — verified at **84 / 84 games (0 mismatches)** against official `meta/games.csv`:
     - Recursive ID-keyed merging of partial `seriesState` (`includesFullState: false`).
     - Explicit `!` rollback isolation (`series-!started-game` abandoned/replayed maps).
     - Strict multi-session partitioning (`grid-started-feed` / `sequenceNumber` resets such as `2855006`).
     - GRID `session_valid` enforcement (excluding invalidated series such as `2855902`).
     - Exact 3D spatial supplement alignment (`val-ability-supplements/{seriesId}.jsonl.zst`) with automatic `5Hz` (Game Changers / Masters) vs `1Hz` (VCT Americas 2025) cadence detection and **nearest-frame fallback that never uses `interpolated` coordinates for `quality == "gap_exceeded"`** (**81** safe fallbacks across **31,319** joined 3D casts).
2. **3D Utility Raycast Studio (`pipeline/analytics.py`, `web/canvas_renderer.js`)**
   - Projects caster 3D `{position, view, velocity}` through an archetype-aware ballistic / directional raycast model to estimate landing zones and elevation pitch angle (`asin(view.z)`).
   - Clusters repeatable lineups by `(team, map, side, agent, ability, economy tier, spatial cell, azimuth sector)` with **round-win difference (percentage points vs team map baseline)** and **15-second combat / opening-pick conversion**.
   - Renders on a **100% procedural zero-trademark tactical canvas** derived strictly from normalized `map.bounds`, coarse `16×16` engagement contours, and aggregated bomb-site centroids (zero Riot Games artwork or team logos).
3. **Operator Economy & Fielding Profiler**
   - Captures pre-buy cash and carried weapons at `round-started-freezetime` and freeze-end inventories at `round-ended-freezetime` to measure **Operator fielding rate when a player has 4,700+ credits or carries one** (fielding includes holdovers and teammate transfers; pre-buy bank tiers are classified strictly by pre-buy cash), Defense vs Attack possession rates, and Operator first-kill round-win conversion with exact sample counts.
   - Plots anti-collision **Repeated Operator Sightline Corridors (`n >= 2` kills)** using coarse `4×4` cell centers only (suppressing every singleton kill) and highlighting lanes that contain an early `<=25s` pick (solid crimson) versus late-round-only lanes (dashed amber). Public real-data digests omit all per-person stat rows (`0` individual player rows) and individual targeting; the clearly badged synthetic fixture (`web/data/synthetic_fixture.json`) demonstrates the per-player breakdown schema offline.
4. **60-Second Coach Timeout Brief & Zero-Leak Client-Side Loader**
   - Generates prioritized (`P1`/`P2`) counter-protocols tied 100% to visible Tab 1 clusters and exact eligible-round Operator fielding ratios (`op_fielded_when_eligible / op_eligible_rounds`), with Markdown copy and `.md` playbook export.
   - Pure static web app (`web/`) deployable directly to **GitHub Pages** with zero backend servers, zero external CDN requests, and 100% client-side `FileReader` custom JSON loading (zero data leaves the browser).

---

## Dataset Subset, Dependencies & Zero-Redistribution Setup

Per `stl-hackathon-2026-grid-starter/LICENSE.md`, **no raw GRID event files, ability supplements, derived row-level caches, or metadata CSVs are ever committed to this repository**.

```
hackathon-workspace/
├── grid_data_do_not_commit/
│   └── stl-hackathon-2026-grid-starter/   # Official GRID data clone (OUTSIDE project repo)
└── skyline-valscouter/                    # This repository (zero raw GRID files)
```

### Representative 36-Series Subset Used for the Bundled Demo Digest
The bundled demo digest (`web/data/demo_digest.json`, strictly team/map aggregates with `n >= 2` coarse `4×4` sightline corridors and `0` per-person stat rows) was generated from a 36-series sparse checkout of `cloud9esports/stl-hackathon-2026-grid-starter` (**84 games checked, 78 valid across 12 maps; the demo displays nine maps covering 69 games**):
- All **19** Cloud9 VCT Americas 2025 series (`1Hz`)
- All **9** Cloud9 GC Game Changers NA Split 2 2026 series (`5Hz`)
- **6** VALORANT Masters Toronto 2025 series (`5Hz`)
- **2** documented edge-case series (`2855006` dual-session and `2855902` invalidated)

The CLI works identically against either this 36-series sparse checkout or a full local clone of all 857 VALORANT series (optional `--include-player-breakdown` and `--include-player-names` are disabled by default and reserved strictly for private local coaching runs during the Hackathon Period).

### Prerequisites
- **Core streaming pipeline**: Python `3.14+` (uses stdlib `compression.zstd`) or Python `3.11–3.13` with `zstandard`.
- **Automated test & E2E screenshot verification**: `pytest`, `Pillow`, `playwright`, and a local Google Chrome / Chromium binary (`pip install pytest pillow playwright zstandard`).

### 1. Build Aggregate Digests Locally from `STL_DATA_DIR`

```bash
export STL_DATA_DIR="../grid_data_do_not_commit/stl-hackathon-2026-grid-starter"
python3 -m pipeline.build_scouting_digest \
  --out web/data/demo_digest.json \
  --synthetic-out web/data/synthetic_fixture.json
```

### 2. Launch the Static Studio Locally (or Deploy `web/` to GitHub Pages)

```bash
cd web && python3 -m http.server 8080
# Open http://127.0.0.1:8080/index.html
```

### 3. Run Full Automated Verification & Zero-Leak Gates

```bash
python3 scripts/verify_bundle_no_raw_events.py
pytest -v -W error
```

---

## JetBrains Air AI Workflow Story

After building the initial streaming parser, web studio, and baseline tests, we opened `skyline-valscouter` in **JetBrains Air (macOS desktop app)** connected to **Antigravity ACP** (`acp.json`) to codify the data-contract invariants in [`.junie/guidelines.md`](.junie/guidelines.md) and harden Stage 1 and OAuth/cookie hygiene verification. See **[`AI_SHOWCASE.md`](AI_SHOWCASE.md)** for real JetBrains Air screenshots, English translations, and [`METHODOLOGY.md`](METHODOLOGY.md) for mathematical details.

---

## License, Hackathon Data Scope & Riot Games Policy Boundary

- **MIT Original Code License**: The **MIT License** in [LICENSE](LICENSE) applies **strictly to original source code, documentation, and `web/data/synthetic_fixture.json` authored for SkyLine ValScouter — NOT to proprietary GRID match data** (see [NOTICE.md](NOTICE.md) for the full GRID Data License boundary and third-party trademark notices).
- **GRID Hackathon Data License Scope (`stl-hackathon-2026-grid-starter/LICENSE.md` §§2, 4(b), 6, 7)**: Historical pro-esports GRID broadcast feeds provided directly by Cloud9/GRID are processed strictly for building, testing, demonstrating, and judging this Cloud9 × JetBrains Hackathon Category 1 post-match coaching prototype during the Hackathon Period only. `web/data/demo_digest.json` (`< 100 KB`) contains strictly team/map aggregate statistics (`n >= 2` coarse `4×4` sightline bins, `0` raw or reconstructible events, `0` per-person stat rows). Public demonstration of GRID-derived aggregates ceases at the end of the Hackathon Period per §6 unless written organizer permission is granted.
- **Riot Games General Policies & VALORANT Developer Policy Scope**: SkyLine ValScouter uses **zero Riot Games Developer APIs**, **zero Riot Client/LCU APIs**, and **zero Riot artwork or logos**. It is strictly a **historical post-match pro-esports coaching review prototype** (NOT a live or ranked matchmaking pre-match opponent scouting tool), and its public real-data demo publishes **strictly team and map aggregate statistics without any specific players (`0` per-person rows, `0` individual targeting)** — matching Riot's aggregate-without-specific-players boundary — while showcasing the per-player table schema exclusively on `web/data/synthetic_fixture.json` (badged `SYNTHETIC DEMO DATA ONLY`). Any future live consumer product, public per-player statistics, or Riot API integration would require prior Riot Developer Portal product registration and Riot Sign On opt-in.
- Match data is provided by GRID.

> SkyLine ValScouter isn't endorsed by Riot Games and doesn't reflect the views or opinions of Riot Games or anyone officially involved in producing or managing Riot Games properties. Riot Games, and all associated properties are trademarks or registered trademarks of Riot Games, Inc.
