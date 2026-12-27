"""Parser for Cloud9/GRID VALORANT 3D ability-cast spatial supplements.

Strictly enforces the supplement quality specification:
  - quality == 'ok': use `interpolated` position, unit view vector, and velocity.
  - quality == 'gap_exceeded': NEVER use `interpolated` (avoids death-boundary cross-round
    phantom coordinates); fall back to whichever of `frame_before` / `frame_after` has
    the smaller `abs(offset_ms)`.
  - quality == 'missing_after' / 'missing_before': use `interpolated` (extrapolated/copied)
    with fallback to the available frame if `interpolated` is missing.
  - quality == 'missing_both': discard cleanly (returns None).
  - Detects per-series movement sampling cadence (5Hz ~200ms vs 1Hz ~1000ms).
"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from .grid_stream import iter_jsonl_zst


@dataclass(frozen=True)
class ResolvedCast3D:
    grid_event_id: str
    series_id: str
    game_id: str
    player_id: str
    ability: str
    slot: str
    quality: str
    source_used: str  # 'interpolated' | 'frame_before' | 'frame_after'
    pos_x: float
    pos_y: float
    pos_z: float
    view_x: float
    view_y: float
    view_z: float
    vel_x: float
    vel_y: float
    vel_z: float
    sample_dt_ms: float | None


def _extract_vec3(obj: Any) -> tuple[float, float, float] | None:
    if not isinstance(obj, dict):
        return None
    x, y, z = obj.get("x"), obj.get("y"), obj.get("z")
    if not all(isinstance(v, (int, float)) for v in (x, y, z)):
        return None
    fx, fy, fz = float(x), float(y), float(z)
    if not all(math.isfinite(v) for v in (fx, fy, fz)):
        return None
    return fx, fy, fz


def _normalize_vec3(v: tuple[float, float, float]) -> tuple[float, float, float]:
    norm = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    if norm < 1e-9 or not math.isfinite(norm):
        return (1.0, 0.0, 0.0)
    return (v[0] / norm, v[1] / norm, v[2] / norm)


def _pick_nearest_frame(
    frame_before: dict[str, Any] | None,
    frame_after: dict[str, Any] | None,
) -> tuple[str, dict[str, Any]] | None:
    candidates: list[tuple[float, str, dict[str, Any]]] = []
    for name, frame in (("frame_before", frame_before), ("frame_after", frame_after)):
        if isinstance(frame, dict) and _extract_vec3(frame.get("position")) is not None:
            off = frame.get("offset_ms")
            dist = abs(float(off)) if isinstance(off, (int, float)) and math.isfinite(float(off)) else float("inf")
            candidates.append((dist, name, frame))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0])
    _, chosen_name, chosen_frame = candidates[0]
    return chosen_name, chosen_frame


def resolve_supplement_record(rec: dict[str, Any]) -> ResolvedCast3D | None:
    """Resolve a single supplement JSON record into a safe 3D cast vector.

    Returns None if `in_grid` is False, `grid_event_id` is empty, `quality == 'missing_both'`,
    or coordinates are non-finite / malformed.
    """
    if not isinstance(rec, dict):
        return None
    if not rec.get("in_grid"):
        return None
    grid_event_id = rec.get("grid_event_id")
    if not grid_event_id:
        return None

    quality = str(rec.get("quality") or "unknown").lower()
    if quality == "missing_both":
        return None

    frame_before = rec.get("frame_before") if isinstance(rec.get("frame_before"), dict) else None
    frame_after = rec.get("frame_after") if isinstance(rec.get("frame_after"), dict) else None

    sample_dt_ms: float | None = None
    if frame_before and frame_after:
        ob = frame_before.get("offset_ms")
        oa = frame_after.get("offset_ms")
        if isinstance(ob, (int, float)) and isinstance(oa, (int, float)):
            dt_val = float(oa) - float(ob)
            if math.isfinite(dt_val) and dt_val > 0:
                sample_dt_ms = dt_val

    source_used = "interpolated"
    chosen: dict[str, Any] | None = None

    if quality == "gap_exceeded":
        # CRITICAL INVARIANT: Never read or use interpolated coordinates on gap_exceeded!
        picked = _pick_nearest_frame(frame_before, frame_after)
        if picked is None:
            return None
        source_used, chosen = picked
    elif quality in ("ok", "missing_after", "missing_before"):
        interp = rec.get("interpolated") if isinstance(rec.get("interpolated"), dict) else None
        if interp is not None and _extract_vec3(interp.get("position")) is not None:
            source_used = "interpolated"
            chosen = interp
        else:
            picked = _pick_nearest_frame(frame_before, frame_after)
            if picked is None:
                return None
            source_used, chosen = picked
    else:
        picked = _pick_nearest_frame(frame_before, frame_after)
        if picked is None:
            return None
        source_used, chosen = picked

    pos = _extract_vec3(chosen.get("position"))
    view = _extract_vec3(chosen.get("view"))
    vel = _extract_vec3(chosen.get("velocity")) or (0.0, 0.0, 0.0)
    if pos is None or view is None:
        return None
    unit_view = _normalize_vec3(view)

    return ResolvedCast3D(
        grid_event_id=str(grid_event_id),
        series_id=str(rec.get("series_id") or ""),
        game_id=str(rec.get("game_id") or ""),
        player_id=str(rec.get("player_id") or ""),
        ability=str(rec.get("ability") or "unknown").lower(),
        slot=str(rec.get("slot") or "UNKNOWN").upper(),
        quality=quality,
        source_used=source_used,
        pos_x=pos[0],
        pos_y=pos[1],
        pos_z=pos[2],
        view_x=unit_view[0],
        view_y=unit_view[1],
        view_z=unit_view[2],
        vel_x=vel[0],
        vel_y=vel[1],
        vel_z=vel[2],
        sample_dt_ms=sample_dt_ms,
    )


@dataclass
class SupplementBundle:
    by_event_id: dict[str, ResolvedCast3D]
    total_records: int
    in_grid_resolved: int
    quality_counts: dict[str, int]
    median_sample_dt_ms: float
    sampling_rate_label: str  # '5Hz' | '1Hz'
    cadence_defaulted: bool = False


def load_supplement_records(records: Iterable[dict[str, Any]]) -> SupplementBundle:
    by_event_id: dict[str, ResolvedCast3D] = {}
    quality_counts: dict[str, int] = {}
    dt_samples: list[float] = []
    total_records = 0

    for rec in records:
        if not isinstance(rec, dict):
            continue
        total_records += 1
        q = str(rec.get("quality") or "unknown").lower()
        quality_counts[q] = quality_counts.get(q, 0) + 1
        resolved = resolve_supplement_record(rec)
        if resolved is not None:
            by_event_id[resolved.grid_event_id] = resolved
            if resolved.sample_dt_ms is not None and resolved.quality == "ok":
                dt_samples.append(resolved.sample_dt_ms)

    cadence_defaulted = len(dt_samples) == 0
    median_dt = float(statistics.median(dt_samples)) if dt_samples else 200.0
    rate_label = "1Hz" if median_dt >= 600.0 else "5Hz"

    return SupplementBundle(
        by_event_id=by_event_id,
        total_records=total_records,
        in_grid_resolved=len(by_event_id),
        quality_counts=quality_counts,
        median_sample_dt_ms=round(median_dt, 1),
        sampling_rate_label=rate_label,
        cadence_defaulted=cadence_defaulted,
    )


def load_supplement_file(path: Path | str) -> SupplementBundle:
    """Stream-load a series' 3D ability supplement .jsonl.zst file."""
    return load_supplement_records(iter_jsonl_zst(path))
