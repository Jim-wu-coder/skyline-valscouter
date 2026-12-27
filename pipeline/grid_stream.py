"""Streaming GRID .jsonl.zst parser with partial-state merging, rollback handling, and session isolation.

Strictly streams compressed feeds without decompressing whole files to disk.
Handles all documented GRID data caveats:
  - Partial seriesState merging when includesFullState is False
  - Explicit '!' rollback events (e.g. series-!started-game)
  - Multi-session files (multiple grid-started-feed envelopes / sequenceNumber resets)
  - GRID session validity flag (valid: true/false)
"""

from __future__ import annotations

import copy
import datetime as dt
import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator

try:
    from compression import zstd as _stdlib_zstd  # Python 3.14+
except ImportError:  # pragma: no cover
    _stdlib_zstd = None

try:
    import zstandard as _zstandard
except ImportError:  # pragma: no cover
    _zstandard = None


def open_zst_text(path: Path | str):
    """Open a .jsonl.zst (or plain .jsonl) file for UTF-8 line streaming."""
    p = Path(path)
    if p.suffix == ".zst":
        if _stdlib_zstd is not None:
            return _stdlib_zstd.open(p, "rt", encoding="utf-8")
        if _zstandard is not None:
            return _zstandard.open(p, "rt", encoding="utf-8")
        raise RuntimeError("Neither stdlib compression.zstd nor zstandard is available.")
    return p.open("rt", encoding="utf-8")


def iter_jsonl_zst(path: Path | str) -> Iterator[dict[str, Any]]:
    """Yield parsed JSON objects from a .jsonl.zst or .jsonl file, skipping blank lines."""
    with open_zst_text(path) as handle:
        for line_no, raw_line in enumerate(handle, start=1):
            stripped = raw_line.strip()
            if not stripped:
                continue
            try:
                obj = json.loads(stripped)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Malformed JSON at {path}:{line_no}: {exc}") from exc
            if not isinstance(obj, dict):
                raise ValueError(f"Expected JSON object at {path}:{line_no}, got {type(obj).__name__}")
            yield obj


def parse_iso_timestamp(ts: str | None) -> float:
    """Convert an ISO-8601 UTC timestamp string to POSIX epoch seconds."""
    if not ts:
        return 0.0
    try:
        parsed = dt.datetime.fromisoformat(ts.replace("Z", "+00:00"))
        return parsed.timestamp()
    except ValueError:
        return 0.0


def _merge_list_by_id(base_list: list[Any], patch_list: list[Any]) -> list[Any]:
    """Merge a partial list of dicts carrying 'id' keys into base_list without dropping absent entries."""
    if not patch_list:
        return base_list
    if not all(isinstance(item, dict) and "id" in item for item in patch_list):
        return list(patch_list)
    if not all(isinstance(item, dict) and "id" in item for item in base_list):
        return list(patch_list)

    index_by_id = {str(item["id"]): idx for idx, item in enumerate(base_list)}
    for patch_item in patch_list:
        item_id = str(patch_item["id"])
        if item_id in index_by_id:
            idx = index_by_id[item_id]
            base_list[idx] = merge_partial_state(base_list[idx], patch_item)
        else:
            index_by_id[item_id] = len(base_list)
            base_list.append(patch_item)
    return base_list


def merge_partial_state(base: Any, patch: Any) -> Any:
    """Recursively merge a partial GRID seriesState into the running full state by ID.

    Missing keys or absent list items in `patch` are preserved from `base`.
    """
    if patch is None:
        return base
    if not isinstance(base, dict) or not isinstance(patch, dict):
        return patch

    for key, patch_val in patch.items():
        if patch_val is None:
            continue
        if key not in base or base[key] is None:
            base[key] = patch_val
        elif isinstance(base[key], dict) and isinstance(patch_val, dict):
            base[key] = merge_partial_state(base[key], patch_val)
        elif isinstance(base[key], list) and isinstance(patch_val, list):
            base[key] = _merge_list_by_id(base[key], patch_val)
        else:
            base[key] = patch_val
    return base


def classify_economy_tier(round_number: int, avg_loadout_value: float) -> str:
    """Classify a team's round buy tier using standard pro VALORANT loadout thresholds."""
    if round_number in (1, 13):
        return "pistol"
    if not math.isfinite(avg_loadout_value) or avg_loadout_value < 1800.0:
        return "eco"
    if avg_loadout_value < 3500.0:
        return "force_half"
    return "full_buy"


