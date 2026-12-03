"""Сквозные (e2e) доказательные RED-тесты по spec.feature и tdr.md."""

from __future__ import annotations

import json
import os
import stat
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
CHECK_SCRIPT = REPO_ROOT / ".apm" / "hooks" / "check-outdated.sh"
OUTDATED_DEPS_HOOK = REPO_ROOT / ".apm" / "hooks" / "outdated-deps.sh"
INSTALL_HOOKS = REPO_ROOT / "skills" / "setup-outdated-skills" / "scripts" / "install-hooks.py"
UPGRADE_SCRIPT = REPO_ROOT / "skills" / "outdated-skills" / "scripts" / "upgrade.py"


def _make_executable(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


@dataclass
class InvariantRecorder:
    readonly_snapshots: dict[Path, bytes] = field(default_factory=dict)
    foreign_hooks_expectations: list[tuple[Path, str]] = field(default_factory=list)
    agent_notices: list[str] = field(default_factory=list)
    upgrade_projects: list[Path] = field(default_factory=list)


@pytest.fixture
def invariants() -> InvariantRecorder:
    recorder = InvariantRecorder()
    yield recorder

    # [INV-1] Проверка при старте сессии не изменяет файлы проекта
    for path, before in recorder.readonly_snapshots.items():
        assert path.read_bytes() == before, f"[INV-1] Изменён файл {path}"

    # [INV-2] Установка хуков не удаляет и не повреждает чужие хуки
    for hooks_json, foreign_marker in recorder.foreign_hooks_expectations:
        if hooks_json.is_file():
            content = hooks_json.read_text(encoding="utf-8")
            assert foreign_marker in content, f"[INV-2] Потерян чужой хук в {hooks_json}"

    # [INV-3] Текст уведомления для агента одинаков между харнессами
    if len(recorder.agent_notices) > 1:
        first = recorder.agent_notices[0]
        for other in recorder.agent_notices[1:]:
            assert other == first, "[INV-3] Текст уведомления различается между харнессами"

    # [INV-4] При обновлении не создаются резервные каталоги
    for project in recorder.upgrade_projects:
        backup_dirs = [p for p in project.iterdir() if "backup" in p.name.lower()]
        assert not backup_dirs, f"[INV-4] Обнаружены резервные каталоги: {backup_dirs}"


@pytest.mark.parametrize("_tag", ["[RULE-1.4]"])
def test_rule_1_4_check_script_and_outdated_deps_emit_unified_notice(
    _tag: str, tmp_path: Path, invariants: InvariantRecorder
) -> None:
    # Given Проект в состоянии есть устаревшие зависимости и активный Харнесс claude-code / gemini-cli
    project = tmp_path / "proj"
    project.mkdir()
    apm_yml = project / "apm.yml"
    apm_lock = project / "apm.lock.yaml"
    apm_yml.write_text("name: demo\nversion: 0.1.0\n", encoding="utf-8")
    apm_lock.write_text("lockfile_version: '1'\n", encoding="utf-8")
    invariants.readonly_snapshots[apm_yml] = apm_yml.read_bytes()
    invariants.readonly_snapshots[apm_lock] = apm_lock.read_bytes()

    bin_dir = tmp_path / "bin"
    _make_executable(
        bin_dir / "apm",
        """#!/usr/bin/env bash
cat <<'OUT'
| Package | Current | Latest | Status | Source |
| --- | --- | --- | --- | --- |
| demo-skill | v1.0.0 | v1.1.0 | outdated | git tags |
OUT
""",
    )
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}"}

    # When выполняется проверка при старте сессии через check-outdated.sh и outdated-deps.sh
    raw_check = subprocess.run([str(CHECK_SCRIPT)], cwd=project, env=env, text=True, capture_output=True)
    claude_res = subprocess.run(
        [str(OUTDATED_DEPS_HOOK)],
        cwd=project,
        env={**env, "CLAUDE_PROJECT_DIR": str(project)},
        text=True,
        capture_output=True,
    )
    plain_res = subprocess.run(
        [str(OUTDATED_DEPS_HOOK)],
        cwd=project,
        env={k: v for k, v in env.items() if k != "CLAUDE_PROJECT_DIR"},
        text=True,
        capture_output=True,
    )

    # Then единый текст уведомления формируется самим check-outdated.sh и доставляется в обёртке claude-code и текстом
    assert raw_check.returncode == 0, raw_check.stderr
    assert "Start your first reply" in raw_check.stdout
    assert "demo-skill: v1.0.0 → v1.1.0" in raw_check.stdout
    assert claude_res.returncode == 0, claude_res.stderr
    claude_msg = json.loads(claude_res.stdout)["hookSpecificOutput"]["additionalContext"]
    invariants.agent_notices.extend([raw_check.stdout.strip(), claude_msg.strip()])
    assert "demo-skill" in plain_res.stdout


