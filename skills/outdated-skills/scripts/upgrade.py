#!/usr/bin/env python3
"""Update `apm.yml` refs from `apm outdated` and refresh resolved dependencies."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass
class Entry:
    git: str
    ref: str | None
    ref_line: int | None
    path: str | None
    is_scalar: bool


@dataclass
class OutdatedRow:
    package: str
    current: str
    latest: str
    source: str


def _strip_scalar(value: str) -> str:
    value = value.strip()
    if " #" in value:
        value = value.split(" #", 1)[0].strip()
    if (value.startswith("'") and value.endswith("'")) or (value.startswith('"') and value.endswith('"')):
        return value[1:-1]
    return value


def parse_entries(lines: list[str]) -> list[Entry]:
    """Locate dependency entries inside dependencies.apm and devDependencies.apm."""
    entries: list[Entry] = []
    section: str | None = None
    in_apm_list = False
    cur: dict[str, Any] | None = None

    def flush() -> None:
        nonlocal cur
        if cur is not None and cur.get("git"):
            entries.append(
                Entry(
                    git=cur["git"],
                    ref=cur.get("ref"),
                    ref_line=cur.get("ref_line"),
                    path=cur.get("path"),
                    is_scalar=cur["is_scalar"],
                )
            )
        cur = None

    for idx, raw_line in enumerate(lines):
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(raw_line) - len(raw_line.lstrip(" "))

        if indent == 0 and stripped.endswith(":"):
            flush()
            key = stripped[:-1].strip()
            section = key if key in ("dependencies", "devDependencies") else None
            in_apm_list = False
            continue

        if section and indent <= 2 and stripped == "apm:":
            flush()
            in_apm_list = True
            continue

        if section and indent <= 2 and stripped.endswith(":"):
            flush()
            in_apm_list = False
            continue

        if not in_apm_list:
            continue

        if stripped.startswith("- "):
            flush()
            rest = stripped[2:].strip()
            if ":" in rest and not rest.startswith(("http://", "https://", "git@")):
                key, value = rest.split(":", 1)
                key = key.strip()
                cur = {"is_scalar": False, key: _strip_scalar(value)}
                if key == "ref":
                    cur["ref_line"] = idx
            else:
                raw_spec = _strip_scalar(rest)
                if "#" in raw_spec:
                    git_part, ref_part = raw_spec.split("#", 1)
                    cur = {"is_scalar": True, "git": git_part, "ref": ref_part, "ref_line": idx}
                else:
                    cur = {"is_scalar": True, "git": raw_spec}
        elif cur is not None and ":" in stripped:
            key, value = stripped.split(":", 1)
            key = key.strip()
            cur[key] = _strip_scalar(value)
            if key == "ref":
                cur["ref_line"] = idx

    flush()
    return entries


def _matches(entry: Entry, package: str) -> bool:
    git = entry.git.removesuffix(".git").strip("/")
    if package in (entry.git, git):
        return True
    if not entry.path and package == git.rsplit("/", 1)[-1]:
        return True
    if entry.path and package == entry.path.strip("/").rsplit("/", 1)[-1]:
        return True
    return False


def _is_semver_range(ref: str | None) -> bool:
    """Return True when ref is a semver range (^, ~, comparator, or wildcard) rather than a fixed tag."""
    if not ref:
        return False
    return ref.startswith(("^", "~", ">", "<")) or "*" in ref or bool(re.search(r"(?:^|\.)[xX]$", ref))


def _rewrite_ref_line(raw_line: str, new_ref: str) -> str:
    """Replace the value on a `ref: ...` line, preserving indentation, quotes, and inline comments."""
    match = re.match(r"^(\s*(?:-\s+)?ref:\s*)(.*?)(\s+#.*)?$", raw_line)
    if not match:
        indent = raw_line[: len(raw_line) - len(raw_line.lstrip(" "))]
        return f"{indent}ref: {new_ref}"
    prefix, old_value, comment = match.group(1), match.group(2).strip(), match.group(3) or ""
    if old_value.startswith("'") and old_value.endswith("'"):
        formatted = f"'{new_ref}'"
    elif old_value.startswith('"') and old_value.endswith('"'):
        formatted = f'"{new_ref}"'
    else:
        formatted = new_ref
    return f"{prefix}{formatted}{comment}"


def _rewrite_scalar_ref_line(raw_line: str, new_ref: str) -> str:
    """Replace `#old_ref` in a scalar dependency line, preserving quotes, comments, and trailing spaces."""
    match = re.match(r"^(\s*-\s+)(['\"]?)([^'\"#\s]+#)([^'\"\s]+)(\2)(\s+#.*?)?(\s*)$", raw_line)
    if not match:
        return raw_line
    prefix, quote, git_with_hash, _old_ref, _end_quote, comment, trailing = match.groups()
    return f"{prefix}{quote}{git_with_hash}{new_ref}{quote}{comment or ''}{trailing}"


def _load_outdated(project_dir: Path) -> list[OutdatedRow]:
    if shutil.which("apm") is None:
        raise RuntimeError("apm is not in PATH")
    res = subprocess.run(
        ["apm", "outdated"],
        cwd=project_dir,
        env={**os.environ, "COLUMNS": "250"},
        text=True,
        capture_output=True,
    )
    if res.returncode != 0:
        reason = (res.stderr or res.stdout).strip() or f"exit code {res.returncode}"
        raise RuntimeError(f"apm outdated failed: {reason}")
    rows: list[OutdatedRow] = []
    columns: dict[str, int] | None = None
    required = ("package", "current", "latest", "status", "source")
    for raw_line in res.stdout.splitlines():
        cols = [cell.strip() for cell in raw_line.replace("│", "|").replace("┃", "|").split("|")]
        labels = [cell.lower() for cell in cols]
        if all(name in labels for name in required):
            columns = {label: idx for idx, label in enumerate(labels) if label}
            continue
        if columns is None or any(columns[name] >= len(cols) for name in required):
            continue
        package, current, latest, status, source = (cols[columns[name]] for name in required)
        if status == "outdated" and package and latest:
            rows.append(
                OutdatedRow(
                    package=package,
                    current=current,
                    latest=latest,
                    source=source.lower(),
                )
            )
    return rows


def _find_transitive_parents(project_dir: Path, package: str) -> list[str]:
    res = subprocess.run(
        ["apm", "deps", "why", package, "--json"],
        cwd=project_dir,
        text=True,
        capture_output=True,
    )
    if res.returncode != 0:
        return []
    try:
        data = json.loads(res.stdout)
    except json.JSONDecodeError:
        return []
    if data.get("package", {}).get("is_direct") is not False:
        return []
    parents: list[str] = []
    for path in data.get("paths", []):
        chain = path.get("chain") or []
        if chain and isinstance(chain[0], dict):
            repo_url = chain[0].get("repo_url")
            if repo_url and repo_url not in parents:
                parents.append(repo_url)
    return parents


def _print_skipped(skipped: list[tuple[OutdatedRow, list[str]]]) -> None:
    for row, parents in skipped:
        print(
            f"skipped {row.package} ({row.current} → {row.latest}): "
            f"transitive via {', '.join(parents)}; bump the parent ref and release a new tag"
        )


def _print_manual_skips(skipped: list[tuple[OutdatedRow, str]]) -> None:
    for row, reason in skipped:
        print(f"skipped {row.package} ({row.current} → {row.latest}): {reason}; update it by hand")


def _fail(message: str, code: int = 1) -> int:
    print(f"error: {message}", file=sys.stderr)
    return code


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Update refs in ./apm.yml from `apm outdated`.")
    parser.add_argument(
        "--all-outdated",
        action="store_true",
        help="Deprecated alias; all outdated dependencies are always upgraded.",
    )
    parser.parse_args(argv)

    project_dir = Path.cwd()
    apm_yml = project_dir / "apm.yml"
    if not apm_yml.is_file():
        return _fail("apm.yml not found in current directory")

    try:
        rows = _load_outdated(project_dir)
    except RuntimeError as exc:
        return _fail(str(exc))

    if not rows:
        print("all dependencies are up to date")
        return 0

    text = apm_yml.read_text(encoding="utf-8")
    lines = text.splitlines()
    entries = parse_entries(lines)

    line_edits: dict[int, str] = {}
    tag_updates: list[tuple[str, str | None, str]] = []
    range_updates: list[tuple[str, str, str, str]] = []
    branch_updates: list[tuple[str, str, str]] = []
    skipped_transitive: list[tuple[OutdatedRow, list[str]]] = []
    skipped_manual: list[tuple[OutdatedRow, str]] = []

    for row in rows:
        matching = [entry for entry in entries if _matches(entry, row.package)]
        if not matching:
            parents = _find_transitive_parents(project_dir, row.package)
            if parents:
                skipped_transitive.append((row, parents))
                continue
            return _fail(f"dependency '{row.package}' not found in apm.yml")

        if row.source == "git branch":
            branch_updates.append((matching[0].git, row.current, row.latest))
            continue
        if row.source != "git tags":
            skipped_manual.append((row, f"unsupported source '{row.source}'"))
            continue
        if not re.fullmatch(r"[^\s()]+", row.latest):
            skipped_manual.append((row, f"latest '{row.latest}' is not a plain ref"))
            continue

        for entry in matching:
            if _is_semver_range(entry.ref):
                assert entry.ref is not None
                range_updates.append((entry.git, row.current, row.latest, entry.ref))
                continue
            if entry.ref_line is None:
                return _fail(f"dependency '{entry.git}' has no ref to update; update it by hand")
            if entry.is_scalar:
                line_edits[entry.ref_line] = _rewrite_scalar_ref_line(lines[entry.ref_line], row.latest)
            else:
                line_edits[entry.ref_line] = _rewrite_ref_line(lines[entry.ref_line], row.latest)
            tag_updates.append((entry.git, entry.ref, row.latest))

    if not tag_updates and not range_updates and not branch_updates:
        _print_skipped(skipped_transitive)
        _print_manual_skips(skipped_manual)
        return 0

    if line_edits:
        for idx, new_line in line_edits.items():
            lines[idx] = new_line
        apm_yml.write_text("\n".join(lines) + ("\n" if text.endswith("\n") else ""), encoding="utf-8")

    res = subprocess.run(["apm", "update", "--yes"], cwd=project_dir, text=True, capture_output=True)
    if res.returncode != 0:
        output = "\n".join(part for part in (res.stdout.strip(), res.stderr.strip()) if part)
        return _fail(output or "apm update failed", code=res.returncode)

    for pkg, old_ref, new_ref in tag_updates + branch_updates:
        print(f"{pkg}: {old_ref} → {new_ref}")
    for pkg, current, latest, ref in range_updates:
        print(f"{pkg}: {current} → {latest} (kept range {ref})")
    _print_skipped(skipped_transitive)
    _print_manual_skips(skipped_manual)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