@dataclass
class RoundSnapshot:
    game_id: str
    round_number: int
    freezetime_end_ts: float
    team_states: dict[str, dict[str, Any]] = field(default_factory=dict)
    winner_team_id: str | None = None
    win_type: str | None = None


@dataclass
class AbilityCastEvent:
    grid_event_id: str
    series_id: str
    game_id: str
    map_name: str
    round_number: int
    occurred_ts: float
    elapsed_round_s: float
    player_id: str
    player_name: str
    team_id: str
    team_name: str
    side: str
    agent: str
    ability_id: str
    econ_tier: str


@dataclass
class KillEvent:
    series_id: str
    game_id: str
    map_name: str
    round_number: int
    occurred_ts: float
    elapsed_round_s: float
    killer_id: str
    killer_name: str
    killer_team_id: str
    killer_team_name: str
    killer_side: str
    killer_agent: str
    killer_x: float
    killer_y: float
    victim_id: str
    victim_x: float
    victim_y: float
    weapon: str
    is_first_kill: bool


@dataclass
class PlantEvent:
    game_id: str
    map_name: str
    round_number: int
    x: float
    y: float


@dataclass
class GameSummary:
    series_id: str
    session: int
    session_valid: bool
    game_id: str
    game_number: int
    map_name: str
    map_bounds: dict[str, dict[str, float]]
    finished: bool
    teams: list[dict[str, Any]]
    rounds: dict[int, RoundSnapshot] = field(default_factory=dict)
    abilities: list[AbilityCastEvent] = field(default_factory=list)
    kills: list[KillEvent] = field(default_factory=list)
    plants: list[PlantEvent] = field(default_factory=list)


@dataclass
class SeriesSessionResult:
    series_id: str
    session: int
    session_valid: bool
    rolled_back_game_ids: set[str]
    games: list[GameSummary]
    envelope_count: int
    event_count: int


def _extract_weapon_from_kill(ev: dict[str, Any]) -> str:
    actor = ev.get("actor") or {}
    delta = actor.get("stateDelta") or {}
    for scope in ("series", "game", "round"):
        wk = (delta.get(scope) or {}).get("weaponKills")
        if isinstance(wk, dict) and wk:
            return str(next(iter(wk.keys()))).lower()
    return "unknown"


def _extract_is_first_kill(ev: dict[str, Any]) -> bool:
    actor = ev.get("actor") or {}
    delta = actor.get("stateDelta") or {}
    for scope in ("round", "game", "series"):
        if (delta.get(scope) or {}).get("firstKill") is True:
            return True
    return False


def _extract_ability_id(ev: dict[str, Any]) -> str:
    target = ev.get("target") or {}
    if target.get("id"):
        return str(target["id"]).lower()
    st = target.get("state") or {}
    if st.get("id"):
        return str(st["id"]).lower()
    if st.get("name"):
        return str(st["name"]).lower().replace(" ", "-")
    return "unknown"


def _safe_xy(pos: Any) -> tuple[float, float] | None:
    if not isinstance(pos, dict):
        return None
    x, y = pos.get("x"), pos.get("y")
    if isinstance(x, (int, float)) and isinstance(y, (int, float)):
        fx, fy = float(x), float(y)
        if math.isfinite(fx) and math.isfinite(fy):
            return fx, fy
    return None


