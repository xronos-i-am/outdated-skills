import json
import os
import stat
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_PATH = REPO_ROOT / "skills" / "outdated-skills" / "scripts" / "upgrade.py"

OUTDATED_HEADER = (
    "| Package | Current | Latest | Status | Source |\n"
    "| --- | --- | --- | --- | --- |\n"
)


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


def _fake_apm(
    tmp_path: Path,
    outdated_rows: str,
    *,
    header: str = OUTDATED_HEADER,
    extra: str = "",
    update_exit: int = 0,
    update_stderr: str = "",
) -> tuple[Path, Path]:
    """Create a fake `apm` that logs calls and serves `outdated`, `update`, and extra handlers."""
    log = tmp_path / "apm_calls"
    bin_dir = tmp_path / "bin"
    _make_executable(
        bin_dir / "apm",
        f"""#!/usr/bin/env bash
printf '%s\\n' "$*" >> '{log}'
if [ "${{1:-}}" = outdated ]; then
  cat <<'OUT'
{header}{outdated_rows}
OUT
  exit 0
fi
if [ "${{1:-}}" = update ]; then
  if [ -n "{update_stderr}" ]; then
    echo "{update_stderr}" >&2
  fi
  exit {update_exit}
fi
{extra}
exit 1
""",
    )
    return bin_dir, log


def _transitive_extra(package: str, parent: str, version: str = "v1.3.1") -> str:
    payload = json.dumps(
        {
            "package": {
                "is_direct": False,
                "repo_url": package,
                "source": "git",
                "version": version,
            },
            "paths": [
                {
                    "chain": [
                        {"constraint": None, "is_direct": True, "repo_url": parent},
                        {"constraint": None, "is_direct": False, "repo_url": package},
                    ]
                }
            ],
        }
    )
    return f"""if [ "${{1:-}}" = deps ] && [ "${{3:-}}" = {package} ]; then
  cat <<'JSON'
{payload}
JSON
  exit 0
fi"""


def _calls(log: Path) -> list[str]:
    return log.read_text(encoding="utf-8").splitlines() if log.is_file() else []


def test_upgrade_updates_mapping_tag_and_preserves_formatting(tmp_path: Path) -> None:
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
    bin_dir, log = _fake_apm(
        tmp_path,
        "| acme/skill-a | v1.0.0 | v1.1.0 | outdated | git tags |",
    )

    res = _run_upgrade(project, bin_dir=bin_dir)

    assert res.returncode == 0, res.stderr + res.stdout
    assert "acme/skill-a: v1.0.0 → v1.1.0" in res.stdout
    updated = (project / "apm.yml").read_text(encoding="utf-8")
    assert "ref: 'v1.1.0'  # pinned" in updated
    assert "ref: v2.0.0" in updated
    assert "# keep the comment" in updated
    assert "update --yes" in _calls(log)
    assert not [p for p in project.iterdir() if "backup" in p.name.lower()]


def test_upgrade_updates_scalar_tag_and_preserves_formatting(tmp_path: Path) -> None:
    project = _project(
        tmp_path,
        "name: demo\n"
        "version: 0.1.0\n"
        "dependencies:\n"
        "  apm:\n"
        "    - 'acme/skill#v1.0.0'  # pinned\n"
        "    - acme/other#v2.0.0\n",
    )
    bin_dir, log = _fake_apm(
        tmp_path,
        "| acme/skill | v1.0.0 | v1.1.0 | outdated | git tags |",
    )

    res = _run_upgrade(project, bin_dir=bin_dir)

    assert res.returncode == 0, res.stderr + res.stdout
    updated = (project / "apm.yml").read_text(encoding="utf-8")
    assert "- 'acme/skill#v1.1.0'  # pinned" in updated
    assert "- acme/other#v2.0.0" in updated
    assert "update --yes" in _calls(log)


def test_upgrade_refreshes_scalar_branch_without_editing_apm_yml(tmp_path: Path) -> None:
    original = (
        "name: demo\n"
        "version: 0.1.0\n"
        "dependencies:\n"
        "  apm:\n"
        "    - metabase/metabase-cli/packages/cli#main\n"
    )
    project = _project(tmp_path, original)
    bin_dir, log = _fake_apm(
        tmp_path,
        "| metabase/metabase-cli/packages/cli | main | 3c28015b | outdated | git branch |",
    )

    res = _run_upgrade(project, bin_dir=bin_dir)

    assert res.returncode == 0, res.stderr + res.stdout
    assert "metabase/metabase-cli/packages/cli: main → 3c28015b" in res.stdout
    assert (project / "apm.yml").read_text(encoding="utf-8") == original
    assert "update --yes" in _calls(log)


