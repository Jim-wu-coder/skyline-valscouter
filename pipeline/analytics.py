"""Core tactical analytics engine for SkyLine ValScouter.

Three domain pillars tailored to Cloud9 x JetBrains Category 1 (VALORANT & Game Changers):
  1. 3D Utility Raycast Clustering (spatial cast centroids + 3D ballistic/ray projection +
     pitch elevation + 15-second First-Kill & Round-Win Lift).
  2. Operator Economy Profiler (bank-tier conditional buy probability, Attacker vs Defender
     frequency, first-kill conversion rate, player tendencies, and early-25s sightline corridors).
  3. Tactical Counter-Strat Briefing Generator (quantitative timeout counter-protocols).
"""

from __future__ import annotations

import datetime as dt
import math
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Any

from .grid_stream import GameSummary
from .supplement import ResolvedCast3D, SupplementBundle

# Categorize abilities for 3D raycast / ballistic projection distance (in cm, 1 unit = 1 cm)
_PROJECTILE_HINTS = (
    "recon",
    "bolt",
    "dart",
    "flash",
    "grenade",
    "molly",
    "swarm",
    "snake-bite",
    "incendiary",
    "aftershock",
    "haunt",
    "seize",
    "prowler",
    "mosh",
    "dizzy",
    "wingman",
    "paint-shells",
    "boom-bot",
    "hot-hands",
    "curveball",
    "fragment",
    "zero-point",
    "guided-salvo",
    "special-delivery",
    "stealth-drone",
    "nova-pulse",
    "paranoia",
    "blindside",
    "leer",
    "sonic-sensor",
    "gravnet",
    "barrier-mesh",
)
_SMOKE_WALL_HINTS = (
    "smoke",
    "screen",
    "cloud",
    "orb",
    "wall",
    "cascade",
    "high-tide",
    "cove",
    "dark-cover",
    "ruse",
    "nebula",
    "sky-smoke",
    "toxic-screen",
    "poison-cloud",
    "shear",
    "blaze",
    "fast-lane",
    "arc-rose",
)
_MOBILITY_SELF_HINTS = (
    "tailwind",
    "updraft",
    "dash",
    "high-gear",
    "teleport",
    "gatecrash",
    "shrouded-step",
    "rendezvous",
    "dismiss",
    "devour",
    "overdrive",
    "heal",
    "stim",
    "satchel",
)

BANK_TIERS = (
    ("lt_3900", "< 3,900"),
    ("3900_4699", "3,900 – 4,699"),
    ("4700_5999", "4,700 – 5,999"),
    ("gte_6000", ">= 6,000"),
)


def classify_bank_tier(pre_buy_credits: float) -> str:
    if not math.isfinite(pre_buy_credits) or pre_buy_credits < 3900.0:
        return "lt_3900"
    if pre_buy_credits < 4700.0:
        return "3900_4699"
    if pre_buy_credits < 6000.0:
        return "4700_5999"
    return "gte_6000"


def classify_ability_archetype(ability_id: str, slot: str) -> str:
    ab = (ability_id or "").lower()
    if any(tok in ab for tok in _SMOKE_WALL_HINTS):
        return "vision_control"
    if any(tok in ab for tok in _PROJECTILE_HINTS):
        return "projectile_info"
    if any(tok in ab for tok in _MOBILITY_SELF_HINTS):
        return "mobility_self"
    if slot == "GRENADE":
        return "projectile_info"
    if slot == "ULTIMATE":
        return "ultimate"
    return "tactical_cast"


def normalize_xy(
    x: float,
    y: float,
    bounds: dict[str, dict[str, float]],
) -> tuple[float, float]:
    """Normalize GRID world coordinates (cm) into [0.02, 0.98] using map.bounds."""
    mn = bounds.get("min") or {}
    mx = bounds.get("max") or {}
    min_x = float(mn.get("x", -10000.0))
    min_y = float(mn.get("y", -10000.0))
    max_x = float(mx.get("x", 10000.0))
    max_y = float(mx.get("y", 10000.0))
    span_x = max(max_x - min_x, 1.0)
    span_y = max(max_y - min_y, 1.0)
    nx = (x - min_x) / span_x
    ny = (y - min_y) / span_y
    return (
        max(0.01, min(0.99, nx)),
        max(0.01, min(0.99, ny)),
    )


def project_3d_raycast(cast: ResolvedCast3D) -> tuple[float, float, float, float]:
    """Estimate 3D utility landing/target point (tx, ty, tz) and pitch angle (deg) from 3D cast state.

    Uses the supplement's exact 3D position, unit aim vector `view`, and player `velocity`:
      - `projectile_info`: ballistic flight approximation combining initial throw speed (~1850 cm/s)
        with caster velocity and gravity (980 cm/s^2) clamped to realistic map travel time [0.45s, 2.2s].
      - `vision_control`: mid-range directional raycast (~1350 cm) scaled by horizontal aim projection.
      - `mobility_self`: short directional vector (~550 cm).
      - `ultimate` / `tactical_cast`: medium raycast (~1050 cm).
    """
    archetype = classify_ability_archetype(cast.ability, cast.slot)
    vz_clamped = max(-1.0, min(1.0, cast.view_z))
    pitch_deg = math.degrees(math.asin(vz_clamped))

    if archetype == "projectile_info":
        throw_speed = 1850.0
        vx = throw_speed * cast.view_x + 0.35 * cast.vel_x
        vy = throw_speed * cast.view_y + 0.35 * cast.vel_y
        vz = throw_speed * cast.view_z + 0.25 * cast.vel_z
        # Approximate flight time until returning to caster ground plane (clamped)
        g = 980.0
        t_flight = (vz + math.sqrt(max(vz * vz + 2.0 * g * 140.0, 1.0))) / g
        t_flight = max(0.45, min(2.1, t_flight))
        tx = cast.pos_x + vx * t_flight
        ty = cast.pos_y + vy * t_flight
        tz = cast.pos_z + vz * t_flight - 0.5 * g * t_flight * t_flight
        return tx, ty, tz, pitch_deg

    if archetype == "vision_control":
        dist = 1350.0
    elif archetype == "mobility_self":
        dist = 550.0
    else:
        dist = 1050.0

    # Horizontal projection length tempered by steep vertical look angles
    horiz_scale = max(0.35, math.sqrt(max(0.0, 1.0 - vz_clamped * vz_clamped)))
    tx = cast.pos_x + cast.view_x * dist * (0.65 + 0.35 * horiz_scale)
    ty = cast.pos_y + cast.view_y * dist * (0.65 + 0.35 * horiz_scale)
    tz = cast.pos_z + cast.view_z * dist * 0.5
    return tx, ty, tz, pitch_deg


