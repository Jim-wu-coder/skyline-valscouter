"""Headless Chrome incognito E2E verification for SkyLine ValScouter static web studio."""

from __future__ import annotations

from pathlib import Path

from scripts.capture_e2e_screenshots import run_e2e_and_capture


def test_headless_chrome_e2e_zero_errors_and_visual_rendering(tmp_path: Path):
    res = run_e2e_and_capture(output_dir=tmp_path)

    assert res["http_status"] == 200
    assert res["console_errors"] == [], f"Console errors: {res['console_errors']}"
    assert res["page_errors"] == [], f"Page errors: {res['page_errors']}"
    assert res["failed_requests"] == [], f"Failed requests: {res['failed_requests']}"
    assert res["util_canvas_non_bg_ratio"] > 0.05, f"Utility canvas looks blank: {res['util_canvas_non_bg_ratio']}"
    assert res["op_canvas_non_bg_ratio"] > 0.05, f"Operator canvas looks blank: {res['op_canvas_non_bg_ratio']}"
    assert res["brief_cards_count"] >= 1
    assert "Custom Local JSON" in res["custom_upload_pill"]
    assert res["overflow_check"]["topbarOverlapRibbon"] is False
    assert res["overflow_check"]["filterOverlapBadges"] is False
    assert res["overflow_check"]["scrollWidth"] <= res["overflow_check"]["clientWidth"]
    assert res["overflow_check"]["scrollHeight"] <= res["overflow_check"]["clientHeight"], (
        f"Vertical overflow past 720px: {res['tab_geometry']}"
    )
    assert res["overflow_check"]["clippedClusterRows"] == 0
    assert res["canvas_collisions"] == [], f"Canvas collisions detected: {res['canvas_collisions']}"

    for name, path_str in res["screenshots"].items():
        p = Path(path_str)
        assert p.exists() and p.stat().st_size > 15_000, f"Screenshot missing/too small: {name}"
