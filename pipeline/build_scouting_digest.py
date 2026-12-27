"""CLI builder for SkyLine ValScouter aggregate digests & meta/games.csv parity checks.

Usage:
  STL_DATA_DIR=../grid_data_do_not_commit/stl-hackathon-2026-grid-starter \
    python3 -m pipeline.build_scouting_digest \
      --out web/data/demo_digest.json \
      --synthetic-out web/data/synthetic_fixture.json
"""

from __future__ import annotations

import argparse
import csv
import math
import os
from pathlib import Path
from typing import Any

from .analytics import SeriesMetadata, build_aggregate_digest, infer_circuit
from .digest_schema import dump_validated_json
from .grid_stream import GameSummary, parse_series_file
from .supplement import SupplementBundle, load_supplement_file

DEFAULT_MAX_DEMO_BYTES = 95_000


def verify_games_parity(
    data_dir: Path,
    parsed_sessions_by_series: dict[str, list[Any]],
) -> tuple[int, list[str]]:
    """Verify 100% score & session_valid parity against official meta/games.csv for parsed series."""
    meta_games_path = data_dir / "meta" / "games.csv"
    if not meta_games_path.exists():
        return 0, [f"meta/games.csv not found at {meta_games_path}"]

    expected_by_key: dict[tuple[str, int, str], dict[str, str]] = {}
    with meta_games_path.open("rt", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            if row.get("title") != "val":
                continue
            sid = str(row["series_id"])
            if sid not in parsed_sessions_by_series:
                continue
            key = (sid, int(row["session"]), str(row["game_id"]))
            expected_by_key[key] = row

    mismatches: list[str] = []
    checked = 0
    seen_keys: set[tuple[str, int, str]] = set()

    for sid, sessions in parsed_sessions_by_series.items():
        for sess in sessions:
            for g in sess.games:
                key = (sid, sess.session, g.game_id)
                seen_keys.add(key)
                exp = expected_by_key.get(key)
                if exp is None:
                    mismatches.append(f"Unexpected game {key} not in meta/games.csv")
                    continue
                checked += 1
                exp_valid = exp["session_valid"].strip().lower() == "true"
                if g.session_valid != exp_valid:
                    mismatches.append(f"session_valid mismatch on {key}: got {g.session_valid}, expected {exp_valid}")
                exp_scores = {
                    str(exp["team1_id"]): int(exp["team1_score"]),
                    str(exp["team2_id"]): int(exp["team2_score"]),
                }
                got_scores = {str(t["id"]): int(t["score"]) for t in g.teams}
                if got_scores != exp_scores:
                    mismatches.append(f"Score mismatch on {key}: got {got_scores}, expected {exp_scores}")

    missing_keys = set(expected_by_key.keys()) - seen_keys
    for mk in sorted(missing_keys):
        mismatches.append(f"Missing expected game {mk} from parsed feed")

    return checked, mismatches


def load_series_metadata(data_dir: Path) -> dict[str, SeriesMetadata]:
    meta: dict[str, SeriesMetadata] = {}
    series_csv = data_dir / "val" / "series.csv"
    if not series_csv.exists():
        return meta
    with series_csv.open("rt", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            sid = str(row["series_id"])
            ev = str(row.get("event") or "")
            meta[sid] = SeriesMetadata(
                series_id=sid,
                event=ev,
                circuit=infer_circuit(ev),
                teams_label=str(row.get("teams") or ""),
            )
    return meta


def run_pipeline(
    data_dir: Path,
    *,
    focus_teams: set[str] | None = None,
    max_demo_bytes: int = DEFAULT_MAX_DEMO_BYTES,
    anonymize_players: bool = True,
    include_player_breakdown: bool = False,
) -> tuple[dict[str, Any], int, list[str]]:
    """Stream all downloaded VALORANT series in data_dir, verify parity, and build digest."""
    val_dir = data_dir / "val"
    supp_dir = data_dir / "val-ability-supplements"
    series_meta = load_series_metadata(data_dir)

    feed_files = sorted(val_dir.glob("events_*_grid.jsonl.zst"))
    if not feed_files:
        raise FileNotFoundError(f"No GRID VALORANT .jsonl.zst files found in {val_dir}")

    parsed_sessions_by_series: dict[str, list[Any]] = {}
    all_games: list[GameSummary] = []
    supplements: dict[str, SupplementBundle] = {}

    for fpath in feed_files:
        sid = fpath.name.replace("events_", "").replace("_grid.jsonl.zst", "")
        sessions = parse_series_file(fpath)
        parsed_sessions_by_series[sid] = sessions
        for sess in sessions:
            all_games.extend(sess.games)
        supp_path = supp_dir / f"{sid}.jsonl.zst"
        if supp_path.exists():
            supplements[sid] = load_supplement_file(supp_path)

    checked_games, parity_mismatches = verify_games_parity(data_dir, parsed_sessions_by_series)

    # Progressive compact sizing so bundled demo strictly obeys <100 KB LICENSE Sec 4(b) budget
    sizing_tiers = [
        (10, 5, None, None),
        (7, 4, 6, 4),
        (6, 4, 5, 3),
        (5, 4, 5, 3),
        (5, 3, 4, 2),
        (4, 3, 4, 2),
    ]
    last_err: Exception | None = None
    for max_cl, max_corr, cap_c9, cap_opp in sizing_tiers:
        digest = build_aggregate_digest(
            all_games,
            supplements,
            series_meta,
            source_mode="real_grid_aggregate",
            focus_teams=focus_teams,
            max_clusters_per_team_map=max_cl,
            max_corridors_per_team_map=max_corr,
            anonymize_players=anonymize_players,
            include_player_breakdown=include_player_breakdown,
        )
        digest["summary"]["series_streamed_total"] = len(feed_files)
        if cap_c9 is not None and cap_opp is not None:
            allowed_pairs: set[tuple[str, str]] = set()
            kept_maps: set[str] = set()
            for t in digest["teams"]:
                cap_maps = cap_c9 if "Cloud9" in t["team_name"] else cap_opp
                t["maps"] = t["maps"][:cap_maps]
                for m in t["maps"]:
                    allowed_pairs.add((t["team_id"], m))
                    kept_maps.add(m)
            digest["maps"] = {m: v for m, v in digest["maps"].items() if m in kept_maps}
            digest["summary"]["maps_covered"] = len(digest["maps"])
            digest["summary"]["displayed_games_covered"] = sum(
                m["games_analyzed"] for m in digest["maps"].values()
            )
            digest["utility_clusters"] = [
                c for c in digest["utility_clusters"] if (c["team_id"], c["map"]) in allowed_pairs
            ]
            digest["operator_profiles"] = [
                p for p in digest["operator_profiles"] if (p["team_id"], p["map"]) in allowed_pairs
            ]
            digest["counter_briefs"] = [
                b for b in digest["counter_briefs"] if (b["team_id"], b["map"]) in allowed_pairs
            ]
            digest["summary"]["per_player_rows_published"] = sum(
                len(p.get("top_snipers") or []) for p in digest["operator_profiles"]
            )
            digest["summary"]["audit_counters"]["displayed_profile_dropped_singletons"] = sum(
                int(p.get("dropped_singleton_corridors_in_profile", 0))
                for p in digest["operator_profiles"]
            )
        try:
            dump_validated_json(digest, max_bytes=max_demo_bytes, compact=True)
            return digest, checked_games, parity_mismatches
        except ValueError as exc:
            last_err = exc
            if "size budget" not in str(exc):
                raise
    raise ValueError(f"Unable to fit digest within {max_demo_bytes} bytes: {last_err}")


def generate_synthetic_fixture() -> dict[str, Any]:
    """Generate a 100% synthetic offline fixture for zero-GRID verification & drag-and-drop demo."""
    grid_n = 16
    grid = [[0] * grid_n for _ in range(grid_n)]
    for y in range(grid_n):
        for x in range(grid_n):
            d1 = math.hypot(x - 3.5, y - 4.0)
            d2 = math.hypot(x - 11.5, y - 4.5)
            d3 = math.hypot(x - 7.5, y - 9.0)
            val = int(round(9.0 * max(math.exp(-d1 * d1 / 7.5), math.exp(-d2 * d2 / 7.5), 0.8 * math.exp(-d3 * d3 / 9.0))))
            grid[y][x] = min(9, max(0, val))

    return {
        "schema_version": "1.0.0",
        "source_mode": "synthetic_verification_fixture",
        "is_synthetic": True,
        "generated_at": "2026-12-27T00:00:00Z",
        "license_notice": "100% synthetic verification fixture authored for SkyLine ValScouter. Contains zero GRID match data and zero real player statistics.",
        "summary": {
            "series_streamed_total": 4,
            "series_processed": 4,
            "valid_games_processed": 8,
            "total_valid_maps_in_corpus": 1,
            "displayed_games_covered": 8,
            "rounds_processed": 176,
            "ability_casts_3d_joined": 420,
            "gap_exceeded_fallbacks": 6,
            "kills_processed": 540,
            "maps_covered": 1,
            "teams_covered": 1,
            "series_5hz": 4,
            "series_1hz": 0,
            "players_anonymized": True,
            "aggregation_scope": "synthetic_full_preview",
            "per_player_rows_published": 2,
            "audit_counters": {
                "candidate_casts": 420,
                "joined_casts": 420,
                "joined_ok": 414,
                "gap_exceeded_fallbacks": 6,
                "missing_after_fallbacks": 0,
                "missing_before_fallbacks": 0,
                "excluded_no_supplement_casts": 0,
                "excluded_by_reason": {},
                "economy_backfills_resolved": 0,
                "default_cadence_fallbacks": 0,
                "default_economy_fallbacks": 0,
                "missing_supplement_games": 0,
                "dropped_singleton_corridors": 0,
                "displayed_profile_dropped_singletons": 0,
                "unhandled_silent_fallbacks": 0,
            },
        },
        "maps": {
            "vanguard-sim": {
                "name": "vanguard-sim",
                "display_name": "Vanguard Sim (Synthetic 5Hz)",
                "games_analyzed": 8,
                "grid_size": grid_n,
                "density_grid": grid,
                "plant_zones": [
                    {"label": "Site A", "nx": 0.24, "ny": 0.27, "share": 0.56},
                    {"label": "Site B", "nx": 0.74, "ny": 0.29, "share": 0.44},
                ],
                "bounds_span": {"width_m": 124.0, "height_m": 118.0},
            }
        },
        "teams": [
            {
                "team_id": "syn-01",
                "team_name": "Apex Synthetic GC (5Hz Upload Demo)",
                "circuit": "Synthetic 5Hz Benchmark",
                "series_count": 4,
                "games_count": 8,
                "sampling_rate": "5Hz",
                "maps": ["vanguard-sim"],
            }
        ],
        "utility_clusters": [
            {
                "team_id": "syn-01",
                "team_name": "Apex Synthetic GC (5Hz Upload Demo)",
                "map": "vanguard-sim",
                "side": "attacker",
                "agent": "sova",
                "ability": "recon-bolt",
                "archetype": "projectile_info",
                "slot": "ABILITY_2",
                "econ_tier": "full_buy",
                "count": 14,
                "cast": {"nx": 0.34, "ny": 0.68, "z_m": 2.4},
                "target": {"nx": 0.25, "ny": 0.28},
                "aim_vec": {"x": -0.24, "y": -0.91, "z": 0.34},
                "pitch_deg": 19.9,
                "avg_round_time_s": 14.2,
                "sector": "South-West",
                "round_win_rate": 0.714,
                "win_lift": 0.184,
                "kill_15s_rate": 0.643,
                "fk_15s_rate": 0.429,
                "hz_5_ratio": 1.0,
                "gap_fallback_count": 1,
            },
            {
                "team_id": "syn-01",
                "team_name": "Apex Synthetic GC (5Hz Upload Demo)",
                "map": "vanguard-sim",
                "side": "defender",
                "agent": "omen",
                "ability": "paranoia",
                "archetype": "projectile_info",
                "slot": "ABILITY_1",
                "econ_tier": "full_buy",
                "count": 11,
                "cast": {"nx": 0.71, "ny": 0.34, "z_m": 1.8},
                "target": {"nx": 0.62, "ny": 0.58},
                "aim_vec": {"x": -0.35, "y": 0.93, "z": -0.05},
                "pitch_deg": -2.9,
                "avg_round_time_s": 22.8,
                "sector": "North-East",
                "round_win_rate": 0.636,
                "win_lift": 0.106,
                "kill_15s_rate": 0.545,
                "fk_15s_rate": 0.273,
                "hz_5_ratio": 1.0,
                "gap_fallback_count": 0,
            },
            {
                "team_id": "syn-01",
                "team_name": "Apex Synthetic GC (5Hz Upload Demo)",
                "map": "vanguard-sim",
                "side": "attacker",
                "agent": "viper",
                "ability": "toxic-screen",
                "archetype": "vision_control",
                "slot": "ABILITY_2",
                "econ_tier": "force_half",
                "count": 9,
                "cast": {"nx": 0.52, "ny": 0.64, "z_m": 1.1},
                "target": {"nx": 0.72, "ny": 0.31},
                "aim_vec": {"x": 0.52, "y": -0.85, "z": 0.04},
                "pitch_deg": 2.3,
                "avg_round_time_s": 9.6,
                "sector": "Mid-Control",
                "round_win_rate": 0.667,
                "win_lift": 0.137,
                "kill_15s_rate": 0.444,
                "fk_15s_rate": 0.222,
                "hz_5_ratio": 1.0,
                "gap_fallback_count": 1,
            },
        ],
        "operator_profiles": [
            {
                "team_id": "syn-01",
                "team_name": "Apex Synthetic GC (5Hz Upload Demo)",
                "map": "vanguard-sim",
                "total_rounds": 176,
                "op_rounds": 34,
                "op_carry_rounds": 11,
                "op_round_rate": 0.193,
                "op_eligible_rounds": 62,
                "op_fielded_when_eligible": 34,
                "op_fielding_prob": 0.548,
                "attack_op_rate": 0.114,
                "defense_op_rate": 0.273,
                "op_fk_rounds": 16,
                "op_fk_wins": 13,
                "op_nofk_rounds": 18,
                "op_nofk_wins": 8,
                "op_fk_rate": 0.471,
                "op_fk_round_win_rate": 0.812,
                "op_nofk_round_win_rate": 0.444,
                "op_total_kills": 41,
                "op_early_kills": 19,
                "risk_level": "CRITICAL",
                "bank_curve": [
                    {"tier": "lt_3900", "label": "< 3,900", "samples": 240, "op_rate": 0.012},
                    {"tier": "3900_4699", "label": "3,900 – 4,699", "samples": 118, "op_rate": 0.034},
                    {"tier": "4700_5999", "label": "4,700 – 5,999", "samples": 88, "op_rate": 0.261},
                    {"tier": "gte_6000", "label": ">= 6,000", "samples": 74, "op_rate": 0.486},
                ],
                "top_snipers": [
                    {
                        "player": "Synthetic Slot A",
                        "agent": "jett",
                        "op_rounds": 24,
                        "eligible_rounds": 44,
                        "op_fielded_when_eligible": 24,
                        "op_carry_rounds": 8,
                        "op_transfer_rounds": 0,
                        "op_fielding_rate": 0.545,
                        "op_kills": 30,
                        "op_first_kills": 12,
                    },
                    {
                        "player": "Synthetic Slot B",
                        "agent": "chamber",
                        "op_rounds": 10,
                        "eligible_rounds": 18,
                        "op_fielded_when_eligible": 10,
                        "op_carry_rounds": 3,
                        "op_transfer_rounds": 0,
                        "op_fielding_rate": 0.556,
                        "op_kills": 11,
                        "op_first_kills": 4,
                    },
                ],
                "dropped_singleton_corridors_in_profile": 0,
                "sightline_corridors": [
                    {
                        "origin": {"nx": 0.28, "ny": 0.29},
                        "target": {"nx": 0.34, "ny": 0.59},
                        "kills": 14,
                        "early_kills": 9,
                        "first_kills": 7,
                        "side": "defender",
                        "sector": "North-West",
                    },
                    {
                        "origin": {"nx": 0.73, "ny": 0.32},
                        "target": {"nx": 0.67, "ny": 0.61},
                        "kills": 10,
                        "early_kills": 6,
                        "first_kills": 4,
                        "side": "defender",
                        "sector": "North-East",
                    },
                ],
            }
        ],
        "counter_briefs": [
            {
                "team_id": "syn-01",
                "team_name": "Apex Synthetic GC (5Hz Upload Demo)",
                "map": "vanguard-sim",
                "actions": [
                    {
                        "priority": "P1",
                        "category": "UTILITY_DENIAL",
                        "headline": "Disrupt Attacker Sova recon-bolt in South-West",
                        "evidence": "14 clustered 3D casts | +18.4 pp round-win diff vs map baseline | 64% 15s combat conversion | pitch +19.9 deg",
                        "protocol": "Pre-break Sova recon at 14s and counter-flash South-West choke before A-site hit.",
                        "confidence": "HIGH",
                        "cluster_ref": {
                            "side": "attacker",
                            "agent": "sova",
                            "ability": "recon-bolt",
                            "sector": "South-West",
                            "count": 14,
                        },
                    },
                    {
                        "priority": "P1",
                        "category": "OPERATOR_COUNTER",
                        "headline": "Operator Alert (CRITICAL): Counter Apex Synthetic GC team Operator setups on Vanguard Sim (>= 4,700 or carry)",
                        "evidence": "54.8% Operator fielding rate when eligible (34/62 eligible rds) | Defense rate 27.3% | 81% win conv on Op FK (13/16 rds)",
                        "protocol": "Mandatory drone/jump-spot North-West lane during first 25s whenever opponent has >= 4,700 credits or carries an Operator.",
                        "confidence": "HIGH",
                    },
                ],
            }
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Build SkyLine ValScouter aggregate scouting digest from GRID data.")
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=Path(os.environ.get("STL_DATA_DIR", "../stl-hackathon-2026-grid-starter")),
        help="Path to local stl-hackathon-2026-grid-starter clone (must stay outside project repo).",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("web/data/demo_digest.json"),
        help="Output path for compact aggregate JSON digest.",
    )
    parser.add_argument(
        "--synthetic-out",
        type=Path,
        default=Path("web/data/synthetic_fixture.json"),
        help="Optional output path for synthetic verification fixture JSON.",
    )
    parser.add_argument(
        "--focus-teams",
        type=str,
        default="Cloud9,Cloud9 GC,G2 Esports,Sentinels",
        help="Comma-separated focus team names (empty string = include all teams).",
    )
    parser.add_argument(
        "--max-bytes",
        type=int,
        default=DEFAULT_MAX_DEMO_BYTES,
        help="Strict byte limit for demo JSON bundle.",
    )
    parser.add_argument(
        "--include-player-breakdown",
        action="store_true",
        default=False,
        help="Private local coaching only: include per-player breakdown rows (default False = strictly team/map aggregates).",
    )
    parser.add_argument(
        "--include-player-names",
        action="store_true",
        default=False,
        help="Private local coaching only (requires --include-player-breakdown): include in-game player handles.",
    )
    args = parser.parse_args()

    focus = {t.strip() for t in args.focus_teams.split(",") if t.strip()} if args.focus_teams else None
    digest, checked_games, mismatches = run_pipeline(
        args.data_dir,
        focus_teams=focus,
        max_demo_bytes=args.max_bytes,
        anonymize_players=not args.include_player_names,
        include_player_breakdown=args.include_player_breakdown,
    )
    if mismatches:
        raise SystemExit("PARITY FAILURE against meta/games.csv:\n" + "\n".join(mismatches[:20]))

    args.out.parent.mkdir(parents=True, exist_ok=True)
    payload = dump_validated_json(digest, max_bytes=args.max_bytes, compact=True)
    args.out.write_text(payload, encoding="utf-8")

    if args.synthetic_out:
        args.synthetic_out.parent.mkdir(parents=True, exist_ok=True)
        syn = generate_synthetic_fixture()
        args.synthetic_out.write_text(dump_validated_json(syn, max_bytes=40_000, compact=False), encoding="utf-8")

    s = digest["summary"]
    print(
        f"OK | Parity verified: {checked_games} games (0 mismatches) | "
        f"Series: {s['series_processed']} ({s['series_5hz']} 5Hz, {s['series_1hz']} 1Hz) | "
        f"Valid games: {s['valid_games_processed']} | Rounds: {s['rounds_processed']} | "
        f"3D casts joined: {s['ability_casts_3d_joined']} (gap_exceeded fallbacks: {s['gap_exceeded_fallbacks']}) | "
        f"Kills: {s['kills_processed']} | Output: {args.out} ({len(payload.encode('utf-8'))} bytes)"
    )


if __name__ == "__main__":
    main()
