#!/usr/bin/env python3
"""Headless Chrome E2E verification & 4x 1280x720 real screenshot capture for SkyLine ValScouter.

Enforces mechanical geometric bounding-box checks:
  - Zero horizontal or vertical viewport clipping at 1280x720 across Tabs 1, 2, 3, and Custom Upload
  - Zero cluster rows clipped past y=720
  - Zero filter-controls / telemetry-badges overlap
  - Zero canvas label collisions (SITE A/B/C vs Operator 1K badges vs GRID BOUNDS footer),
    verified on both default landing view AND Cloud9 Lotus edge case.
"""

from __future__ import annotations

import functools
import http.server
import json
import socketserver
import threading
from pathlib import Path
from typing import Any

from PIL import Image
from playwright.sync_api import sync_playwright

REPO_ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = REPO_ROOT / "web"
SCREENSHOT_DIR = REPO_ROOT.parent / "artifacts" / "screenshots"


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return


def _start_static_server(directory: Path):
    handler = functools.partial(_QuietHandler, directory=str(directory))
    httpd = socketserver.TCPServer(("127.0.0.1", 0), handler)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return httpd, port


def _canvas_non_bg_ratio(png_bytes: bytes) -> float:
    from io import BytesIO

    img = Image.open(BytesIO(png_bytes)).convert("RGB")
    pixels = list(img.get_flattened_data()) if hasattr(img, "get_flattened_data") else list(img.getdata())
    if not pixels:
        return 0.0
    non_bg = sum(1 for (r, g, b) in pixels if (r > 24 or g > 38 or b > 60))
    return non_bg / len(pixels)


def _eval_page_geometry(page) -> dict[str, Any]:
    return page.evaluate(
        """() => {
            const doc = document.documentElement;
            const topbar = document.querySelector('.topbar').getBoundingClientRect();
            const ribbon = document.querySelector('.filter-ribbon').getBoundingClientRect();
            const controls = document.querySelector('.filter-controls').getBoundingClientRect();
            const badges = document.querySelector('.telemetry-badges').getBoundingClientRect();
            const rows = Array.from(document.querySelectorAll('#cluster-list .cluster-row'));
            const clippedRows = rows.filter((r) => {
                const b = r.getBoundingClientRect();
                return b.height > 0 && b.bottom > window.innerHeight + 1;
            }).length;
            return {
                scrollWidth: doc.scrollWidth,
                clientWidth: doc.clientWidth,
                scrollHeight: doc.scrollHeight,
                clientHeight: doc.clientHeight,
                topbarOverlapRibbon: topbar.bottom > ribbon.top + 1,
                filterOverlapBadges: controls.right > badges.left - 2,
                clippedClusterRows: clippedRows,
            };
        }"""
    )


def _eval_canvas_collisions(page, canvas_selector: str) -> list[str]:
    return page.evaluate(
        """(sel) => {
            const canvas = document.querySelector(sel);
            const lay = canvas && canvas.__skylineLayout;
            if (!lay) return ['missing __skylineLayout'];
            const overlap = (a, b) => !(a.x2 < b.x1 || a.x1 > b.x2 || a.y2 < b.y1 || a.y1 > b.y2);
            const hits = [];
            const sites = lay.siteLabelBoxes || [];
            const badges = lay.badgeBoxes || [];
            const bounds = lay.boundsTextBox;
            for (const b of badges) {
                for (const s of sites) {
                    if (overlap(b, s)) hits.push(`badge ${b.label} overlaps ${s.label}`);
                }
                if (bounds && overlap(b, bounds)) hits.push(`badge ${b.label} overlaps GRID BOUNDS`);
            }
            for (const s of sites) {
                if (bounds && overlap(s, bounds)) hits.push(`site ${s.label} overlaps GRID BOUNDS`);
            }
            for (let i = 0; i < badges.length; i++) {
                for (let j = i + 1; j < badges.length; j++) {
                    if (overlap(badges[i], badges[j])) hits.push(`badge ${badges[i].label} overlaps badge ${badges[j].label}`);
                }
            }
            return hits;
        }""",
        canvas_selector,
    )