@pytest.mark.parametrize("_tag", ["[RULE-5.1]"])
def test_rule_5_1_install_hooks_configures_agy_cursor_codex_and_copies_shared_adapter(
    _tag: str, tmp_path: Path, invariants: InvariantRecorder
) -> None:
    # Given Харнессы agy, cursor и codex в области проекта с существующим чужим хуком
    project = tmp_path / "proj"
    (project / ".agents").mkdir(parents=True)
    agy_hooks = project / ".agents" / "hooks.json"
    agy_hooks.write_text(
        json.dumps({"hooks": {"SessionStart": [{"command": "echo foreign-hook"}]}}),
        encoding="utf-8",
    )
    invariants.foreign_hooks_expectations.append((agy_hooks, "echo foreign-hook"))

    # When выполняется установка хуков через install-hooks.py
    res = subprocess.run(
        [
            "python3",
            str(INSTALL_HOOKS),
            "--dir",
            str(project),
            "--project",
            "--target",
            "agy,cursor,codex",
            "--check-script",
            str(CHECK_SCRIPT),
            "--format",
            "json",
        ],
        text=True,
        capture_output=True,
    )

    # Then харнессы настроены, скопирован общий модуль hook_adapter.py и чужой хук сохранён
    assert res.returncode == 0, res.stderr + res.stdout
    runtime_dir = project / ".agents" / "hooks" / "outdated-skills"
    assert (runtime_dir / "hook_adapter.py").is_file()
    assert (runtime_dir / "agy-hook.py").is_file()
    assert (runtime_dir / "cursor-hook.py").is_file()
    assert (runtime_dir / "codex-hook.py").is_file()
    assert (runtime_dir / "check-outdated.sh").is_file()
    assert (project / ".cursor" / "hooks.json").is_file()
    assert (project / ".codex" / "hooks.json").is_file()


@pytest.mark.parametrize("_tag", ["[RULE-5.2]"])
def test_rule_5_2_install_hooks_opencode_uses_unified_check_output_without_tsv(
    _tag: str, tmp_path: Path, invariants: InvariantRecorder
) -> None:
    # Given Харнесс opencode в области пользователя
    home = tmp_path / "home"
    home.mkdir()
    env = {
        **os.environ,
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "XDG_DATA_HOME": str(home / ".local" / "share"),
    }

    # When выполняется установка хука для opencode
    res = subprocess.run(
        [
            "python3",
            str(INSTALL_HOOKS),
            "--global",
            "--target",
            "opencode",
            "--check-script",
            str(CHECK_SCRIPT),
            "--format",
            "json",
        ],
        env=env,
        text=True,
        capture_output=True,
    )

    # Then плагин opencode установлен и использует единый вывод check-outdated.sh без --format tsv
    assert res.returncode == 0, res.stderr + res.stdout
    plugin = home / ".config" / "opencode" / "plugins" / "outdated-skills.ts"
    assert plugin.is_file()
    plugin_text = plugin.read_text(encoding="utf-8")
    assert "--format" not in plugin_text
    assert '"tsv"' not in plugin_text