def _safe_round(val: float, digits: int = 4) -> float:
    if not math.isfinite(val):
        return 0.0
    return round(float(val), digits)


def _sector_label(nx: float, ny: float) -> str:
    col = "West" if nx < 0.35 else ("Mid" if nx <= 0.65 else "East")
    row = "North" if ny < 0.35 else ("Center" if ny <= 0.65 else "South")
    if col == "Mid" and row == "Center":
        return "Mid-Control"
    return f"{row}-{col}"


def _derive_plant_zones(points: list[tuple[float, float]]) -> list[dict[str, Any]]:
    """Cluster normalized bomb-plant coordinates into 2-3 coarse site centroids without raw coords."""
    if not points:
        return []
    # Coarse 6x6 binning to find distinct site peaks
    bins: dict[tuple[int, int], list[tuple[float, float]]] = defaultdict(list)
    for nx, ny in points:
        bx = min(5, max(0, int(nx * 6)))
        by = min(5, max(0, int(ny * 6)))
        bins[(bx, by)].append((nx, ny))

    sorted_bins = sorted(bins.items(), key=lambda kv: len(kv[1]), reverse=True)
    zones: list[dict[str, Any]] = []
    for _, pts in sorted_bins:
        cx = sum(p[0] for p in pts) / len(pts)
        cy = sum(p[1] for p in pts) / len(pts)
        # Merge into existing zone if within 0.22 normalized radius
        merged = False
        for z in zones:
            if math.hypot(z["nx"] - cx, z["ny"] - cy) < 0.22:
                tot = z["count"] + len(pts)
                z["nx"] = (z["nx"] * z["count"] + cx * len(pts)) / tot
                z["ny"] = (z["ny"] * z["count"] + cy * len(pts)) / tot
                z["count"] = tot
                merged = True
                break
        if not merged:
            zones.append({"nx": cx, "ny": cy, "count": len(pts)})
        if len(zones) >= 3:
            break

    zones.sort(key=lambda z: z["nx"])
    labels = ["Site A", "Site B", "Site C"]
    total = max(sum(z["count"] for z in zones), 1)
    out = []
    for idx, z in enumerate(zones):
        out.append(
            {
                "label": labels[idx] if idx < len(labels) else f"Site {idx + 1}",
                "nx": _safe_round(z["nx"], 3),
                "ny": _safe_round(z["ny"], 3),
                "share": _safe_round(z["count"] / total, 3),
            }
        )
    return out


@dataclass
class SeriesMetadata:
    series_id: str
    event: str
    circuit: str  # 'VCT Americas' | 'Game Changers' | 'Masters' | 'Other'
    teams_label: str


def infer_circuit(event_name: str) -> str:
    ev = (event_name or "").lower()
    if "game changers" in ev:
        return "Game Changers"
    if "masters" in ev:
        return "VCT Masters"
    if "vct americas" in ev:
        return "VCT Americas"
    return "Pro Circuit"


