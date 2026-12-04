import json
import os
import subprocess
from pathlib import Path

from _fake_apm import PACKAGE, seed_fake_apm as _seed_fake_apm

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_PATH = REPO_ROOT / "skills" / "setup-outdated-skills" / "scripts" / "install-hooks.py"
CHECK_SCRIPT = REPO_ROOT / ".apm" / "hooks" / "check-outdated.sh"


def _write_check_script(package_dir: Path) -> Path:
    check = package_dir / ".apm" / "hooks" / "check-outdated.sh"
    check.parent.mkdir(parents=True, exist_ok=True)
    check.write_text(CHECK_SCRIPT.read_text(encoding="utf-8"), encoding="utf-8")
    return package_dir


def _seed_apm_package(project: Path) -> Path:
    return _write_check_script(project / "apm_modules" / PACKAGE)


def _run_install_hooks(
    project: Path,
    *extra_args: str,
    home: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    # Tests seed the fake apm in tmp_path / "bin"; the project lives in tmp_path / "proj".
    fake_bin = project.parent / "bin"
    if fake_bin.is_dir():
        env["PATH"] = f"{fake_bin}{os.pathsep}{env.get('PATH', '')}"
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

    package_dir = project / "apm_modules" / PACKAGE
    _seed_fake_apm(tmp_path, project_pkg=(PACKAGE, package_dir))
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
    package_dir = _seed_apm_package(project)
    _seed_fake_apm(tmp_path, project_pkg=(PACKAGE, package_dir))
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
    package_dir = _seed_apm_package(project)
    _seed_fake_apm(tmp_path, project_pkg=(PACKAGE, package_dir))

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
    package_dir = _seed_apm_package(project)
    _seed_fake_apm(tmp_path, project_pkg=(PACKAGE, package_dir))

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
    package_dir = _seed_apm_package(project)
    _seed_fake_apm(tmp_path, project_pkg=(PACKAGE, package_dir))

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
    package_dir = _seed_apm_package(project)
    _seed_fake_apm(tmp_path, project_pkg=(PACKAGE, package_dir))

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
    package_dir = _write_check_script(home / ".apm" / "apm_modules" / PACKAGE)
    _seed_fake_apm(tmp_path, global_pkg=(PACKAGE, package_dir))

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
    package_dir = _seed_apm_package(project)
    _seed_fake_apm(tmp_path, project_pkg=(PACKAGE, package_dir))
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
    package_dir = _seed_apm_package(project)
    _seed_fake_apm(tmp_path, project_pkg=(PACKAGE, package_dir))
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
    package_dir = _seed_apm_package(project)
    _seed_fake_apm(tmp_path, project_pkg=(PACKAGE, package_dir))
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
    package_dir = _seed_apm_package(project)
    _seed_fake_apm(tmp_path, project_pkg=(PACKAGE, package_dir))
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
    package_dir = _write_check_script(home / ".apm" / "apm_modules" / PACKAGE)
    _seed_fake_apm(tmp_path, global_pkg=(PACKAGE, package_dir))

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
    package_dir = _seed_apm_package(project)
    _seed_fake_apm(tmp_path, project_pkg=(PACKAGE, package_dir))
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


def test_install_hooks_auto_detects_project_scope(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    package_dir = _seed_apm_package(project)
    _seed_fake_apm(tmp_path, project_pkg=(PACKAGE, package_dir))

    res = _run_install_hooks(project, "--target", "agy", "--dry-run", "--format", "json")
    assert res.returncode == 0, res.stderr + res.stdout
    payload = json.loads(res.stdout)
    assert payload["scope"] == "project"
    assert payload["check_script"] == str(package_dir / ".apm" / "hooks" / "check-outdated.sh")


def test_install_hooks_auto_detects_global_scope_with_wrapped_install_path(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    project.mkdir()
    home = tmp_path / "home"
    home.mkdir()
    package_dir = _write_check_script(home / ".apm" / "apm_modules" / "xronos-i-am" / "outdated-skills")
    assert len(str(package_dir)) > 60
    _seed_fake_apm(tmp_path, global_pkg=(PACKAGE, package_dir), wrap_install_path=True)

    res = _run_install_hooks(project, "--target", "agy", "--dry-run", "--format", "json", home=home)
    assert res.returncode == 0, res.stderr + res.stdout
    payload = json.loads(res.stdout)
    assert payload["scope"] == "global"
    assert payload["check_script"] == str(package_dir / ".apm" / "hooks" / "check-outdated.sh")


def test_install_hooks_requires_explicit_scope_when_installed_in_both(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    project_package = _seed_apm_package(project)
    home = tmp_path / "home"
    home.mkdir()
    global_package = _write_check_script(home / ".apm" / "apm_modules" / PACKAGE)
    _seed_fake_apm(
        tmp_path,
        project_pkg=(PACKAGE, project_package),
        global_pkg=(PACKAGE, global_package),
    )

    ambiguous = _run_install_hooks(project, "--target", "agy", "--dry-run", "--format", "json", home=home)
    assert ambiguous.returncode == 1
    assert "both project and global scopes" in json.loads(ambiguous.stdout)["error"]

    forced_project = _run_install_hooks(
        project, "--project", "--target", "agy", "--dry-run", "--format", "json", home=home
    )
    assert forced_project.returncode == 0, forced_project.stderr + forced_project.stdout
    assert json.loads(forced_project.stdout)["scope"] == "project"

    forced_global = _run_install_hooks(
        project, "--global", "--target", "agy", "--dry-run", "--format", "json", home=home
    )
    assert forced_global.returncode == 0, forced_global.stderr + forced_global.stdout
    assert json.loads(forced_global.stdout)["scope"] == "global"


def test_install_hooks_rejects_global_flag_for_project_only_package(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    package_dir = _seed_apm_package(project)
    _seed_fake_apm(tmp_path, project_pkg=(PACKAGE, package_dir))

    res = _run_install_hooks(project, "--global", "--target", "agy", "--dry-run", "--format", "json")
    assert res.returncode == 1
    error = json.loads(res.stdout)["error"]
    assert "not installed in the global scope" in error
    assert "apm install -g 'xronos-i-am/outdated-skills#^2.0.0'" in error


def test_install_hooks_rejects_project_flag_for_global_only_package(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    project.mkdir()
    home = tmp_path / "home"
    home.mkdir()
    package_dir = _write_check_script(home / ".apm" / "apm_modules" / PACKAGE)
    _seed_fake_apm(tmp_path, global_pkg=(PACKAGE, package_dir))

    res = _run_install_hooks(project, "--project", "--target", "agy", "--dry-run", "--format", "json", home=home)
    assert res.returncode == 1
    error = json.loads(res.stdout)["error"]
    assert "not installed in the project scope" in error
    assert "apm install --dev 'xronos-i-am/outdated-skills#^2.0.0'" in error


def test_install_hooks_reports_when_package_is_not_installed(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    project.mkdir()
    _seed_fake_apm(tmp_path)

    res = _run_install_hooks(project, "--target", "agy", "--dry-run", "--format", "json")
    assert res.returncode == 1
    assert "not installed via apm" in json.loads(res.stdout)["error"]


def test_install_hooks_reports_apm_deps_failure(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    project.mkdir()
    _seed_fake_apm(tmp_path, deps_error="boom")

    res = _run_install_hooks(project, "--target", "agy", "--dry-run", "--format", "json")
    assert res.returncode == 1
    assert "'apm deps list --all' failed: boom" in json.loads(res.stdout)["error"]


def test_install_hooks_reports_apm_view_failure(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    package_dir = _seed_apm_package(project)
    _seed_fake_apm(tmp_path, project_pkg=(PACKAGE, package_dir), view_error="broken")

    res = _run_install_hooks(project, "--project", "--target", "agy", "--dry-run", "--format", "json")
    assert res.returncode == 1
    assert "'apm view xronos-i-am/outdated-skills' failed: broken" in json.loads(res.stdout)["error"]


def test_install_hooks_skips_codex_and_removes_duplicate_when_managed_by_apm(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    package_dir = _seed_apm_package(project)
    _seed_fake_apm(tmp_path, project_pkg=(PACKAGE, package_dir), active_targets=["claude", "codex"])

    codex_hooks = project / ".codex" / "hooks.json"
    codex_hooks.parent.mkdir(parents=True)
    codex_hooks.write_text(
        json.dumps(
            {
                "hooks": {
                    "SessionStart": [
                        {
                            "matcher": "startup|clear",
                            "hooks": [{"type": "command", "command": ".codex/hooks/outdated-skills/outdated-deps.sh"}],
                        },
                        {
                            "matcher": "startup|clear",
                            "hooks": [{"type": "command", "command": "python3 old/codex-hook.py"}],
                        },
                    ]
                }
            }
        ),
        encoding="utf-8",
    )

    dry = _run_install_hooks(project, "--target", "codex", "--dry-run", "--format", "json")
    assert dry.returncode == 0, dry.stderr + dry.stdout
    dry_payload = json.loads(dry.stdout)
    assert _row(dry_payload, "codex")["status"] == "managed_by_apm"
    assert {item["target"] for item in dry_payload["apm_targets"]} == {"claude", "codex"}
    # dry-run does not modify the file
    assert len(json.loads(codex_hooks.read_text(encoding="utf-8"))["hooks"]["SessionStart"]) == 2

    installed = _run_install_hooks(project, "--target", "codex", "--format", "json")
    assert installed.returncode == 0, installed.stderr + installed.stdout
    assert _row(json.loads(installed.stdout), "codex")["status"] == "managed_by_apm"
    groups = json.loads(codex_hooks.read_text(encoding="utf-8"))["hooks"]["SessionStart"]
    assert len(groups) == 1
    assert "outdated-deps.sh" in groups[0]["hooks"][0]["command"]


def test_install_hooks_skips_agy_and_removes_duplicate_when_managed_by_apm(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    package_dir = _seed_apm_package(project)
    _seed_fake_apm(tmp_path, project_pkg=(PACKAGE, package_dir), active_targets=["claude", "antigravity"])

    agy_hooks = project / ".agents" / "hooks.json"
    agy_hooks.parent.mkdir(parents=True)
    agy_hooks.write_text(
        json.dumps(
            {
                "apm": {
                    "SessionStart": [
                        {"type": "command", "command": "./hooks/outdated-skills/outdated-deps.sh"}
                    ]
                },
                "outdated-skills": {
                    "SessionStart": [{"type": "command", "command": "python3 old/agy-hook.py"}]
                },
            }
        ),
        encoding="utf-8",
    )

    dry = _run_install_hooks(project, "--target", "agy", "--dry-run", "--format", "json")
    assert dry.returncode == 0, dry.stderr + dry.stdout
    payload = json.loads(dry.stdout)
    assert _row(payload, "agy")["status"] == "managed_by_apm"
    assert any(item["target"] == "antigravity" for item in payload["apm_targets"])
    # dry-run does not modify the file
    assert "outdated-skills" in json.loads(agy_hooks.read_text(encoding="utf-8"))

    installed = _run_install_hooks(project, "--target", "agy", "--format", "json")
    assert installed.returncode == 0, installed.stderr + installed.stdout
    assert _row(json.loads(installed.stdout), "agy")["status"] == "managed_by_apm"
    data = json.loads(agy_hooks.read_text(encoding="utf-8"))
    assert "apm" in data
    assert "outdated-skills" not in data


def test_install_hooks_dry_run_reports_up_to_date_and_next_step_in_text(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    package_dir = _seed_apm_package(project)
    _seed_fake_apm(tmp_path, project_pkg=(PACKAGE, package_dir))

    before = _run_install_hooks(project, "--target", "opencode", "--dry-run")
    assert before.returncode == 0, before.stderr + before.stdout
    assert "dry_run (install)" in before.stdout
    assert "**Next step**: confirm which targets to install (`opencode`)" in before.stdout

    install = _run_install_hooks(project, "--target", "opencode")
    assert install.returncode == 0, install.stderr + install.stdout

    after = _run_install_hooks(project, "--target", "opencode", "--dry-run")
    assert after.returncode == 0, after.stderr + after.stdout
    assert "dry_run (up_to_date)" in after.stdout
    assert "**Next step**: nothing to install" in after.stdout