def _build_session_result(
    series_id: str,
    session_idx: int,
    last_full_state: dict[str, Any] | None,
    running_state: dict[str, Any],
    rolled_back_game_ids: set[str],
    game_rounds: dict[str, dict[int, RoundSnapshot]],
    game_abilities: dict[str, list[AbilityCastEvent]],
    game_kills: dict[str, list[KillEvent]],
    game_plants: dict[str, list[PlantEvent]],
    envelope_count: int,
    event_count: int,
) -> SeriesSessionResult:
    final_state = last_full_state if last_full_state is not None else running_state
    session_valid = bool(final_state.get("valid", False))

    games_out: list[GameSummary] = []
    for raw_game in final_state.get("games") or []:
        gid = str(raw_game.get("id", ""))
        if not gid or gid in rolled_back_game_ids:
            continue
        raw_map = raw_game.get("map") or {}
        map_name = str(raw_map.get("name", "unknown")).lower()
        bounds = raw_map.get("bounds") or {}
        teams_summary = []
        for t in raw_game.get("teams") or []:
            teams_summary.append(
                {
                    "id": str(t.get("id", "")),
                    "name": str(t.get("name", "")),
                    "side": str(t.get("side", "")).lower(),
                    "score": int(t.get("score") or 0),
                    "won": bool(t.get("won", False)),
                }
            )
        games_out.append(
            GameSummary(
                series_id=series_id,
                session=session_idx,
                session_valid=session_valid,
                game_id=gid,
                game_number=int(raw_game.get("sequenceNumber") or len(games_out) + 1),
                map_name=map_name,
                map_bounds=bounds,
                finished=bool(raw_game.get("finished", False)),
                teams=teams_summary,
                rounds=game_rounds.get(gid, {}),
                abilities=game_abilities.get(gid, []),
                kills=game_kills.get(gid, []),
                plants=game_plants.get(gid, []),
            )
        )

    return SeriesSessionResult(
        series_id=series_id,
        session=session_idx,
        session_valid=session_valid,
        rolled_back_game_ids=set(rolled_back_game_ids),
        games=games_out,
        envelope_count=envelope_count,
        event_count=event_count,
    )


def _find_active_game(state: dict[str, Any], ev: dict[str, Any], rolled_back: set[str]) -> dict[str, Any] | None:
    """Locate the currently active game dict inside merged running_state."""
    ev_games = (ev.get("seriesState") or {}).get("games") or []
    target_gid: str | None = None
    if len(ev_games) == 1 and ev_games[0].get("id"):
        target_gid = str(ev_games[0]["id"])
    elif ev_games:
        for g in reversed(ev_games):
            gid = str(g.get("id", ""))
            if gid and gid not in rolled_back and not g.get("finished"):
                target_gid = gid
                break
        if target_gid is None:
            target_gid = str(ev_games[-1].get("id", ""))

    state_games = state.get("games") or []
    if target_gid:
        for g in state_games:
            if str(g.get("id", "")) == target_gid:
                return g
    for g in reversed(state_games):
        gid = str(g.get("id", ""))
        if gid and gid not in rolled_back and not g.get("finished"):
            return g
    for g in reversed(state_games):
        gid = str(g.get("id", ""))
        if gid and gid not in rolled_back:
            return g
    return None


