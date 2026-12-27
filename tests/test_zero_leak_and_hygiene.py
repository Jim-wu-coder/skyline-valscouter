"""Mechanical anti-disqualification assertions:
  - 0 raw GRID files in git ls-files, git rev-list --all --objects, and web/
  - .gitignore actively ignores *.jsonl.zst
  - demo_digest.json < 100 KB with 0 NaN and 0 raw event keys
  - 0 unauthorized Riot/Cloud9 trademark asset URLs or leaked secrets/OAuth tokens/cookies
  - Stage 1 compliance: MIT LICENSE, README.md, METHODOLOGY.md, AI_SHOWCASE.md, and
    non-empty .junie/ or .air/ config exist
"""

from __future__ import annotations

from pathlib import Path

from scripts.verify_bundle_no_raw_events import (
    _check_digest_blob_no_singletons,
    _collect_secret_scan_files,
    check_riot_disclaimer_presence,
    check_stage1_compliance,
    run_all_checks,
    scan_text_for_secrets,
)


def test_zero_leak_and_trademark_hygiene_gate():
    ok, errors = run_all_checks()
    assert ok, "Zero-leak / hygiene gate failed:\n" + "\n".join(errors)


def test_required_submission_docs_exist(repo_root: Path):
    for rel in ("LICENSE", "README.md", "METHODOLOGY.md", "AI_SHOWCASE.md", ".gitignore"):
        p = repo_root / rel
        assert p.exists() and p.stat().st_size > 100, f"Missing or empty required file: {rel}"

    # Verify AI_SHOWCASE.md documents the completed authentic JetBrains Air workflow with real images
    showcase = (repo_root / "AI_SHOWCASE.md").read_text(encoding="utf-8")
    assert "PENDING OWNER SIGN-IN" not in showcase.upper()
    assert "docs/images/air_03_diff_and_tests.png" in showcase
    for img_name in ("air_01_task_prompt.png", "air_02_agent_execution.png", "air_03_diff_and_tests.png"):
        img_path = repo_root / "docs" / "images" / img_name
        assert img_path.exists() and img_path.stat().st_size > 20_000, f"Missing Air screenshot: {img_name}"


def test_stage1_compliance_enforces_docs_and_jetbrains_config(tmp_path: Path):
    # Empty directory fails all required docs and .junie/.air config (untracked mode for tmp_path)
    errs = check_stage1_compliance(tmp_path, require_tracked=False)
    assert len(errs) == 5

    # Populate required docs, but leave .junie/ with only whitespace
    for name in ("LICENSE", "README.md", "METHODOLOGY.md", "AI_SHOWCASE.md"):
        (tmp_path / name).write_text("placeholder content\n", encoding="utf-8")
    (tmp_path / ".junie").mkdir()
    (tmp_path / ".junie" / "guidelines.md").write_text("   \n", encoding="utf-8")
    errs = check_stage1_compliance(tmp_path, require_tracked=False)
    assert len(errs) == 1
    assert ".junie/ or .air/" in errs[0]

    # Non-empty .junie/ or .air/ config satisfies Stage 1 compliance
    (tmp_path / ".junie" / "guidelines.md").write_text("# Guidelines\n", encoding="utf-8")
    assert check_stage1_compliance(tmp_path, require_tracked=False) == []

    # Fail-closed check: require_tracked=True in non-git directory MUST return git failure
    tracked_errs = check_stage1_compliance(tmp_path, require_tracked=True)
    assert any("fail-closed" in e for e in tracked_errs)

    # Removing .junie/ and adding non-empty .air/ config also satisfies Stage 1 compliance
    (tmp_path / ".junie" / "guidelines.md").unlink()
    (tmp_path / ".air").mkdir()
    (tmp_path / ".air" / "config.json").write_text('{"project": "skyline"}\n', encoding="utf-8")
    assert check_stage1_compliance(tmp_path, require_tracked=False) == []


