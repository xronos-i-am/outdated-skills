import json
import os
import stat
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_PATH = REPO_ROOT / "skills" / "outdated-skills" / "scripts" / "safe-upgrade.sh"


def _make_executable(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _run_upgrade(
    project: Path,
    *extra_args: str,
    bin_dir: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    if bin_dir is not None:
        env["PATH"] = f"{bin_dir}:{env['PATH']}"
    return subprocess.run(
        [str(SCRIPT_PATH), "--dir", str(project), *extra_args],
        env=env,
        text=True,
        capture_output=True,
    )


def test_safe_upgrade_updates_only_selected_ref_and_shows_lockfile_and_dir_diffs(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    project.mkdir()
    apm_yml_before = (
        "name: demo\n"
        "version: 0.1.0\n"
        "dependencies:\n"
        "  apm:\n"
        "    # Keep formatting and comments\n"
        "    - git: acme/skill-a\n"
        "      ref: 'v1.0.0'\n"
        "    - git: acme/skill-b\n"
        "      ref: v2.0.0\n"
    )
    (project / "apm.yml").write_text(apm_yml_before, encoding="utf-8")
    (project / "apm.lock.yaml").write_text(
        "lockfile_version: '1'\ndependencies:\n- name: skill-a\n  resolved_ref: v1.0.0\n- name: skill-b\n  resolved_ref: v2.0.0\n",
        encoding="utf-8",
    )
    (project / ".claude" / "skills" / "skill-a").mkdir(parents=True)
    (project / ".claude" / "skills" / "skill-a" / "SKILL.md").write_text("# skill-a v1\n", encoding="utf-8")

    bin_dir = tmp_path / "bin"
    _make_executable(
        bin_dir / "apm",
        """#!/usr/bin/env bash
set -e
if [ "${1:-}" = "install" ]; then
  cat > apm.lock.yaml <<'LOCK'
lockfile_version: '1'
dependencies:
- name: skill-a
  resolved_ref: v1.1.0
- name: skill-b
  resolved_ref: v2.0.0
LOCK
  printf '# skill-a v1.1.0\n' > .claude/skills/skill-a/SKILL.md
  mkdir -p .agents/skills/skill-a
  printf '# agents skill-a v1.1.0\n' > .agents/skills/skill-a/SKILL.md
  exit 0
fi
if [ "${1:-}" = "outdated" ]; then
  echo "All packages up-to-date."
  exit 0
fi
exit 1
""",
    )

    res = _run_upgrade(project, "-p", "acme/skill-a=v1.1.0", "--format", "json", bin_dir=bin_dir)
    assert res.returncode == 0, res.stderr + res.stdout
    payload = json.loads(res.stdout)

    assert payload["status"] == "upgraded"
    updated_yml = (project / "apm.yml").read_text(encoding="utf-8")
    assert "# Keep formatting and comments" in updated_yml
    assert "ref: 'v1.1.0'" in updated_yml
    assert "ref: v2.0.0" in updated_yml

    assert "+  resolved_ref: v1.1.0" in payload["diffs"]["lockfile"]
    assert ".claude/skills/skill-a/SKILL.md" in payload["diffs"]["generated"]["modified"]
    assert ".agents/skills/skill-a/SKILL.md" in payload["diffs"]["generated"]["added"]


def test_safe_upgrade_works_without_initial_lockfile_and_rolls_back_cleanly_on_error(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    project.mkdir()
    original_yml = (
        "name: demo\n"
        "version: 0.1.0\n"
        "dependencies:\n"
        "  apm:\n"
        "    - git: acme/skill-a\n"
        "      ref: v1.0.0\n"
    )
    (project / "apm.yml").write_text(original_yml, encoding="utf-8")

    bin_dir = tmp_path / "bin"
    _make_executable(
        bin_dir / "apm",
        """#!/usr/bin/env bash
if [ "${1:-}" = "install" ]; then
  echo "partial lock" > apm.lock.yaml
  mkdir -p apm_modules/acme/skill-a .claude/hooks
  echo "partial module" > apm_modules/acme/skill-a/SKILL.md
  echo "broken" > .claude/hooks/partial.sh
  echo "fatal: tag v9.9.9 not found" >&2
  exit 1
fi
exit 1
""",
    )

    res = _run_upgrade(project, "-p", "skill-a=v9.9.9", "--format", "json", bin_dir=bin_dir)
    assert res.returncode != 0
    payload = json.loads(res.stdout)

    assert payload["status"] == "rolled_back"
    assert payload["rolled_back"] is True
    assert (project / "apm.yml").read_text(encoding="utf-8") == original_yml
    assert not (project / "apm.lock.yaml").exists()
    assert not (project / "apm_modules").exists()
    assert not (project / ".claude").exists()


def test_safe_upgrade_uses_make_setup_for_skill_kit_projects(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    project.mkdir()
    (project / "apm.yml").write_text(
        "name: demo\nversion: 0.1.0\ndevDependencies:\n  apm:\n    - git: xronos-i-am/skill-kit\n      ref: v0.3.20\n    - git: xronos-i-am/skill-kit\n      ref: v0.3.20\n      path: dev-skills\n",
        encoding="utf-8",
    )
    (project / "apm.lock.yaml").write_text("lockfile_version: '1'\ndependencies: []\n", encoding="utf-8")
    (project / "Makefile").write_text(
        "KIT := apm_modules/xronos-i-am/skill-kit/kit\nsetup:\n\tapm install\n\t$(KIT)/bump-kit.sh\n",
        encoding="utf-8",
    )
    _make_executable(
        project / "apm_modules" / "xronos-i-am" / "skill-kit" / "kit" / "bump-kit.sh",
        """#!/usr/bin/env bash
python3 - <<'PY'
from pathlib import Path
p = Path("apm.yml")
p.write_text(p.read_text().replace("v0.3.20", "v0.3.26"))
PY
""",
    )

    bin_dir = tmp_path / "bin"
    _make_executable(
        bin_dir / "apm",
        """#!/usr/bin/env bash
if [ "${1:-}" = "install" ]; then
  echo "lockfile_version: '1'" > apm.lock.yaml
  echo "# updated by make setup" >> apm.lock.yaml
  exit 0
fi
if [ "${1:-}" = "outdated" ]; then
  echo "All packages up-to-date."
  exit 0
fi
exit 0
""",
    )

    res = _run_upgrade(project, "-p", "skill-kit", "--format", "json", bin_dir=bin_dir)
    assert res.returncode == 0, res.stderr + res.stdout
    payload = json.loads(res.stdout)

    assert payload["status"] == "upgraded"
    assert payload["used_make_setup"] is True
    assert "v0.3.26" in (project / "apm.yml").read_text(encoding="utf-8")
    assert "+      ref: v0.3.26" in payload["diffs"]["apm_yml"]


def test_safe_upgrade_keep_backup_and_manual_rollback(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    project.mkdir()
    original_yml = "name: demo\nversion: 0.1.0\ndependencies:\n  apm:\n    - git: acme/skill-a\n      ref: v1.0.0\n"
    (project / "apm.yml").write_text(original_yml, encoding="utf-8")
    backup_dir = tmp_path / "backup"

    bin_dir = tmp_path / "bin"
    _make_executable(
        bin_dir / "apm",
        """#!/usr/bin/env bash
if [ "${1:-}" = "install" ]; then
  echo "lockfile_version: '1'" > apm.lock.yaml
  mkdir -p .claude/skills/skill-a
  echo "v2" > .claude/skills/skill-a/SKILL.md
  exit 0
fi
if [ "${1:-}" = "outdated" ]; then
  exit 0
fi
exit 1
""",
    )

    up_res = _run_upgrade(
        project,
        "-p",
        "skill-a=v2.0.0",
        "--keep-backup",
        "--backup-dir",
        str(backup_dir),
        "--format",
        "json",
        bin_dir=bin_dir,
    )
    assert up_res.returncode == 0, up_res.stderr + up_res.stdout
    assert (project / "apm.lock.yaml").is_file()
    assert "v2.0.0" in (project / "apm.yml").read_text(encoding="utf-8")

    rb_res = _run_upgrade(project, "--rollback", str(backup_dir), "--format", "json", bin_dir=bin_dir)
    assert rb_res.returncode == 0, rb_res.stderr + rb_res.stdout
    rb_payload = json.loads(rb_res.stdout)
    assert rb_payload["status"] == "rolled_back"
    assert (project / "apm.yml").read_text(encoding="utf-8") == original_yml
    assert not (project / "apm.lock.yaml").exists()
    assert not (project / ".claude").exists()


def test_safe_upgrade_monorepo_updates_only_matching_virtual_path_and_renders_dir_diffs(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    project.mkdir()
    (project / "apm.yml").write_text(
        "name: demo\nversion: 0.1.0\ndependencies:\n  apm:\n    - git: acme/mono\n      ref: v1.0.0\n      path: pkg-a\n    - git: acme/mono\n      ref: v1.0.0\n      path: pkg-b\n",
        encoding="utf-8",
    )
    (project / "apm.lock.yaml").write_text(
        "lockfile_version: '1'\ndependencies:\n- repo_url: acme/mono\n  name: pkg-a\n  resolved_ref: v1.0.0\n  virtual_path: pkg-a\n- repo_url: acme/mono\n  name: pkg-b\n  resolved_ref: v1.0.0\n  virtual_path: pkg-b\n",
        encoding="utf-8",
    )
    (project / ".cursor" / "skills" / "pkg-a").mkdir(parents=True)
    (project / ".cursor" / "skills" / "pkg-a" / "SKILL.md").write_text("old\n", encoding="utf-8")

    bin_dir = tmp_path / "bin"
    _make_executable(
        bin_dir / "apm",
        """#!/usr/bin/env bash
if [ "${1:-}" = "install" ]; then
  echo "new" > .cursor/skills/pkg-a/SKILL.md
  exit 0
fi
if [ "${1:-}" = "outdated" ]; then
  exit 0
fi
exit 1
""",
    )

    res = _run_upgrade(project, "-p", "pkg-a=v1.2.0", bin_dir=bin_dir)
    assert res.returncode == 0, res.stderr + res.stdout
    yml_lines = (project / "apm.yml").read_text(encoding="utf-8").splitlines()
    assert yml_lines[5:7] == ["      ref: v1.2.0", "      path: pkg-a"]
    assert yml_lines[8:10] == ["      ref: v1.0.0", "      path: pkg-b"]
    assert "### `.cursor/skills/pkg-a/SKILL.md`" in res.stdout
    assert "+new" in res.stdout