@pytest.mark.parametrize("_tag", ["[RULE-8.1]"])
def test_rule_8_1_upgrade_updates_selected_ref_and_runs_apm_install(
    _tag: str, tmp_path: Path, invariants: InvariantRecorder
) -> None:
    # Given Проект без skill-kit с устаревшей зависимостью и выбранной конкретной зависимостью
    project = tmp_path / "proj"
    project.mkdir()
    invariants.upgrade_projects.append(project)
    (project / "apm.yml").write_text(
        "name: demo\nversion: 0.1.0\ndependencies:\n  apm:\n"
        "    - git: acme/skill-a\n      ref: v1.0.0\n"
        "    - git: acme/skill-b\n      ref: v2.0.0\n",
        encoding="utf-8",
    )
    marker = tmp_path / "apm_called"
    bin_dir = tmp_path / "bin"
    _make_executable(
        bin_dir / "apm",
        f"#!/usr/bin/env bash\nif [ \"${{1:-}}\" = \"install\" ]; then touch '{marker}'; exit 0; fi\nexit 1\n",
    )
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}"}

    # When выполняется Обновление зависимостей для acme/skill-a=v1.1.0
    res = subprocess.run(
        [str(UPGRADE_SCRIPT), "--dir", str(project), "-p", "acme/skill-a=v1.1.0", "--format", "json"],
        env=env,
        text=True,
        capture_output=True,
    )

    # Then ref выбранной зависимости обновлён, apm install вызван, статус upgraded
    assert res.returncode == 0, res.stderr + res.stdout
    payload: dict[str, Any] = json.loads(res.stdout)
    assert payload.get("status") == "upgraded"
    updated = (project / "apm.yml").read_text(encoding="utf-8")
    assert "ref: v1.1.0" in updated
    assert "ref: v2.0.0" in updated
    assert marker.is_file()


@pytest.mark.parametrize("_tag", ["[RULE-9.1]"])
def test_rule_9_1_upgrade_skill_kit_project_runs_make_setup_without_editing_ref(
    _tag: str, tmp_path: Path, invariants: InvariantRecorder
) -> None:
    # Given Проект с управлением skill-kit в Makefile
    project = tmp_path / "proj"
    project.mkdir()
    invariants.upgrade_projects.append(project)
    original_yml = (
        "name: demo\nversion: 0.1.0\ndependencies:\n  apm:\n"
        "    - git: xronos-i-am/skill-kit\n      ref: v0.1.0\n"
    )
    (project / "apm.yml").write_text(original_yml, encoding="utf-8")
    (project / "Makefile").write_text("KIT := apm_modules/xronos-i-am/skill-kit/kit\nsetup:\n\t@echo ok\n", encoding="utf-8")
    marker = tmp_path / "make_setup_called"
    bin_dir = tmp_path / "bin"
    _make_executable(
        bin_dir / "make",
        f"#!/usr/bin/env bash\nif [ \"${{1:-}}\" = \"setup\" ]; then touch '{marker}'; exit 0; fi\nexit 1\n",
    )
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}"}

    # When выполняется Обновление зависимостей для skill-kit
    res = subprocess.run(
        [str(UPGRADE_SCRIPT), "--dir", str(project), "-p", "xronos-i-am/skill-kit=v0.2.0", "--format", "json"],
        env=env,
        text=True,
        capture_output=True,
    )

    # Then вызван make setup без ручной правки ref в apm.yml
    assert res.returncode == 0, res.stderr + res.stdout
    payload = json.loads(res.stdout)
    assert payload.get("status") == "upgraded"
    assert payload.get("mode") == "skill_kit"
    assert marker.is_file()
    assert (project / "apm.yml").read_text(encoding="utf-8") == original_yml


@pytest.mark.parametrize("_tag", ["[RULE-11.1]"])
def test_rule_11_1_upgrade_returns_error_on_apm_failure_without_rollback(
    _tag: str, tmp_path: Path, invariants: InvariantRecorder
) -> None:
    # Given Проект без skill-kit, где apm install завершается ошибкой
    project = tmp_path / "proj"
    project.mkdir()
    invariants.upgrade_projects.append(project)
    (project / "apm.yml").write_text(
        "name: demo\nversion: 0.1.0\ndependencies:\n  apm:\n    - git: acme/skill-a\n      ref: v1.0.0\n",
        encoding="utf-8",
    )
    bin_dir = tmp_path / "bin"
    _make_executable(bin_dir / "apm", "#!/usr/bin/env bash\necho 'fatal: ref not found' >&2\nexit 1\n")
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}"}

    # When выполняется Обновление зависимостей
    res = subprocess.run(
        [str(UPGRADE_SCRIPT), "--dir", str(project), "-p", "acme/skill-a=v9.9.9", "--format", "json"],
        env=env,
        text=True,
        capture_output=True,
    )

    # Then возвращается ненулевой код и ошибка, автоматический откат apm.yml не выполняется
    assert res.returncode != 0
    assert "v9.9.9" in (project / "apm.yml").read_text(encoding="utf-8")