def test_singleton_blob_scanner_and_riot_disclaimer(repo_root: Path):
    bad_singleton = (
        '{"source_mode":"real_grid_aggregate","summary":{"aggregation_scope":"team_map_only","per_player_rows_published":0},'
        '"operator_profiles":[{"sightline_corridors":[{"kills":1}],"top_snipers":[]}]}'
    )
    errs = _check_digest_blob_no_singletons(bad_singleton, "test-blob")
    assert len(errs) == 1 and "Singleton sightline corridor" in errs[0]

    bad_person_row = (
        '{"source_mode":"real_grid_aggregate","summary":{"aggregation_scope":"team_map_only","per_player_rows_published":0},'
        '"operator_profiles":[{"sightline_corridors":[{"kills":2}],"top_snipers":[{"player":"Sniper Slot A"}]}]}'
    )
    p_errs = _check_digest_blob_no_singletons(bad_person_row, "test-blob")
    assert len(p_errs) == 1 and "Per-person stat rows" in p_errs[0]

    bad_targeted_brief = (
        '{"source_mode":"real_grid_aggregate","summary":{"aggregation_scope":"team_map_only","per_player_rows_published":0},'
        '"operator_profiles":[{"sightline_corridors":[{"kills":2}],"top_snipers":[]}],'
        '"counter_briefs":[{"actions":[{"category":"OPERATOR_COUNTER","headline":"Operator Alert: Track Sniper Slot A (Neon) when >= 4,700"}]}]}'
    )
    b_errs = _check_digest_blob_no_singletons(bad_targeted_brief, "test-blob")
    assert len(b_errs) == 1 and "Targeted individual Operator brief" in b_errs[0]

    good_blob = (
        '{"source_mode":"real_grid_aggregate","summary":{"aggregation_scope":"team_map_only","per_player_rows_published":0},'
        '"operator_profiles":[{"sightline_corridors":[{"kills":2}],"top_snipers":[]}],'
        '"counter_briefs":[{"actions":[{"category":"OPERATOR_COUNTER","headline":"Operator Alert (ELEVATED): Counter Cloud9 GC team Operator setups on Lotus (>= 4,700 or carry)"}]}]}'
    )
    assert _check_digest_blob_no_singletons(good_blob, "test-blob") == []

    assert check_riot_disclaimer_presence(repo_root) == []


def test_oauth_and_cookie_scanner_detects_leaks_and_covers_agent_dirs(tmp_path: Path):
    # Construct synthetic secret payloads dynamically so this test file contains no literal tokens
    oauth_samples = [
        "ya29." + "A" * 24,
        "gho_" + "B" * 24,
        "perm:" + "C" * 20,
        "eyJ" + "a" * 12 + ".eyJ" + "b" * 12 + "." + "c" * 12,
        "Author" + "ization: Bear" + "er " + "D" * 24,
        '"refresh' + 'Token": "' + "E" * 24 + '"',
    ]
    for sample in oauth_samples:
        assert "OAuth token" in scan_text_for_secrets(sample), f"Missed OAuth sample: {sample}"

    cookie_samples = [
        "Cook" + "ie: sid=" + "f" * 16,
        "Set-Cook" + "ie: auth=" + "g" * 16 + "; HttpOnly",
        "JSESSION" + "ID=" + "h" * 16,
        "__Secure-" + "session=" + "i" * 16,
        "# Netscape HTTP Cook" + "ie File\n",
    ]
    for sample in cookie_samples:
        assert "HTTP cookie/session token" in scan_text_for_secrets(sample), (
            f"Missed cookie sample: {sample}"
        )

    # Normal documentation prose mentioning OAuth tokens/cookies must not trigger false positives
    assert scan_text_for_secrets("Never commit OAuth tokens, API keys, or cookies.") == []

    # Extensionless files inside .junie/ and .air/ must be included in scan scope
    (tmp_path / ".junie").mkdir()
    (tmp_path / ".air").mkdir()
    junie_file = tmp_path / ".junie" / "credentials"
    air_file = tmp_path / ".air" / "session"
    junie_file.write_text("clean\n", encoding="utf-8")
    air_file.write_text("clean\n", encoding="utf-8")
    scanned_list, scan_errs = _collect_secret_scan_files(tmp_path)
    assert scan_errs == []
    scanned = set(scanned_list)
    assert junie_file in scanned
    assert air_file in scanned