def run_e2e_and_capture(output_dir: Path = SCREENSHOT_DIR) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    httpd, port = _start_static_server(WEB_DIR)
    url = f"http://127.0.0.1:{port}/index.html"

    console_errors: list[str] = []
    page_errors: list[str] = []
    failed_requests: list[str] = []
    http_status = 0
    screenshots: dict[str, str] = {}
    canvas_collisions: list[str] = []
    tab_geometry: dict[str, dict[str, Any]] = {}

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome", headless=True)
            context = browser.new_context(viewport={"width": 1280, "height": 720}, device_scale_factor=1)
            page = context.new_page()

            page.on(
                "console",
                lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
            )
            page.on("pageerror", lambda exc: page_errors.append(str(exc)))
            page.on(
                "requestfailed",
                lambda req: failed_requests.append(f"{req.method} {req.url}: {req.failure}"),
            )
            page.on(
                "response",
                lambda res: failed_requests.append(f"HTTP {res.status} {res.url}") if res.status >= 400 else None,
            )

            resp = page.goto(url, wait_until="networkidle")
            http_status = resp.status if resp else 0
            page.wait_for_selector("#cluster-list .cluster-row", timeout=10_000)
            page.wait_for_timeout(300)

            # Shot 1: 3D Utility Raycast Studio (default Cloud9 GC 5Hz landing view)
            tab_geometry["tab1_utility"] = _eval_page_geometry(page)
            canvas_collisions.extend(f"tab1:{h}" for h in _eval_canvas_collisions(page, "#tactical-canvas"))
            canvas_png = page.locator("#tactical-canvas").screenshot()
            util_ratio = _canvas_non_bg_ratio(canvas_png)
            shot1 = output_dir / "01_utility_raycast_studio.png"
            page.screenshot(path=str(shot1), full_page=False)
            screenshots["01_utility_raycast_studio"] = str(shot1)

            # Shot 2: Operator Economy Profiler (default Cloud9 GC)
            page.click("#tab-btn-operator")
            page.wait_for_timeout(250)
            tab_geometry["tab2_operator"] = _eval_page_geometry(page)
            canvas_collisions.extend(f"tab2_default:{h}" for h in _eval_canvas_collisions(page, "#op-canvas"))
            op_canvas_png = page.locator("#op-canvas").screenshot()
            op_ratio = _canvas_non_bg_ratio(op_canvas_png)
            shot2 = output_dir / "02_operator_economy_profiler.png"
            page.screenshot(path=str(shot2), full_page=False)
            screenshots["02_operator_economy_profiler"] = str(shot2)

            # Also verify Cloud9 (VCT) on Lotus (historically had SITE C / 1K / GRID BOUNDS collision!)
            c9_val = page.evaluate(
                """() => {
                    const opts = Array.from(document.querySelectorAll('#filter-team option'));
                    const c9 = opts.find((o) => o.textContent.startsWith('Cloud9 ('));
                    return c9 ? c9.value : null;
                }"""
            )
            if c9_val:
                page.select_option("#filter-team", c9_val)
                page.wait_for_timeout(150)
                if page.locator("#filter-map option[value='lotus']").count() > 0:
                    page.select_option("#filter-map", "lotus")
                    page.wait_for_timeout(200)
                    canvas_collisions.extend(
                        f"tab2_c9_lotus:{h}" for h in _eval_canvas_collisions(page, "#op-canvas")
                    )
                # Switch back to default Cloud9 GC for Shot 3
                c9gc_val = page.evaluate(
                    """() => {
                        const opts = Array.from(document.querySelectorAll('#filter-team option'));
                        const gc = opts.find((o) => o.textContent.startsWith('Cloud9 GC'));
                        return gc ? gc.value : null;
                    }"""
                )
                if c9gc_val:
                    page.select_option("#filter-team", c9gc_val)
                    page.wait_for_timeout(150)

            # Shot 3: Tactical Counter-Strat Brief
            page.click("#tab-btn-brief")
            page.wait_for_timeout(250)
            tab_geometry["tab3_brief"] = _eval_page_geometry(page)
            brief_count = page.locator("#brief-cards .brief-item").count()
            shot3 = output_dir / "03_tactical_counter_brief.png"
            page.screenshot(path=str(shot3), full_page=False)
            screenshots["03_tactical_counter_brief"] = str(shot3)

            # Shot 4: Custom Local JSON Upload (Synthetic 5Hz Fixture)
            page.click("#tab-btn-utility")
            page.wait_for_timeout(150)
            page.click("#open-loader-btn")
            page.wait_for_timeout(150)
            page.set_input_files("#json-file-input", str(WEB_DIR / "data" / "synthetic_fixture.json"))
            page.wait_for_timeout(300)
            custom_pill = page.locator("#source-mode-pill").inner_text()
            tab_geometry["tab4_custom"] = _eval_page_geometry(page)
            canvas_collisions.extend(f"tab4_custom:{h}" for h in _eval_canvas_collisions(page, "#tactical-canvas"))
            shot4 = output_dir / "04_custom_upload_gc_5hz.png"
            page.screenshot(path=str(shot4), full_page=False)
            screenshots["04_custom_upload_gc_5hz"] = str(shot4)

            browser.close()
    finally:
        httpd.shutdown()
        httpd.server_close()

    overflow_summary = {
        "scrollWidth": max(g["scrollWidth"] for g in tab_geometry.values()),
        "clientWidth": min(g["clientWidth"] for g in tab_geometry.values()),
        "scrollHeight": max(g["scrollHeight"] for g in tab_geometry.values()),
        "clientHeight": min(g["clientHeight"] for g in tab_geometry.values()),
        "topbarOverlapRibbon": any(g["topbarOverlapRibbon"] for g in tab_geometry.values()),
        "filterOverlapBadges": any(g["filterOverlapBadges"] for g in tab_geometry.values()),
        "clippedClusterRows": max(g["clippedClusterRows"] for g in tab_geometry.values()),
    }

    return {
        "http_status": http_status,
        "console_errors": console_errors,
        "page_errors": page_errors,
        "failed_requests": failed_requests,
        "util_canvas_non_bg_ratio": round(util_ratio, 4),
        "op_canvas_non_bg_ratio": round(op_ratio, 4),
        "brief_cards_count": brief_count,
        "custom_upload_pill": custom_pill,
        "overflow_check": overflow_summary,
        "tab_geometry": tab_geometry,
        "canvas_collisions": canvas_collisions,
        "screenshots": screenshots,
    }


if __name__ == "__main__":
    result = run_e2e_and_capture()
    print(json.dumps(result, indent=2))
    assert result["http_status"] == 200
    assert len(result["console_errors"]) == 0
    assert len(result["page_errors"]) == 0
    assert len(result["failed_requests"]) == 0
    assert result["util_canvas_non_bg_ratio"] > 0.05
    assert result["op_canvas_non_bg_ratio"] > 0.05
    assert not result["overflow_check"]["topbarOverlapRibbon"]
    assert not result["overflow_check"]["filterOverlapBadges"]
    assert result["overflow_check"]["scrollWidth"] <= result["overflow_check"]["clientWidth"]
    assert result["overflow_check"]["scrollHeight"] <= result["overflow_check"]["clientHeight"]
    assert result["overflow_check"]["clippedClusterRows"] == 0
    assert result["canvas_collisions"] == []