def build_aggregate_digest(
    games: list[GameSummary],
    supplements_by_series: dict[str, SupplementBundle],
    series_meta: dict[str, SeriesMetadata],
    *,
    source_mode: str = "real_grid_aggregate",
    focus_teams: set[str] | None = None,
    max_clusters_per_team_map: int = 12,
    max_corridors_per_team_map: int = 6,
    min_corridor_kills: int = 2,
    anonymize_players: bool = True,
    include_player_breakdown: bool = False,
) -> dict[str, Any]:
    """Compute the full SkyLine ValScouter aggregate digest from validated GRID GameSummaries."""
    valid_games = [g for g in games if g.session_valid]

    # Map topology accumulators (coarse 16x16 engagement grid + bomb-plant zones)
    GRID_N = 16
    CORRIDOR_GRID_N = 4  # Coarse 4x4 spatial cell centers only (zero single-kill coordinate exposure)
    map_bounds_by_name: dict[str, dict[str, dict[str, float]]] = {}
    map_density_grid: dict[str, list[list[int]]] = {}
    map_plant_pts: dict[str, list[tuple[float, float]]] = defaultdict(list)
    map_game_counts: Counter[str] = Counter()

    # Team registry & baseline round win rate
    team_meta: dict[str, dict[str, Any]] = {}
    team_map_rounds: dict[tuple[str, str], dict[str, int]] = defaultdict(lambda: {"played": 0, "won": 0})

    # Utility cluster buckets: key = (team_id, map_name, side, agent, ability, econ_tier, cx_bin, cy_bin, dir_bin)
    util_buckets: dict[tuple[Any, ...], dict[str, Any]] = {}

    # Operator economy accumulators per (team_id, map_name)
    op_stats: dict[tuple[str, str], dict[str, Any]] = {}

    def _ensure_op(tid: str, tname: str, mname: str) -> dict[str, Any]:
        key = (tid, mname)
        if key not in op_stats:
            op_stats[key] = {
                "team_id": tid,
                "team_name": tname,
                "map": mname,
                "total_rounds": 0,
                "attack_rounds": 0,
                "defense_rounds": 0,
                "op_rounds": 0,
                "op_attack_rounds": 0,
                "op_defense_rounds": 0,
                "op_eligible_rounds": 0,  # rounds where >=1 player had pre_money >= 4700 or carried op
                "op_fielded_when_eligible": 0,
                "op_carry_rounds": 0,
                "bank_tiers": {k: {"eligible_players": 0, "op_players": 0} for k, _ in BANK_TIERS},
                "op_fk_rounds": 0,
                "op_fk_wins": 0,
                "op_nofk_rounds": 0,
                "op_nofk_wins": 0,
                "op_total_kills": 0,
                "op_early_kills": 0,  # <= 25s post freezetime
                "players": defaultdict(
                    lambda: {
                        "name": "",
                        "op_rounds": 0,
                        "eligible_rounds": 0,
                        "op_fielded_when_eligible": 0,
                        "op_carry_rounds": 0,
                        "op_transfer_rounds": 0,
                        "op_kills": 0,
                        "op_first_kills": 0,
                        "agents": Counter(),
                    }
                ),
                "corridor_buckets": defaultdict(
                    lambda: {
                        "count": 0,
                        "early_count": 0,
                        "fk_count": 0,
                        "side": Counter(),
                    }
                ),
            }
        return op_stats[key]

    total_rounds_processed = 0
    candidate_casts = 0
    total_casts_joined = 0
    joined_ok_casts = 0
    total_gap_fallbacks = 0
    missing_after_fallbacks = 0
    missing_before_fallbacks = 0
    excluded_no_supplement_casts = 0
    excluded_by_reason: Counter[str] = Counter()
    economy_backfills_resolved = 0
    total_kills_processed = 0
    default_cadence_fallbacks = 0
    default_economy_fallbacks = 0
    missing_supplement_games = 0
    dropped_singleton_corridors = 0
    series_seen: set[str] = set()
    hz_series_counts: Counter[str] = Counter()

    for game in valid_games:
        series_seen.add(game.series_id)
        mname = game.map_name
        if not mname or mname == "unknown":
            continue
        bounds = game.map_bounds
        if not bounds or "min" not in bounds or "max" not in bounds:
            continue
        map_bounds_by_name[mname] = bounds
        map_game_counts[mname] += 1
        grid = map_density_grid.setdefault(mname, [[0] * GRID_N for _ in range(GRID_N)])

        supp = supplements_by_series.get(game.series_id)
        if supp is None:
            missing_supplement_games += 1
            default_cadence_fallbacks += 1
            hz_label = "1Hz"
        else:
            if supp.cadence_defaulted:
                default_cadence_fallbacks += 1
            hz_label = supp.sampling_rate_label
        smeta = series_meta.get(game.series_id)
        circuit = smeta.circuit if smeta else "Pro Circuit"

        # Register teams
        for t in game.teams:
            tid = t["id"]
            tname = t["name"]
            if not tid:
                continue
            tm = team_meta.setdefault(
                tid,
                {
                    "team_id": tid,
                    "team_name": tname,
                    "circuits": Counter(),
                    "series_ids": set(),
                    "games": 0,
                    "maps": Counter(),
                    "hz_modes": Counter(),
                },
            )
            tm["team_name"] = tname or tm["team_name"]
            tm["circuits"][circuit] += 1
            tm["series_ids"].add(game.series_id)
            tm["games"] += 1
            tm["maps"][mname] += 1
            tm["hz_modes"][hz_label] += 1

        # Plants -> map topology
        for pl in game.plants:
            nx, ny = normalize_xy(pl.x, pl.y, bounds)
            map_plant_pts[mname].append((nx, ny))

        # Index kills per round for 15-second utility impact lookup & Op sightlines
        kills_by_round: dict[int, list[Any]] = defaultdict(list)
        for k in game.kills:
            total_kills_processed += 1
            kills_by_round[k.round_number].append(k)
            # Update coarse engagement density grid (both killer and victim)
            for px, py in ((k.killer_x, k.killer_y), (k.victim_x, k.victim_y)):
                nx, ny = normalize_xy(px, py, bounds)
                gx = min(GRID_N - 1, max(0, int(nx * GRID_N)))
                gy = min(GRID_N - 1, max(0, int(ny * GRID_N)))
                grid[gy][gx] += 1

        # Process rounds for baseline win rates & Operator Economy Profiler
        for rnum, snap in game.rounds.items():
            total_rounds_processed += 1
            round_kills = kills_by_round.get(rnum, [])
            for tid, tst in snap.team_states.items():
                tname = tst["team_name"]
                if focus_teams and tname not in focus_teams and tid not in focus_teams:
                    continue
                side = tst["side"]
                won = snap.winner_team_id == tid
                team_map_rounds[(tid, mname)]["played"] += 1
                if won:
                    team_map_rounds[(tid, mname)]["won"] += 1

                op = _ensure_op(tid, tname, mname)
                op["total_rounds"] += 1
                if side == "attacker":
                    op["attack_rounds"] += 1
                elif side == "defender":
                    op["defense_rounds"] += 1

                team_has_op = False
                team_op_eligible = False
                team_carried_op = False
                for pl in tst["players"]:
                    # Pre-buy bank tier is classified STRICTLY by pre-buy cash (pre_money),
                    # never net worth, so cash-poor Operator carriers remain in their true cash tier.
                    pre_cash = float(pl["pre_money"])
                    btier = classify_bank_tier(pre_cash)
                    op["bank_tiers"][btier]["eligible_players"] += 1
                    if pl["has_operator"]:
                        op["bank_tiers"][btier]["op_players"] += 1
                        team_has_op = True

                    is_pl_eligible = pre_cash >= 4700.0 or bool(pl["carried_operator"])
                    if is_pl_eligible:
                        team_op_eligible = True
                    if pl["carried_operator"] and pl["has_operator"]:
                        team_carried_op = True

                    pstat = op["players"][pl["id"]]
                    pstat["name"] = pl["name"]
                    if is_pl_eligible:
                        pstat["eligible_rounds"] += 1
                    if pl["has_operator"]:
                        pstat["op_rounds"] += 1
                        if is_pl_eligible:
                            pstat["op_fielded_when_eligible"] += 1
                        else:
                            pstat["op_transfer_rounds"] += 1
                        if pl["carried_operator"]:
                            pstat["op_carry_rounds"] += 1
                        if pl["agent"]:
                            pstat["agents"][pl["agent"]] += 1

                if team_op_eligible:
                    op["op_eligible_rounds"] += 1
                    if team_has_op:
                        op["op_fielded_when_eligible"] += 1
                if team_carried_op:
                    op["op_carry_rounds"] += 1

                if team_has_op:
                    op["op_rounds"] += 1
                    if side == "attacker":
                        op["op_attack_rounds"] += 1
                    elif side == "defender":
                        op["op_defense_rounds"] += 1

                    # Check Operator kills & first kills in this round
                    team_op_fk = False
                    for rk in round_kills:
                        if rk.killer_team_id == tid and rk.weapon == "operator":
                            op["op_total_kills"] += 1
                            if rk.elapsed_round_s <= 25.0:
                                op["op_early_kills"] += 1
                            pstat = op["players"][rk.killer_id]
                            pstat["name"] = rk.killer_name or pstat["name"]
                            pstat["op_kills"] += 1
                            if rk.is_first_kill:
                                team_op_fk = True
                                pstat["op_first_kills"] += 1

                            # Aggregate Op kill sightline corridor on coarse 4x4 grid (cell centers only!)
                            knx, kny = normalize_xy(rk.killer_x, rk.killer_y, bounds)
                            vnx, vny = normalize_xy(rk.victim_x, rk.victim_y, bounds)
                            ox = min(CORRIDOR_GRID_N - 1, max(0, int(knx * CORRIDOR_GRID_N)))
                            oy = min(CORRIDOR_GRID_N - 1, max(0, int(kny * CORRIDOR_GRID_N)))
                            tx_bin = min(CORRIDOR_GRID_N - 1, max(0, int(vnx * CORRIDOR_GRID_N)))
                            ty_bin = min(CORRIDOR_GRID_N - 1, max(0, int(vny * CORRIDOR_GRID_N)))
                            ckey = (ox, oy, tx_bin, ty_bin)
                            cb = op["corridor_buckets"][ckey]
                            cb["count"] += 1
                            if rk.elapsed_round_s <= 25.0:
                                cb["early_count"] += 1
                            if rk.is_first_kill:
                                cb["fk_count"] += 1
                            cb["side"][rk.killer_side] += 1

                    if team_op_fk:
                        op["op_fk_rounds"] += 1
                        if won:
                            op["op_fk_wins"] += 1
                    else:
                        op["op_nofk_rounds"] += 1
                        if won:
                            op["op_nofk_wins"] += 1

        # Process 3D Utility Raycast Clusters (join GRID ability events to supplement)
        if supp is None:
            for ab_ev in game.abilities:
                if focus_teams and ab_ev.team_name not in focus_teams and ab_ev.team_id not in focus_teams:
                    continue
                candidate_casts += 1
                excluded_no_supplement_casts += 1
                excluded_by_reason["missing_series_supplement"] += 1
            continue
        for ab_ev in game.abilities:
            if focus_teams and ab_ev.team_name not in focus_teams and ab_ev.team_id not in focus_teams:
                continue
            candidate_casts += 1
            cast3d = supp.by_event_id.get(ab_ev.grid_event_id)
            if cast3d is None:
                excluded_no_supplement_casts += 1
                excluded_by_reason["no_supplement_entry"] += 1
                continue
            total_casts_joined += 1
            if cast3d.quality == "ok":
                joined_ok_casts += 1
            elif cast3d.quality == "gap_exceeded":
                total_gap_fallbacks += 1
            elif cast3d.quality == "missing_after":
                missing_after_fallbacks += 1
            elif cast3d.quality == "missing_before":
                missing_before_fallbacks += 1

            cnx, cny = normalize_xy(cast3d.pos_x, cast3d.pos_y, bounds)
            tx, ty, tz, pitch_deg = project_3d_raycast(cast3d)
            tnx, tny = normalize_xy(tx, ty, bounds)

            # Spatial bin (9x9) + 8-way angular aim bin
            ax = cast3d.view_x
            ay = cast3d.view_y
            angle = math.atan2(ay, ax)  # [-pi, pi]
            dir_bin = int(((angle + math.pi) / (2.0 * math.pi)) * 8.0) % 8
            cx_bin = min(8, max(0, int(cnx * 9)))
            cy_bin = min(8, max(0, int(cny * 9)))

            # Backfill economy tier from the round's freeze-end snapshot so buy-phase setup casts
            # (e.g. Viper wall / Cypher trip) inherit the round's true buy tier instead of 'unknown'.
            econ_tier = ab_ev.econ_tier
            snap = game.rounds.get(ab_ev.round_number)
            if (not econ_tier or econ_tier == "unknown") and snap is not None:
                t_st = snap.team_states.get(ab_ev.team_id)
                if t_st and t_st.get("econ_tier"):
                    econ_tier = t_st["econ_tier"]
                    economy_backfills_resolved += 1
            if not econ_tier or econ_tier == "unknown":
                default_economy_fallbacks += 1
                econ_tier = "full_buy"

            bkey = (
                ab_ev.team_id,
                ab_ev.team_name,
                mname,
                ab_ev.side,
                ab_ev.agent,
                ab_ev.ability_id,
                cast3d.slot,
                econ_tier,
                cx_bin,
                cy_bin,
                dir_bin,
            )
            bucket = util_buckets.get(bkey)
            if bucket is None:
                bucket = {
                    "count": 0,
                    "ok_count": 0,
                    "gap_fallback_count": 0,
                    "hz_5_count": 0,
                    "cnx_sum": 0.0,
                    "cny_sum": 0.0,
                    "cnz_sum": 0.0,
                    "tnx_sum": 0.0,
                    "tny_sum": 0.0,
                    "vx_sum": 0.0,
                    "vy_sum": 0.0,
                    "vz_sum": 0.0,
                    "pitch_sum": 0.0,
                    "elapsed_sum": 0.0,
                    "round_wins": 0,
                    "fk_15s": 0,
                    "kills_15s": 0,
                }
                util_buckets[bkey] = bucket

            bucket["count"] += 1
            if cast3d.quality == "ok":
                bucket["ok_count"] += 1
            elif cast3d.quality == "gap_exceeded":
                bucket["gap_fallback_count"] += 1
            if hz_label == "5Hz":
                bucket["hz_5_count"] += 1

            bucket["cnx_sum"] += cnx
            bucket["cny_sum"] += cny
            bucket["cnz_sum"] += cast3d.pos_z
            bucket["tnx_sum"] += tnx
            bucket["tny_sum"] += tny
            bucket["vx_sum"] += cast3d.view_x
            bucket["vy_sum"] += cast3d.view_y
            bucket["vz_sum"] += cast3d.view_z
            bucket["pitch_sum"] += pitch_deg
            bucket["elapsed_sum"] += ab_ev.elapsed_round_s

            # Round win & 15s post-cast combat impact
            snap = game.rounds.get(ab_ev.round_number)
            if snap is not None and snap.winner_team_id == ab_ev.team_id:
                bucket["round_wins"] += 1

            r_kills = kills_by_round.get(ab_ev.round_number, [])
            got_k15 = False
            got_fk15 = False
            for rk in r_kills:
                if rk.killer_team_id == ab_ev.team_id:
                    dt_k = rk.occurred_ts - ab_ev.occurred_ts
                    if 0.0 <= dt_k <= 15.0:
                        got_k15 = True
                        if rk.is_first_kill:
                            got_fk15 = True
            if got_k15:
                bucket["kills_15s"] += 1
            if got_fk15:
                bucket["fk_15s"] += 1

    # Track 5Hz vs 1Hz across processed series
    for sid in series_seen:
        supp = supplements_by_series.get(sid)
        if supp:
            hz_series_counts[supp.sampling_rate_label] += 1

    # Assemble map topology summaries (compact quantized 0..9 density integers)
    maps_out: dict[str, Any] = {}
    for mname, grid in sorted(map_density_grid.items()):
        max_cell = max((max(row) for row in grid), default=1)
        max_cell = max(max_cell, 1)
        quantized = [
            [min(9, int(round((val / max_cell) * 9))) for val in row]
            for row in grid
        ]
        bounds = map_bounds_by_name[mname]
        maps_out[mname] = {
            "name": mname,
            "display_name": mname.capitalize(),
            "games_analyzed": map_game_counts[mname],
            "grid_size": GRID_N,
            "density_grid": quantized,
            "plant_zones": _derive_plant_zones(map_plant_pts.get(mname, [])),
            "bounds_span": {
                "width_m": _safe_round((bounds["max"]["x"] - bounds["min"]["x"]) / 100.0, 1),
                "height_m": _safe_round((bounds["max"]["y"] - bounds["min"]["y"]) / 100.0, 1),
            },
        }

    # Assemble team catalog (keep focus teams if requested, else top teams by games)
    teams_list = []
    for tid, tm in team_meta.items():
        if focus_teams and tm["team_name"] not in focus_teams and tid not in focus_teams:
            continue
        primary_circuit = tm["circuits"].most_common(1)[0][0] if tm["circuits"] else "Pro Circuit"
        primary_hz = tm["hz_modes"].most_common(1)[0][0] if tm["hz_modes"] else "1Hz"
        teams_list.append(
            {
                "team_id": tid,
                "team_name": tm["team_name"],
                "circuit": primary_circuit,
                "series_count": len(tm["series_ids"]),
                "games_count": tm["games"],
                "sampling_rate": primary_hz,
                "maps": [m for m, _ in tm["maps"].most_common()],
            }
        )
    teams_list.sort(key=lambda t: (-t["games_count"], t["team_name"]))

    # Assemble utility clusters (top K per team/map so bundle stays compact and high-signal)
    clusters_by_tm: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for bkey, b in util_buckets.items():
        tid, tname, mname, side, agent, ability, slot, econ_tier, _, _, _ = bkey
        cnt = b["count"]
        if cnt < 2:
            continue
        base_r = team_map_rounds.get((tid, mname), {"played": 1, "won": 0})
        base_wr = base_r["won"] / max(base_r["played"], 1)
        cluster_wr = b["round_wins"] / cnt
        win_lift = cluster_wr - base_wr

        cnx = b["cnx_sum"] / cnt
        cny = b["cny_sum"] / cnt
        tnx = b["tnx_sum"] / cnt
        tny = b["tny_sum"] / cnt
        avg_pitch = b["pitch_sum"] / cnt
        vnorm = math.sqrt(b["vx_sum"] ** 2 + b["vy_sum"] ** 2 + b["vz_sum"] ** 2) or 1.0

        clusters_by_tm[(tid, mname)].append(
            {
                "team_id": tid,
                "team_name": tname,
                "map": mname,
                "side": side,
                "agent": agent,
                "ability": ability,
                "archetype": classify_ability_archetype(ability, slot),
                "slot": slot,
                "econ_tier": econ_tier,
                "count": cnt,
                "cast": {"nx": _safe_round(cnx, 3), "ny": _safe_round(cny, 3), "z_m": _safe_round((b["cnz_sum"] / cnt) / 100.0, 2)},
                "target": {"nx": _safe_round(tnx, 3), "ny": _safe_round(tny, 3)},
                "aim_vec": {
                    "x": _safe_round(b["vx_sum"] / vnorm, 3),
                    "y": _safe_round(b["vy_sum"] / vnorm, 3),
                    "z": _safe_round(b["vz_sum"] / vnorm, 3),
                },
                "pitch_deg": _safe_round(avg_pitch, 1),
                "avg_round_time_s": _safe_round(b["elapsed_sum"] / cnt, 1),
                "sector": _sector_label(cnx, cny),
                "round_win_rate": _safe_round(cluster_wr, 3),
                "win_lift": _safe_round(win_lift, 3),
                "kill_15s_rate": _safe_round(b["kills_15s"] / cnt, 3),
                "fk_15s_rate": _safe_round(b["fk_15s"] / cnt, 3),
                "hz_5_ratio": _safe_round(b["hz_5_count"] / cnt, 2),
                "gap_fallback_count": b["gap_fallback_count"],
            }
        )

    utility_clusters_out: list[dict[str, Any]] = []
    exported_clusters_by_tm: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for key, clist in clusters_by_tm.items():
        # Rank by sample volume weighted with positive tactical impact so top clusters cover both
        # bread-and-butter defaults and high-win-lift executes
        clist.sort(key=lambda c: (c["count"] * (1.0 + max(0.0, c["win_lift"])), c["kill_15s_rate"]), reverse=True)
        top_visible = clist[:max_clusters_per_team_map]
        exported_clusters_by_tm[key] = top_visible
        utility_clusters_out.extend(top_visible)

    # Assemble Operator economy profiles
    operator_profiles_out: list[dict[str, Any]] = []
    for (tid, mname), op in sorted(op_stats.items(), key=lambda kv: -kv[1]["total_rounds"]):
        tr = max(op["total_rounds"], 1)
        elig = max(op["op_eligible_rounds"], 1)
        op_r = max(op["op_rounds"], 1)

        bank_curve = []
        for bkey, blabel in BANK_TIERS:
            bt = op["bank_tiers"][bkey]
            ep = bt["eligible_players"]
            bank_curve.append(
                {
                    "tier": bkey,
                    "label": blabel,
                    "samples": ep,
                    "op_rate": _safe_round(bt["op_players"] / ep, 3) if ep > 0 else 0.0,
                }
            )

        top_snipers: list[dict[str, Any]] = []
        if include_player_breakdown:
            top_snipers_raw = []
            for pid, ps in op["players"].items():
                if ps["op_rounds"] == 0 and ps["op_kills"] == 0:
                    continue
                top_agent = ps["agents"].most_common(1)[0][0] if ps["agents"] else "flex"
                elig_p = max(ps["eligible_rounds"], 1)
                fielded_elig_p = ps["op_fielded_when_eligible"]
                top_snipers_raw.append(
                    {
                        "_pid": str(pid),
                        "player": ps["name"] or pid,
                        "agent": top_agent,
                        "op_rounds": ps["op_rounds"],
                        "eligible_rounds": ps["eligible_rounds"],
                        "op_fielded_when_eligible": fielded_elig_p,
                        "op_carry_rounds": ps["op_carry_rounds"],
                        "op_transfer_rounds": ps["op_transfer_rounds"],
                        "op_fielding_rate": _safe_round(fielded_elig_p / elig_p, 3) if ps["eligible_rounds"] > 0 else 0.0,
                        "op_kills": ps["op_kills"],
                        "op_first_kills": ps["op_first_kills"],
                    }
                )
            top_snipers_raw.sort(key=lambda p: (-p["op_rounds"], -p["op_kills"], p["_pid"]))
            for idx_s, s_rec in enumerate(top_snipers_raw[:4]):
                s_out = {k: v for k, v in s_rec.items() if k != "_pid"}
                if anonymize_players:
                    slot_letter = chr(ord("A") + idx_s) if idx_s < 26 else str(idx_s + 1)
                    s_out["player"] = f"Sniper Slot {slot_letter}"
                top_snipers.append(s_out)

        # Count ALL suppressed singleton corridor buckets across this profile BEFORE applying display cap!
        profile_dropped_singletons = sum(
            1 for cb in op["corridor_buckets"].values() if 0 < cb["count"] < min_corridor_kills
        )
        dropped_singleton_corridors += profile_dropped_singletons

        corridors = []
        for ckey, cb in sorted(op["corridor_buckets"].items(), key=lambda kv: (-kv[1]["count"], -kv[1]["fk_count"])):
            c = cb["count"]
            if c < min_corridor_kills:
                continue
            ox_b, oy_b, tx_b, ty_b = ckey
            # Strictly publish coarse 4x4 cell centers only — never exact raw kill coordinates!
            kx = (ox_b + 0.5) / CORRIDOR_GRID_N
            ky = (oy_b + 0.5) / CORRIDOR_GRID_N
            vx = (tx_b + 0.5) / CORRIDOR_GRID_N
            vy = (ty_b + 0.5) / CORRIDOR_GRID_N
            corridors.append(
                {
                    "origin": {"nx": _safe_round(kx, 3), "ny": _safe_round(ky, 3)},
                    "target": {"nx": _safe_round(vx, 3), "ny": _safe_round(vy, 3)},
                    "kills": c,
                    "early_kills": cb["early_count"],
                    "first_kills": cb["fk_count"],
                    "side": cb["side"].most_common(1)[0][0] if cb["side"] else "defender",
                    "sector": _sector_label(kx, ky),
                }
            )
            if len(corridors) >= max_corridors_per_team_map:
                break

        fk_conv = op["op_fk_wins"] / op["op_fk_rounds"] if op["op_fk_rounds"] > 0 else 0.0
        nofk_conv = op["op_nofk_wins"] / op["op_nofk_rounds"] if op["op_nofk_rounds"] > 0 else 0.0
        op_fielding_prob = op["op_fielded_when_eligible"] / elig

        risk_level = (
            "CRITICAL"
            if (op["op_rounds"] >= 3 and op_fielding_prob >= 0.45)
            else ("ELEVATED" if (op["op_rounds"] >= 2 and op_fielding_prob >= 0.22) else "LOW")
        )

        operator_profiles_out.append(
            {
                "team_id": tid,
                "team_name": op["team_name"],
                "map": mname,
                "total_rounds": op["total_rounds"],
                "op_rounds": op["op_rounds"],
                "op_carry_rounds": op["op_carry_rounds"],
                "op_round_rate": _safe_round(op["op_rounds"] / tr, 3),
                "op_eligible_rounds": op["op_eligible_rounds"],
                "op_fielded_when_eligible": op["op_fielded_when_eligible"],
                "op_fielding_prob": _safe_round(op_fielding_prob, 3),
                "attack_op_rate": _safe_round(op["op_attack_rounds"] / max(op["attack_rounds"], 1), 3),
                "defense_op_rate": _safe_round(op["op_defense_rounds"] / max(op["defense_rounds"], 1), 3),
                "op_fk_rounds": op["op_fk_rounds"],
                "op_fk_wins": op["op_fk_wins"],
                "op_nofk_rounds": op["op_nofk_rounds"],
                "op_nofk_wins": op["op_nofk_wins"],
                "op_fk_rate": _safe_round(op["op_fk_rounds"] / op_r, 3) if op["op_rounds"] > 0 else 0.0,
                "op_fk_round_win_rate": _safe_round(fk_conv, 3),
                "op_nofk_round_win_rate": _safe_round(nofk_conv, 3),
                "op_total_kills": op["op_total_kills"],
                "op_early_kills": op["op_early_kills"],
                "risk_level": risk_level,
                "bank_curve": bank_curve,
                "top_snipers": top_snipers,
                "sightline_corridors": corridors,
                "dropped_singleton_corridors_in_profile": profile_dropped_singletons,
            }
        )

    # Dynamic residual reconciliation (NEVER hardcode 0!)
    cast_population_residual = abs(candidate_casts - (total_casts_joined + excluded_no_supplement_casts))
    join_quality_residual = abs(
        total_casts_joined
        - (joined_ok_casts + total_gap_fallbacks + missing_after_fallbacks + missing_before_fallbacks)
    )
    unhandled_silent_fallbacks = cast_population_residual + join_quality_residual

    # Assemble Tactical Counter-Strat Briefings strictly from exported Tab 1 visible clusters
    op_index = {(p["team_id"], p["map"]): p for p in operator_profiles_out}
    counter_briefs_out = _generate_counter_briefs(
        exported_clusters_by_tm,
        op_index,
        include_player_breakdown=include_player_breakdown,
    )
    per_player_rows = sum(len(p["top_snipers"]) for p in operator_profiles_out)
    agg_scope = "local_player_breakdown" if include_player_breakdown else "team_map_only"

    return {
        "schema_version": "1.0.0",
        "source_mode": source_mode,
        "is_synthetic": source_mode != "real_grid_aggregate",
        "generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "license_notice": (
            "Strictly team and map aggregate statistics derived for Sky's The Limit 2026 judging under "
            "Data License Sec 4(b). Zero raw GRID events and zero individual player stat rows included."
            if not include_player_breakdown
            else "Private local coaching digest with player breakdown enabled. Do not publish publicly."
        ),
        "summary": {
            "series_processed": len(series_seen),
            "valid_games_processed": len(valid_games),
            "total_valid_maps_in_corpus": len(maps_out),
            "displayed_games_covered": sum(m["games_analyzed"] for m in maps_out.values()),
            "rounds_processed": total_rounds_processed,
            "ability_casts_3d_joined": total_casts_joined,
            "gap_exceeded_fallbacks": total_gap_fallbacks,
            "kills_processed": total_kills_processed,
            "maps_covered": len(maps_out),
            "teams_covered": len(teams_list),
            "series_5hz": hz_series_counts.get("5Hz", 0),
            "series_1hz": hz_series_counts.get("1Hz", 0),
            "players_anonymized": anonymize_players or (not include_player_breakdown),
            "aggregation_scope": agg_scope,
            "per_player_rows_published": per_player_rows,
            "audit_counters": {
                "candidate_casts": candidate_casts,
                "joined_casts": total_casts_joined,
                "joined_ok": joined_ok_casts,
                "gap_exceeded_fallbacks": total_gap_fallbacks,
                "missing_after_fallbacks": missing_after_fallbacks,
                "missing_before_fallbacks": missing_before_fallbacks,
                "excluded_no_supplement_casts": excluded_no_supplement_casts,
                "excluded_by_reason": dict(sorted(excluded_by_reason.items())),
                "economy_backfills_resolved": economy_backfills_resolved,
                "default_cadence_fallbacks": default_cadence_fallbacks,
                "default_economy_fallbacks": default_economy_fallbacks,
                "missing_supplement_games": missing_supplement_games,
                "dropped_singleton_corridors": dropped_singleton_corridors,
                "displayed_profile_dropped_singletons": dropped_singleton_corridors,
                "unhandled_silent_fallbacks": unhandled_silent_fallbacks,
            },
        },
        "maps": maps_out,
        "teams": teams_list,
        "utility_clusters": utility_clusters_out,
        "operator_profiles": operator_profiles_out,
        "counter_briefs": counter_briefs_out,
    }


