#!/usr/bin/env python3
"""Matched 10-check deterministic acceptance suite for SkyLine ValScouter.

Runs the exact same 10 fixed, objective acceptance checks against any target
repository directory (e.g., initial baseline commit vs. final sanitized candidate)
on the same host hardware and headless Chrome runtime.

Scoring rule:
  score = passed_checks / 10  (range 0.0 .. 1.0, higher_is_better = True)
"""

from __future__ import annotations

import argparse
import functools
import http.server
import json
import math
import re
import socketserver
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

from PIL import Image
from playwright.sync_api import sync_playwright

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from scripts.verify_bundle_no_raw_events import (  # noqa: E402
    FORBIDDEN_PATH_RE,
    FORBIDDEN_TRADEMARK_ASSET_RE,
    RIOT_DISCLAIMER_EXACT,
    _check_digest_blob_no_singletons,
    _collect_secret_scan_files,
    _git_lines_strict,
    scan_text_for_secrets,
)

MAX_DEMO_DIGEST_BYTES = 100_000
COARSE_CENTERS = {0.125, 0.375, 0.625, 0.875}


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


def _has_non_finite(obj: Any) -> bool:
    if isinstance(obj, float):
        return not math.isfinite(obj)
    if isinstance(obj, dict):
        return any(_has_non_finite(v) for v in obj.values())
    if isinstance(obj, list):
        return any(_has_non_finite(v) for v in obj)
    return False


def _check_1_zero_raw_grid(target: Path) -> tuple[bool, str]:
    ok, tracked, err = _git_lines_strict("ls-files", repo_root=target)
    if not ok:
        return False, err
    ok, hist, err = _git_lines_strict("rev-list", "--all", "--objects", repo_root=target)
    if not ok:
        return False, err
    violations = []
    for p in tracked:
        if FORBIDDEN_PATH_RE.search(p):
            violations.append(f"tracked:{p}")
    for line in hist:
        parts = line.split(maxsplit=1)
        if len(parts) < 2:
            continue
        if FORBIDDEN_PATH_RE.search(parts[1]):
            violations.append(f"history:{parts[1]}")
    web_dir = target / "web"
    if web_dir.exists():
        for fp in web_dir.rglob("*"):
            if fp.is_file():
                rel = str(fp.relative_to(target))
                if FORBIDDEN_PATH_RE.search(rel):
                    violations.append(f"web:{rel}")
    return (len(violations) == 0), ("OK" if not violations else f"{len(violations)} violations ({violations[0]})")


def _check_2_zero_singleton_corridors(target: Path) -> tuple[bool, str]:
    digest_path = target / "web" / "data" / "demo_digest.json"
    if not digest_path.exists():
        return False, "missing web/data/demo_digest.json"
    raw = digest_path.read_text(encoding="utf-8")
    errs = _check_digest_blob_no_singletons(raw, "working web/data/demo_digest.json")
    data = json.loads(raw)
    if data.get("source_mode") == "real_grid_aggregate":
        for op in data.get("operator_profiles", []):
            for c in op.get("sightline_corridors", []):
                for pt_key in ("origin", "target"):
                    pt = c.get(pt_key, {})
                    if pt.get("nx") not in COARSE_CENTERS or pt.get("ny") not in COARSE_CENTERS:
                        errs.append(f"non-coarse coordinate {pt} in {op.get('team_name')} {op.get('map')}")

    ok, hist, git_err = _git_lines_strict("rev-list", "--all", "--objects", repo_root=target)
    if not ok:
        return False, git_err
    seen = set()
    for line in hist:
        parts = line.split(maxsplit=1)
        if len(parts) == 2 and parts[1].endswith("demo_digest.json") and parts[0] not in seen:
            seen.add(parts[0])
            proc = subprocess.run(
                ["git", "cat-file", "-p", parts[0]],
                cwd=target,
                capture_output=True,
                text=True,
                check=False,
            )
            if proc.returncode != 0:
                errs.append(f"git cat-file failed for {parts[0][:7]}")
            else:
                errs.extend(_check_digest_blob_no_singletons(proc.stdout, f"blob {parts[0][:7]}"))
    return (len(errs) == 0), ("OK" if not errs else f"{len(errs)} issues ({errs[0]})")