def test_upgrade_refreshes_unpinned_scalar_branch_without_editing_apm_yml(tmp_path: Path) -> None:
    original = (
        "name: demo\n"
        "version: 0.1.0\n"
        "dependencies:\n"
        "  apm:\n"
        "    - xronos-i-am/outdated-skills\n"
    )
    project = _project(tmp_path, original)
    bin_dir, log = _fake_apm(
        tmp_path,
        "| xronos-i-am/outdated-skills | (default) | 58af1d77 | outdated | git branch |",
    )

    res = _run_upgrade(project, bin_dir=bin_dir)

    assert res.returncode == 0, res.stderr + res.stdout
    assert (project / "apm.yml").read_text(encoding="utf-8") == original
    assert "update --yes" in _calls(log)


def test_upgrade_skips_transitive_dependency_and_updates_direct(tmp_path: Path) -> None:
    project = _project(
        tmp_path,
        "name: demo\n"
        "version: 0.1.0\n"
        "dependencies:\n"
        "  apm:\n"
        "    - git: acme/skill-a\n"
        "      ref: v1.0.0\n",
    )
    bin_dir, log = _fake_apm(
        tmp_path,
        "| acme/skill-a | v1.0.0 | v1.1.0 | outdated | git tags |\n"
        "| mattpocock/skills | v1.3.1 | v1.3.2 | outdated | git tags |",
        extra=_transitive_extra("mattpocock/skills", "gp-corp/agent-kit"),
    )

    res = _run_upgrade(project, bin_dir=bin_dir)

    assert res.returncode == 0, res.stderr + res.stdout
    updated = (project / "apm.yml").read_text(encoding="utf-8")
    assert "ref: v1.1.0" in updated
    assert "skipped mattpocock/skills (v1.3.1 → v1.3.2): transitive via gp-corp/agent-kit" in res.stdout
    assert "update --yes" in _calls(log)


def test_upgrade_only_transitive_does_not_run_apm_update(tmp_path: Path) -> None:
    original = (
        "name: demo\n"
        "version: 0.1.0\n"
        "dependencies:\n"
        "  apm:\n"
        "    - git: acme/skill-a\n"
        "      ref: v1.0.0\n"
    )
    project = _project(tmp_path, original)
    bin_dir, log = _fake_apm(
        tmp_path,
        "| mattpocock/skills | v1.3.1 | v1.3.2 | outdated | git tags |",
        extra=_transitive_extra("mattpocock/skills", "gp-corp/agent-kit"),
    )

    res = _run_upgrade(project, bin_dir=bin_dir)

    assert res.returncode == 0, res.stderr + res.stdout
    assert "skipped mattpocock/skills (v1.3.1 → v1.3.2): transitive via gp-corp/agent-kit" in res.stdout
    assert (project / "apm.yml").read_text(encoding="utf-8") == original
    assert "update --yes" not in _calls(log)


def test_upgrade_fails_when_missing_and_not_transitive(tmp_path: Path) -> None:
    project = _project(
        tmp_path,
        "name: demo\nversion: 0.1.0\ndependencies:\n  apm:\n    - git: acme/skill-a\n      ref: v1.0.0\n",
    )
    bin_dir, log = _fake_apm(
        tmp_path,
        "| acme/missing | v1.0.0 | v1.1.0 | outdated | git tags |",
        extra="""if [ "${1:-}" = deps ]; then
  echo '{"error": "not_installed", "query": "acme/missing"}'
  exit 0
fi""",
    )

    res = _run_upgrade(project, bin_dir=bin_dir)

    assert res.returncode != 0
    assert "not found in apm.yml" in res.stderr
    assert "update --yes" not in _calls(log)


def test_upgrade_returns_apm_error_without_rollback_or_backup(tmp_path: Path) -> None:
    project = _project(
        tmp_path,
        "name: demo\nversion: 0.1.0\ndependencies:\n  apm:\n    - git: acme/skill-a\n      ref: v1.0.0\n",
    )
    bin_dir, log = _fake_apm(
        tmp_path,
        "| acme/skill-a | v1.0.0 | v9.9.9 | outdated | git tags |",
        update_exit=1,
        update_stderr="fatal: ref not found",
    )

    res = _run_upgrade(project, bin_dir=bin_dir)

    assert res.returncode != 0
    assert "fatal: ref not found" in res.stderr
    assert "v9.9.9" in (project / "apm.yml").read_text(encoding="utf-8")
    assert "update --yes" in _calls(log)
    assert not [p for p in project.iterdir() if "backup" in p.name.lower()]


def test_upgrade_accepts_legacy_all_outdated_flag(tmp_path: Path) -> None:
    project = _project(
        tmp_path,
        "name: demo\nversion: 0.1.0\ndependencies:\n  apm:\n    - git: acme/skill-a\n      ref: v1.0.0\n",
    )
    bin_dir, _log = _fake_apm(
        tmp_path,
        "| acme/skill-a | v1.0.0 | v1.2.0 | outdated | git tags |",
    )

    res = _run_upgrade(project, "--all-outdated", bin_dir=bin_dir)

    assert res.returncode == 0, res.stderr + res.stdout
    assert "acme/skill-a: v1.0.0 → v1.2.0" in res.stdout
    assert "ref: v1.2.0" in (project / "apm.yml").read_text(encoding="utf-8")


