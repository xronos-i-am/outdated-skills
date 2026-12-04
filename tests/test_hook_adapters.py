import json
import os
import stat
import subprocess
from pathlib import Path

from _fake_apm import PACKAGE, seed_fake_apm

REPO_ROOT = Path(__file__).resolve().parent.parent
SKILL_SCRIPTS = REPO_ROOT / "skills" / "setup-outdated-skills" / "scripts"
AGY_HOOK = SKILL_SCRIPTS / "agy-hook.py"
CURSOR_HOOK = SKILL_SCRIPTS / "cursor-hook.py"
CODEX_HOOK = SKILL_SCRIPTS / "codex-hook.py"
INSTALL_HOOKS = SKILL_SCRIPTS / "install-hooks.py"
CHECK_SCRIPT = REPO_ROOT / ".apm" / "hooks" / "check-outdated.sh"
OUTDATED_DEPS = REPO_ROOT / ".apm" / "hooks" / "outdated-deps.sh"


def _make_executable(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _run_agy_hook(adapter: Path, workspace: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["python3", str(adapter)],
        input=json.dumps({"workspacePaths": [str(workspace)]}),
        text=True,
        capture_output=True,
    )


def _seed_outdated_project(
    tmp_path: Path,
    *,
    outdated_table: str,
    why_body: str = 'printf \'{"package":{"is_direct":true,"repo_url":"%s"},"paths":[]}\\n\' "$3"\n  exit 0',
) -> tuple[Path, dict[str, str]]:
    project = tmp_path / "proj"
    project.mkdir()
    (project / "apm.yml").write_text("name: demo\nversion: 0.1.0\n", encoding="utf-8")
    (project / "apm.lock.yaml").write_text("lockfile_version: '1'\n", encoding="utf-8")
    bin_dir = tmp_path / "bin"
    _make_executable(
        bin_dir / "apm",
        f"""#!/usr/bin/env bash
if [ "${{1:-}}" = "outdated" ]; then
  cat <<'OUT'
{outdated_table.rstrip()}
OUT
  exit 0
fi
if [ "${{1:-}}" = "deps" ] && [ "${{2:-}}" = "why" ]; then
  {why_body}
fi
exit 1
""",
    )
    return project, {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}"}


def test_check_script_prints_the_unified_notice(tmp_path: Path) -> None:
    project, env = _seed_outdated_project(
        tmp_path,
        outdated_table=(
            "| Package | Current | Latest | Status | Source |\n"
            "| --- | --- | --- | --- | --- |\n"
            "| demo-skill | v1.0.0 | v1.1.0 | outdated | git tags |"
        ),
    )

    res = subprocess.run([str(CHECK_SCRIPT)], cwd=project, env=env, text=True, capture_output=True)
    assert res.returncode == 0, res.stderr
    assert res.stdout.startswith("Start your first reply")
    assert "❗ outdated-skills: newer versions are available" in res.stdout
    assert "  demo-skill: v1.0.0 → v1.1.0" in res.stdout
    assert "Use the `outdated-skills` skill to upgrade." in res.stdout
    assert "The apm outdated rows:" not in res.stdout
    assert "| demo-skill |" not in res.stdout
    assert "Transitive dependencies" not in res.stdout

    plain = subprocess.run([str(CHECK_SCRIPT), "--plain"], cwd=project, env=env, text=True, capture_output=True)
    assert plain.returncode == 0, plain.stderr
    assert "Start your first reply" not in plain.stdout
    assert "  demo-skill: v1.0.0 → v1.1.0" in plain.stdout
    assert "Use the `outdated-skills` skill to upgrade." in plain.stdout
    assert "The apm outdated rows:" not in plain.stdout


def test_check_script_separates_direct_and_transitive_dependencies(tmp_path: Path) -> None:
    project, env = _seed_outdated_project(
        tmp_path,
        outdated_table=(
            "| Package | Current | Latest | Status | Source |\n"
            "| --- | --- | --- | --- | --- |\n"
            "| acme/direct-skill | v1.0.0 | v1.2.0 | outdated | git tags |\n"
            "| acme/shared-skill | v2.0.0 | v2.1.0 | outdated | git tags |"
        ),
        why_body="""case "$3" in
    acme/direct-skill)
      printf '{"package":{"is_direct":true,"repo_url":"acme/direct-skill"},"paths":[]}\\n'
      ;;
    acme/shared-skill)
      printf '{"package":{"is_direct":false,"repo_url":"acme/shared-skill"},"paths":[{"chain":[{"repo_url":"acme/parent-a","is_direct":true},{"repo_url":"acme/shared-skill","is_direct":false}]},{"chain":[{"repo_url":"acme/parent-b","is_direct":true},{"repo_url":"acme/shared-skill","is_direct":false}]},{"chain":[{"repo_url":"acme/parent-a","is_direct":true},{"repo_url":"acme/shared-skill","is_direct":false}]}]}\\n'
      ;;
    *)
      exit 1
      ;;
  esac
  exit 0""",
    )

    res = subprocess.run([str(CHECK_SCRIPT), "--plain"], cwd=project, env=env, text=True, capture_output=True)
    assert res.returncode == 0, res.stderr
    expected = (
        "❗ outdated-skills: newer versions are available\n"
        "  acme/direct-skill: v1.0.0 → v1.2.0\n"
        "\n"
        "Transitive dependencies (not declared directly in apm.yml; update parent ref/release, or re-resolve lockfile if parent already allows it):\n"
        "  acme/shared-skill: v2.0.0 → v2.1.0 (via acme/parent-a, acme/parent-b)\n"
        "\n"
        "Use the `outdated-skills` skill to upgrade.\n"
    )
    assert res.stdout == expected


def test_check_script_omits_upgrade_hint_when_only_transitive_outdated(tmp_path: Path) -> None:
    project, env = _seed_outdated_project(
        tmp_path,
        outdated_table=(
            "| Package | Current | Latest | Status | Source |\n"
            "| --- | --- | --- | --- | --- |\n"
            "| acme/shared-skill | v2.0.0 | v2.1.0 | outdated | git tags |"
        ),
        why_body=(
            'printf \'{"package":{"is_direct":false,"repo_url":"acme/shared-skill"},'
            '"paths":[{"chain":[{"repo_url":"acme/parent","is_direct":true},'
            '{"repo_url":"acme/shared-skill","is_direct":false}]}]}\\n\'\n  exit 0'
        ),
    )

    res = subprocess.run([str(CHECK_SCRIPT), "--plain"], cwd=project, env=env, text=True, capture_output=True)
    assert res.returncode == 0, res.stderr
    expected = (
        "❗ outdated-skills: newer versions are available\n"
        "\n"
        "Transitive dependencies (not declared directly in apm.yml; update parent ref/release, or re-resolve lockfile if parent already allows it):\n"
        "  acme/shared-skill: v2.0.0 → v2.1.0 (via acme/parent)\n"
    )
    assert res.stdout == expected
    assert "Use the `outdated-skills` skill to upgrade." not in res.stdout


def test_check_script_falls_back_when_deps_why_fails_or_returns_invalid_json(tmp_path: Path) -> None:
    project, env = _seed_outdated_project(
        tmp_path,
        outdated_table=(
            "| Package | Current | Latest | Status | Source |\n"
            "| --- | --- | --- | --- | --- |\n"
            "| acme/err-skill | v1.0.0 | v1.1.0 | outdated | git tags |\n"
            "| acme/bad-json | v2.0.0 | v2.1.0 | outdated | git tags |"
        ),
        why_body="""if [ "$3" = "acme/bad-json" ]; then
    printf 'not json at all\\n'
    exit 0
  fi
  echo "package not found" >&2
  exit 1""",
    )

    res = subprocess.run([str(CHECK_SCRIPT), "--plain"], cwd=project, env=env, text=True, capture_output=True)
    assert res.returncode == 0, res.stderr
    expected = (
        "❗ outdated-skills: newer versions are available\n"
        "  acme/err-skill: v1.0.0 → v1.1.0\n"
        "  acme/bad-json: v2.0.0 → v2.1.0\n"
    )
    assert res.stdout == expected
    assert "(via" not in res.stdout
    assert "Transitive dependencies" not in res.stdout
    assert "Use the `outdated-skills` skill to upgrade." not in res.stdout


def test_check_script_parses_table_with_wanted_column_by_header(tmp_path: Path) -> None:
    project, env = _seed_outdated_project(
        tmp_path,
        outdated_table=(
            "┃ Package       ┃ Current ┃ Wanted ┃ Latest ┃ Status   ┃ Source   ┃\n"
            "│ acme/pkg-a    │ v1.0.0  │ v1.2.0 │ v2.0.0 │ outdated │ git tags │\n"
            "│ acme/pkg-ok   │ v1.0.0  │ v1.0.0 │ v1.0.0 │ up-to-date │ git tags │"
        ),
    )

    res = subprocess.run([str(CHECK_SCRIPT), "--plain"], cwd=project, env=env, text=True, capture_output=True)
    assert res.returncode == 0, res.stderr
    assert "  acme/pkg-a: v1.0.0 → v2.0.0\n" in res.stdout
    assert "acme/pkg-ok" not in res.stdout
    assert "Use the `outdated-skills` skill to upgrade." in res.stdout


def test_check_script_is_silent_for_unknown_rows_and_missing_apm_yml(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    project.mkdir()
    (project / "apm.yml").write_text("name: demo\nversion: 0.1.0\n", encoding="utf-8")
    (project / "apm.lock.yaml").write_text("lockfile_version: '1'\n", encoding="utf-8")
    bin_dir = tmp_path / "bin"
    _make_executable(
        bin_dir / "apm",
        """#!/usr/bin/env bash
printf '| demo-skill | v1.0.0 | v1.0.0 | unknown | git tags |\\n'
""",
    )
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}"}

    unknown = subprocess.run([str(CHECK_SCRIPT)], cwd=project, env=env, text=True, capture_output=True)
    assert unknown.returncode == 0, unknown.stderr
    assert unknown.stdout == ""

    (project / "apm.yml").unlink()
    missing = subprocess.run([str(CHECK_SCRIPT)], cwd=project, env=env, text=True, capture_output=True)
    assert missing.returncode == 0, missing.stderr
    assert missing.stdout == ""


def test_outdated_deps_wraps_the_same_notice_for_claude_and_plain(tmp_path: Path) -> None:
    project, env = _seed_outdated_project(
        tmp_path,
        outdated_table="| demo-skill | v1.0.0 | v1.1.0 | outdated | git tags |",
    )

    claude = subprocess.run(
        ["bash", str(OUTDATED_DEPS)],
        cwd=project,
        env={**env, "CLAUDE_PROJECT_DIR": str(project)},
        text=True,
        capture_output=True,
    )
    assert claude.returncode == 0, claude.stderr
    message = json.loads(claude.stdout)["hookSpecificOutput"]["additionalContext"]
    assert message == subprocess.run(
        [str(CHECK_SCRIPT)], cwd=project, env=env, text=True, capture_output=True
    ).stdout.strip()

    plain = subprocess.run(["bash", str(OUTDATED_DEPS)], cwd=project, env=env, text=True, capture_output=True)
    assert plain.returncode == 0, plain.stderr
    assert "demo-skill: v1.0.0 → v1.1.0" in plain.stdout
    assert "Start your first reply" not in plain.stdout


def test_agy_hook_wraps_outdated_notice_into_inject_steps(tmp_path: Path) -> None:
    adapter = tmp_path / "agy-hook.py"
    adapter.write_text(AGY_HOOK.read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "hook_adapter.py").write_text(
        (SKILL_SCRIPTS / "hook_adapter.py").read_text(encoding="utf-8"), encoding="utf-8"
    )
    notice = "Start your first reply...\n\n❗ outdated-skills: newer versions are available\n  demo-skill: v1 → v2"
    _make_executable(tmp_path / "check-outdated.sh", f"#!/usr/bin/env bash\nprintf '%s\\n' '{notice}'\n")

    res = _run_agy_hook(adapter, tmp_path)
    assert res.returncode == 0, res.stderr
    payload = json.loads(res.stdout)
    assert payload["injectSteps"][0]["systemMessage"]["systemMessage"] == notice


def test_agy_hook_is_silent_without_a_notice(tmp_path: Path) -> None:
    adapter = tmp_path / "agy-hook.py"
    adapter.write_text(AGY_HOOK.read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "hook_adapter.py").write_text(
        (SKILL_SCRIPTS / "hook_adapter.py").read_text(encoding="utf-8"), encoding="utf-8"
    )
    _make_executable(tmp_path / "check-outdated.sh", "#!/usr/bin/env bash\nexit 0\n")

    res = _run_agy_hook(adapter, tmp_path)
    assert res.returncode == 0, res.stderr
    assert json.loads(res.stdout) == {}


def test_agy_hook_stays_silent_when_the_check_fails(tmp_path: Path) -> None:
    adapter = tmp_path / "agy-hook.py"
    adapter.write_text(AGY_HOOK.read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "hook_adapter.py").write_text(
        (SKILL_SCRIPTS / "hook_adapter.py").read_text(encoding="utf-8"), encoding="utf-8"
    )
    _make_executable(tmp_path / "check-outdated.sh", "#!/usr/bin/env bash\nexit 1\n")

    res = _run_agy_hook(adapter, tmp_path)
    assert res.returncode == 0, res.stderr
    assert json.loads(res.stdout) == {}


def test_install_hooks_uses_the_repository_root_from_a_subdirectory(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    subdir = repo / "nested" / "dir"
    subdir.mkdir(parents=True)
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Test User",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test User",
        "GIT_COMMITTER_EMAIL": "test@example.com",
    }
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo, env=env, check=True)
    (repo / "apm.yml").write_text("name: demo\nversion: 0.1.0\n", encoding="utf-8")
    check = repo / "apm_modules" / "xronos-i-am" / "outdated-skills" / ".apm" / "hooks" / "check-outdated.sh"
    check.parent.mkdir(parents=True)
    check.write_text(CHECK_SCRIPT.read_text(encoding="utf-8"), encoding="utf-8")
    bin_dir = seed_fake_apm(tmp_path, project_pkg=(PACKAGE, repo / "apm_modules" / PACKAGE))
    env["PATH"] = f"{bin_dir}:{env['PATH']}"

    res = subprocess.run(
        [
            "python3",
            str(INSTALL_HOOKS),
            "--dir",
            str(subdir),
            "--target",
            "opencode",
            "--project",
            "--format",
            "json",
        ],
        env=env,
        text=True,
        capture_output=True,
    )
    assert res.returncode == 0, res.stderr + res.stdout
    payload = json.loads(res.stdout)
    assert payload["project_dir"] == str(repo)
    assert (repo / ".opencode" / "plugins" / "outdated-skills.ts").is_file()
    assert not (repo / ".agents" / "hooks" / "outdated-skills").exists()


