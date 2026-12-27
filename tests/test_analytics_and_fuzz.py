"""Tests for 3D raycast projection, Operator economy profiling, counter-strat generation,
zero-NaN schema invariants, and malformed/boundary input fuzzing.
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

import pytest

from pipeline.analytics import (
    SeriesMetadata,
    build_aggregate_digest,
    classify_bank_tier,
    normalize_xy,
    project_3d_raycast,
)
from pipeline.build_scouting_digest import generate_synthetic_fixture
from pipeline.digest_schema import dump_validated_json, validate_digest
from pipeline.grid_stream import (
    AbilityCastEvent,
    GameSummary,
    KillEvent,
    PlantEvent,
    RoundSnapshot,
    iter_jsonl_zst,
)
from pipeline.supplement import ResolvedCast3D, SupplementBundle, resolve_supplement_record


def test_3d_raycast_projection_finite_and_pitch_accurate():
    cast_up = ResolvedCast3D(
        grid_event_id="e1",
        series_id="s1",
        game_id="g1",
        player_id="p1",
        ability="recon-bolt",
        slot="ABILITY_2",
        quality="ok",
        source_used="interpolated",
        pos_x=1000.0,
        pos_y=2000.0,
        pos_z=150.0,
        view_x=0.8660254,
        view_y=0.0,
        view_z=0.5,
        vel_x=200.0,
        vel_y=0.0,
        vel_z=0.0,
        sample_dt_ms=200.0,
    )
    tx, ty, tz, pitch = project_3d_raycast(cast_up)
    assert all(math.isfinite(v) for v in (tx, ty, tz, pitch))
    assert pitch == pytest.approx(30.0, abs=0.2)
    assert tx > cast_up.pos_x  # Projected forward along +X


def test_analytics_end_to_end_synthetic_game_and_counter_brief():
    bounds = {"min": {"x": 0.0, "y": 0.0}, "max": {"x": 10000.0, "y": 10000.0}}
    rounds = {}
    abilities = []
    kills = []
    supp_map = {}

    for r in range(1, 7):
        t0 = 1000.0 * r
        has_op = r >= 3
        rounds[r] = RoundSnapshot(
            game_id="g1",
            round_number=r,
            freezetime_end_ts=t0,
            winner_team_id="t1" if r in (1, 3, 4, 5) else "t2",
            win_type="opponentEliminated",
            team_states={
                "t1": {
                    "team_id": "t1",
                    "team_name": "TestSquad",
                    "side": "defender",
                    "score_before": r - 1,
                    "avg_loadout": 4200.0,
                    "econ_tier": "full_buy",
                    "players": [
                        {
                            "id": "p1",
                            "name": "SniperOne",
                            "agent": "jett",
                            "pre_money": 5400.0 if has_op else 3200.0,
                            "pre_net_worth": 5400.0 if has_op else 3200.0,
                            "remaining_money": 500.0,
                            "loadout_value": 5200.0 if has_op else 2800.0,
                            "has_operator": has_op,
                            "carried_operator": False,
                            "bought_operator": has_op,
                            "has_sniper": has_op,
                            "items": ["operator"] if has_op else ["vandal"],
                        }
                    ],
                }
            },
        )
        ev_id = f"ab-{r}"
        abilities.append(
            AbilityCastEvent(
                grid_event_id=ev_id,
                series_id="s1",
                game_id="g1",
                map_name="lotus",
                round_number=r,
                occurred_ts=t0 + 12.0,
                elapsed_round_s=12.0,
                player_id="p1",
                player_name="SniperOne",
                team_id="t1",
                team_name="TestSquad",
                side="defender",
                agent="sova",
                ability_id="recon-bolt",
                econ_tier="full_buy",
            )
        )
        supp_map[ev_id] = ResolvedCast3D(
            grid_event_id=ev_id,
            series_id="s1",
            game_id="g1",
            player_id="p1",
            ability="recon-bolt",
            slot="ABILITY_2",
            quality="ok",
            source_used="interpolated",
            pos_x=3000.0,
            pos_y=3200.0,
            pos_z=200.0,
            view_x=0.9,
            view_y=0.2,
            view_z=0.38,
            vel_x=0.0,
            vel_y=0.0,
            vel_z=0.0,
            sample_dt_ms=200.0,
        )
        if has_op:
            kills.append(
                KillEvent(
                    series_id="s1",
                    game_id="g1",
                    map_name="lotus",
                    round_number=r,
                    occurred_ts=t0 + 18.0,
                    elapsed_round_s=18.0,
                    killer_id="p1",
                    killer_name="SniperOne",
                    killer_team_id="t1",
                    killer_team_name="TestSquad",
                    killer_side="defender",
                    killer_agent="jett",
                    killer_x=2500.0,
                    killer_y=2800.0,
                    victim_id="v1",
                    victim_x=7200.0,
                    victim_y=3100.0,
                    weapon="operator",
                    is_first_kill=True,
                )
            )

    game = GameSummary(
        series_id="s1",
        session=1,
        session_valid=True,
        game_id="g1",
        game_number=1,
        map_name="lotus",
        map_bounds=bounds,
        finished=True,
        teams=[{"id": "t1", "name": "TestSquad", "side": "defender", "score": 4, "won": True}],
        rounds=rounds,
        abilities=abilities,
        kills=kills,
        plants=[PlantEvent(game_id="g1", map_name="lotus", round_number=2, x=2200.0, y=2400.0)],
    )
    supp_bundle = SupplementBundle(
        by_event_id=supp_map,
        total_records=len(supp_map),
        in_grid_resolved=len(supp_map),
        quality_counts={"ok": len(supp_map)},
        median_sample_dt_ms=200.0,
        sampling_rate_label="5Hz",
    )
    meta = {"s1": SeriesMetadata(series_id="s1", event="Game Changers NA", circuit="Game Changers", teams_label="TestSquad vs Opp")}
    digest = build_aggregate_digest([game], {"s1": supp_bundle}, meta)
    ok, errs = validate_digest(digest, max_bytes=50_000)
    assert ok and errs == []
    assert len(digest["utility_clusters"]) == 1
    assert digest["utility_clusters"][0]["count"] == 6
    assert len(digest["operator_profiles"]) == 1
    op = digest["operator_profiles"][0]
    assert op["op_rounds"] == 4
    assert op["op_fielding_prob"] == pytest.approx(1.0)
    assert op["risk_level"] == "CRITICAL"
    assert len(op["sightline_corridors"]) == 1
    assert op["sightline_corridors"][0]["kills"] == 4
    # Coarse 4x4 cell centers only (0.125, 0.375, 0.625, 0.875)
    assert op["sightline_corridors"][0]["origin"]["nx"] in (0.125, 0.375, 0.625, 0.875)
    assert op["sightline_corridors"][0]["target"]["nx"] in (0.125, 0.375, 0.625, 0.875)
    assert digest["summary"]["audit_counters"]["unhandled_silent_fallbacks"] == 0
    assert len(digest["counter_briefs"]) == 1
    assert len(digest["counter_briefs"][0]["actions"]) >= 2


def test_operator_carry_holdover_transfer_and_singleton_corridor_suppression():
    """Verify P1-2 carry-only, holdover, and teammate-transfer Operator fielding semantics
    plus P0 singleton sightline corridor suppression (min_corridor_kills >= 2).
    """
    bounds = {"min": {"x": 0.0, "y": 0.0}, "max": {"x": 10000.0, "y": 10000.0}}
    rounds = {
        # Round 1: Carry-only eligible (pre_money=1800 < 4700, carried_operator=True) -> eligible & fielded
        1: RoundSnapshot(
            game_id="g1",
            round_number=1,
            freezetime_end_ts=1000.0,
            winner_team_id="t1",
            win_type="opponentEliminated",
            team_states={
                "t1": {
                    "team_id": "t1",
                    "team_name": "FieldSquad",
                    "side": "defender",
                    "score_before": 0,
                    "avg_loadout": 4100.0,
                    "econ_tier": "full_buy",
                    "players": [
                        {
                            "id": "p1",
                            "name": "CarrySniper",
                            "agent": "jett",
                            "pre_money": 1800.0,
                            "pre_net_worth": 6500.0,
                            "remaining_money": 1200.0,
                            "loadout_value": 5300.0,
                            "has_operator": True,
                            "carried_operator": True,
                            "bought_operator": False,
                            "has_sniper": True,
                            "items": ["operator"],
                        }
                    ],
                }
            },
        ),
        # Round 2: Same-player holdover with >= 4700 cash & carried_operator=True
        2: RoundSnapshot(
            game_id="g1",
            round_number=2,
            freezetime_end_ts=2000.0,
            winner_team_id="t1",
            win_type="opponentEliminated",
            team_states={
                "t1": {
                    "team_id": "t1",
                    "team_name": "FieldSquad",
                    "side": "defender",
                    "score_before": 1,
                    "avg_loadout": 4600.0,
                    "econ_tier": "full_buy",
                    "players": [
                        {
                            "id": "p1",
                            "name": "CarrySniper",
                            "agent": "jett",
                            "pre_money": 5200.0,
                            "pre_net_worth": 9900.0,
                            "remaining_money": 5200.0,
                            "loadout_value": 4700.0,
                            "has_operator": True,
                            "carried_operator": True,
                            "bought_operator": False,
                            "has_sniper": True,
                            "items": ["operator"],
                        }
                    ],
                }
            },
        ),
        # Round 3: Teammate transfer — p2 has 5000 cash (makes team eligible), p1 has 1500 & no carry
        # but receives Operator drop from p2! p1's eligible numerator must NOT exceed eligible_rounds.
        3: RoundSnapshot(
            game_id="g1",
            round_number=3,
            freezetime_end_ts=3000.0,
            winner_team_id="t2",
            win_type="opponentEliminated",
            team_states={
                "t1": {
                    "team_id": "t1",
                    "team_name": "FieldSquad",
                    "side": "attacker",
                    "score_before": 2,
                    "avg_loadout": 4300.0,
                    "econ_tier": "full_buy",
                    "players": [
                        {
                            "id": "p1",
                            "name": "CarrySniper",
                            "agent": "jett",
                            "pre_money": 1500.0,
                            "pre_net_worth": 1500.0,
                            "remaining_money": 500.0,
                            "loadout_value": 4700.0,
                            "has_operator": True,
                            "carried_operator": False,
                            "bought_operator": True,
                            "has_sniper": True,
                            "items": ["operator"],
                        },
                        {
                            "id": "p2",
                            "name": "Dropper",
                            "agent": "omen",
                            "pre_money": 5100.0,
                            "pre_net_worth": 5100.0,
                            "remaining_money": 400.0,
                            "loadout_value": 2900.0,
                            "has_operator": False,
                            "carried_operator": False,
                            "bought_operator": False,
                            "has_sniper": False,
                            "items": ["vandal"],
                        },
                    ],
                }
            },
        ),
    }
    # Single kill in cell (0,0)->(3,3) MUST be suppressed (kills == 1 < 2)
    kills = [
        KillEvent(
            series_id="s1",
            game_id="g1",
            map_name="lotus",
            round_number=1,
            occurred_ts=1015.0,
            elapsed_round_s=15.0,
            killer_id="p1",
            killer_name="CarrySniper",
            killer_team_id="t1",
            killer_team_name="FieldSquad",
            killer_side="defender",
            killer_agent="jett",
            killer_x=500.0,
            killer_y=500.0,
            victim_id="v1",
            victim_x=9000.0,
            victim_y=9000.0,
            weapon="operator",
            is_first_kill=True,
        )
    ]
    game = GameSummary(
        series_id="s1",
        session=1,
        session_valid=True,
        game_id="g1",
        game_number=1,
        map_name="lotus",
        map_bounds=bounds,
        finished=True,
        teams=[{"id": "t1", "name": "FieldSquad", "side": "defender", "score": 2, "won": True}],
        rounds=rounds,
        abilities=[],
        kills=kills,
        plants=[],
    )
    # Default public export MUST omit per-person rows & targeted individual headlines (P1-5)
    pub_digest = build_aggregate_digest([game], {}, {}, anonymize_players=True, include_player_breakdown=False)
    pub_op = pub_digest["operator_profiles"][0]
    assert pub_digest["summary"]["aggregation_scope"] == "team_map_only"
    assert pub_digest["summary"]["per_player_rows_published"] == 0
    assert pub_op["top_snipers"] == []
    op_act = next(a for a in pub_digest["counter_briefs"][0]["actions"] if a["category"] == "OPERATOR_COUNTER")
    assert "Sniper Slot" not in op_act["headline"]
    assert "CarrySniper" not in op_act["headline"]
    assert "Counter FieldSquad team Operator setups" in op_act["headline"]

    # Opt-in private local breakdown mode preserves aligned per-player carry/holdover/transfer metrics
    digest = build_aggregate_digest([game], {}, {}, anonymize_players=True, include_player_breakdown=True)
    op = digest["operator_profiles"][0]
    assert op["op_eligible_rounds"] == 3
    assert op["op_fielded_when_eligible"] == 3
    assert op["op_carry_rounds"] == 2
    assert op["op_fk_rounds"] == 1 and op["op_fk_wins"] == 1
    # P1-2: Cash-poor, high-net-worth carrier (pre_money=1800 < 3900, pre_net_worth=6500 >= 6000)
    # MUST land in lt_3900 cash bank tier (NOT gte_6000) while remaining eligible via carry!
    bank_by_tier = {row["tier"]: row for row in op["bank_curve"]}
    assert bank_by_tier["lt_3900"]["samples"] == 2  # Round 1 carrier (1800) + Round 3 receiver (1500)
    assert bank_by_tier["lt_3900"]["op_rate"] == pytest.approx(1.0)
    assert bank_by_tier["4700_5999"]["samples"] == 2  # Round 2 holdover (5200) + Round 3 dropper (5100)
    assert bank_by_tier["4700_5999"]["op_rate"] == pytest.approx(0.5)
    assert bank_by_tier["gte_6000"]["samples"] == 0
    # P0: singleton kill corridor suppressed
    assert op["sightline_corridors"] == []
    ac = digest["summary"]["audit_counters"]
    assert ac["dropped_singleton_corridors"] == 1
    assert ac["displayed_profile_dropped_singletons"] == 1
    assert ac["missing_supplement_games"] == 1
    assert ac["default_cadence_fallbacks"] == 1
    assert ac["unhandled_silent_fallbacks"] == 0
    # P1-2: CarrySniper had 2 eligible rounds, 3 total Op rounds (1 teammate transfer) -> rate 2/2 = 1.0
    sniper = op["top_snipers"][0]
    assert sniper["player"] == "Sniper Slot A"
    assert sniper["op_rounds"] == 3
    assert sniper["eligible_rounds"] == 2
    assert sniper["op_fielded_when_eligible"] == 2
    assert sniper["op_transfer_rounds"] == 1
    assert sniper["op_carry_rounds"] == 2
    assert sniper["op_fielding_rate"] == pytest.approx(1.0)


def test_saturated_profile_counts_all_singletons_pre_cap_and_reconciles_exclusions():
    """Verify P1-6:
    1. A profile hitting max_corridors_per_team_map MUST still count all trailing singleton buckets.
    2. Unmatched ability casts (missing supplement entry) are explicitly counted in excluded_no_supplement_casts
       and dynamically reconciled against candidate_casts so unhandled_silent_fallbacks == 0 without hardcoding.
    """
    bounds = {"min": {"x": 0.0, "y": 0.0}, "max": {"x": 10000.0, "y": 10000.0}}
    rounds = {
        1: RoundSnapshot(
            game_id="g_sat",
            round_number=1,
            freezetime_end_ts=1000.0,
            winner_team_id="t1",
            win_type="opponentEliminated",
            team_states={
                "t1": {
                    "team_id": "t1",
                    "team_name": "SatTeam",
                    "side": "defender",
                    "score_before": 0,
                    "avg_loadout": 4800.0,
                    "econ_tier": "full_buy",
                    "players": [
                        {
                            "id": "p1",
                            "name": "RealHandleShouldNotAppear",
                            "agent": "jett",
                            "pre_money": 5200.0,
                            "pre_net_worth": 5200.0,
                            "remaining_money": 500.0,
                            "loadout_value": 4700.0,
                            "has_operator": True,
                            "carried_operator": False,
                            "bought_operator": True,
                            "has_sniper": True,
                            "items": ["operator"],
                        }
                    ],
                }
            },
        )
    }

    def _mk_kill(kx: float, ky: float, vx: float, vy: float) -> KillEvent:
        return KillEvent(
            series_id="s_sat",
            game_id="g_sat",
            map_name="pearl",
            round_number=1,
            occurred_ts=1012.0,
            elapsed_round_s=12.0,
            killer_id="p1",
            killer_name="RealHandleShouldNotAppear",
            killer_team_id="t1",
            killer_team_name="SatTeam",
            killer_side="defender",
            killer_agent="jett",
            killer_x=kx,
            killer_y=ky,
            victim_id="v1",
            victim_x=vx,
            victim_y=vy,
            weapon="operator",
            is_first_kill=False,
        )

    # 2 repeated corridors (2 kills each) hitting max_corridors_per_team_map=2, PLUS 3 trailing singleton buckets!
    kills = [
        _mk_kill(500.0, 500.0, 9000.0, 9000.0),
        _mk_kill(600.0, 600.0, 9100.0, 9100.0),
        _mk_kill(3000.0, 500.0, 9000.0, 500.0),
        _mk_kill(3100.0, 600.0, 9100.0, 600.0),
        # 3 distinct singleton buckets
        _mk_kill(500.0, 3000.0, 500.0, 9000.0),
        _mk_kill(6000.0, 6000.0, 9000.0, 500.0),
        _mk_kill(9000.0, 3000.0, 500.0, 500.0),
    ]
    abilities = [
        AbilityCastEvent(
            grid_event_id="ev_ok",
            series_id="s_sat",
            game_id="g_sat",
            map_name="pearl",
            round_number=1,
            occurred_ts=1005.0,
            elapsed_round_s=5.0,
            player_id="p1",
            player_name="RealHandleShouldNotAppear",
            team_id="t1",
            team_name="SatTeam",
            side="defender",
            agent="brimstone",
            ability_id="sky-smoke",
            econ_tier="unknown",
        ),
        AbilityCastEvent(
            grid_event_id="ev_missing_supp",
            series_id="s_sat",
            game_id="g_sat",
            map_name="pearl",
            round_number=1,
            occurred_ts=1006.0,
            elapsed_round_s=6.0,
            player_id="p1",
            player_name="RealHandleShouldNotAppear",
            team_id="t1",
            team_name="SatTeam",
            side="defender",
            agent="brimstone",
            ability_id="sky-smoke",
            econ_tier="full_buy",
        ),
    ]
    supp = SupplementBundle(
        by_event_id={
            "ev_ok": ResolvedCast3D(
                grid_event_id="ev_ok",
                series_id="s_sat",
                game_id="g_sat",
                player_id="p1",
                ability="sky-smoke",
                slot="ABILITY_1",
                quality="ok",
                source_used="interpolated",
                pos_x=1000.0,
                pos_y=1000.0,
                pos_z=100.0,
                view_x=1.0,
                view_y=0.0,
                view_z=0.0,
                vel_x=0.0,
                vel_y=0.0,
                vel_z=0.0,
                sample_dt_ms=200.0,
            )
        },
        total_records=1,
        in_grid_resolved=1,
        quality_counts={"ok": 1},
        median_sample_dt_ms=200.0,
        sampling_rate_label="5Hz",
        cadence_defaulted=False,
    )
    game = GameSummary(
        series_id="s_sat",
        session=1,
        session_valid=True,
        game_id="g_sat",
        game_number=1,
        map_name="pearl",
        map_bounds=bounds,
        finished=True,
        teams=[{"id": "t1", "name": "SatTeam", "side": "defender", "score": 1, "won": True}],
        rounds=rounds,
        abilities=abilities,
        kills=kills,
        plants=[],
    )
    digest = build_aggregate_digest(
        [game],
        {"s_sat": supp},
        {},
        max_corridors_per_team_map=2,
        anonymize_players=True,
        include_player_breakdown=False,
    )
    op = digest["operator_profiles"][0]
    assert len(op["sightline_corridors"]) == 2
    ac = digest["summary"]["audit_counters"]
    assert ac["dropped_singleton_corridors"] == 3
    assert ac["displayed_profile_dropped_singletons"] == 3
    assert ac["candidate_casts"] == 2
    assert ac["joined_casts"] == 1
    assert ac["joined_ok"] == 1
    assert ac["excluded_no_supplement_casts"] == 1
    assert ac["excluded_by_reason"] == {"no_supplement_entry": 1}
    assert ac["economy_backfills_resolved"] == 1
    assert ac["default_economy_fallbacks"] == 0
    assert ac["unhandled_silent_fallbacks"] == 0
    assert op["top_snipers"] == []
    assert digest["summary"]["aggregation_scope"] == "team_map_only"
    assert digest["summary"]["per_player_rows_published"] == 0
    assert "RealHandleShouldNotAppear" not in json.dumps(digest)


def test_boundary_empty_and_malformed_inputs(tmp_path: Path):
    # Empty valid game list produces a valid 0-NaN empty digest
    empty_digest = build_aggregate_digest([], {}, {})
    ok, errs = validate_digest(empty_digest)
    assert ok and errs == []
    assert empty_digest["summary"]["valid_games_processed"] == 0

    # Malformed JSONL raises clear ValueError instead of crashing mysteriously
    bad_file = tmp_path / "broken.jsonl"
    bad_file.write_text('{"ok": 1}\n{not-valid-json\n', encoding="utf-8")
    with pytest.raises(ValueError, match="Malformed JSON"):
        list(iter_jsonl_zst(bad_file))

    # Empty file yields 0 rows cleanly
    empty_file = tmp_path / "empty.jsonl"
    empty_file.write_text("", encoding="utf-8")
    assert list(iter_jsonl_zst(empty_file)) == []

    # NaN / Inf coordinates in supplement or bank tier handled cleanly
    assert classify_bank_tier(float("nan")) == "lt_3900"
    nx, ny = normalize_xy(5000.0, 5000.0, {"min": {"x": 5000.0, "y": 5000.0}, "max": {"x": 5000.0, "y": 5000.0}})
    assert math.isfinite(nx) and math.isfinite(ny)
    assert resolve_supplement_record(
        {
            "in_grid": True,
            "grid_event_id": "nan-1",
            "quality": "ok",
            "interpolated": {"position": {"x": float("nan"), "y": 1.0, "z": 0.0}, "view": {"x": 1.0, "y": 0.0, "z": 0.0}},
        }
    ) is None

    # Schema validator rejects NaN and forbidden raw GRID keys
    syn = generate_synthetic_fixture()
    assert validate_digest(syn)[0] is True
    bad_nan = {**syn, "summary": {**syn["summary"], "rounds_processed": float("nan")}}
    assert validate_digest(bad_nan)[0] is False
    with pytest.raises(ValueError):
        dump_validated_json(bad_nan)

    bad_raw = {**syn, "events": [{"id": "leaked"}]}
    ok_raw, raw_errs = validate_digest(bad_raw)
    assert ok_raw is False
    assert any("Forbidden raw GRID key" in e for e in raw_errs)


def _assert_cross_tab_brief_invariants(digest: dict) -> None:
    """P1-1 & P1-2 regression checks:
    1. Every utility brief action MUST correspond to a visible cluster exported in utility_clusters.
    2. Every Operator brief action's printed pct & (k/N) fraction MUST match within <= 0.1pp
       and use op_bought_when_eligible / op_eligible_rounds (never total_rounds).
    3. summary.maps_covered must equal len(maps).
    """
    assert digest["summary"]["maps_covered"] == len(digest["maps"])

    visible_by_tm: dict[tuple[str, str], list[dict]] = {}
    for c in digest["utility_clusters"]:
        visible_by_tm.setdefault((c["team_id"], c["map"]), []).append(c)

    op_by_tm = {(p["team_id"], p["map"]): p for p in digest["operator_profiles"]}

    op_ratio_re = re.compile(
        r"([0-9]+(?:\.[0-9]+)?)% Operator fielding rate when eligible \((\d+)/(\d+) eligible rds\)"
    )
    util_actions_checked = 0
    op_actions_checked = 0

    for prof in digest["operator_profiles"]:
        if digest.get("source_mode") == "real_grid_aggregate":
            for lane in prof.get("sightline_corridors") or []:
                assert lane["kills"] >= 2, f"Singleton corridor found in real digest: {lane}"
                assert lane["origin"]["nx"] in (0.125, 0.375, 0.625, 0.875)
                assert lane["origin"]["ny"] in (0.125, 0.375, 0.625, 0.875)
                assert lane["target"]["nx"] in (0.125, 0.375, 0.625, 0.875)
                assert lane["target"]["ny"] in (0.125, 0.375, 0.625, 0.875)

    for brief in digest["counter_briefs"]:
        key = (brief["team_id"], brief["map"])
        visible_clusters = visible_by_tm.get(key, [])
        op = op_by_tm.get(key)
        for act in brief["actions"]:
            cat = act["category"]
            if cat in ("UTILITY_DENIAL", "TEMPO_PUNISH"):
                util_actions_checked += 1
                ref = act.get("cluster_ref")
                assert isinstance(ref, dict), f"Missing cluster_ref on {key} {cat}"
                matched = any(
                    c["side"] == ref["side"]
                    and c["agent"] == ref["agent"]
                    and c["ability"] == ref["ability"]
                    and c["sector"] == ref["sector"]
                    and c["count"] == ref["count"]
                    for c in visible_clusters
                )
                assert matched, (
                    f"Orphaned brief cluster on {key}: {ref} not found in visible Tab 1 clusters "
                    f"({[(c['agent'], c['ability'], c['sector'], c['count']) for c in visible_clusters]})"
                )
            elif cat == "OPERATOR_COUNTER":
                op_actions_checked += 1
                assert op is not None
                m = op_ratio_re.search(act["evidence"])
                assert m is not None, f"Operator evidence ratio format mismatch: {act['evidence']}"
                printed_pct = float(m.group(1))
                num = int(m.group(2))
                den = int(m.group(3))
                assert den == op["op_eligible_rounds"], (
                    f"Denominator mismatch on {key}: printed {den}, expected op_eligible_rounds={op['op_eligible_rounds']}"
                )
                assert num == op["op_fielded_when_eligible"], (
                    f"Numerator mismatch on {key}: printed {num}, expected op_fielded_when_eligible={op['op_fielded_when_eligible']}"
                )
                true_pct = (num / max(den, 1)) * 100.0
                assert abs(printed_pct - true_pct) <= 0.1, (
                    f"Percentage/ratio drift on {key}: printed {printed_pct}% vs {num}/{den}={true_pct:.2f}%"
                )

    assert util_actions_checked >= 1
    assert op_actions_checked >= 1
    assert "audit_counters" in digest["summary"]
    ac = digest["summary"]["audit_counters"]
    assert ac["candidate_casts"] == ac["joined_casts"] + ac["excluded_no_supplement_casts"]
    assert ac["joined_casts"] == (
        ac["joined_ok"]
        + ac["gap_exceeded_fallbacks"]
        + ac["missing_after_fallbacks"]
        + ac["missing_before_fallbacks"]
    )
    assert ac["missing_supplement_games"] == 0
    assert ac["unhandled_silent_fallbacks"] == 0
    if digest.get("source_mode") == "real_grid_aggregate":
        assert ac["candidate_casts"] == 31_355
        assert ac["joined_casts"] == 31_319
        assert ac["joined_ok"] == 31_235
        assert ac["gap_exceeded_fallbacks"] == 81
        assert ac["missing_after_fallbacks"] == 3
        assert ac["excluded_no_supplement_casts"] == 36
        assert ac["economy_backfills_resolved"] == 7_610
        assert ac["default_economy_fallbacks"] == 0
        assert ac["default_cadence_fallbacks"] == 0
        assert ac["dropped_singleton_corridors"] == 86
        assert ac["displayed_profile_dropped_singletons"] == 62
        # P1-5: Public real_grid_aggregate MUST be strictly team/map-only (0 per-person rows, 0 individual targeting)
        assert digest["summary"]["aggregation_scope"] == "team_map_only"
        assert digest["summary"]["per_player_rows_published"] == 0
        for prof in digest["operator_profiles"]:
            assert prof["top_snipers"] == [], f"Unexpected per-person rows in real digest: {prof['top_snipers']}"
        for brief in digest["counter_briefs"]:
            for act in brief["actions"]:
                if act["category"] == "OPERATOR_COUNTER":
                    assert "Sniper Slot" not in act["headline"]
                    assert not re.search(r"Track\s+.+?\s*\([^)]+\)", act["headline"])
    else:
        # Synthetic fixture showcases the per-player breakdown schema clearly badged synthetic
        assert digest.get("is_synthetic") is True
        assert digest["summary"]["aggregation_scope"] == "synthetic_full_preview"
        assert len(digest["operator_profiles"][0]["top_snipers"]) == 2


def test_cross_tab_cluster_parity_and_operator_ratio_math(repo_root: Path):
    for rel in ("web/data/demo_digest.json", "web/data/synthetic_fixture.json"):
        p = repo_root / rel
        assert p.exists(), f"Missing bundle {rel}"
        digest = json.loads(p.read_text(encoding="utf-8"))
        _assert_cross_tab_brief_invariants(digest)

