"""Модульные (unit) доказательные RED-тесты по spec.feature и tdr.md."""

from __future__ import annotations

import importlib.util
import io
import json
import stat
import sys
from contextlib import redirect_stdout
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
HOOK_ADAPTER_PATH = REPO_ROOT / "skills" / "setup-outdated-skills" / "scripts" / "hook_adapter.py"


def _load_hook_adapter() -> Any:
    spec = importlib.util.spec_from_file_location("hook_adapter", HOOK_ADAPTER_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _make_executable(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


@dataclass
class InvariantRecorder:
    readonly_snapshots: dict[Path, bytes] = field(default_factory=dict)
    agent_notices: list[str] = field(default_factory=list)


@pytest.fixture
def invariants() -> InvariantRecorder:
    recorder = InvariantRecorder()
    yield recorder

    # [INV-1] Проверка при старте не изменяет файлы проекта
    for path, before in recorder.readonly_snapshots.items():
        assert path.read_bytes() == before, f"[INV-1] Изменён файл {path}"

    # [INV-3] Текст уведомления одинаков между харнессами
    if len(recorder.agent_notices) > 1:
        assert len(set(recorder.agent_notices)) == 1, "[INV-3] Текст уведомления различается"


def _invoke_adapter(
    monkeypatch: pytest.MonkeyPatch,
    *,
    stdin_payload: dict[str, Any],
    workspace_keys: tuple[str, ...],
    wrap_message: Any,
    check_script: Path,
) -> dict[str, Any]:
    adapter = _load_hook_adapter()
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(stdin_payload)))
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = adapter.run(
            workspace_keys=workspace_keys,
            wrap_message=wrap_message,
            check_script=check_script,
        )
    assert rc == 0
    return json.loads(buf.getvalue())


@pytest.mark.parametrize("_tag", ["[RULE-1.1]"])
def test_rule_1_1_hook_adapter_wraps_notice_for_agy(
    _tag: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, invariants: InvariantRecorder
) -> None:
    # Given Проект с устаревшими зависимостями и активный Харнесс agy
    notice = "Start your first reply...\n\n❗ outdated-skills: newer versions are available\n  demo: v1 → v2"
    check = tmp_path / "check-outdated.sh"
    _make_executable(check, f"#!/usr/bin/env bash\nprintf '%s\\n' '{notice}'\n")

    # When выполняется проверка при старте сессии через hook_adapter.run
    out = _invoke_adapter(
        monkeypatch,
        stdin_payload={"workspacePaths": [str(tmp_path)]},
        workspace_keys=("workspacePaths", "cwd"),
        wrap_message=lambda msg: {"injectSteps": [{"systemMessage": {"systemMessage": msg}}]},
        check_script=check,
    )

    # Then уведомление обёрнуто в формат agy
    assert out["injectSteps"][0]["systemMessage"]["systemMessage"] == notice


@pytest.mark.parametrize("_tag", ["[RULE-1.2]"])
def test_rule_1_2_hook_adapter_wraps_notice_for_cursor(
    _tag: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, invariants: InvariantRecorder
) -> None:
    # Given Проект с устаревшими зависимостями и активный Харнесс cursor
    notice = "Start your first reply...\n\n❗ outdated-skills: newer versions are available\n  demo: v1 → v2"
    check = tmp_path / "check-outdated.sh"
    _make_executable(check, f"#!/usr/bin/env bash\nprintf '%s\\n' '{notice}'\n")

    # When выполняется проверка при старте сессии через hook_adapter.run
    out = _invoke_adapter(
        monkeypatch,
        stdin_payload={"workspace_roots": [str(tmp_path)]},
        workspace_keys=("workspace_roots", "cwd"),
        wrap_message=lambda msg: {"additional_context": msg},
        check_script=check,
    )

    # Then уведомление обёрнуто в формат cursor
    assert out["additional_context"] == notice


@pytest.mark.parametrize("_tag", ["[RULE-1.3]"])
def test_rule_1_3_hook_adapter_wraps_notice_for_codex(
    _tag: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, invariants: InvariantRecorder
) -> None:
    # Given Проект с устаревшими зависимостями и активный Харнесс codex
    notice = "Start your first reply...\n\n❗ outdated-skills: newer versions are available\n  demo: v1 → v2"
    check = tmp_path / "check-outdated.sh"
    _make_executable(check, f"#!/usr/bin/env bash\nprintf '%s\\n' '{notice}'\n")

    # When выполняется проверка при старте сессии через hook_adapter.run
    out = _invoke_adapter(
        monkeypatch,
        stdin_payload={"cwd": str(tmp_path)},
        workspace_keys=("cwd",),
        wrap_message=lambda msg: {
            "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": msg}
        },
        check_script=check,
    )

    # Then уведомление обёрнуто в формат codex
    assert out["hookSpecificOutput"]["additionalContext"] == notice


