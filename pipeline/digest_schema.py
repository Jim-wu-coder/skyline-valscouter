"""Validation and sanitization for SkyLine ValScouter aggregate scouting digests.

Enforces:
  1. Zero NaN / Infinity numeric values anywhere in the JSON tree.
  2. Zero forbidden raw GRID keys (e.g. 'events', 'grid_event_id', 'seriesState', 'occurredAt').
  3. Strict size budget for web-bundled demo digests (< 100 KB per LICENSE.md §4(b)).
"""

from __future__ import annotations

import json
import math
import re
from typing import Any

ANONYMIZED_SLOT_RE = re.compile(r"^Sniper Slot [A-Z0-9]+$")

FORBIDDEN_RAW_KEYS = frozenset(
    {
        "events",
        "grid_event_id",
        "seriesState",
        "seriesStateDelta",
        "occurredAt",
        "occurred_at",
        "correlationId",
        "sequenceNumber",
        "frame_before",
        "frame_after",
        "interpolated",
        "includesFullState",
    }
)

REQUIRED_TOP_LEVEL_KEYS = frozenset(
    {
        "schema_version",
        "source_mode",
        "generated_at",
        "summary",
        "maps",
        "teams",
        "utility_clusters",
        "operator_profiles",
        "counter_briefs",
    }
)


def _walk_validate(obj: Any, path: str, errors: list[str]) -> None:
    if isinstance(obj, bool) or obj is None:
        return
    if isinstance(obj, (int, float)):
        if not math.isfinite(obj):
            errors.append(f"Non-finite number at {path}: {obj!r}")
        return
    if isinstance(obj, str):
        return
    if isinstance(obj, list):
        for idx, item in enumerate(obj):
            _walk_validate(item, f"{path}[{idx}]", errors)
        return
    if isinstance(obj, dict):
        for key, val in obj.items():
            if key in FORBIDDEN_RAW_KEYS:
                errors.append(f"Forbidden raw GRID key '{key}' found at {path}.{key}")
            _walk_validate(val, f"{path}.{key}", errors)
        return
    errors.append(f"Unsupported type {type(obj).__name__} at {path}")


def validate_digest(
    digest: dict[str, Any],
    *,
    max_bytes: int | None = None,
) -> tuple[bool, list[str]]:
    """Validate an aggregate scouting digest dict. Returns (ok, errors)."""
    errors: list[str] = []
    if not isinstance(digest, dict):
        return False, ["Digest root must be a JSON object."]

    missing = REQUIRED_TOP_LEVEL_KEYS - set(digest.keys())
    if missing:
        errors.append(f"Missing required top-level keys: {sorted(missing)}")

    _walk_validate(digest, "$", errors)

    # P0 anti-singleton corridor guard & P1-5 pure team/map aggregate guard on real GRID aggregate bundles
    if digest.get("source_mode") == "real_grid_aggregate":
        summary = digest.get("summary") or {}
        agg_scope = summary.get("aggregation_scope", "team_map_only")
        enforce_anon = bool(summary.get("players_anonymized", True))
        for p_idx, prof in enumerate(digest.get("operator_profiles") or []):
            if not isinstance(prof, dict):
                continue
            for c_idx, lane in enumerate(prof.get("sightline_corridors") or []):
                kills = lane.get("kills", 0) if isinstance(lane, dict) else 0
                if not isinstance(kills, int) or kills < 2:
                    errors.append(
                        f"Singleton sightline corridor (kills={kills} < 2) disallowed in real_grid_aggregate "
                        f"at operator_profiles[{p_idx}].sightline_corridors[{c_idx}]"
                    )
            snipers = prof.get("top_snipers") or []
            if agg_scope == "team_map_only" and len(snipers) > 0:
                errors.append(
                    f"Per-person stat rows ({len(snipers)}) disallowed in team_map_only real_grid_aggregate "
                    f"at operator_profiles[{p_idx}].top_snipers"
                )
            elif enforce_anon:
                for s_idx, sniper in enumerate(snipers):
                    pl_label = sniper.get("player", "") if isinstance(sniper, dict) else ""
                    if not isinstance(pl_label, str) or not ANONYMIZED_SLOT_RE.match(pl_label):
                        errors.append(
                            f"Non-anonymized player handle {pl_label!r} disallowed in public real_grid_aggregate "
                            f"at operator_profiles[{p_idx}].top_snipers[{s_idx}]"
                        )

    if max_bytes is not None:
        try:
            raw_bytes = len(json.dumps(digest, allow_nan=False, separators=(",", ":")).encode("utf-8"))
            if raw_bytes > max_bytes:
                errors.append(f"Digest exceeds size budget: {raw_bytes} bytes > {max_bytes} bytes")
        except ValueError as exc:
            errors.append(f"JSON serialization failed (likely NaN/Inf): {exc}")

    return (len(errors) == 0), errors


def dump_validated_json(digest: dict[str, Any], *, max_bytes: int | None = None, compact: bool = True) -> str:
    """Validate and serialize a digest to strict RFC-8259 JSON (allow_nan=False)."""
    ok, errors = validate_digest(digest, max_bytes=max_bytes)
    if not ok:
        raise ValueError("Invalid scouting digest: " + "; ".join(errors))
    if compact:
        return json.dumps(digest, allow_nan=False, separators=(",", ":"))
    return json.dumps(digest, allow_nan=False, indent=2)