def _generate_counter_briefs(
    clusters_by_tm: dict[tuple[str, str], list[dict[str, Any]]],
    op_index: dict[tuple[str, str], dict[str, Any]],
    *,
    include_player_breakdown: bool = False,
) -> list[dict[str, Any]]:
    briefs: list[dict[str, Any]] = []
    all_keys = sorted(set(clusters_by_tm.keys()) | set(op_index.keys()))

    for tid, mname in all_keys:
        clist = clusters_by_tm.get((tid, mname), [])
        op = op_index.get((tid, mname))
        if not clist and not op:
            continue

        tname = (op["team_name"] if op else clist[0]["team_name"])
        actions: list[dict[str, Any]] = []

        # 1. Counter top high-impact utility cluster
        ranked_util = sorted(
            clist,
            key=lambda c: (c["win_lift"] * math.log1p(c["count"]), c["kill_15s_rate"], c["count"]),
            reverse=True,
        )
        if ranked_util:
            top_u = ranked_util[0]
            lift_pct = round(top_u["win_lift"] * 100.0, 1)
            k15_pct = round(top_u["kill_15s_rate"] * 100.0, 1)
            pitch_note = (
                "high-arc lineup"
                if top_u["pitch_deg"] >= 18.0
                else ("downward hold/clear" if top_u["pitch_deg"] <= -12.0 else "flat contact cast")
            )
            counter_action = (
                f"Pre-smoke or counter-flash {top_u['sector']} at ~{int(round(top_u['avg_round_time_s']))}s; "
                f"expect {top_u['agent'].capitalize()} {top_u['ability']} ({pitch_note}) before commit."
            )
            actions.append(
                {
                    "priority": "P1",
                    "category": "UTILITY_DENIAL",
                    "headline": f"Disrupt {top_u['side'].capitalize()} {top_u['agent'].capitalize()} {top_u['ability']} in {top_u['sector']}",
                    "evidence": (
                        f"{top_u['count']} clustered 3D casts | {lift_pct:+.1f} pp round-win diff vs map baseline | "
                        f"{k15_pct:.0f}% 15s combat conversion | pitch {top_u['pitch_deg']:+.1f} deg"
                    ),
                    "protocol": counter_action,
                    "confidence": "HIGH" if top_u["count"] >= 6 else "MEDIUM",
                    "cluster_ref": {
                        "side": top_u["side"],
                        "agent": top_u["agent"],
                        "ability": top_u["ability"],
                        "sector": top_u["sector"],
                        "count": top_u["count"],
                    },
                }
            )

        # 2. Counter Operator Economy Threat
        if op and op["op_rounds"] > 0:
            trig_pct = round(op["op_fielding_prob"] * 100.0, 1)
            def_pct = round(op["defense_op_rate"] * 100.0, 1)
            fk_win_pct = round(op["op_fk_round_win_rate"] * 100.0, 1)
            fielded_elig = int(op.get("op_fielded_when_eligible", op["op_rounds"]))
            elig_rds = int(op.get("op_eligible_rounds", op["total_rounds"]))
            fk_wins = int(op.get("op_fk_wins", 0))
            fk_rds = int(op.get("op_fk_rounds", 0))
            fk_conv_txt = (
                f"{fk_win_pct:.0f}% win conv on Op FK ({fk_wins}/{fk_rds} rds)"
                if fk_rds > 0
                else "0/0 Op FK rds"
            )
            hot_sector = (
                op["sightline_corridors"][0]["sector"]
                if op["sightline_corridors"]
                else "main long angles"
            )
            if include_player_breakdown and op["top_snipers"]:
                sniper_txt = f"{op['top_snipers'][0]['player']} ({op['top_snipers'][0]['agent'].capitalize()})"
                op_headline = f"Operator Alert ({op['risk_level']}): Track {sniper_txt} when >= 4,700 or carrying"
            else:
                # Strictly team/map-level counter brief (zero per-person slot or agent targeting)
                op_headline = (
                    f"Operator Alert ({op['risk_level']}): Counter {tname} team Operator setups "
                    f"on {mname.capitalize()} (>= 4,700 or carry)"
                )
            actions.append(
                {
                    "priority": "P1" if op["risk_level"] == "CRITICAL" else "P2",
                    "category": "OPERATOR_COUNTER",
                    "headline": op_headline,
                    "evidence": (
                        f"{trig_pct:.1f}% Operator fielding rate when eligible ({fielded_elig}/{elig_rds} eligible rds) | "
                        f"Defense rate {def_pct:.1f}% | {fk_conv_txt}"
                    ),
                    "protocol": (
                        f"Force utility clear (drone/dog/jump-spot) into {hot_sector} during first 25s on rounds "
                        f"where {tname} has >= 4,700 credits or carries an Operator; avoid dry-peeking long corridors."
                    ),
                    "confidence": "HIGH" if (elig_rds >= 15 and op["op_rounds"] >= 6) else "MEDIUM",
                }
            )

        # 3. Tempo / Economy exploitation from secondary utility cluster
        side_alt = [c for c in ranked_util[1:] if c["side"] != (ranked_util[0]["side"] if ranked_util else "")]
        secondary = side_alt[0] if side_alt else (ranked_util[1] if len(ranked_util) > 1 else None)
        if secondary:
            timing_label = (
                "pre-round setup (0.0s)"
                if secondary["avg_round_time_s"] <= 0.5
                else f"avg {secondary['avg_round_time_s']:.1f}s into round"
            )
            actions.append(
                {
                    "priority": "P2",
                    "category": "TEMPO_PUNISH",
                    "headline": f"Punish {secondary['side'].capitalize()} {secondary['econ_tier'].replace('_', ' ')} default ({secondary['agent'].capitalize()})",
                    "evidence": (
                        f"{secondary['count']} casts {timing_label} | "
                        f"{secondary['ability']} from {secondary['sector']}"
                    ),
                    "protocol": (
                        f"Hold counter-reclear utility past {int(round(secondary['avg_round_time_s'])) + 6}s to "
                        f"re-take space immediately after {secondary['ability']} expires."
                    ),
                    "confidence": "HIGH" if secondary["count"] >= 5 else "MEDIUM",
                    "cluster_ref": {
                        "side": secondary["side"],
                        "agent": secondary["agent"],
                        "ability": secondary["ability"],
                        "sector": secondary["sector"],
                        "count": secondary["count"],
                    },
                }
            )

        if actions:
            briefs.append(
                {
                    "team_id": tid,
                    "team_name": tname,
                    "map": mname,
                    "actions": actions,
                }
            )
    return briefs
