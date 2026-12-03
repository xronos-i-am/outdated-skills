import os
import stat
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_PATH = REPO_ROOT / "skills" / "outdated-skills" / "scripts" / "upgrade.py"


def _make_executable(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _run_upgrade(
    project: Path,
    *args: str,
    bin_dir: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    if bin_dir is not None:
        env["PATH"] = f"{bin_dir}:{env['PATH']}"
    return subprocess.run(
        [str(SCRIPT_PATH), *args],
        cwd=project,
        env=env,
        text=True,
        capture_output=True,
    )


def _project(tmp_path: Path, yml: str) -> Path:
    project = tmp_path / "proj"
    project.mkdir()
    (project / "apm.yml").write_text(yml, encoding="utf-8")
    return project


def _fake_apm(tmp_path: Path, content: str) -> Path:
    bin_dir = tmp_path / "bin"
    _make_executable(bin_dir / "apm", content)
    return bin_dir


def test_upgrade_updates_only_the_selected_ref_and_preserves_formatting(tmp_path: Path) -> None:
    project = _project(
        tmp_path,
        "name: demo\n"
        "version: 0.1.0\n"
        "dependencies:\n"
        "  apm:\n"
        "    # keep the comment\n"
        "    - git: acme/skill-a\n"
        "      ref: 'v1.0.0'  # pinned\n"
        "    - git: acme/skill-b\n"
        "      ref: v2.0.0\n",
    )
    marker = tmp_path / "apm_install_called"
    bin_dir = _fake_apm(
        tmp_path,
        f"#!/usr/bin/env bash\n[ \"${{1:-}}\" = install ] || exit 1\ntouch '{marker}'\n",
    )

    res = _run_upgrade(project, "acme/skill-a=v1.1.0", bin_dir=bin_dir)

    assert res.returncode == 0, res.stderr + res.stdout
    assert "acme/skill-a: v1.0.0 → v1.1.0" in res.stdout
    updated = (project / "apm.yml").read_text(encoding="utf-8")
    assert "ref: 'v1.1.0'  # pinned" in updated
    assert "ref: v2.0.0" in updated
    assert "# keep the comment" in updated
    assert marker.is_file()
    assert not [p for p in project.iterdir() if "backup" in p.name.lower()]


def test_upgrade_all_outdated_uses_apm_outdated_rows(tmp_path: Path) -> None:
    project = _project(
        tmp_path,
        "name: demo\nversion: 0.1.0\ndependencies:\n  apm:\n"
        "    - git: acme/skill-a\n      ref: v1.0.0\n"
        "    - git: acme/skill-b\n      ref: v2.0.0\n",
    )
    bin_dir = _fake_apm(
        tmp_path,
        """#!/usr/bin/env bash
if [ "${1:-}" = outdated ]; then
  cat <<'OUT'
| Package | Current | Latest | Status | Source |
| --- | --- | --- | --- | --- |
| skill-a | v1.0.0 | v1.2.0 | outdated | git tags |
| skill-b | v2.0.0 | v2.1.0 | outdated | git tags |
OUT
  exit 0
fi
[ "${1:-}" = install ] || exit 1
exit 0
""",
    )

    res = _run_upgrade(project, "--all-outdated", bin_dir=bin_dir)

    assert res.returncode == 0, res.stderr + res.stdout
    assert "acme/skill-a: v1.0.0 → v1.2.0" in res.stdout
    assert "acme/skill-b: v2.0.0 → v2.1.0" in res.stdout
    updated = (project / "apm.yml").read_text(encoding="utf-8")
    assert "ref: v1.2.0" in updated
    assert "ref: v2.1.0" in updated


def test_upgrade_returns_apm_error_without_rollback_or_backup(tmp_path: Path) -> None:
    project = _project(
        tmp_path,
        "name: demo\nversion: 0.1.0\ndependencies:\n  apm:\n    - git: acme/skill-a\n      ref: v1.0.0\n",
    )
    marker = tmp_path / "install_called"
    bin_dir = _fake_apm(
        tmp_path,
        f"#!/usr/bin/env bash\ntouch '{marker}'\necho 'fatal: ref not found' >&2\nexit 1\n",
    )

    res = _run_upgrade(project, "acme/skill-a=v9.9.9", bin_dir=bin_dir)

    assert res.returncode != 0
    assert "fatal: ref not found" in res.stderr
    assert "v9.9.9" in (project / "apm.yml").read_text(encoding="utf-8")
    assert "ref: v1.0.0" not in (project / "apm.yml").read_text(encoding="utf-8")
    assert marker.is_file()
    assert not [p for p in project.iterdir() if "backup" in p.name.lower()]


def test_upgrade_reports_a_missing_dependency(tmp_path: Path) -> None:
    project = _project(
        tmp_path,
        "name: demo\nversion: 0.1.0\ndependencies:\n  apm:\n    - git: acme/skill-a\n      ref: v1.0.0\n",
    )
    bin_dir = _fake_apm(tmp_path, "#!/usr/bin/env bash\nexit 0\n")

    res = _run_upgrade(project, "acme/missing=v1.0.0", bin_dir=bin_dir)

    assert res.returncode != 0
    assert "not found in apm.yml" in res.stderr


def test_upgrade_requires_a_pkg_equals_ref_spec(tmp_path: Path) -> None:
    original = "name: demo\nversion: 0.1.0\ndependencies:\n  apm:\n    - git: acme/skill-a\n      ref: v1.0.0\n"
    project = _project(tmp_path, original)
    bin_dir = _fake_apm(tmp_path, "#!/usr/bin/env bash\nexit 0\n")

    res = _run_upgrade(project, "acme/skill-a", bin_dir=bin_dir)

    assert res.returncode != 0
    assert (project / "apm.yml").read_text(encoding="utf-8") == original
