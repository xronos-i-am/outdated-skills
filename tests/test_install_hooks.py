import json
import os
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_PATH = REPO_ROOT / "skills" / "setup-outdated-skills" / "scripts" / "install-hooks.py"
CHECK_SCRIPT = REPO_ROOT / ".apm" / "hooks" / "check-outdated.sh"


def _seed_apm_package(project: Path) -> Path:
    check = project / "apm_modules" / "xronos-i-am" / "outdated-skills" / ".apm" / "hooks" / "check-outdated.sh"
    check.parent.mkdir(parents=True, exist_ok=True)
    check.write_text(CHECK_SCRIPT.read_text(encoding="utf-8"), encoding="utf-8")
    return check


def _run_install_hooks(
    project: Path,
    *extra_args: str,
    home: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    if home is not None:
        env["HOME"] = str(home)
        env["XDG_CONFIG_HOME"] = str(home / ".config")
        env["XDG_DATA_HOME"] = str(home / ".local" / "share")
    return subprocess.run(
        ["python3", str(SCRIPT_PATH), "--dir", str(project), *extra_args],
        env=env,
        text=True,
        capture_output=True,
    )


def _row(payload: dict, target: str) -> dict:
    for row in payload["targets"]:
        if row["target"] == target:
            return row
    raise AssertionError(f"no row for {target}: {payload}")


def test_install_hooks_reports_start_errors_as_json(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    project.mkdir()

    unknown = _run_install_hooks(project, "--target", "claude", "--project", "--format", "json")
    assert unknown.returncode == 2
    payload = json.loads(unknown.stdout)
    assert payload["targets"] == []
    assert "unknown target" in payload["error"]

    missing = _run_install_hooks(
        project,
        "--target",
        "agy",
        "--project",
        "--format",
        "json",
    )
    assert missing.returncode == 1
    payload = json.loads(missing.stdout)
    assert payload["targets"] == []
    assert "check-outdated.sh not found" in payload["error"]


def test_install_hooks_dry_run_refuses_a_broken_hooks_file(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    _seed_apm_package(project)
    config = project / ".codex" / "hooks.json"
    config.parent.mkdir(parents=True)
    config.write_text("{not json", encoding="utf-8")

    res = _run_install_hooks(
        project,
        "--target",
        "codex",
        "--project",
        "--dry-run",
        "--format",
        "json",
    )
    assert res.returncode != 0
    assert config.read_text(encoding="utf-8") == "{not json"
    assert not (project / ".agents" / "hooks" / "outdated-skills").exists()


def test_install_hooks_refuses_claude_and_gemini_targets(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    project.mkdir()

    for target in ("claude", "gemini"):
        res = _run_install_hooks(project, "--target", target, "--project")
        assert res.returncode == 2
        assert "unknown target" in res.stderr
        assert "APM" in res.stderr


def test_install_hooks_all_installs_all_native_targets(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    _seed_apm_package(project)

    res = _run_install_hooks(
        project,
        "--target",
        "all",
        "--project",
        "--format",
        "json",
    )
    assert res.returncode == 0, res.stderr + res.stdout
    payload = json.loads(res.stdout)
    for target in ("agy", "opencode", "cursor", "codex"):
        assert _row(payload, target)["status"] == "installed"
    assert (project / ".agents" / "hooks.json").is_file()
    assert (project / ".opencode" / "plugins" / "outdated-skills.ts").is_file()
    assert (project / ".cursor" / "hooks.json").is_file()
    assert (project / ".codex" / "hooks.json").is_file()
    assert not (project / ".agents" / "hooks" / "outdated-skills").exists()


def test_install_hooks_is_idempotent_and_dry_run_writes_nothing(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    _seed_apm_package(project)

    dry = _run_install_hooks(
        project,
        "--target",
        "agy",
        "--project",
        "--dry-run",
        "--format",
        "json",
    )
    assert dry.returncode == 0, dry.stderr + dry.stdout
    assert _row(json.loads(dry.stdout), "agy")["status"] == "dry_run"
    assert not (project / ".agents" / "hooks.json").exists()

    first = _run_install_hooks(
        project,
        "--target",
        "agy",
        "--project",
        "--format",
        "json",
    )
    assert first.returncode == 0, first.stderr + first.stdout
    hooks_before = (project / ".agents" / "hooks.json").read_text(encoding="utf-8")

    second = _run_install_hooks(
        project,
        "--target",
        "agy",
        "--project",
        "--format",
        "json",
    )
    assert second.returncode == 0, second.stderr + second.stdout
    assert (project / ".agents" / "hooks.json").read_text(encoding="utf-8") == hooks_before
    assert len(json.loads(hooks_before)["outdated-skills"]["SessionStart"]) == 1


def test_install_hooks_agy_project_points_to_apm_module_without_copying(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    _seed_apm_package(project)

    res = _run_install_hooks(
        project,
        "--target",
        "agy",
        "--project",
        "--format",
        "json",
    )
    assert res.returncode == 0, res.stderr + res.stdout
    row = _row(json.loads(res.stdout), "agy")
    assert row["status"] == "installed"

    hooks = json.loads((project / ".agents" / "hooks.json").read_text(encoding="utf-8"))
    command = hooks["outdated-skills"]["SessionStart"][0]["command"]
    assert "apm_modules/xronos-i-am/outdated-skills/skills/setup-outdated-skills/scripts/agy-hook.py" in command
    assert not (project / ".agents" / "hooks" / "outdated-skills").exists()


def test_install_hooks_opencode_project_points_to_apm_module_check_script(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    _seed_apm_package(project)

    res = _run_install_hooks(
        project,
        "--target",
        "opencode",
        "--project",
        "--format",
        "json",
    )
    assert res.returncode == 0, res.stderr + res.stdout
    row = _row(json.loads(res.stdout), "opencode")
    assert row["status"] == "installed"

    plugin = project / ".opencode" / "plugins" / "outdated-skills.ts"
    text = plugin.read_text(encoding="utf-8")
    assert "managed by outdated-skills" in text
    assert "__OUTDATED_SKILLS_CHECK__" not in text
    assert "apm_modules/xronos-i-am/outdated-skills/.apm/hooks/check-outdated.sh" in text
    assert not (project / ".agents" / "hooks" / "outdated-skills").exists()
    # opencode 2 ignores the V1 named export, so the plugin must keep the V2 shape.
    assert "export default Plugin.define({" in text
    assert 'id: "outdated-skills"' in text
    assert "setup(ctx)" in text


def test_install_hooks_global_uses_user_directories(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    project.mkdir()
    home = tmp_path / "home"
    home.mkdir()

    res = _run_install_hooks(
        project,
        "--target",
        "agy,opencode",
        "--global",
        "--format",
        "json",
        home=home,
    )
    assert res.returncode == 0, res.stderr + res.stdout
    payload = json.loads(res.stdout)
    assert payload["scope"] == "global"
    assert _row(payload, "agy")["status"] == "installed"
    assert _row(payload, "opencode")["status"] == "installed"

    assert (home / ".gemini" / "config" / "hooks.json").is_file()
    assert (home / ".local" / "share" / "outdated-skills" / "agy-hook.py").is_file()
    assert (home / ".local" / "share" / "outdated-skills" / "hook_adapter.py").is_file()
    assert (home / ".config" / "opencode" / "plugins" / "outdated-skills.ts").is_file()


def test_install_hooks_refuses_to_overwrite_a_foreign_opencode_plugin(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    _seed_apm_package(project)
    plugin = project / ".opencode" / "plugins" / "outdated-skills.ts"
    plugin.parent.mkdir(parents=True)
    plugin.write_text("// my own plugin\n", encoding="utf-8")

    res = _run_install_hooks(
        project,
        "--target",
        "opencode",
        "--project",
        "--format",
        "json",
    )
    assert res.returncode != 0
    row = _row(json.loads(res.stdout), "opencode")
    assert row["status"] == "failed"
    assert plugin.read_text(encoding="utf-8") == "// my own plugin\n"

    forced = _run_install_hooks(
        project,
        "--target",
        "opencode",
        "--project",
        "--force",
        "--format",
        "json",
    )
    assert forced.returncode == 0, forced.stderr + forced.stdout
    assert "managed by outdated-skills" in plugin.read_text(encoding="utf-8")


def test_install_hooks_refuses_a_broken_hooks_file_without_force(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    _seed_apm_package(project)
    config = project / ".cursor" / "hooks.json"
    config.parent.mkdir(parents=True)
    config.write_text("{not json", encoding="utf-8")

    res = _run_install_hooks(
        project,
        "--target",
        "cursor",
        "--project",
        "--format",
        "json",
    )
    assert res.returncode != 0
    assert config.read_text(encoding="utf-8") == "{not json"
    assert not (project / ".agents" / "hooks" / "outdated-skills").exists()

    forced = _run_install_hooks(
        project,
        "--target",
        "cursor",
        "--project",
        "--force",
        "--format",
        "json",
    )
    assert forced.returncode == 0, forced.stderr + forced.stdout
    assert json.loads(config.read_text(encoding="utf-8"))["version"] == 1


def test_install_hooks_cursor_project_preserves_existing_hooks(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    _seed_apm_package(project)
    cursor_hooks = project / ".cursor" / "hooks.json"
    cursor_hooks.parent.mkdir(parents=True)
    cursor_hooks.write_text(
        json.dumps(
            {
                "version": 1,
                "hooks": {
                    "sessionStart": [{"command": "./my-custom-hook.sh"}],
                    "beforeShellExecution": [{"command": "./guard.sh"}],
                },
            }
        ),
        encoding="utf-8",
    )

    first = _run_install_hooks(
        project,
        "--target",
        "cursor",
        "--project",
        "--format",
        "json",
    )
    assert first.returncode == 0, first.stderr + first.stdout
    row = _row(json.loads(first.stdout), "cursor")
    assert row["status"] == "installed"

    # Re-run to verify idempotency and preservation of user hooks.
    second = _run_install_hooks(
        project,
        "--target",
        "cursor",
        "--project",
        "--format",
        "json",
    )
    assert second.returncode == 0, second.stderr + second.stdout
    data = json.loads(cursor_hooks.read_text(encoding="utf-8"))
    assert data["version"] == 1
    assert data["hooks"]["beforeShellExecution"] == [{"command": "./guard.sh"}]
    session_entries = data["hooks"]["sessionStart"]
    assert len(session_entries) == 2
    assert session_entries[0] == {"command": "./my-custom-hook.sh"}
    assert "apm_modules/xronos-i-am/outdated-skills/skills/setup-outdated-skills/scripts/cursor-hook.py" in session_entries[1]["command"]
    assert not (project / ".agents" / "hooks" / "outdated-skills").exists()


def test_install_hooks_codex_project_preserves_existing_hooks(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    _seed_apm_package(project)
    codex_hooks = project / ".codex" / "hooks.json"
    codex_hooks.parent.mkdir(parents=True)
    codex_hooks.write_text(
        json.dumps(
            {
                "hooks": {
                    "SessionStart": [
                        {"matcher": "startup", "hooks": [{"type": "command", "command": "./custom.sh"}]}
                    ]
                }
            }
        ),
        encoding="utf-8",
    )

    first = _run_install_hooks(
        project,
        "--target",
        "codex",
        "--project",
        "--format",
        "json",
    )
    assert first.returncode == 0, first.stderr + first.stdout
    row = _row(json.loads(first.stdout), "codex")
    assert row["status"] == "installed"

    second = _run_install_hooks(
        project,
        "--target",
        "codex",
        "--project",
        "--format",
        "json",
    )
    assert second.returncode == 0, second.stderr + second.stdout
    data = json.loads(codex_hooks.read_text(encoding="utf-8"))
    groups = data["hooks"]["SessionStart"]
    assert len(groups) == 2
    assert groups[0]["hooks"][0]["command"] == "./custom.sh"
    assert "apm_modules/xronos-i-am/outdated-skills/skills/setup-outdated-skills/scripts/codex-hook.py" in groups[1]["hooks"][0]["command"]
    assert not (project / ".agents" / "hooks" / "outdated-skills").exists()


def test_install_hooks_global_cursor_and_codex_use_home_dirs(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    project.mkdir()
    home = tmp_path / "home"
    home.mkdir()

    res = _run_install_hooks(
        project,
        "--target",
        "cursor,codex",
        "--global",
        "--format",
        "json",
        home=home,
    )
    assert res.returncode == 0, res.stderr + res.stdout
    payload = json.loads(res.stdout)
    assert payload["scope"] == "global"
    assert _row(payload, "cursor")["status"] == "installed"
    assert _row(payload, "codex")["status"] == "installed"
    assert (home / ".cursor" / "hooks.json").is_file()
    assert (home / ".codex" / "hooks.json").is_file()
    assert (home / ".local" / "share" / "outdated-skills" / "cursor-hook.py").is_file()
    assert (home / ".local" / "share" / "outdated-skills" / "codex-hook.py").is_file()


def test_install_hooks_project_cleans_only_legacy_python_adapters(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    _seed_apm_package(project)
    legacy_dir = project / ".agents" / "hooks" / "outdated-skills"
    legacy_dir.mkdir(parents=True)
    for name in ("hook_adapter.py", "agy-hook.py", "cursor-hook.py", "codex-hook.py"):
        (legacy_dir / name).write_text("# legacy\n", encoding="utf-8")
    (legacy_dir / "check-outdated.sh").write_text("# apm-owned\n", encoding="utf-8")
    (legacy_dir / "outdated-deps.sh").write_text("# apm-owned\n", encoding="utf-8")

    res = _run_install_hooks(project, "--target", "agy", "--project", "--format", "json")
    assert res.returncode == 0, res.stderr + res.stdout

    for name in ("hook_adapter.py", "agy-hook.py", "cursor-hook.py", "codex-hook.py"):
        assert not (legacy_dir / name).exists()
    assert (legacy_dir / "check-outdated.sh").is_file()
    assert (legacy_dir / "outdated-deps.sh").is_file()


def test_install_hooks_self_repo_uses_repo_relative_paths_and_no_commit_advice(tmp_path: Path) -> None:
    project = tmp_path / "self-repo"
    check = project / ".apm" / "hooks" / "check-outdated.sh"
    check.parent.mkdir(parents=True)
    check.write_text(CHECK_SCRIPT.read_text(encoding="utf-8"), encoding="utf-8")

    res = _run_install_hooks(project, "--target", "agy,opencode", "--project")
    assert res.returncode == 0, res.stderr + res.stdout
    assert "commit" not in res.stdout.lower()

    hooks = json.loads((project / ".agents" / "hooks.json").read_text(encoding="utf-8"))
    assert "skills/setup-outdated-skills/scripts/agy-hook.py" in hooks["outdated-skills"]["SessionStart"][0]["command"]
    plugin_text = (project / ".opencode" / "plugins" / "outdated-skills.ts").read_text(encoding="utf-8")
    assert '".apm/hooks/check-outdated.sh"' in plugin_text
