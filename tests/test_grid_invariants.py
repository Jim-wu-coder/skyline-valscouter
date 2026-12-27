"""Tests for GRID streaming invariants, rollback handling, multi-session isolation,
3D supplement gap_exceeded fallback, and 100% parity against official meta/games.csv.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from pipeline.build_scouting_digest import verify_games_parity
from pipeline.grid_stream import merge_partial_state, parse_series_envelopes, parse_series_file
from pipeline.supplement import load_supplement_records, resolve_supplement_record


def test_partial_state_merge_preserves_unmentioned_fields():
    base = {
        "id": "s1",
        "valid": True,
        "games": [
            {
                "id": "g1",
                "map": {"name": "lotus", "bounds": {"min": {"x": 0, "y": 0}, "max": {"x": 1000, "y": 1000}}},
                "teams": [
                    {
                        "id": "t1",
                        "name": "Cloud9",
                        "side": "attacker",
                        "score": 5,
                        "players": [
                            {"id": "p1", "name": "Alpha", "character": {"name": "sova"}, "money": 3200},
                            {"id": "p2", "name": "Beta", "character": {"name": "omen"}, "money": 4100},
                        ],
                    }
                ],
            },
            {"id": "g2", "map": {"name": "haven"}, "teams": []},
        ],
    }
    patch = {
        "id": "s1",
        "games": [
            {
                "id": "g1",
                "teams": [
                    {
                        "id": "t1",
                        "score": 6,
                        "players": [{"id": "p1", "money": 2900}],
                    }
                ],
            }
        ],
    }
    merged = merge_partial_state(base, patch)
    assert len(merged["games"]) == 2
    g1 = merged["games"][0]
    assert g1["map"]["name"] == "lotus"
    t1 = g1["teams"][0]
    assert t1["score"] == 6
    assert t1["side"] == "attacker"
    assert len(t1["players"]) == 2
    assert t1["players"][0]["character"]["name"] == "sova"
    assert t1["players"][0]["money"] == 2900
    assert t1["players"][1]["money"] == 4100


def test_rollback_event_drops_abandoned_game_and_events():
    envelopes = [
        {
            "seriesId": "999001",
            "sequenceNumber": 1,
            "occurredAt": "2026-07-01T12:00:00.000Z",
            "events": [{"id": "e1", "type": "grid-started-feed", "includesFullState": False}],
        },
        {
            "seriesId": "999001",
            "sequenceNumber": 2,
            "occurredAt": "2026-07-01T12:01:00.000Z",
            "events": [
                {
                    "id": "e2",
                    "type": "series-started-game",
                    "includesFullState": True,
                    "seriesState": {
                        "id": "999001",
                        "valid": True,
                        "games": [
                            {
                                "id": "game-abandoned",
                                "sequenceNumber": 1,
                                "map": {"name": "ascent", "bounds": {"min": {"x": 0, "y": 0}, "max": {"x": 100, "y": 100}}},
                                "teams": [{"id": "t1", "name": "A", "side": "attacker", "score": 2, "players": []}],
                            }
                        ],
                    },
                }
            ],
        },
        {
            "seriesId": "999001",
            "sequenceNumber": 3,
            "occurredAt": "2026-07-01T12:05:00.000Z",
            "events": [
                {
                    "id": "e3",
                    "type": "series-!started-game",
                    "target": {"type": "game", "id": "game-abandoned"},
                    "includesFullState": False,
                },
                {
                    "id": "e4",
                    "type": "series-started-game",
                    "includesFullState": True,
                    "seriesState": {
                        "id": "999001",
                        "valid": True,
                        "games": [
                            {
                                "id": "game-replayed",
                                "sequenceNumber": 1,
                                "finished": True,
                                "map": {"name": "ascent", "bounds": {"min": {"x": 0, "y": 0}, "max": {"x": 100, "y": 100}}},
                                "teams": [
                                    {"id": "t1", "name": "A", "side": "attacker", "score": 13, "won": True, "players": []},
                                    {"id": "t2", "name": "B", "side": "defender", "score": 9, "won": False, "players": []},
                                ],
                            }
                        ],
                    },
                },
            ],
        },
    ]
    sessions = parse_series_envelopes(iter(envelopes), series_id_fallback="999001")
    assert len(sessions) == 1
    assert "game-abandoned" in sessions[0].rolled_back_game_ids
    assert [g.game_id for g in sessions[0].games] == ["game-replayed"]
    assert sessions[0].games[0].teams[0]["score"] == 13


def test_dual_session_isolation_synthetic():
    envelopes = [
        {
            "seriesId": "999002",
            "sequenceNumber": 1,
            "occurredAt": "2026-07-01T10:00:00.000Z",
            "events": [
                {
                    "id": "e1",
                    "type": "grid-started-feed",
                    "includesFullState": True,
                    "seriesState": {
                        "id": "999002",
                        "valid": True,
                        "games": [
                            {
                                "id": "real-game-1",
                                "sequenceNumber": 1,
                                "finished": True,
                                "map": {"name": "lotus"},
                                "teams": [{"id": "t1", "name": "A", "score": 13, "won": True, "players": []}],
                            }
                        ],
                    },
                }
            ],
        },
        {
            "seriesId": "999002",
            "sequenceNumber": 1,
            "occurredAt": "2026-07-03T10:00:00.000Z",
            "events": [
                {
                    "id": "e2",
                    "type": "grid-started-feed",
                    "includesFullState": True,
                    "seriesState": {"id": "999002", "valid": False, "games": []},
                }
            ],
        },
    ]
    sessions = parse_series_envelopes(iter(envelopes), series_id_fallback="999002")
    assert len(sessions) == 2
    assert sessions[0].session == 1 and sessions[0].session_valid is True and len(sessions[0].games) == 1
    assert sessions[1].session == 2 and sessions[1].session_valid is False and len(sessions[1].games) == 0


def test_supplement_gap_exceeded_never_uses_interpolated():
    # Simulate death-boundary cast: frame_before is -16ms (real cast spot), frame_after is +14500ms (next round spawn!),
    # interpolated is a phantom mid-wall point that MUST be rejected.
    rec = {
        "series_id": "2972877",
        "game_id": "g1",
        "grid_event_id": "evt-gap-1",
        "in_grid": True,
        "player_id": "p1",
        "ability": "recon-bolt",
        "slot": "ABILITY_2",
        "quality": "gap_exceeded",
        "frame_before": {
            "offset_ms": -16,
            "position": {"x": 4000.0, "y": 2000.0, "z": 120.0},
            "view": {"x": 1.0, "y": 0.0, "z": 0.0},
            "velocity": {"x": 0.0, "y": 0.0, "z": 0.0},
        },
        "frame_after": {
            "offset_ms": 14500,
            "position": {"x": -9000.0, "y": -9000.0, "z": 500.0},
            "view": {"x": 0.0, "y": 1.0, "z": 0.0},
            "velocity": {"x": 0.0, "y": 0.0, "z": 0.0},
        },
        "interpolated": {
            "position": {"x": -2500.0, "y": -3500.0, "z": 310.0},
            "view": {"x": 0.707, "y": 0.707, "z": 0.0},
            "velocity": {"x": 0.0, "y": 0.0, "z": 0.0},
        },
    }
    resolved = resolve_supplement_record(rec)
    assert resolved is not None
    assert resolved.source_used == "frame_before"
    assert resolved.pos_x == pytest.approx(4000.0)
    assert resolved.pos_y == pytest.approx(2000.0)
    assert resolved.pos_z == pytest.approx(120.0)

    # Verify missing_both and in_grid=False return None cleanly
    assert resolve_supplement_record({**rec, "quality": "missing_both"}) is None
    assert resolve_supplement_record({**rec, "in_grid": False}) is None


def test_supplement_hz_cadence_detection():
    records_5hz = [
        {
            "series_id": "s5",
            "game_id": "g1",
            "grid_event_id": f"e{i}",
            "in_grid": True,
            "player_id": "p1",
            "ability": "shear",
            "slot": "ABILITY_1",
            "quality": "ok",
            "frame_before": {"offset_ms": -80, "position": {"x": 1, "y": 2, "z": 3}, "view": {"x": 1, "y": 0, "z": 0}},
            "frame_after": {"offset_ms": 120, "position": {"x": 1, "y": 2, "z": 3}, "view": {"x": 1, "y": 0, "z": 0}},
            "interpolated": {"position": {"x": 1, "y": 2, "z": 3}, "view": {"x": 1, "y": 0, "z": 0}, "velocity": {"x": 0, "y": 0, "z": 0}},
        }
        for i in range(5)
    ]
    records_1hz = [
        {
            **r,
            "frame_before": {"offset_ms": -400, "position": {"x": 1, "y": 2, "z": 3}, "view": {"x": 1, "y": 0, "z": 0}},
            "frame_after": {"offset_ms": 600, "position": {"x": 1, "y": 2, "z": 3}, "view": {"x": 1, "y": 0, "z": 0}},
        }
        for r in records_5hz
    ]
    b5 = load_supplement_records(records_5hz)
    b1 = load_supplement_records(records_1hz)
    assert b5.sampling_rate_label == "5Hz" and b5.median_sample_dt_ms == pytest.approx(200.0)
    assert b1.sampling_rate_label == "1Hz" and b1.median_sample_dt_ms == pytest.approx(1000.0)


def test_real_grid_edge_cases_and_games_csv_parity(grid_data_dir: Path | None):
    if grid_data_dir is None:
        pytest.skip("Local STL_DATA_DIR not present in environment")

    # Test representative real Cloud9 GC (5Hz), Cloud9 VCT (1Hz), dual-session 2855006, and invalid 2855902
    sample_sids = ["2972877", "2748746", "2855006", "2855902"]
    parsed_by_sid = {}
    for sid in sample_sids:
        fpath = grid_data_dir / "val" / f"events_{sid}_grid.jsonl.zst"
        if fpath.exists():
            parsed_by_sid[sid] = parse_series_file(fpath)

    assert len(parsed_by_sid) >= 2
    if "2855006" in parsed_by_sid:
        assert len(parsed_by_sid["2855006"]) == 2
    if "2855902" in parsed_by_sid:
        assert parsed_by_sid["2855902"][0].session_valid is False
        assert len(parsed_by_sid["2855902"][0].games) == 0

    checked, mismatches = verify_games_parity(grid_data_dir, parsed_by_sid)
    assert checked >= 4
    assert mismatches == []