@pytest.mark.parametrize("_tag", ["[RULE-4.1]"])
def test_rule_4_1_hook_adapter_emits_error_notice_when_apm_missing(
    _tag: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Given Проект в состоянии ошибка проверки из-за отсутствия apm
    err_notice = "Start your first reply...\n\n❗ outdated-skills: dependency check not done — apm is not in PATH"
    check = tmp_path / "check-outdated.sh"
    _make_executable(check, f"#!/usr/bin/env bash\nprintf '%s\\n' '{err_notice}'\n")

    # When выполняется проверка при старте сессии
    out = _invoke_adapter(
        monkeypatch,
        stdin_payload={"cwd": str(tmp_path)},
        workspace_keys=("cwd",),
        wrap_message=lambda msg: {"additional_context": msg},
        check_script=check,
    )

    # Then выводится уведомление о невыполненной проверке с причиной
    assert "dependency check not done" in out.get("additional_context", "")


@pytest.mark.parametrize("_tag", ["[RULE-4.2]"])
def test_rule_4_2_hook_adapter_emits_error_notice_when_lockfile_missing(
    _tag: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Given Проект в состоянии ошибка проверки из-за отсутствия apm.lock.yaml
    err_notice = "Start your first reply...\n\n❗ outdated-skills: dependency check not done — no apm.lock.yaml"
    check = tmp_path / "check-outdated.sh"
    _make_executable(check, f"#!/usr/bin/env bash\nprintf '%s\\n' '{err_notice}'\n")

    # When выполняется проверка при старте сессии
    out = _invoke_adapter(
        monkeypatch,
        stdin_payload={"cwd": str(tmp_path)},
        workspace_keys=("cwd",),
        wrap_message=lambda msg: {"additional_context": msg},
        check_script=check,
    )

    # Then выводится уведомление о невыполненной проверке с причиной
    assert "apm.lock.yaml" in out.get("additional_context", "")


@pytest.mark.parametrize("_tag", ["[RULE-4.3]"])
def test_rule_4_3_hook_adapter_emits_error_notice_when_apm_outdated_fails(
    _tag: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Given Проект в состоянии ошибка проверки из-за сбоя apm outdated
    err_notice = "Start your first reply...\n\n❗ outdated-skills: dependency check not done — apm outdated failed"
    check = tmp_path / "check-outdated.sh"
    _make_executable(check, f"#!/usr/bin/env bash\nprintf '%s\\n' '{err_notice}'\n")

    # When выполняется проверка при старте сессии
    out = _invoke_adapter(
        monkeypatch,
        stdin_payload={"cwd": str(tmp_path)},
        workspace_keys=("cwd",),
        wrap_message=lambda msg: {"additional_context": msg},
        check_script=check,
    )

    # Then выводится уведомление о невыполненной проверке с причиной
    assert "apm outdated failed" in out.get("additional_context", "")


@pytest.mark.parametrize("_tag", ["[MUT-GIVEN-1.1]"])
def test_mut_given_1_1_only_unknown_dependency_produces_empty_output(
    _tag: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Given в Проекте есть только неизвестная зависимость (check-outdated.sh возвращает пустой вывод)
    check = tmp_path / "check-outdated.sh"
    _make_executable(check, "#!/usr/bin/env bash\nexit 0\n")

    # When выполняется проверка при старте сессии
    out = _invoke_adapter(
        monkeypatch,
        stdin_payload={"cwd": str(tmp_path)},
        workspace_keys=("cwd",),
        wrap_message=lambda msg: {"additional_context": msg},
        check_script=check,
    )

    # Then уведомление не выводится
    assert out == {}


@pytest.mark.parametrize("_tag", ["[MUT-WHEN-5.1]"])
def test_mut_when_5_1_without_install_hooks_harnesses_remain_unconfigured(
    _tag: str, tmp_path: Path
) -> None:
    # Given Харнессы в состоянии не настроен в области проекта
    project = tmp_path / "proj"
    project.mkdir()

    # When установка хуков не выполняется
    _ = project

    # Then файлы хуков на диске не появляются
    assert not (project / ".agents" / "hooks.json").exists()
    assert not (project / ".cursor" / "hooks.json").exists()
    assert not (project / ".codex" / "hooks.json").exists()