def _check_3_cross_tab_cluster_parity(target: Path) -> tuple[bool, str]:
    digest_path = target / "web" / "data" / "demo_digest.json"
    if not digest_path.exists():
        return False, "missing demo_digest.json"
    data = json.loads(digest_path.read_text(encoding="utf-8"))
    clusters_by_tm: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for c in data.get("utility_clusters", []):
        clusters_by_tm.setdefault((c["team_id"], c["map"]), []).append(c)

    checked = 0
    mismatches = 0
    for brief in data.get("counter_briefs", []):
        tm_clusters = clusters_by_tm.get((brief["team_id"], brief["map"]), [])
        for rec in brief.get("actions", []):
            cat = rec.get("category", "")
            title = rec.get("headline", "")
            ev = rec.get("evidence", "")
            if cat == "UTILITY_DENIAL":
                checked += 1
                m = re.match(r"Disrupt (Attacker|Defender) (\S+) (\S+) in (.+)", title)
                if not m or not any(
                    c["side"] == m.group(1).lower()
                    and c["agent"].lower() == m.group(2).lower()
                    and c["ability"] == m.group(3)
                    and c["sector"] == m.group(4)
                    for c in tm_clusters
                ):
                    mismatches += 1
            elif cat == "TEMPO_PUNISH":
                checked += 1
                m = re.search(r"(\S+) from (.+)$", ev)
                if not m or not any(
                    c["ability"] == m.group(1) and c["sector"] == m.group(2)
                    for c in tm_clusters
                ):
                    mismatches += 1
    if checked == 0:
        return False, "no utility recommendations found"
    return (mismatches == 0), f"{checked - mismatches}/{checked} matched"


def _check_4_operator_ratio_math(target: Path) -> tuple[bool, str]:
    digest_path = target / "web" / "data" / "demo_digest.json"
    if not digest_path.exists():
        return False, "missing demo_digest.json"
    data = json.loads(digest_path.read_text(encoding="utf-8"))
    op_by_tm = {(o["team_id"], o["map"]): o for o in data.get("operator_profiles", [])}
    checked = 0
    for brief in data.get("counter_briefs", []):
        op = op_by_tm.get((brief["team_id"], brief["map"]))
        if not op:
            continue
        if "op_fielded_when_eligible" not in op or "op_fielding_prob" not in op:
            return False, "missing op_fielded_when_eligible / op_fielding_prob semantics"
        for rec in brief.get("actions", []):
            if rec.get("category") != "OPERATOR_COUNTER":
                continue
            checked += 1
            ev = rec.get("evidence", "")
            m = re.search(
                r"(\d+(?:\.\d+)?)% Operator fielding rate when eligible \((\d+)/(\d+) eligible rds\)",
                ev,
            )
            if not m:
                return False, f"missing fielding rate format in: {ev}"
            pct, num, den = float(m.group(1)), int(m.group(2)), int(m.group(3))
            if den != op["op_eligible_rounds"] or num != op["op_fielded_when_eligible"]:
                return False, f"mismatch {num}/{den} vs {op['op_fielded_when_eligible']}/{op['op_eligible_rounds']}"
            if den > 0 and abs(pct - (100.0 * num / den)) > 0.11:
                return False, f"percent drift {pct}% vs {100.0 * num / den:.2f}%"
    if checked == 0:
        return False, "no Operator Counter briefs checked"
    return True, f"{checked}/{checked} exact fielding ratios"


def _check_5_riot_disclaimer(target: Path) -> tuple[bool, str]:
    missing = []
    for rel in ("web/index.html", "README.md", "NOTICE.md"):
        p = target / rel
        if not p.exists():
            missing.append(rel)
            continue
        norm = " ".join(p.read_text(encoding="utf-8", errors="ignore").split())
        if RIOT_DISCLAIMER_EXACT not in norm:
            missing.append(rel)
    lic = target / "LICENSE"
    if not lic.exists() or not lic.read_text(encoding="utf-8", errors="ignore").strip().startswith("MIT License"):
        missing.append("LICENSE(MIT)")
    return (len(missing) == 0), ("OK" if not missing else f"missing exact disclaimer/MIT in {', '.join(missing)}")


def _check_6_stage1_docs_and_tracked_config(target: Path) -> tuple[bool, str]:
    missing = [
        rel
        for rel in ("LICENSE", "README.md", "METHODOLOGY.md", "AI_SHOWCASE.md")
        if not (target / rel).exists() or (target / rel).stat().st_size == 0
    ]
    ok, tracked, err = _git_lines_strict("ls-files", repo_root=target)
    if not ok:
        return False, err
    has_cfg = False
    for rel in tracked:
        if rel.startswith(".junie/") or rel.startswith(".air/"):
            fp = target / rel
            if fp.is_file() and fp.read_text(encoding="utf-8", errors="ignore").strip():
                has_cfg = True
                break
    if not has_cfg:
        missing.append("tracked .junie/ or .air/")
    return (len(missing) == 0), ("OK" if not missing else f"missing: {', '.join(missing)}")


