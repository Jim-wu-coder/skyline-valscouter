#!/usr/bin/env python3
"""Zero-Leak, Anti-Singleton, Size, Trademark, Stage 1 Compliance, and Secret Hygiene Gate.

Fails closed (non-zero exit code) on ANY violation of:
  1. Git command execution failure (never treats failed git commands as empty).
  2. Zero raw GRID files (.zst, .jsonl, .parquet, .sqlite, .duckdb, meta CSVs, starter repo)
     in git ls-files, git rev-list --all --objects, or the web/ publish directory.
  3. Zero singleton sightline corridors (kills < 2) in working-tree web/data/demo_digest.json
     AND in every historical demo_digest.json blob reachable from git rev-list --all --objects.
  4. Positive .gitignore enforcement probe (`_leak_probe.jsonl.zst` must be ignored).
  5. Demo digest JSON < 100 KB, zero NaN/Inf, zero forbidden raw GRID keys.
  6. Zero unauthorized Riot/Cloud9/team logo or image asset links in web/, plus mandatory
     full Riot Games General Policies non-endorsement disclaimer in web/index.html, README.md, LICENSE.
  7. Zero leaked API keys, private keys, OAuth tokens, or HTTP cookies across all
     git-tracked files (including .junie/ and .air/) and working-tree text/config files.
  8. Stage 1 submission compliance: non-empty LICENSE, README.md, METHODOLOGY.md,
     AI_SHOWCASE.md, and at least one non-empty git-tracked config file under .junie/ or .air/.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from pipeline.digest_schema import ANONYMIZED_SLOT_RE, validate_digest

REQUIRED_SUBMISSION_FILES = ("LICENSE", "README.md", "METHODOLOGY.md", "AI_SHOWCASE.md")
JETBRAINS_CONFIG_DIRS = (".junie", ".air")
RIOT_DISCLAIMER_EXACT = (
    "SkyLine ValScouter isn't endorsed by Riot Games and doesn't reflect the views or opinions "
    "of Riot Games or anyone officially involved in producing or managing Riot Games properties. "
    "Riot Games, and all associated properties are trademarks or registered trademarks of Riot Games, Inc."
)
TEXT_SCAN_SUFFIXES = (
    ".py",
    ".js",
    ".html",
    ".css",
    ".md",
    ".json",
    ".yml",
    ".yaml",
    ".toml",
    ".txt",
    ".ini",
    ".cfg",
    ".xml",
    ".env",
    ".sh",
    ".cookies",
)

FORBIDDEN_PATH_RE = re.compile(
    r"(\.(zst|jsonl|parquet|sqlite|sqlite3|duckdb)$|"
    r"(^|/)(series|games|rosters|players|teams|tournaments|characters)\.csv$|"
    r"stl-hackathon-2026-grid-starter|grid_data|raw_grid)",
    re.IGNORECASE,
)

FORBIDDEN_TRADEMARK_ASSET_RE = re.compile(
    r"(riotgames\.com|playvalorant\.com|valorant-api\.com|cloud9\.gg/.*\.(png|svg|jpg|webp)|"
    r"riot_logo|valorant_logo|cloud9_logo)",
    re.IGNORECASE,
)

SECRET_TOKEN_RE = re.compile(
    r"(AIza[0-9A-Za-z\-_]{35}|sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{30,}|"
    r"xox[baprs]-[A-Za-z0-9\-]{10,}|-----BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY-----)"
)

OAUTH_TOKEN_RE = re.compile(
    r"("
    r"ya29\.[0-9A-Za-z\-_]{20,}|"
    r"gh[opusr]_[A-Za-z0-9]{20,}|"
    r"github_pat_[A-Za-z0-9_]{20,}|"
    r"perm[:\-][A-Za-z0-9+/=._-]{16,}|"
    r"eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}|"
    r"(?i:\bAuthorization\s*[:=]\s*[\"']?Bearer\s+[A-Za-z0-9\-._~+/=]{16,})|"
    r"(?i:[\"']?(?:oauth_?(?:access_?|refresh_?)?token|access_?token|refresh_?token|id_?token|client_?secret)"
    r"[\"']?\s*[:=]\s*[\"']?[A-Za-z0-9\-._~+/=]{16,})"
    r")"
)

COOKIE_SECRET_RE = re.compile(
    r"("
    r"(?:^|[\r\n])#\s*Netscape HTTP Cookie File\b|"
    r"(?:^|[\r\n])\s*(?:set-)?cookie\s*:\s*[A-Za-z0-9_.-]+=[^\s;]{8,}|"
    r"[\"'](?:set-)?(?:session_?|auth_?)?cookie[\"']\s*[:=]\s*[\"'][^\"'=]{2,}=[^\"']{8,}[\"']|"
    r"\b(?:JSESSIONID|PHPSESSID|ASP\.NET_SessionId|connect\.sid|sessionid|session_token|"
    r"__Secure-[A-Za-z0-9_.-]+|__Host-[A-Za-z0-9_.-]+)\s*=\s*[A-Za-z0-9\-._~+/=%]{12,}"
    r")",
    re.IGNORECASE,
)


def _git_lines_strict(*args: str, repo_root: Path = REPO_ROOT) -> tuple[bool, list[str], str]:
    """Run a git command and return (ok, lines, stderr). Never silently drops failures."""
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:
        return False, [], str(exc)
    if proc.returncode != 0:
        return False, [], proc.stderr.strip() or f"git {' '.join(args)} exited {proc.returncode}"
    lines = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
    return True, lines, ""


def scan_text_for_secrets(text: str) -> list[str]:
    """Return list of secret/credential categories matched in text."""
    findings: list[str] = []
    if SECRET_TOKEN_RE.search(text):
        findings.append("API secret/private key")
    if OAUTH_TOKEN_RE.search(text):
        findings.append("OAuth token")
    if COOKIE_SECRET_RE.search(text):
        findings.append("HTTP cookie/session token")
    return findings


def check_stage1_compliance(
    repo_root: Path = REPO_ROOT,
    *,
    require_tracked: bool = True,
) -> list[str]:
    """Enforce Stage 1 required documentation and non-empty (git-tracked) .junie/ or .air/ config."""
    errors: list[str] = []
    for rel in REQUIRED_SUBMISSION_FILES:
        fpath = repo_root / rel
        if not fpath.is_file() or not fpath.read_bytes().strip():
            errors.append(f"Stage 1 compliance violation: missing or empty required file {rel}")

    tracked_set: set[str] | None = None
    if require_tracked:
        ok_ls, ls_lines, err_ls = _git_lines_strict("ls-files", repo_root=repo_root)
        if not ok_ls:
            errors.append(f"Git ls-files failed during Stage 1 check (fail-closed): {err_ls}")
            return errors
        tracked_set = set(ls_lines)

    config_files: list[Path] = []
    for cfg_dir_name in JETBRAINS_CONFIG_DIRS:
        cfg_dir = repo_root / cfg_dir_name
        if not cfg_dir.is_dir():
            continue
        for fpath in cfg_dir.rglob("*"):
            if (
                not fpath.is_file()
                or fpath.name == ".DS_Store"
                or "__pycache__" in fpath.parts
                or ".git" in fpath.parts
            ):
                continue
            rel_posix = fpath.relative_to(repo_root).as_posix()
            if tracked_set is not None and rel_posix not in tracked_set:
                continue
            if fpath.read_bytes().strip():
                config_files.append(fpath)

    if not config_files:
        qual = "git-tracked " if require_tracked else ""
        errors.append(
            f"Stage 1 compliance violation: missing non-empty {qual}JetBrains agent config in .junie/ or .air/"
        )

    return errors


def _check_digest_blob_no_singletons(raw_text: str, label: str) -> list[str]:
    errs: list[str] = []
    try:
        obj = json.loads(raw_text)
    except Exception as exc:
        return [f"Malformed JSON in {label}: {exc}"]
    if not isinstance(obj, dict):
        return [f"Expected JSON object in {label}"]
    if obj.get("source_mode") != "real_grid_aggregate":
        return []
    summary = obj.get("summary") or {}
    if summary.get("aggregation_scope") != "team_map_only":
        errs.append(
            f"Public real_grid_aggregate must declare summary.aggregation_scope='team_map_only' in {label} "
            f"(got {summary.get('aggregation_scope')!r})"
        )
    if summary.get("per_player_rows_published") != 0:
        errs.append(
            f"Public real_grid_aggregate must declare summary.per_player_rows_published=0 in {label} "
            f"(got {summary.get('per_player_rows_published')!r})"
        )
    for p_idx, prof in enumerate(obj.get("operator_profiles") or []):
        if not isinstance(prof, dict):
            continue
        for c_idx, lane in enumerate(prof.get("sightline_corridors") or []):
            kills = lane.get("kills", 0) if isinstance(lane, dict) else 0
            if not isinstance(kills, int) or kills < 2:
                errs.append(
                    f"Singleton sightline corridor (kills={kills} < 2) in {label} "
                    f"at operator_profiles[{p_idx}].sightline_corridors[{c_idx}]"
                )
        snipers = prof.get("top_snipers") or []
        if len(snipers) > 0:
            errs.append(
                f"Per-person stat rows ({len(snipers)}) disallowed in public real_grid_aggregate {label} "
                f"at operator_profiles[{p_idx}].top_snipers"
            )
    for b_idx, brief in enumerate(obj.get("counter_briefs") or []):
        if not isinstance(brief, dict):
            continue
        for a_idx, act in enumerate(brief.get("actions") or []):
            if isinstance(act, dict) and act.get("category") == "OPERATOR_COUNTER":
                hl = str(act.get("headline") or "")
                if re.search(r"(Sniper Slot|Track\s+.+?\s*\([^)]+\))", hl, flags=re.IGNORECASE):
                    errs.append(
                        f"Targeted individual Operator brief headline {hl!r} disallowed in public {label} "
                        f"at counter_briefs[{b_idx}].actions[{a_idx}]"
                    )
    return errs


def _collect_secret_scan_files(repo_root: Path = REPO_ROOT) -> tuple[list[Path], list[str]]:
    """Collect all git-tracked files, all .junie/ and .air/ files, and working-tree text files."""
    files: set[Path] = set()
    errors: list[str] = []

    ok_ls, ls_lines, err_ls = _git_lines_strict("ls-files", repo_root=repo_root)
    if ok_ls:
        for rel in ls_lines:
            fpath = repo_root / rel
            if fpath.is_file():
                files.add(fpath)
    elif (repo_root / ".git").exists():
        errors.append(f"Git ls-files failed during secret scan (fail-closed): {err_ls}")

    for cfg_dir_name in JETBRAINS_CONFIG_DIRS:
        cfg_dir = repo_root / cfg_dir_name
        if not cfg_dir.is_dir():
            continue
        for fpath in cfg_dir.rglob("*"):
            if ".git" in fpath.parts or "__pycache__" in fpath.parts or ".pytest_cache" in fpath.parts:
                continue
            if fpath.is_file():
                files.add(fpath)

    for fpath in repo_root.rglob("*"):
        if ".git" in fpath.parts or "__pycache__" in fpath.parts or ".pytest_cache" in fpath.parts:
            continue
        if fpath.is_file() and fpath.suffix.lower() in TEXT_SCAN_SUFFIXES:
            files.add(fpath)

    return sorted(files, key=lambda p: p.relative_to(repo_root).as_posix()), errors


def check_riot_disclaimer_presence(repo_root: Path = REPO_ROOT) -> list[str]:
    """Verify the full official Riot Games General Policies disclaimer appears in UI & docs,
    and verify LICENSE remains a clean standard MIT License (for GitHub SPDX detection).
    """
    errors: list[str] = []
    for rel in ("web/index.html", "README.md", "NOTICE.md"):
        p = repo_root / rel
        if not p.is_file():
            errors.append(f"Missing file for Riot legal notice check: {rel}")
            continue
        text = " ".join(p.read_text(encoding="utf-8", errors="ignore").split())
        if RIOT_DISCLAIMER_EXACT not in text:
            errors.append(f"Full official Riot Games General Policies disclaimer missing in {rel}")

    lic_path = repo_root / "LICENSE"
    if not lic_path.is_file():
        errors.append("Missing LICENSE file")
    else:
        lic_text = lic_path.read_text(encoding="utf-8", errors="ignore").strip()
        if not lic_text.startswith("MIT License"):
            errors.append("LICENSE must start with standard 'MIT License' header for GitHub SPDX detection")
        if "Permission is hereby granted, free of charge" not in lic_text or 'THE SOFTWARE IS PROVIDED "AS IS"' not in lic_text:
            errors.append("LICENSE missing standard MIT License body clauses")
        if "Riot Games" in lic_text or "GRID" in lic_text:
            errors.append("LICENSE must remain pure standard MIT text (move GRID/Riot notices to NOTICE.md so GitHub detects SPDX MIT)")
    return errors


def run_all_checks(repo_root: Path = REPO_ROOT) -> tuple[bool, list[str]]:
    errors: list[str] = []

    # 1. Fail-closed git tracked files check
    ok_ls, tracked_files, err_ls = _git_lines_strict("ls-files", repo_root=repo_root)
    if not ok_ls:
        errors.append(f"Git ls-files failed (fail-closed): {err_ls}")
    else:
        for path in tracked_files:
            if FORBIDDEN_PATH_RE.search(path):
                errors.append(f"Forbidden raw GRID path tracked in git ls-files: {path}")

    # 2. Fail-closed full git object history check (raw GRID paths AND historical demo_digest singletons)
    ok_head, _, err_head = _git_lines_strict("rev-parse", "--verify", "HEAD", repo_root=repo_root)
    if not ok_head:
        errors.append(f"Git HEAD verification failed (fail-closed): {err_head}")
    else:
        ok_rev, rev_lines, err_rev = _git_lines_strict("rev-list", "--all", "--objects", repo_root=repo_root)
        if not ok_rev:
            errors.append(f"Git rev-list failed (fail-closed): {err_rev}")
        else:
            checked_blobs: set[str] = set()
            for line in rev_lines:
                parts = line.split(maxsplit=1)
                if len(parts) != 2:
                    continue
                oid, path = parts
                if FORBIDDEN_PATH_RE.search(path):
                    errors.append(f"Forbidden raw GRID path in git history: {path}")
                if path.endswith("demo_digest.json") and oid not in checked_blobs:
                    checked_blobs.add(oid)
                    proc = subprocess.run(
                        ["git", "cat-file", "-p", oid],
                        cwd=repo_root,
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    if proc.returncode != 0:
                        errors.append(f"Failed reading historical git blob {oid} ({path})")
                    else:
                        errors.extend(_check_digest_blob_no_singletons(proc.stdout, f"git blob {oid[:7]} ({path})"))

    # 3. Walk repo working tree (excluding .git) for stray raw files
    for fpath in repo_root.rglob("*"):
        if ".git" in fpath.parts or "__pycache__" in fpath.parts or ".pytest_cache" in fpath.parts:
            continue
        if not fpath.is_file():
            continue
        rel = fpath.relative_to(repo_root).as_posix()
        if FORBIDDEN_PATH_RE.search(rel):
            errors.append(f"Forbidden raw GRID file present in repo tree: {rel}")

    # 4. Positive .gitignore probe
    probe = repo_root / "_leak_probe.jsonl.zst"
    try:
        probe.write_bytes(b"probe")
        chk = subprocess.run(
            ["git", "check-ignore", "-q", probe.name],
            cwd=repo_root,
            check=False,
        )
        if chk.returncode != 0:
            errors.append(".gitignore failed to ignore _leak_probe.jsonl.zst")
    finally:
        if probe.exists():
            probe.unlink()

    # 5. Validate web/data/*.json bundles (incl. P0 anti-singleton corridor guard)
    for name, budget in (("demo_digest.json", 100_000), ("synthetic_fixture.json", 50_000)):
        bpath = repo_root / "web" / "data" / name
        if not bpath.exists():
            errors.append(f"Missing expected web data bundle: {bpath}")
            continue
        raw_text = bpath.read_text(encoding="utf-8")
        try:
            obj = json.loads(raw_text)
        except Exception as exc:
            errors.append(f"Failed parsing {name}: {exc}")
            continue
        ok, v_errs = validate_digest(obj, max_bytes=budget)
        if not ok:
            errors.extend(f"{name}: {e}" for e in v_errs)
        errors.extend(_check_digest_blob_no_singletons(raw_text, f"working tree web/data/{name}"))

    # 6. Trademark asset hygiene in web/ + full Riot Games legal disclaimer
    web_dir = repo_root / "web"
    if web_dir.is_dir():
        for fpath in web_dir.rglob("*"):
            if fpath.is_file() and fpath.suffix.lower() in (".html", ".css", ".js", ".svg"):
                text = fpath.read_text(encoding="utf-8", errors="ignore")
                if FORBIDDEN_TRADEMARK_ASSET_RE.search(text):
                    errors.append(
                        f"Unauthorized Riot/Cloud9 trademark asset URL in {fpath.relative_to(repo_root)}"
                    )
    errors.extend(check_riot_disclaimer_presence(repo_root=repo_root))

    # 7. Secret, OAuth token, and cookie scan across all tracked files (including .junie/ and .air/)
    scan_files, scan_errs = _collect_secret_scan_files(repo_root=repo_root)
    errors.extend(scan_errs)
    for fpath in scan_files:
        text = fpath.read_text(encoding="utf-8", errors="ignore")
        findings = scan_text_for_secrets(text)
        if findings:
            rel = fpath.relative_to(repo_root).as_posix()
            errors.append(f"Potential {' / '.join(findings)} detected in {rel}")

    # 8. Stage 1 compliance: required docs + non-empty git-tracked .junie/ or .air/ config
    errors.extend(check_stage1_compliance(repo_root=repo_root, require_tracked=True))

    return (len(errors) == 0), errors


def main() -> None:
    ok, errors = run_all_checks()
    if not ok:
        print("ZERO-LEAK / ANTI-SINGLETON / HYGIENE / STAGE 1 GATE FAILED:")
        for err in errors:
            print("  -", err)
        raise SystemExit(1)
    print(
        "ZERO-LEAK / ANTI-SINGLETON / HYGIENE / STAGE 1 GATE PASSED "
        "(0 raw GRID files, 0 singleton corridors in tree or git history, 0 secrets/OAuth/cookies, "
        "0 trademark assets, full Riot disclaimer, tracked .junie/.air config verified)"
    )


if __name__ == "__main__":
    main()
