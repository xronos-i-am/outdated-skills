import json
import os
import stat
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SKILL_SCRIPTS = REPO_ROOT / "skills" / "setup-outdated-skills" / "scripts"
AGY_HOOK = SKILL_SCRIPTS / "agy-hook.py"
CURSOR_HOOK = SKILL_SCRIPTS / "cursor-hook.py"
CODEX_HOOK = SKILL_SCRIPTS / "codex-hook.py"
CHECK_SCRIPT = SKILL_SCRIPTS / "check-outdated.sh"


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


def test_agy_hook_wraps_outdated_rows_into_inject_steps(tmp_path: Path) -> None:
    adapter = tmp_path / "agy-hook.py"
    adapter.write_text(AGY_HOOK.read_text(encoding="utf-8"), encoding="utf-8")
    _make_executable(
        tmp_path / "check-outdated.sh",
        """#!/usr/bin/env bash
cat <<'JSON'
{"status":"outdated","code":null,"reason":null,"outdated":[
  {"name":"demo-skill","current":"v1.0.0","latest":"v1.1.0","source":"git tags"}
]}
JSON
""",
    )

    res = _run_agy_hook(adapter, tmp_path)
    assert res.returncode == 0, res.stderr
    payload = json.loads(res.stdout)
    message = payload["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert "Start your first reply" in message
    assert "demo-skill: v1.0.0 → v1.1.0" in message
    assert "| demo-skill | v1.0.0 | v1.1.0 | outdated | git tags |" in message


def test_agy_hook_is_silent_without_apm_yml(tmp_path: Path) -> None:
    adapter = tmp_path / "agy-hook.py"
    adapter.write_text(AGY_HOOK.read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "check-outdated.sh").write_bytes(CHECK_SCRIPT.read_bytes())
    (tmp_path / "check-outdated.sh").chmod(0o755)

    res = _run_agy_hook(adapter, tmp_path)
    assert res.returncode == 0, res.stderr
    assert json.loads(res.stdout) == {}


def test_agy_hook_stays_silent_when_the_check_fails(tmp_path: Path) -> None:
    adapter = tmp_path / "agy-hook.py"
    adapter.write_text(AGY_HOOK.read_text(encoding="utf-8"), encoding="utf-8")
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

    res = subprocess.run(
        [
            str(SKILL_SCRIPTS / "install-hooks.sh"),
            "--dir",
            str(subdir),
            "--target",
            "opencode",
            "--project",
            "--check-script",
            str(CHECK_SCRIPT),
            "--format",
            "json",
        ],
        text=True,
        capture_output=True,
    )
    assert res.returncode == 0, res.stderr + res.stdout
    payload = json.loads(res.stdout)
    assert payload["project_dir"] == str(repo)
    assert (repo / ".opencode" / "plugins" / "outdated-skills.ts").is_file()
    assert (repo / ".agents" / "hooks" / "outdated-skills" / "check-outdated.sh").is_file()


def test_vendored_check_script_matches_the_hooks_skill_copy() -> None:
    hooks_dir = REPO_ROOT / ".apm" / "hooks"
    assert (hooks_dir / "check-outdated.sh").read_bytes() == CHECK_SCRIPT.read_bytes()
    assert (hooks_dir / "outdated-deps.sh").is_file()
    payload = json.loads((hooks_dir / "outdated-deps.json").read_text(encoding="utf-8"))
    assert payload["hooks"]["SessionStart"][0]["matcher"] == "startup|clear"
    assert payload["hooks"]["SessionStart"][0]["hooks"][0]["command"] == "./outdated-deps.sh"


def test_package_does_not_depend_on_the_free_hook_package() -> None:
    text = (REPO_ROOT / "apm.yml").read_text(encoding="utf-8")
    assert "git: xronos-i-am/outdated-skills\n" not in text
    assert (REPO_ROOT / ".apm" / "hooks" / "check-outdated.sh").is_file()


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
        "#!/usr/bin/env bash\nprintf '| demo-skill | v1.0.0 | v1.1.0 | outdated | git tags |\\n'\n",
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
        ["bash", str(CHECK_SCRIPT), "--format", "tsv"],
        cwd=project,
        env=env,
        text=True,
        capture_output=True,
    )
    assert res.returncode == 0, res.stderr
    assert res.stdout.strip() == "outdated\tdemo-skill\tv1.0.0\tv1.1.0\tgit tags"


def test_cursor_hook_wraps_outdated_rows_into_additional_context(tmp_path: Path) -> None:
    adapter = tmp_path / "cursor-hook.py"
    adapter.write_text(CURSOR_HOOK.read_text(encoding="utf-8"), encoding="utf-8")
    _make_executable(
        tmp_path / "check-outdated.sh",
        """#!/usr/bin/env bash
cat <<'JSON'
{"status":"outdated","code":null,"reason":null,"outdated":[
  {"name":"demo-skill","current":"v1.0.0","latest":"v1.1.0","source":"git tags"}
]}
JSON
""",
    )

    res = subprocess.run(
        ["python3", str(adapter)],
        input=json.dumps({"workspace_roots": [str(tmp_path)]}),
        text=True,
        capture_output=True,
    )
    assert res.returncode == 0, res.stderr
    payload = json.loads(res.stdout)
    message = payload["additional_context"]
    assert "Start your first reply" in message
    assert "demo-skill: v1.0.0 → v1.1.0" in message


def test_codex_hook_wraps_outdated_rows_into_hook_specific_output(tmp_path: Path) -> None:
    adapter = tmp_path / "codex-hook.py"
    adapter.write_text(CODEX_HOOK.read_text(encoding="utf-8"), encoding="utf-8")
    _make_executable(
        tmp_path / "check-outdated.sh",
        """#!/usr/bin/env bash
cat <<'JSON'
{"status":"outdated","code":null,"reason":null,"outdated":[
  {"name":"demo-skill","current":"v1.0.0","latest":"v1.1.0","source":"git tags"}
]}
JSON
""",
    )

    res = subprocess.run(
        ["python3", str(adapter)],
        input=json.dumps({"cwd": str(tmp_path)}),
        text=True,
        capture_output=True,
    )
    assert res.returncode == 0, res.stderr
    payload = json.loads(res.stdout)
    assert payload["hookSpecificOutput"]["hookEventName"] == "SessionStart"
    message = payload["hookSpecificOutput"]["additionalContext"]
    assert "Start your first reply" in message
    assert "demo-skill: v1.0.0 → v1.1.0" in message
