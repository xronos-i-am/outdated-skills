import json
import os
import stat
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_PATH = REPO_ROOT / "skills" / "outdated-skills" / "scripts" / "diagnose.sh"


def _make_executable(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _run_diagnose(
    project: Path,
    *extra_args: str,
    bin_dir: Path | None = None,
    clean_path: bool = False,
    extra_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    if clean_path and bin_dir is not None:
        # Keep standard system dirs for bash/python3/git, excluding apm/mise/glab from user local bins
        env["PATH"] = f"{bin_dir}:/usr/bin:/bin"
    elif bin_dir is not None:
        env["PATH"] = f"{bin_dir}:{env['PATH']}"
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [str(SCRIPT_PATH), "--dir", str(project), *extra_args],
        env=env,
        text=True,
        capture_output=True,
    )


def test_diagnose_reports_missing_lockfile_apm_and_mise(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    project.mkdir()
    (project / "apm.yml").write_text(
        "name: demo\nversion: 0.1.0\ndependencies:\n  apm:\n    - git: acme/skill\n      ref: v1.0.0\n",
        encoding="utf-8",
    )
    (project / "mise.toml").write_text('[tools]\napm = "0.35"\n', encoding="utf-8")

    empty_bin = tmp_path / "empty-bin"
    empty_bin.mkdir()
    for tool in ("bash", "python3", "git", "dirname", "env"):
        os.symlink(f"/usr/bin/{tool}", empty_bin / tool)

    res = subprocess.run(
        [str(SCRIPT_PATH), "--dir", str(project), "--format", "json", "--strict"],
        env={**os.environ, "PATH": str(empty_bin)},
        text=True,
        capture_output=True,
    )
    assert res.returncode == 1, res.stderr
    assert res.stdout, res.stderr
    payload = json.loads(res.stdout)

    assert payload["status"] == "issues_found"
    assert payload["checks"]["apm_yml"]["present"] is True
    assert payload["checks"]["lockfile"]["present"] is False
    assert payload["checks"]["apm"]["present"] is False
    assert payload["checks"]["mise"]["config_present"] is True
    assert payload["checks"]["mise"]["present"] is False
    assert any("apm.lock.yaml" in step["title"] or "apm.lock.yaml" in step.get("command", "") for step in payload["remediation_steps"])


def test_diagnose_gitlab_https_missing_auth_and_helper_gives_step_by_step_setup(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    project.mkdir()
    (project / "apm.yml").write_text(
        "name: demo\nversion: 0.1.0\ndependencies:\n  apm:\n    - git: git@gitlab.corp.example:team/private-skill.git\n      ref: v1.0.0\n",
        encoding="utf-8",
    )
    (project / "apm.lock.yaml").write_text(
        "lockfile_version: '1'\ndependencies:\n- repo_url: team/private-skill\n  name: private-skill\n  host: gitlab.corp.example\n  resolved_ref: v1.0.0\n",
        encoding="utf-8",
    )

    bin_dir = tmp_path / "bin"
    _make_executable(
        bin_dir / "apm",
        """#!/usr/bin/env bash
if [ "${1:-}" = "--version" ]; then
  echo "Agent Package Manager (APM) CLI version 0.35.0"
  exit 0
fi
if [ "${1:-}" = "outdated" ]; then
  cat <<'TABLE'
┌───────────────┬─────────┬────────┬─────────┬─────────────────────┐
│ Package       │ Current │ Latest │ Status  │ Source              │
├───────────────┼─────────┼────────┼─────────┼─────────────────────┤
│ private-skill │ v1.0.0  │ -      │ unknown │ gitlab.corp.example │
└───────────────┴─────────┴────────┴─────────┴─────────────────────┘
TABLE
  exit 0
fi
exit 1
""",
    )
    _make_executable(
        bin_dir / "glab",
        """#!/usr/bin/env bash
echo "gitlab.corp.example: not logged in" >&2
exit 1
""",
    )
    _make_executable(
        bin_dir / "mise",
        """#!/usr/bin/env bash
echo "2026.11.2"
""",
    )

    git_global = tmp_path / "gitconfig"
    git_global.write_text("", encoding="utf-8")

    res = _run_diagnose(
        project,
        "--format",
        "json",
        bin_dir=bin_dir,
        clean_path=True,
        extra_env={"GIT_CONFIG_GLOBAL": str(git_global)},
    )
    assert res.returncode == 0, res.stderr
    payload = json.loads(res.stdout)

    assert payload["status"] == "issues_found"
    hosts = {h["host"]: h for h in payload["gitlab_hosts"]}
    assert "gitlab.corp.example" in hosts
    gl = hosts["gitlab.corp.example"]
    assert gl["glab_installed"] is True
    assert gl["glab_auth_ok"] is False
    assert gl["credential_helper_ok"] is False
    commands = [s["command"] for s in gl["steps"] if s.get("command")]
    assert any("glab auth login --hostname gitlab.corp.example" in c for c in commands)
    assert any("credential.https://gitlab.corp.example.helper" in c for c in commands)
    assert any("git ls-remote --tags" in c for c in commands)


def test_diagnose_configure_gitlab_sets_credential_helper_and_passes_when_authed(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    project.mkdir()
    (project / "apm.yml").write_text(
        "name: demo\nversion: 0.1.0\ndependencies:\n  apm:\n    - git: git@gitlab.corp.example:team/private-skill.git\n      ref: v1.0.0\n",
        encoding="utf-8",
    )
    (project / "apm.lock.yaml").write_text(
        "lockfile_version: '1'\ndependencies:\n- repo_url: team/private-skill\n  name: private-skill\n  host: gitlab.corp.example\n  resolved_ref: v1.0.0\n",
        encoding="utf-8",
    )

    bin_dir = tmp_path / "bin"
    _make_executable(
        bin_dir / "apm",
        """#!/usr/bin/env bash
if [ "${1:-}" = "--version" ]; then
  echo "0.35.0"
  exit 0
fi
if [ "${1:-}" = "outdated" ]; then
  echo "All packages up-to-date."
  exit 0
fi
exit 1
""",
    )
    _make_executable(
        bin_dir / "glab",
        """#!/usr/bin/env bash
if [ "${1:-}" = "auth" ] && [ "${2:-}" = "status" ]; then
  echo "Logged in to gitlab.corp.example"
  exit 0
fi
exit 1
""",
    )
    _make_executable(
        bin_dir / "mise",
        "#!/usr/bin/env bash\necho '2026.11.2'\n",
    )

    git_global = tmp_path / "gitconfig"
    git_global.write_text("", encoding="utf-8")

    res = _run_diagnose(
        project,
        "--format",
        "json",
        "--configure-gitlab",
        "--strict",
        bin_dir=bin_dir,
        clean_path=True,
        extra_env={"GIT_CONFIG_GLOBAL": str(git_global)},
    )
    assert res.returncode == 0, res.stderr + res.stdout
    payload = json.loads(res.stdout)
    assert payload["status"] == "ok"
    gl = payload["gitlab_hosts"][0]
    assert gl["glab_auth_ok"] is True
    assert gl["credential_helper_ok"] is True
    assert "!glab auth git-credential" in gl["credential_helpers"]
    assert "!glab auth git-credential" in git_global.read_text(encoding="utf-8")


def test_diagnose_rejects_non_glab_credential_helper_for_gitlab_host(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    project.mkdir()
    (project / "apm.yml").write_text(
        "name: demo\nversion: 0.1.0\ndependencies:\n  apm:\n    - git: git@gitlab.corp.example:team/private-skill.git\n      ref: v1.0.0\n",
        encoding="utf-8",
    )
    (project / "apm.lock.yaml").write_text("lockfile_version: '1'\ndependencies: []\n", encoding="utf-8")

    bin_dir = tmp_path / "bin"
    _make_executable(bin_dir / "apm", "#!/usr/bin/env bash\necho '0.35.0'\n")
    _make_executable(bin_dir / "glab", "#!/usr/bin/env bash\necho 'Logged in'\n")

    git_global = tmp_path / "gitconfig"
    git_global.write_text('[credential "https://gitlab.corp.example"]\n\thelper = cache\n', encoding="utf-8")

    res = _run_diagnose(
        project,
        "--format",
        "json",
        "--skip-outdated",
        bin_dir=bin_dir,
        clean_path=True,
        extra_env={"GIT_CONFIG_GLOBAL": str(git_global)},
    )
    assert res.returncode == 0
    payload = json.loads(res.stdout)
    assert payload["status"] == "issues_found"
    assert payload["gitlab_hosts"][0]["credential_helper_ok"] is False