def parse_series_envelopes(
    envelopes: Iterator[dict[str, Any]],
    series_id_fallback: str = "unknown",
) -> list[SeriesSessionResult]:
    """Stream-parse GRID envelopes into isolated feed sessions with full state integrity."""
    sessions: list[SeriesSessionResult] = []

    session_idx = 0
    series_id = series_id_fallback
    running_state: dict[str, Any] = {}
    last_full_state: dict[str, Any] | None = None
    rolled_back_game_ids: set[str] = set()

    # Per-game mutable accumulators for the active session
    game_rounds: dict[str, dict[int, RoundSnapshot]] = {}
    game_abilities: dict[str, list[AbilityCastEvent]] = {}
    game_kills: dict[str, list[KillEvent]] = {}
    game_plants: dict[str, list[PlantEvent]] = {}
    current_round_by_game: dict[str, int] = {}
    pre_buy_money_by_game_round: dict[tuple[str, int], dict[str, dict[str, Any]]] = {}
    player_context_by_game: dict[str, dict[str, dict[str, Any]]] = {}

    envelope_count = 0
    event_count = 0
    last_seq_num = 0

    def _flush_current_session() -> None:
        if session_idx == 0:
            return
        sessions.append(
            _build_session_result(
                series_id=series_id,
                session_idx=session_idx,
                last_full_state=last_full_state,
                running_state=running_state,
                rolled_back_game_ids=rolled_back_game_ids,
                game_rounds=game_rounds,
                game_abilities=game_abilities,
                game_kills=game_kills,
                game_plants=game_plants,
                envelope_count=envelope_count,
                event_count=event_count,
            )
        )

    def _reset_session(new_idx: int) -> None:
        nonlocal session_idx, running_state, last_full_state, rolled_back_game_ids
        nonlocal game_rounds, game_abilities, game_kills, game_plants
        nonlocal current_round_by_game, pre_buy_money_by_game_round, player_context_by_game
        nonlocal envelope_count, event_count, last_seq_num
        session_idx = new_idx
        running_state = {}
        last_full_state = None
        rolled_back_game_ids = set()
        game_rounds = {}
        game_abilities = {}
        game_kills = {}
        game_plants = {}
        current_round_by_game = {}
        pre_buy_money_by_game_round = {}
        player_context_by_game = {}
        envelope_count = 0
        event_count = 0
        last_seq_num = 0

    for env in envelopes:
        if not isinstance(env, dict):
            continue
        events = env.get("events")
        if not isinstance(events, list):
            continue

        env_sid = str(env.get("seriesId") or series_id)
        if env_sid:
            series_id = env_sid

        seq_num = int(env.get("sequenceNumber") or 0)
        starts_new_feed = any(
            isinstance(ev, dict) and ev.get("type") == "grid-started-feed" for ev in events
        )
        if session_idx == 0:
            _reset_session(1)
        elif starts_new_feed or (seq_num > 0 and last_seq_num > 0 and seq_num < last_seq_num):
            _flush_current_session()
            _reset_session(session_idx + 1)

        if seq_num > 0:
            last_seq_num = seq_num
        envelope_count += 1
        env_ts = parse_iso_timestamp(env.get("occurredAt"))

        for ev in events:
            if not isinstance(ev, dict):
                continue
            event_count += 1
            ev_type = str(ev.get("type") or "")
            ss = ev.get("seriesState")
            if isinstance(ss, dict):
                if ev.get("includesFullState"):
                    running_state = ss
                    last_full_state = ss
                else:
                    running_state = merge_partial_state(running_state, ss)

            # Handle explicit game rollback ('series-!started-game')
            if ev_type == "series-!started-game":
                target_id = str((ev.get("target") or {}).get("id") or "")
                if target_id:
                    rolled_back_game_ids.add(target_id)
                    if isinstance(running_state.get("games"), list):
                        running_state["games"] = [
                            g for g in running_state["games"] if str(g.get("id", "")) != target_id
                        ]
                continue

            active_game = _find_active_game(running_state, ev, rolled_back_game_ids)
            if active_game is None:
                continue
            gid = str(active_game.get("id") or "")
            if not gid or gid in rolled_back_game_ids:
                continue

            map_name = str((active_game.get("map") or {}).get("name") or "unknown").lower()

            # Refresh player -> (team, side, agent, name) context whenever teams have full info
            p_ctx = player_context_by_game.setdefault(gid, {})
            for team in active_game.get("teams") or []:
                tid = str(team.get("id") or "")
                tname = str(team.get("name") or "")
                tside = str(team.get("side") or "").lower()
                for pl in team.get("players") or []:
                    pid = str(pl.get("id") or "")
                    if not pid:
                        continue
                    cur = p_ctx.setdefault(
                        pid,
                        {
                            "player_name": "",
                            "team_id": tid,
                            "team_name": tname,
                            "side": tside,
                            "agent": "unknown",
                        },
                    )
                    if pl.get("name"):
                        cur["player_name"] = str(pl["name"])
                    if tid:
                        cur["team_id"] = tid
                    if tname:
                        cur["team_name"] = tname
                    if tside:
                        cur["side"] = tside
                    char = pl.get("character")
                    if isinstance(char, dict) and (char.get("name") or char.get("id")):
                        cur["agent"] = str(char.get("name") or char.get("id")).lower()

            # Track round transitions
            if ev_type == "game-started-round":
                rnum = int(
                    ((ev.get("target") or {}).get("state") or {}).get("sequenceNumber")
                    or current_round_by_game.get(gid, 0) + 1
                )
                current_round_by_game[gid] = rnum

            elif ev_type == "round-started-freezetime":
                rnum = int(
                    ((ev.get("actor") or {}).get("state") or {}).get("sequenceNumber")
                    or current_round_by_game.get(gid, 0)
                    or 1
                )
                current_round_by_game[gid] = rnum
                # Snapshot pre-buy credits & carried items before players purchase
                pre_map: dict[str, dict[str, Any]] = {}
                for team in active_game.get("teams") or []:
                    for pl in team.get("players") or []:
                        pid = str(pl.get("id") or "")
                        if not pid:
                            continue
                        items = [
                            str(it.get("id", "")).lower()
                            for it in ((pl.get("inventory") or {}).get("items") or [])
                            if isinstance(it, dict)
                        ]
                        pre_map[pid] = {
                            "pre_money": float(pl.get("money") or 0.0),
                            "pre_loadout": float(pl.get("loadoutValue") or 0.0),
                            "pre_net_worth": float(pl.get("netWorth") or 0.0),
                            "pre_items": items,
                        }
                pre_buy_money_by_game_round[(gid, rnum)] = pre_map

            elif ev_type == "round-ended-freezetime":
                rnum = int(
                    ((ev.get("actor") or {}).get("state") or {}).get("sequenceNumber")
                    or current_round_by_game.get(gid, 0)
                    or 1
                )
                current_round_by_game[gid] = rnum
                pre_map = pre_buy_money_by_game_round.get((gid, rnum), {})
                snap = RoundSnapshot(
                    game_id=gid,
                    round_number=rnum,
                    freezetime_end_ts=env_ts,
                )
                for team in active_game.get("teams") or []:
                    tid = str(team.get("id") or "")
                    tname = str(team.get("name") or "")
                    tside = str(team.get("side") or "").lower()
                    players_info = []
                    loadout_sum = 0.0
                    for pl in team.get("players") or []:
                        pid = str(pl.get("id") or "")
                        items = [
                            str(it.get("id", "")).lower()
                            for it in ((pl.get("inventory") or {}).get("items") or [])
                            if isinstance(it, dict)
                        ]
                        loadout_val = float(pl.get("loadoutValue") or 0.0)
                        rem_money = float(pl.get("money") or 0.0)
                        net_worth = float(pl.get("netWorth") or (rem_money + loadout_val))
                        loadout_sum += loadout_val
                        pre = pre_map.get(pid, {})
                        # Purchasing power at round start (prefer pre_money, fallback to net_worth)
                        pre_money = float(pre.get("pre_money", net_worth))
                        pre_net = float(pre.get("pre_net_worth", net_worth))
                        had_op_before = "operator" in (pre.get("pre_items") or [])
                        has_op = "operator" in items
                        has_sniper = any(w in items for w in ("operator", "outlaw", "marshal"))
                        ctx = p_ctx.get(pid, {})
                        players_info.append(
                            {
                                "id": pid,
                                "name": str(pl.get("name") or ctx.get("player_name") or pid),
                                "agent": ctx.get("agent", "unknown"),
                                "pre_money": pre_money,
                                "pre_net_worth": pre_net,
                                "remaining_money": rem_money,
                                "loadout_value": loadout_val,
                                "has_operator": has_op,
                                "carried_operator": had_op_before,
                                "bought_operator": has_op and not had_op_before,
                                "has_sniper": has_sniper,
                                "items": items,
                            }
                        )
                    n_pl = max(len(players_info), 1)
                    avg_loadout = loadout_sum / n_pl
                    econ_tier = classify_economy_tier(rnum, avg_loadout)
                    snap.team_states[tid] = {
                        "team_id": tid,
                        "team_name": tname,
                        "side": tside,
                        "score_before": int(team.get("score") or 0),
                        "avg_loadout": round(avg_loadout, 1),
                        "econ_tier": econ_tier,
                        "players": players_info,
                    }
                game_rounds.setdefault(gid, {})[rnum] = snap

            elif ev_type == "team-won-round":
                rnum = int(
                    ((ev.get("target") or {}).get("state") or {}).get("sequenceNumber")
                    or current_round_by_game.get(gid, 0)
                )
                winner_tid = str((ev.get("actor") or {}).get("id") or "")
                win_type = str(
                    (((ev.get("actor") or {}).get("stateDelta") or {}).get("round") or {}).get(
                        "winType", ""
                    )
                )
                snap = game_rounds.setdefault(gid, {}).get(rnum)
                if snap is not None and winner_tid:
                    snap.winner_team_id = winner_tid
                    snap.win_type = win_type

            elif ev_type == "player-used-ability":
                pid = str((ev.get("actor") or {}).get("id") or "")
                ev_id = str(ev.get("id") or "")
                if not pid or not ev_id:
                    continue
                rnum = current_round_by_game.get(gid, 0)
                ctx = p_ctx.get(pid, {})
                tid = ctx.get("team_id", "")
                snap = game_rounds.get(gid, {}).get(rnum)
                econ_tier = "unknown"
                elapsed_s = 0.0
                if snap is not None:
                    elapsed_s = max(0.0, env_ts - snap.freezetime_end_ts) if snap.freezetime_end_ts else 0.0
                    t_st = snap.team_states.get(tid)
                    if t_st:
                        econ_tier = t_st["econ_tier"]
                game_abilities.setdefault(gid, []).append(
                    AbilityCastEvent(
                        grid_event_id=ev_id,
                        series_id=series_id,
                        game_id=gid,
                        map_name=map_name,
                        round_number=rnum,
                        occurred_ts=env_ts,
                        elapsed_round_s=elapsed_s,
                        player_id=pid,
                        player_name=ctx.get("player_name", pid),
                        team_id=tid,
                        team_name=ctx.get("team_name", ""),
                        side=ctx.get("side", "unknown"),
                        agent=ctx.get("agent", "unknown"),
                        ability_id=_extract_ability_id(ev),
                        econ_tier=econ_tier,
                    )
                )

            elif ev_type == "player-killed-player":
                killer_id = str((ev.get("actor") or {}).get("id") or "")
                victim_id = str((ev.get("target") or {}).get("id") or "")
                k_pos = _safe_xy((((ev.get("actor") or {}).get("state") or {}).get("game") or {}).get("position"))
                v_pos = _safe_xy((((ev.get("target") or {}).get("state") or {}).get("game") or {}).get("position"))
                if not killer_id or not victim_id or k_pos is None or v_pos is None:
                    continue
                rnum = current_round_by_game.get(gid, 0)
                ctx = p_ctx.get(killer_id, {})
                snap = game_rounds.get(gid, {}).get(rnum)
                elapsed_s = (
                    max(0.0, env_ts - snap.freezetime_end_ts)
                    if (snap is not None and snap.freezetime_end_ts)
                    else 0.0
                )
                game_kills.setdefault(gid, []).append(
                    KillEvent(
                        series_id=series_id,
                        game_id=gid,
                        map_name=map_name,
                        round_number=rnum,
                        occurred_ts=env_ts,
                        elapsed_round_s=elapsed_s,
                        killer_id=killer_id,
                        killer_name=ctx.get("player_name", killer_id),
                        killer_team_id=ctx.get("team_id", ""),
                        killer_team_name=ctx.get("team_name", ""),
                        killer_side=ctx.get("side", "unknown"),
                        killer_agent=ctx.get("agent", "unknown"),
                        killer_x=k_pos[0],
                        killer_y=k_pos[1],
                        victim_id=victim_id,
                        victim_x=v_pos[0],
                        victim_y=v_pos[1],
                        weapon=_extract_weapon_from_kill(ev),
                        is_first_kill=_extract_is_first_kill(ev),
                    )
                )

            elif ev_type == "player-completed-plantBomb":
                planter_id = str((ev.get("actor") or {}).get("id") or "")
                p_pos = _safe_xy((((ev.get("actor") or {}).get("state") or {}).get("game") or {}).get("position"))
                if p_pos is None and planter_id:
                    for team in active_game.get("teams") or []:
                        for pl in team.get("players") or []:
                            if str(pl.get("id") or "") == planter_id:
                                p_pos = _safe_xy(pl.get("position"))
                                break
                if p_pos is not None:
                    rnum = current_round_by_game.get(gid, 0)
                    game_plants.setdefault(gid, []).append(
                        PlantEvent(
                            game_id=gid,
                            map_name=map_name,
                            round_number=rnum,
                            x=p_pos[0],
                            y=p_pos[1],
                        )
                    )

    _flush_current_session()
    return sessions


def parse_series_file(path: Path | str) -> list[SeriesSessionResult]:
    """Stream-parse a single GRID .jsonl.zst (or .jsonl) series file."""
    p = Path(path)
    stem_sid = p.name.replace("events_", "").replace("_grid.jsonl.zst", "").replace(".jsonl", "")
    return parse_series_envelopes(iter_jsonl_zst(p), series_id_fallback=stem_sid)