def test_agy_hook_resolves_check_script_from_package_root(tmp_path: Path) -> None:
    pkg = tmp_path / "apm_modules" / "xronos-i-am" / "outdated-skills"
    scripts = pkg / "skills" / "setup-outdated-skills" / "scripts"
    scripts.mkdir(parents=True)
    adapter = scripts / "agy-hook.py"
    adapter.write_text(AGY_HOOK.read_text(encoding="utf-8"), encoding="utf-8")
    (scripts / "hook_adapter.py").write_text(
        (SKILL_SCRIPTS / "hook_adapter.py").read_text(encoding="utf-8"), encoding="utf-8"
    )
    notice = "Start your first reply...\n\n❗ outdated-skills: newer versions are available"
    _make_executable(pkg / ".apm" / "hooks" / "check-outdated.sh", f"#!/usr/bin/env bash\nprintf '%s\\n' '{notice}'\n")

    res = _run_agy_hook(adapter, tmp_path)
    assert res.returncode == 0, res.stderr
    payload = json.loads(res.stdout)
    assert payload["injectSteps"][0]["systemMessage"]["systemMessage"] == notice


def test_package_ships_the_hook_that_apm_deploys() -> None:
    hooks_dir = REPO_ROOT / ".apm" / "hooks"
    assert (hooks_dir / "check-outdated.sh").is_file()
    assert (hooks_dir / "outdated-deps.sh").is_file()
    payload = json.loads((hooks_dir / "outdated-deps.json").read_text(encoding="utf-8"))
    assert payload["hooks"]["SessionStart"][0]["matcher"] == "startup|clear"
    assert payload["hooks"]["SessionStart"][0]["hooks"][0]["command"] == "./outdated-deps.sh"


