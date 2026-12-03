#!/usr/bin/env python3
"""Update selected `ref:` pins in ./apm.yml and run `apm install`."""

from __future__ import annotations

import argparse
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
                cur = {"is_scalar": True, "git": _strip_scalar(rest)}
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


def _load_outdated(project_dir: Path) -> list[tuple[str, str]]:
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
    rows: list[tuple[str, str]] = []
    for raw_line in res.stdout.splitlines():
        cols = [cell.strip() for cell in raw_line.replace("│", "|").replace("┃", "|").split("|")]
        if len(cols) >= 5 and cols[4] == "outdated" and cols[1] and cols[3]:
            rows.append((cols[1], cols[3]))
    return rows


def _parse_specs(raw_specs: list[str]) -> list[tuple[str, str]]:
    specs: list[tuple[str, str]] = []
    for raw in raw_specs:
        if "=" not in raw:
            raise RuntimeError(f"invalid spec '{raw}': expected <pkg>=<ref>")
        pkg, ref = raw.split("=", 1)
        pkg, ref = pkg.strip(), ref.strip()
        if not pkg or not ref:
            raise RuntimeError(f"invalid spec '{raw}': expected <pkg>=<ref>")
        specs.append((pkg, ref))
    return specs


def _fail(message: str, code: int = 1) -> int:
    print(f"error: {message}", file=sys.stderr)
    return code


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Update ref pins in ./apm.yml and run apm install.")
    parser.add_argument("packages", nargs="*", help="Packages to update as <pkg>=<ref>")
    parser.add_argument("--all-outdated", action="store_true", help="Upgrade all packages reported by `apm outdated`")
    args = parser.parse_args(argv)

    project_dir = Path.cwd()
    apm_yml = project_dir / "apm.yml"
    if not apm_yml.is_file():
        return _fail("apm.yml not found in current directory")

    try:
        requests = _load_outdated(project_dir) if args.all_outdated else _parse_specs(args.packages)
    except RuntimeError as exc:
        return _fail(str(exc))

    if not requests:
        return _fail("no packages specified (pass <pkg>=<ref> or --all-outdated)")

    text = apm_yml.read_text(encoding="utf-8")
    lines = text.splitlines()
    entries = parse_entries(lines)

    line_edits: dict[int, str] = {}
    changes: list[tuple[str, str | None, str]] = []
    for pkg, target_ref in requests:
        matching = [entry for entry in entries if _matches(entry, pkg)]
        if not matching:
            return _fail(f"dependency '{pkg}' not found in apm.yml")
        for entry in matching:
            if entry.is_scalar or entry.ref_line is None:
                return _fail(f"dependency '{entry.git}' has no ref: field; update it by hand")
            line_edits[entry.ref_line] = _rewrite_ref_line(lines[entry.ref_line], target_ref)
            changes.append((entry.git, entry.ref, target_ref))

    for idx, new_line in line_edits.items():
        lines[idx] = new_line
    apm_yml.write_text("\n".join(lines) + ("\n" if text.endswith("\n") else ""), encoding="utf-8")

    if shutil.which("apm") is None:
        return _fail("apm is not in PATH")

    res = subprocess.run(["apm", "install"], cwd=project_dir, text=True, capture_output=True)
    if res.returncode != 0:
        output = "\n".join(part for part in (res.stdout.strip(), res.stderr.strip()) if part)
        return _fail(output or "apm install failed", code=res.returncode)

    for pkg, old_ref, new_ref in changes:
        print(f"{pkg}: {old_ref} → {new_ref}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