def test_upgrade_reads_columns_by_header_when_wanted_is_present(tmp_path: Path) -> None:
    project = _project(
        tmp_path,
        "name: demo\nversion: 0.1.0\ndependencies:\n  apm:\n    - git: acme/skill-a\n      ref: v1.0.0\n",
    )
    bin_dir, log = _fake_apm(
        tmp_path,
        "| acme/skill-a | v1.0.0 | v1.0.5 | v1.1.0 | outdated | git tags |",
        header=(
            "| Package | Current | Wanted | Latest | Status | Source |\n"
            "| --- | --- | --- | --- | --- | --- |\n"
        ),
    )

    res = _run_upgrade(project, bin_dir=bin_dir)

    assert res.returncode == 0, res.stderr + res.stdout
    assert "ref: v1.1.0" in (project / "apm.yml").read_text(encoding="utf-8")
    assert "update --yes" in _calls(log)


def test_upgrade_skips_commit_pin_with_tag_and_hash_latest(tmp_path: Path) -> None:
    original = (
        "name: demo\n"
        "version: 0.1.0\n"
        "dependencies:\n"
        "  apm:\n"
        "    - git: xronos-i-am/skill-kit\n"
        "      ref: 4ee1071797db5e8dfd801ee89148c80ad6de5744\n"
    )
    project = _project(tmp_path, original)
    bin_dir, log = _fake_apm(
        tmp_path,
        "| xronos-i-am/skill-kit | 4ee10717 | v0.3.35 (3b4c0c4b) | outdated | git tags |",
    )

    res = _run_upgrade(project, bin_dir=bin_dir)

    assert res.returncode == 0, res.stderr + res.stdout
    assert "latest 'v0.3.35 (3b4c0c4b)' is not a plain ref" in res.stdout
    assert (project / "apm.yml").read_text(encoding="utf-8") == original
    assert "update --yes" not in _calls(log)


def test_upgrade_preserves_trailing_spaces_in_scalar_line(tmp_path: Path) -> None:
    project = _project(
        tmp_path,
        "name: demo\n"
        "version: 0.1.0\n"
        "dependencies:\n"
        "  apm:\n"
        "    - acme/skill#v1.0.0   \n",
    )
    bin_dir, _log = _fake_apm(
        tmp_path,
        "| acme/skill | v1.0.0 | v1.1.0 | outdated | git tags |",
    )

    res = _run_upgrade(project, bin_dir=bin_dir)

    assert res.returncode == 0, res.stderr + res.stdout
    assert "    - acme/skill#v1.1.0   \n" in (project / "apm.yml").read_text(encoding="utf-8")


def test_upgrade_refreshes_scalar_semver_range_without_editing_apm_yml(tmp_path: Path) -> None:
    original = (
        "name: demo\n"
        "version: 0.1.0\n"
        "devDependencies:\n"
        "  apm:\n"
        "    - xronos-i-am/outdated-skills#^2.0.0\n"
    )
    project = _project(tmp_path, original)
    bin_dir, log = _fake_apm(
        tmp_path,
        "| xronos-i-am/outdated-skills | v2.3.0 | v2.4.1 | outdated | git tags |",
    )

    res = _run_upgrade(project, bin_dir=bin_dir)

    assert res.returncode == 0, res.stderr + res.stdout
    assert "xronos-i-am/outdated-skills: v2.3.0 → v2.4.1 (kept range ^2.0.0)" in res.stdout
    assert (project / "apm.yml").read_text(encoding="utf-8") == original
    assert "update --yes" in _calls(log)


def test_upgrade_refreshes_mapping_semver_ranges_without_editing_apm_yml(tmp_path: Path) -> None:
    original = (
        "name: demo\n"
        "version: 0.1.0\n"
        "devDependencies:\n"
        "  apm:\n"
        "    - git: acme/agent-kit\n"
        "      ref: ^1.0.0\n"
        "    - git: acme/helper\n"
        "      ref: '~1.2.0'\n"
    )
    project = _project(tmp_path, original)
    bin_dir, log = _fake_apm(
        tmp_path,
        "| acme/agent-kit | v1.2.4 | v1.2.9 | outdated | git tags |\n"
        "| acme/helper | v1.2.0 | v1.2.3 | outdated | git tags |",
    )

    res = _run_upgrade(project, bin_dir=bin_dir)

    assert res.returncode == 0, res.stderr + res.stdout
    assert "acme/agent-kit: v1.2.4 → v1.2.9 (kept range ^1.0.0)" in res.stdout
    assert "acme/helper: v1.2.0 → v1.2.3 (kept range ~1.2.0)" in res.stdout
    assert (project / "apm.yml").read_text(encoding="utf-8") == original
    assert "update --yes" in _calls(log)
