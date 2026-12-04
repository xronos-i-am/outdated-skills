import json
import shlex
from pathlib import Path

PACKAGE = "xronos-i-am/outdated-skills"


def _shell_quote(value: str | Path) -> str:
    return "'" + str(value).replace("'", "'\\''") + "'"


def seed_fake_apm(
    tmp_path: Path,
    *,
    project_pkg: tuple[str, Path] | None = None,
    global_pkg: tuple[str, Path] | None = None,
    active_targets: list[str] | None = None,
    wrap_install_path: bool = False,
    deps_error: str | None = None,
    view_error: str | None = None,
) -> Path:
    """Write a fake `apm` that answers `deps list --all`, `view`, and `targets --json --all`."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    apm = bin_dir / "apm"
    deps_failure = (
        f"printf '%s\\n' {_shell_quote(deps_error)} >&2\nexit 1\n" if deps_error else ""
    )
    view_failure = (
        f"printf '%s\\n' {_shell_quote(view_error)} >&2\nexit 1\n" if view_error else ""
    )

    def deps_section(title: str, pkg: tuple[str, Path] | None) -> str:
        if pkg is None:
            return (
                f"APM Dependencies ({title})\n"
                f"[i] No APM dependencies installed ({title.lower()})\n"
            )
        return (
            f"APM Dependencies ({title})\n"
            "┃ Package │ Version ┃\n"
            "┃ ------- │ ------- ┃\n"
            f"┃ {pkg[0]} │ 0.0.1 ┃\n"
        )

    deps_all = deps_section("Project", project_pkg) + "\n" + deps_section("Global", global_pkg)
    project_name = _shell_quote(project_pkg[0]) if project_pkg else "''"
    project_path = _shell_quote(project_pkg[1]) if project_pkg else "''"
    global_name = _shell_quote(global_pkg[0]) if global_pkg else "''"
    global_path = _shell_quote(global_pkg[1]) if global_pkg else "''"
    if wrap_install_path:
        install_path_block = r"""first=$(printf '%s' "$path" | cut -c1-60)
rest=$(printf '%s' "$path" | cut -c61-)
printf '┃ Install Path: %s ┃\n' "$first"
printf '┃ %s ┃\n' "$rest"
"""
    else:
        install_path_block = r"""printf '┃ Install Path: %s ┃\n' "$path"
"""

    deploy_dirs = {
        "claude": ".claude/",
        "codex": ".codex/",
        "cursor": ".cursor/",
        "antigravity": ".agents/",
        "gemini": ".gemini/",
        "copilot": ".github/",
        "opencode": ".opencode/",
    }
    targets_payload = json.dumps(
        [
            {
                "target": name,
                "status": "active",
                "source": "apm.yml",
                "deploy_dir": deploy_dirs.get(name, f".{name}/"),
                "needs": None,
                "meta_target": False,
            }
            for name in (active_targets or [])
        ]
    )

    script = f"""#!/bin/sh
if [ "$1" = "targets" ]; then
cat <<'TARGETS'
{targets_payload}
TARGETS
exit 0
fi
if [ "$1" = "deps" ] && [ "$2" = "list" ] && [ "$3" = "--all" ]; then
{deps_failure}cat <<'DEPS'
{deps_all}
DEPS
exit 0
fi
if [ "$1" = "view" ]; then
{view_failure}pkg="$2"
if [ "${{3:-}}" = "-g" ]; then
target={global_name}
path={global_path}
else
target={project_name}
path={project_path}
fi
if [ -z "$target" ] || [ "$pkg" != "$target" ]; then
printf "[x] Package '%s' not found in apm_modules/\\n" "$pkg" >&2
exit 1
fi
{install_path_block}printf '┃ ┃\\n'
printf '┃ Context Files: ┃\\n'
exit 0
fi
echo "fake apm: unsupported command: $*" >&2
exit 2
"""
    apm.write_text(script, encoding="utf-8")
    apm.chmod(0o755)
    return bin_dir