def _check_7_zero_secrets_and_trademarks(target: Path) -> tuple[bool, str]:
    files, errs = _collect_secret_scan_files(target)
    if errs:
        return False, errs[0]
    for fp in files:
        text = fp.read_text(encoding="utf-8", errors="ignore")
        hits = scan_text_for_secrets(text)
        if hits:
            return False, f"secret in {fp.relative_to(target)}: {hits[0]}"
    web_dir = target / "web"
    if web_dir.exists():
        for fp in web_dir.rglob("*"):
            if fp.is_file() and fp.suffix.lower() in (".html", ".js", ".css", ".json", ".svg"):
                text = fp.read_text(encoding="utf-8", errors="ignore")
                if FORBIDDEN_TRADEMARK_ASSET_RE.search(text):
                    return False, f"trademark URL in {fp.relative_to(target)}"
    return True, f"0 leaks across {len(files)} scanned files"


def _check_8_audit_counters_and_size(target: Path) -> tuple[bool, str]:
    digest_path = target / "web" / "data" / "demo_digest.json"
    if not digest_path.exists():
        return False, "missing demo_digest.json"
    sz = digest_path.stat().st_size
    if sz > MAX_DEMO_DIGEST_BYTES:
        return False, f"oversized {sz} > {MAX_DEMO_DIGEST_BYTES}"
    data = json.loads(digest_path.read_text(encoding="utf-8"))
    if _has_non_finite(data):
        return False, "contains NaN/Inf"
    ac = data.get("summary", {}).get("audit_counters")
    if not isinstance(ac, dict):
        return False, "missing summary.audit_counters"
    req_int_keys = (
        "candidate_casts",
        "joined_casts",
        "joined_ok",
        "gap_exceeded_fallbacks",
        "missing_after_fallbacks",
        "missing_before_fallbacks",
        "excluded_no_supplement_casts",
        "economy_backfills_resolved",
        "default_cadence_fallbacks",
        "default_economy_fallbacks",
        "missing_supplement_games",
        "dropped_singleton_corridors",
        "displayed_profile_dropped_singletons",
        "unhandled_silent_fallbacks",
    )
    for k in req_int_keys:
        if k not in ac or not isinstance(ac[k], int):
            return False, f"missing integer audit_counters.{k}"
    if ac["candidate_casts"] <= 0:
        return False, f"invalid candidate_casts={ac['candidate_casts']}"
    if ac["candidate_casts"] != ac["joined_casts"] + ac["excluded_no_supplement_casts"]:
        return False, (
            f"population mismatch: candidate_casts={ac['candidate_casts']} != "
            f"joined={ac['joined_casts']} + excluded={ac['excluded_no_supplement_casts']}"
        )
    join_sum = (
        ac["joined_ok"]
        + ac["gap_exceeded_fallbacks"]
        + ac["missing_after_fallbacks"]
        + ac["missing_before_fallbacks"]
    )
    if ac["joined_casts"] != join_sum:
        return False, f"join sub-bucket mismatch: joined_casts={ac['joined_casts']} != sum={join_sum}"
    if ac["unhandled_silent_fallbacks"] != 0:
        return False, f"unhandled_silent_fallbacks={ac['unhandled_silent_fallbacks']}"
    if ac["missing_supplement_games"] != 0:
        return False, f"missing_supplement_games={ac['missing_supplement_games']}"
    if ac["dropped_singleton_corridors"] < ac["displayed_profile_dropped_singletons"]:
        return False, (
            f"dropped_singleton_corridors={ac['dropped_singleton_corridors']} < "
            f"displayed={ac['displayed_profile_dropped_singletons']}"
        )
    if data.get("source_mode") == "real_grid_aggregate":
        if ac["dropped_singleton_corridors"] != 86 or ac["displayed_profile_dropped_singletons"] != 62:
            return False, (
                f"unexpected real singleton counts: total={ac['dropped_singleton_corridors']} (exp 86), "
                f"displayed={ac['displayed_profile_dropped_singletons']} (exp 62)"
            )
    return True, (
        f"{sz} bytes, reconciled {ac['candidate_casts']}={ac['joined_casts']}+{ac['excluded_no_supplement_casts']} "
        f"(singletons={ac['dropped_singleton_corridors']}/{ac['displayed_profile_dropped_singletons']}, residual=0)"
    )


