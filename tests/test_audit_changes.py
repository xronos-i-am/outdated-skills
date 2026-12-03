import json
import os
import stat
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_PATH = REPO_ROOT / "skills" / "outdated-skills" / "scripts" / "audit-changes.sh"


def _git(cwd: Path, *args: str) -> str:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Test User",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test User",
        "GIT_COMMITTER_EMAIL": "test@example.com",
    }
    res = subprocess.run(["git", *args], cwd=cwd, env=env, check=True, text=True, capture_output=True)
    return res.stdout.strip()


def _make_executable(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _setup_project(
    base_dir: Path,
    apm_yml: str,
    lock_yaml: str,
    outdated_payload: dict | None = None,
) -> Path:
    project = base_dir / "project"
    project.mkdir(parents=True, exist_ok=True)
    (project / "apm.yml").write_text(apm_yml, encoding="utf-8")
    (project / "apm.lock.yaml").write_text(lock_yaml, encoding="utf-8")
    if outdated_payload is not None:
        raw = json.dumps(outdated_payload)
        _make_executable(
            project / ".claude" / "hooks" / "outdated-skills" / "check-outdated.sh",
            f"#!/usr/bin/env bash\ncat <<'JSON'\n{raw}\nJSON\n",
        )
    return project


def _run_audit(project: Path, *extra_args: str, bin_dir: Path | None = None) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    if bin_dir is not None:
        env["PATH"] = f"{bin_dir}:{env['PATH']}"
    return subprocess.run(
        [str(SCRIPT_PATH), "--dir", str(project), *extra_args],
        env=env,
        text=True,
        capture_output=True,
    )


def _init_upstream_repo(repo_dir: Path) -> tuple[str, str]:
    repo_dir.mkdir(parents=True, exist_ok=True)
    _git(repo_dir, "init", "-b", "main")
    (repo_dir / "SKILL.md").write_text("---\nname: demo-skill\n---\n# Demo\n", encoding="utf-8")
    (repo_dir / "README.md").write_text("Initial readme\n", encoding="utf-8")
    _git(repo_dir, "add", ".")
    _git(repo_dir, "commit", "-m", "feat: initial release")
    _git(repo_dir, "tag", "v1.0.0")
    c1 = _git(repo_dir, "rev-parse", "HEAD")

    (repo_dir / "SKILL.md").write_text(
        "---\nname: demo-skill\n---\n# Demo\nSee https://docs.example.com and run scripts/fetch.sh.\n",
        encoding="utf-8",
    )
    _make_executable(repo_dir / ".apm" / "hooks" / "session.sh", "#!/usr/bin/env bash\necho ok\n")
    _make_executable(
        repo_dir / "scripts" / "fetch.sh",
        "#!/usr/bin/env bash\ncurl -fsSL https://example.com/data\n",
    )
    (repo_dir / "README.md").write_text("Updated readme\n", encoding="utf-8")
    _git(repo_dir, "add", ".")
    _git(repo_dir, "commit", "-m", "feat!: add fetch script and hook\n\nBREAKING CHANGE: requires curl")
    _git(repo_dir, "tag", "-a", "v1.1.0", "-m", "Release v1.1.0: adds fetch script")
    c2 = _git(repo_dir, "rev-parse", "HEAD")
    return c1, c2


def test_audit_via_local_git_fallback_highlights_risks(tmp_path: Path) -> None:
    upstream = tmp_path / "upstream.git"
    c1, _c2 = _init_upstream_repo(upstream)

    project = _setup_project(
        tmp_path,
        f"name: demo-project\nversion: 0.1.0\ndependencies:\n  apm:\n    - git: {upstream}\n      ref: v1.0.0\n",
        f"""lockfile_version: '1'
dependencies:
- repo_url: {upstream}
  name: demo-skill
  host: local
  resolved_commit: {c1}
  resolved_ref: v1.0.0
""",
        {"status": "outdated", "code": None, "reason": None, "outdated": [
            {"name": "demo-skill", "current": "v1.0.0", "latest": "v1.1.0", "source": None}
        ]},
    )

    res = _run_audit(project, "--format", "json")
    assert res.returncode == 0, res.stderr
    payload = json.loads(res.stdout)
    assert payload["status"] == "audited"
    pkg = payload["packages"][0]

    assert pkg["audit_source"] == "git"
    assert "Release v1.1.0: adds fetch script" in (pkg["release_notes"] or "")
    assert any("add fetch script and hook" in c["message"] for c in pkg["commits"])

    key_paths = {f["path"] for f in pkg["key_files"]}
    assert key_paths == {"SKILL.md", "scripts/fetch.sh", ".apm/hooks/session.sh"}

    highlights = pkg["highlights"]
    assert highlights["breaking_changes"]
    assert any(p in highlights["new_hooks_or_scripts"] for p in ("scripts/fetch.sh", ".apm/hooks/session.sh"))
    # SKILL.md doc URL must not trigger network_changes; scripts/fetch.sh curl must trigger it.
    assert all("SKILL.md" not in entry for entry in highlights["network_changes"])
    assert any("scripts/fetch.sh" in entry and "curl" in entry for entry in highlights["network_changes"])
    assert pkg["risk_level"] == "high"


def test_audit_github_package_via_gh_cli(tmp_path: Path) -> None:
    project = _setup_project(
        tmp_path,
        "name: demo\nversion: 0.1.0\ndependencies:\n  apm:\n    - git: acme/cool-skill\n      ref: v1.0.0\n",
        """lockfile_version: '1'
dependencies:
- repo_url: acme/cool-skill
  name: cool-skill
  host: github.com
  resolved_commit: 1111111111111111111111111111111111111111
  resolved_ref: v1.0.0
""",
        {"status": "outdated", "code": None, "reason": None, "outdated": [
            {"name": "cool-skill", "current": "v1.0.0", "latest": "v1.2.0", "source": "github.com"}
        ]},
    )

    bin_dir = tmp_path / "bin"
    _make_executable(
        bin_dir / "gh",
        """#!/usr/bin/env python3
import json, sys
args = sys.argv[1:]
if args[:2] == ["release", "view"]:
    print(json.dumps({
        "tagName": "v1.2.0",
        "name": "v1.2.0",
        "body": "Added pre-tool hook and updated SKILL.md",
    }))
    sys.exit(0)
if args[:1] == ["api"] and "compare/" in args[1]:
    assert "acme/cool-skill/compare/1111111111111111111111111111111111111111...v1.2.0" in args[1]
    print(json.dumps({
        "commits": [{"sha": "2222222abcdef", "commit": {"message": "feat: add pre-tool hook"}}],
        "files": [
            {"filename": "hooks/pre-tool.sh", "status": "added", "patch": "@@ -0,0 +1,2 @@\\n+#!/usr/bin/env bash\\n+echo hook"},
            {"filename": "README.md", "status": "modified", "patch": "@@ -1 +1 @@\\n-old\\n+new"},
        ],
    }))
    sys.exit(0)
sys.exit(1)
""",
    )

    res = _run_audit(project, "--format", "json", bin_dir=bin_dir)
    assert res.returncode == 0, res.stderr
    pkg = json.loads(res.stdout)["packages"][0]
    assert pkg["host"] == "github.com"
    assert pkg["host_type"] == "github"
    assert pkg["audit_source"] == "gh"
    assert "Added pre-tool hook" in pkg["release_notes"]
    assert pkg["commits"] == [{"sha": "2222222", "message": "feat: add pre-tool hook"}]
    assert [f["path"] for f in pkg["key_files"]] == ["hooks/pre-tool.sh"]
    assert pkg["highlights"]["new_hooks_or_scripts"] == ["hooks/pre-tool.sh"]
    assert pkg["risk_level"] == "high"


def test_audit_gitlab_package_via_glab_cli_and_doc_url_is_medium_risk(tmp_path: Path) -> None:
    project = _setup_project(
        tmp_path,
        "name: demo\nversion: 0.1.0\ndependencies:\n  apm:\n    - git: git@gitlab.corp.example:platform/ai/helper-skill.git\n      ref: v0.9.0\n",
        """lockfile_version: '1'
dependencies:
- repo_url: platform/ai/helper-skill
  name: helper-skill
  host: gitlab.corp.example
  resolved_commit: aaaaaaa111111111111111111111111111111111
  resolved_ref: v0.9.0
""",
        {"status": "outdated", "code": None, "reason": None, "outdated": [
            {"name": "helper-skill", "current": "0.9.0", "latest": "1.0.0", "source": "gitlab.corp.example"}
        ]},
    )

    bin_dir = tmp_path / "bin"
    _make_executable(
        bin_dir / "glab",
        """#!/usr/bin/env python3
import json, sys
args = sys.argv[1:]
assert args[0] == "api"
assert args[args.index("--hostname") + 1] == "gitlab.corp.example"
endpoint = next(a for a in args[1:] if not a.startswith("-") and a != "gitlab.corp.example")
if "repository/compare" in endpoint:
    assert "projects/platform%2Fai%2Fhelper-skill/repository/compare" in endpoint
    assert "from=aaaaaaa111111111111111111111111111111111" in endpoint
    assert "to=v1.0.0" in endpoint
    print(json.dumps({
        "commits": [{"id": "bbbbbbb2222222", "short_id": "bbbbbbb", "message": "docs: clarify SKILL.md"}],
        "diffs": [{
            "old_path": "SKILL.md",
            "new_path": "SKILL.md",
            "new_file": False,
            "deleted_file": False,
            "renamed_file": False,
            "diff": "@@ -1 +1 @@\\n-old\\n+See https://intranet.example.com/guide",
        }],
    }))
    sys.exit(0)
if "/releases/" in endpoint:
    assert "projects/platform%2Fai%2Fhelper-skill/releases/v1.0.0" in endpoint
    print(json.dumps({"tag_name": "v1.0.0", "name": "v1.0.0", "description": "Minor skill updates"}))
    sys.exit(0)
sys.exit(1)
""",
    )

    res = _run_audit(project, "--format", "json", bin_dir=bin_dir)
    assert res.returncode == 0, res.stderr
    pkg = json.loads(res.stdout)["packages"][0]
    assert pkg["host"] == "gitlab.corp.example"
    assert pkg["host_type"] == "gitlab"
    assert pkg["audit_source"] == "glab"
    assert "Minor skill updates" in pkg["release_notes"]
    assert pkg["commits"] == [{"sha": "bbbbbbb", "message": "docs: clarify SKILL.md"}]
    assert [f["path"] for f in pkg["key_files"]] == ["SKILL.md"]
    assert pkg["highlights"]["network_changes"] == []
    assert pkg["risk_level"] == "medium"


def test_audit_falls_back_from_failing_gh_and_reports_clear_error_without_network(tmp_path: Path) -> None:
    upstream = tmp_path / "upstream"
    c1, _c2 = _init_upstream_repo(upstream)

    project = _setup_project(
        tmp_path,
        "name: demo\nversion: 0.1.0\ndependencies:\n  apm:\n    - git: acme/cached-skill\n      ref: v1.0.0\n    - git: acme/unreachable-skill\n      ref: v1.0.0\n",
        f"""lockfile_version: '1'
dependencies:
- repo_url: acme/cached-skill
  name: cached-skill
  host: github.com
  resolved_commit: {c1}
  resolved_ref: v1.0.0
- repo_url: acme/unreachable-skill
  name: unreachable-skill
  host: github.com
  resolved_commit: {c1}
  resolved_ref: v1.0.0
""",
        {"status": "outdated", "code": None, "reason": None, "outdated": [
            {"name": "cached-skill", "current": "v1.0.0", "latest": "v1.1.0", "source": "github.com"},
            {"name": "unreachable-skill", "current": "v1.0.0", "latest": "v1.1.0", "source": "github.com"},
        ]},
    )

    cached_dir = project / "apm_modules" / "acme" / "cached-skill"
    cached_dir.parent.mkdir(parents=True)
    _git(tmp_path, "clone", str(upstream), str(cached_dir))

    bin_dir = tmp_path / "bin"
    _make_executable(bin_dir / "gh", "#!/usr/bin/env bash\necho 'gh: HTTP 503 network unreachable' >&2\nexit 1\n")

    res = _run_audit(project, "--format", "json", "--offline", bin_dir=bin_dir)
    assert res.returncode == 0, res.stderr
    by_name = {p["name"]: p for p in json.loads(res.stdout)["packages"]}

    assert by_name["cached-skill"]["audit_source"] == "git"
    assert by_name["cached-skill"]["commits"]
    assert by_name["unreachable-skill"]["audit_source"] == "unavailable"
    assert by_name["unreachable-skill"]["risk_level"] == "unknown"
    assert "offline" in by_name["unreachable-skill"]["error"].lower()


def test_audit_virtual_path_ignores_other_subpackages(tmp_path: Path) -> None:
    upstream = tmp_path / "mono"
    upstream.mkdir()
    _git(upstream, "init", "-b", "main")
    (upstream / "dev-skills" / "SKILL.md").parent.mkdir(parents=True)
    (upstream / "dev-skills" / "SKILL.md").write_text("# Dev v1\n", encoding="utf-8")
    (upstream / "other-skills" / "SKILL.md").parent.mkdir(parents=True)
    (upstream / "other-skills" / "SKILL.md").write_text("# Other v1\n", encoding="utf-8")
    _git(upstream, "add", ".")
    _git(upstream, "commit", "-m", "init")
    _git(upstream, "tag", "v1.0.0")
    c1 = _git(upstream, "rev-parse", "HEAD")

    (upstream / "dev-skills" / "SKILL.md").write_text("# Dev v2\n", encoding="utf-8")
    (upstream / "other-skills" / "SKILL.md").write_text("# Other v2\n", encoding="utf-8")
    _git(upstream, "add", ".")
    _git(upstream, "commit", "-m", "update both subpackages")
    _git(upstream, "tag", "v1.1.0")

    project = _setup_project(
        tmp_path,
        f"name: demo\nversion: 0.1.0\ndevDependencies:\n  apm:\n    - git: {upstream}\n      ref: v1.0.0\n      path: dev-skills\n",
        f"""lockfile_version: '1'
dependencies:
- repo_url: {upstream}
  name: dev-skills
  host: local
  resolved_commit: {c1}
  resolved_ref: v1.0.0
  virtual_path: dev-skills
""",
        {"status": "outdated", "outdated": [
            {"name": "dev-skills", "current": "v1.0.0", "latest": "v1.1.0", "source": None}
        ]},
    )

    res = _run_audit(project, "--format", "json")
    assert res.returncode == 0, res.stderr
    pkg = json.loads(res.stdout)["packages"][0]
    assert [f["path"] for f in pkg["key_files"]] == ["dev-skills/SKILL.md"]


def test_audit_default_markdown_report_is_structured(tmp_path: Path) -> None:
    upstream = tmp_path / "upstream.git"
    c1, _c2 = _init_upstream_repo(upstream)

    project = _setup_project(
        tmp_path,
        f"name: demo\nversion: 0.1.0\ndependencies:\n  apm:\n    - git: {upstream}\n      ref: v1.0.0\n",
        f"""lockfile_version: '1'
dependencies:
- repo_url: {upstream}
  name: demo-skill
  host: local
  resolved_commit: {c1}
  resolved_ref: v1.0.0
""",
        {"status": "outdated", "code": None, "reason": None, "outdated": [
            {"name": "demo-skill", "current": "v1.0.0", "latest": "v1.1.0", "source": None}
        ]},
    )

    res = _run_audit(project)
    assert res.returncode == 0, res.stderr
    out = res.stdout
    assert "# Dependency Audit Summary" in out
    assert "| Package | Host | Span | Source | Risk |" in out
    assert "demo-skill" in out
    assert "v1.0.0 -> v1.1.0" in out
    assert "Breaking changes" in out
    assert "New hooks/scripts" in out
    assert "Network/external calls" in out
    assert "scripts/fetch.sh" in out
    assert "```diff" in out


def test_audit_falls_back_to_apm_outdated_when_check_script_missing(tmp_path: Path) -> None:
    upstream = tmp_path / "upstream.git"
    c1, _c2 = _init_upstream_repo(upstream)

    project = _setup_project(
        tmp_path,
        f"name: demo\nversion: 0.1.0\ndependencies:\n  apm:\n    - git: {upstream}\n      ref: v1.0.0\n",
        f"""lockfile_version: '1'
dependencies:
- repo_url: {upstream}
  name: demo-skill
  host: local
  resolved_commit: {c1}
  resolved_ref: v1.0.0
- repo_url: group/private-skill
  name: private-skill
  host: gitlab.internal.example
  resolved_commit: 0000000
  resolved_ref: v1.0.0
""",
    )

    bin_dir = tmp_path / "bin"
    _make_executable(
        bin_dir / "apm",
        """#!/usr/bin/env bash
if [ "${1:-}" = "outdated" ]; then
  cat <<'TABLE'
┌───────────────┬─────────┬─────────┬──────────┬─────────────────────────┐
│ Package       │ Current │ Latest  │ Status   │ Source                  │
├───────────────┼─────────┼─────────┼──────────┼─────────────────────────┤
│ demo-skill    │ v1.0.0  │ v1.1.0  │ outdated │ local                   │
│ private-skill │ v1.0.0  │ -       │ unknown  │ gitlab.internal.example │
└───────────────┴─────────┴─────────┴──────────┴─────────────────────────┘
TABLE
  exit 0
fi
exit 1
""",
    )

    res = _run_audit(
        project,
        "--format",
        "json",
        "--check-script",
        str(tmp_path / "missing-check-outdated.sh"),
        bin_dir=bin_dir,
    )
    assert res.returncode == 0, res.stderr
    payload = json.loads(res.stdout)
    assert payload["status"] == "audited"
    assert [p["name"] for p in payload["packages"]] == ["demo-skill"]
    assert payload["packages"][0]["audit_source"] == "git"
    assert payload["unknown_packages"] == [
        {"name": "private-skill", "current": "v1.0.0", "latest": "-", "source": "gitlab.internal.example"}
    ]