def test_package_does_not_depend_on_the_free_hook_package() -> None:
    text = (REPO_ROOT / "apm.yml").read_text(encoding="utf-8")
    assert "git: xronos-i-am/outdated-skills\n" not in text


def test_check_outdated_prefers_mise_apm_when_path_has_stale_mise_install(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    project.mkdir()
    (project / "apm.yml").write_text("name: demo\nversion: 0.1.0\n", encoding="utf-8")
    (project / "apm.lock.yaml").write_text("lockfile_version: '4'\n", encoding="utf-8")

    stale_dir = tmp_path / "mise" / "installs" / "apm" / "0.35.0"
    current_dir = tmp_path / "mise" / "installs" / "apm" / "0.39.0"
    bin_dir = tmp_path / "bin"
    _make_executable(
        stale_dir / "apm",
        "#!/usr/bin/env bash\necho \"Error: Unsupported lockfile version '4'\" >&2\nexit 1\n",
    )
    _make_executable(
        current_dir / "apm",
        """#!/usr/bin/env bash
if [ "${1:-}" = "outdated" ]; then
  printf '| demo-skill | v1.0.0 | v1.1.0 | outdated | git tags |\\n'
  exit 0
fi
if [ "${1:-}" = "deps" ] && [ "${2:-}" = "why" ]; then
  printf '{"package":{"is_direct":true,"repo_url":"%s"},"paths":[]}\\n' "$3"
  exit 0
fi
exit 1
""",
    )
    _make_executable(
        bin_dir / "mise",
        f"#!/usr/bin/env bash\n[ \"$1\" = which ] && [ \"$2\" = apm ] && printf '%s\\n' '{current_dir / 'apm'}'\n",
    )

    env = {
        **os.environ,
        "PATH": f"{stale_dir}:{bin_dir}:/usr/bin:/bin",
    }
    res = subprocess.run(
        ["bash", str(CHECK_SCRIPT)],
        cwd=project,
        env=env,
        text=True,
        capture_output=True,
    )
    assert res.returncode == 0, res.stderr
    assert "demo-skill: v1.0.0 → v1.1.0" in res.stdout
    assert "Unsupported lockfile version" not in res.stdout


def test_cursor_hook_wraps_outdated_notice_into_additional_context(tmp_path: Path) -> None:
    adapter = tmp_path / "cursor-hook.py"
    adapter.write_text(CURSOR_HOOK.read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "hook_adapter.py").write_text(
        (SKILL_SCRIPTS / "hook_adapter.py").read_text(encoding="utf-8"), encoding="utf-8"
    )
    notice = "Start your first reply...\n\n❗ outdated-skills: newer versions are available"
    _make_executable(tmp_path / "check-outdated.sh", f"#!/usr/bin/env bash\nprintf '%s\\n' '{notice}'\n")

    res = subprocess.run(
        ["python3", str(adapter)],
        input=json.dumps({"workspace_roots": [str(tmp_path)]}),
        text=True,
        capture_output=True,
    )
    assert res.returncode == 0, res.stderr
    assert json.loads(res.stdout)["additional_context"] == notice


def test_codex_hook_wraps_outdated_notice_into_hook_specific_output(tmp_path: Path) -> None:
    adapter = tmp_path / "codex-hook.py"
    adapter.write_text(CODEX_HOOK.read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "hook_adapter.py").write_text(
        (SKILL_SCRIPTS / "hook_adapter.py").read_text(encoding="utf-8"), encoding="utf-8"
    )
    notice = "Start your first reply...\n\n❗ outdated-skills: newer versions are available"
    _make_executable(tmp_path / "check-outdated.sh", f"#!/usr/bin/env bash\nprintf '%s\\n' '{notice}'\n")

    res = subprocess.run(
        ["python3", str(adapter)],
        input=json.dumps({"cwd": str(tmp_path)}),
        text=True,
        capture_output=True,
    )
    assert res.returncode == 0, res.stderr
    payload = json.loads(res.stdout)
    assert payload["hookSpecificOutput"]["hookEventName"] == "SessionStart"
    assert payload["hookSpecificOutput"]["additionalContext"] == notice


def test_outdated_deps_emits_harness_json_from_stdin_regardless_of_script_path(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    project.mkdir()
    notice = "Start your first reply...\n\n❗ outdated-skills: newer versions are available"
    check_body = f"#!/usr/bin/env bash\nprintf '%s\\n' '{notice}'\n"

    # Script lives in an arbitrary directory with no harness name in its path.
    custom_dir = tmp_path / "custom-location"
    _make_executable(custom_dir / "check-outdated.sh", check_body)
    _make_executable(custom_dir / "outdated-deps.sh", OUTDATED_DEPS.read_text(encoding="utf-8"))
    script = custom_dir / "outdated-deps.sh"

    # Claude Code / Codex CLI: hook_event_name == "SessionStart"
    codex_res = subprocess.run(
        ["bash", str(script)],
        input=json.dumps({"hook_event_name": "SessionStart", "cwd": str(project)}),
        cwd=tmp_path,
        text=True,
        capture_output=True,
    )
    assert codex_res.returncode == 0, codex_res.stderr
    codex_payload = json.loads(codex_res.stdout)
    assert codex_payload["hookSpecificOutput"]["hookEventName"] == "SessionStart"
    assert codex_payload["hookSpecificOutput"]["additionalContext"] == notice

    # Cursor: workspace_roots
    cursor_res = subprocess.run(
        ["bash", str(script)],
        input=json.dumps({"workspace_roots": [str(project)]}),
        cwd=tmp_path,
        text=True,
        capture_output=True,
    )
    assert cursor_res.returncode == 0, cursor_res.stderr
    assert json.loads(cursor_res.stdout)["additional_context"] == notice

    # Antigravity: workspacePaths / hookEventName (camelCase)
    agy_res = subprocess.run(
        ["bash", str(script)],
        input=json.dumps({"hookEventName": "SessionStart", "workspacePaths": [str(project)]}),
        cwd=tmp_path,
        text=True,
        capture_output=True,
    )
    assert agy_res.returncode == 0, agy_res.stderr
    assert json.loads(agy_res.stdout)["injectSteps"][0]["systemMessage"]["systemMessage"] == notice

    # When ./hooks.json in the hook's starting cwd defines an enabled native `outdated-skills` key, outdated-deps.sh yields {}.
    agy_cfg_dir = tmp_path / "anywhere-hooks-dir"
    agy_cfg_dir.mkdir()
    (agy_cfg_dir / "hooks.json").write_text(
        json.dumps({"outdated-skills": {"SessionStart": [{"type": "command", "command": "python3 agy-hook.py"}]}}),
        encoding="utf-8",
    )
    yield_res = subprocess.run(
        ["bash", str(script)],
        input=json.dumps({"hookEventName": "SessionStart", "workspacePaths": [str(project)]}),
        cwd=agy_cfg_dir,
        text=True,
        capture_output=True,
    )
    assert yield_res.returncode == 0, yield_res.stderr
    assert json.loads(yield_res.stdout) == {}