def _check_9_and_10_browser_e2e(target: Path) -> tuple[tuple[bool, str], tuple[bool, str]]:
    web_dir = target / "web"
    if not (web_dir / "index.html").exists():
        return (False, "missing web/index.html"), (False, "missing web/index.html")
    httpd, port = _start_static_server(web_dir)
    url = f"http://127.0.0.1:{port}/index.html"
    console_errors: list[str] = []
    page_errors: list[str] = []
    failed_requests: list[str] = []
    geom_issues: list[str] = []
    interactions = 0

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome", headless=True)
            context = browser.new_context(viewport={"width": 1280, "height": 720}, device_scale_factor=1)
            page = context.new_page()
            page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
            page.on("pageerror", lambda exc: page_errors.append(str(exc)))
            page.on("requestfailed", lambda req: failed_requests.append(f"{req.url}: {req.failure}"))
            page.on("response", lambda res: failed_requests.append(f"HTTP {res.status} {res.url}") if res.status >= 400 else None)

            resp = page.goto(url, wait_until="networkidle")
            http_status = resp.status if resp else 0
            page.wait_for_selector("#cluster-list .cluster-row", timeout=10_000)
            page.wait_for_timeout(200)
            interactions += 1

            def check_geom(label: str, canvas_sel: str | None) -> None:
                g = page.evaluate(
                    """() => {
                        const doc = document.documentElement;
                        const topbar = document.querySelector('.topbar').getBoundingClientRect();
                        const ribbon = document.querySelector('.filter-ribbon').getBoundingClientRect();
                        const controls = document.querySelector('.filter-controls').getBoundingClientRect();
                        const badges = document.querySelector('.telemetry-badges').getBoundingClientRect();
                        const rows = Array.from(document.querySelectorAll('#cluster-list .cluster-row'));
                        const clipped = rows.filter(r => {
                            const b = r.getBoundingClientRect();
                            return b.height > 0 && b.bottom > window.innerHeight + 1;
                        }).length;
                        return {
                            sw: doc.scrollWidth, cw: doc.clientWidth,
                            sh: doc.scrollHeight, ch: doc.clientHeight,
                            topOverlap: topbar.bottom > ribbon.top + 1,
                            filterOverlap: controls.right > badges.left - 2,
                            clipped
                        };
                    }"""
                )
                if g["sw"] > g["cw"]:
                    geom_issues.append(f"{label}:scrollWidth {g['sw']}>{g['cw']}")
                if g["sh"] > g["ch"]:
                    geom_issues.append(f"{label}:scrollHeight {g['sh']}>{g['ch']}")
                if g["clipped"] > 0:
                    geom_issues.append(f"{label}:clippedRows={g['clipped']}")
                if g["topOverlap"] or g["filterOverlap"]:
                    geom_issues.append(f"{label}:headerOverlap")
                if canvas_sel:
                    colls = page.evaluate(
                        """(sel) => {
                            const c = document.querySelector(sel);
                            const lay = c && c.__skylineLayout;
                            if (!lay) return ['missing __skylineLayout'];
                            const ov = (a, b) => !(a.x2 < b.x1 || a.x1 > b.x2 || a.y2 < b.y1 || a.y1 > b.y2);
                            const hits = [];
                            const sites = lay.siteLabelBoxes || [];
                            const badges = lay.badgeBoxes || [];
                            const bounds = lay.boundsTextBox;
                            for (const b of badges) {
                                for (const s of sites) if (ov(b, s)) hits.push(`badge-site`);
                                if (bounds && ov(b, bounds)) hits.push(`badge-bounds`);
                            }
                            for (const s of sites) if (bounds && ov(s, bounds)) hits.push(`site-bounds`);
                            for (let i = 0; i < badges.length; i++)
                                for (let j = i + 1; j < badges.length; j++)
                                    if (ov(badges[i], badges[j])) hits.push(`badge-badge`);
                            return hits;
                        }""",
                        canvas_sel,
                    )
                    for h in colls:
                        geom_issues.append(f"{label}:{h}")

            util_ratio = _canvas_non_bg_ratio(page.locator("#tactical-canvas").screenshot())
            check_geom("tab1", "#tactical-canvas")

            page.click("#tab-btn-operator")
            page.wait_for_timeout(200)
            interactions += 1
            op_ratio = _canvas_non_bg_ratio(page.locator("#op-canvas").screenshot())
            check_geom("tab2", "#op-canvas")

            # Also check Cloud9 Lotus edge case if available
            c9_val = page.evaluate(
                """() => {
                    const o = Array.from(document.querySelectorAll('#filter-team option')).find(x => x.textContent.startsWith('Cloud9 ('));
                    return o ? o.value : null;
                }"""
            )
            if c9_val:
                page.select_option("#filter-team", c9_val)
                page.wait_for_timeout(120)
                if page.locator("#filter-map option[value='lotus']").count() > 0:
                    page.select_option("#filter-map", "lotus")
                    page.wait_for_timeout(150)
                    interactions += 1
                    check_geom("tab2_c9_lotus", "#op-canvas")

            page.click("#tab-btn-brief")
            page.wait_for_timeout(180)
            interactions += 1
            check_geom("tab3", None)

            page.click("#tab-btn-utility")
            page.wait_for_timeout(120)
            page.click("#open-loader-btn")
            page.wait_for_timeout(120)
            synth = web_dir / "data" / "synthetic_fixture.json"
            if synth.exists():
                page.set_input_files("#json-file-input", str(synth))
                page.wait_for_timeout(220)
                interactions += 1
            pill = page.locator("#source-mode-pill").inner_text()
            check_geom("tab4_custom", "#tactical-canvas")
            browser.close()
    finally:
        httpd.shutdown()
        httpd.server_close()

    c9_ok = (
        http_status == 200
        and len(console_errors) == 0
        and len(page_errors) == 0
        and len(failed_requests) == 0
        and util_ratio > 0.05
        and op_ratio > 0.05
        and "Custom" in pill
    )
    c9_msg = (
        f"HTTP {http_status}, {interactions} interactions, util={util_ratio:.3f}, op={op_ratio:.3f}, "
        f"errs={len(console_errors)}/{len(page_errors)}/{len(failed_requests)}, pill={pill}"
    )
    c10_ok = len(geom_issues) == 0
    c10_msg = "OK (1280x720 zero clip/overlap/collision)" if c10_ok else "; ".join(geom_issues[:4])
    return (c9_ok, c9_msg), (c10_ok, c10_msg)


def evaluate_repo(target: Path) -> dict[str, Any]:
    results: dict[str, dict[str, Any]] = {}
    checks = [
        ("01_zero_raw_grid_files", _check_1_zero_raw_grid),
        ("02_zero_singleton_sightline_corridors", _check_2_zero_singleton_corridors),
        ("03_cross_tab_cluster_parity", _check_3_cross_tab_cluster_parity),
        ("04_operator_eligible_ratio_math", _check_4_operator_ratio_math),
        ("05_full_riot_legal_disclaimer", _check_5_riot_disclaimer),
        ("06_stage1_docs_and_tracked_jetbrains_config", _check_6_stage1_docs_and_tracked_config),
        ("07_zero_secrets_and_trademark_assets", _check_7_zero_secrets_and_trademarks),
        ("08_explicit_audit_counters_and_size_budget", _check_8_audit_counters_and_size),
    ]
    for name, fn in checks:
        ok, detail = fn(target)
        results[name] = {"passed": ok, "detail": detail}

    c9, c10 = _check_9_and_10_browser_e2e(target)
    results["09_e2e_browser_zero_errors_and_upload"] = {"passed": c9[0], "detail": c9[1]}
    results["10_e2e_viewport_1280x720_geometry"] = {"passed": c10[0], "detail": c10[1]}

    passed = sum(1 for r in results.values() if r["passed"])
    total = len(results)
    head_proc = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"],
        cwd=target,
        capture_output=True,
        text=True,
        check=False,
    )
    return {
        "target": str(target),
        "git_head": head_proc.stdout.strip() if head_proc.returncode == 0 else "unknown",
        "passed": passed,
        "total": total,
        "score": round(passed / total, 4),
        "checks": results,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Run fixed 10-check matched acceptance suite.")
    ap.add_argument("--target", type=Path, default=REPO_ROOT)
    ap.add_argument("--json-out", type=Path, default=None)
    args = ap.parse_args()
    res = evaluate_repo(args.target.resolve())
    out_txt = json.dumps(res, indent=2)
    print(out_txt)
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(out_txt + "\n", encoding="utf-8")
    return 0 if res["passed"] == res["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
