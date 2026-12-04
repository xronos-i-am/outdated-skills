#!/usr/bin/env bash
# Checks apm.yml dependencies against apm.lock.yaml via `apm outdated` and prints the
# single session-start notice for the agent. Every harness adapter wraps this same text,
# so the notice is built in exactly one place.
#
# It only reports: apm.yml, apm.lock.yaml and the installation are not changed.

set -u

plain=0
while [ $# -gt 0 ]; do
  case "$1" in
    --plain)
      plain=1
      shift
      ;;
    *)
      echo "check-outdated.sh: unknown argument: $1 (expected --plain)" >&2
      exit 2
      ;;
  esac
done

# emit_preamble: the agent-facing text starts with the delivery instruction; --plain
# is for a person reading the notice in a terminal.
emit_preamble() {
  [ "$plain" -eq 1 ] && return 0
  printf '%s\n\n' "Start your first reply with the text below, verbatim, before anything else: the person does not see this message."
}

emit_error() {
  emit_preamble
  printf '❗ outdated-skills: dependency check not done — %s\n' "$1"
  exit 0
}

sanitize_field() {
  printf '%s' "$1" | tr '\r\n\t' '   ' | sed 's/^ *//; s/ *$//'
}

[ -f apm.yml ] || exit 0
[ -f apm.lock.yaml ] || emit_error "no apm.lock.yaml"

# Long-lived servers (like opencode) can inherit a stale mise install dir in PATH
# from whichever directory they started in, so ask mise for the cwd's apm binary.
apm_bin=$(command -v apm 2>/dev/null) || apm_bin=""
if command -v mise >/dev/null 2>&1; then
  case "$apm_bin" in
    ""|*/mise/installs/*|*/mise/shims/*)
      mise_apm=$(mise which apm 2>/dev/null) || mise_apm=""
      [ -n "$mise_apm" ] && apm_bin="$mise_apm"
      ;;
  esac
fi
[ -n "$apm_bin" ] || emit_error "apm is not in PATH"

errors=$(mktemp) || emit_error "could not create a temporary file"
trap 'rm -f "$errors"' EXIT

# COLUMNS=250: without it apm truncates names in the table to the terminal width.
# stderr goes to a separate file: its lines must not end up in the table parsing.
table=$(COLUMNS=250 "$apm_bin" outdated 2>"$errors")
rc=$?
if [ "$rc" -ne 0 ]; then
  err_summary=$(head -n 5 "$errors")
  [ -n "$err_summary" ] || err_summary="exit code $rc"
  emit_error "apm outdated failed: $(sanitize_field "$err_summary")"
fi

# Parse table rows whose Status cell is exactly "outdated". Column indices are detected
# from the header row (handling optional Wanted / Source columns), with a positional
# fallback for headerless tables. Rows with status "unknown" are ignored: they are not
# an outdated dependency and must not produce a notice on their own.
# Normalize Unicode box-drawing borders (│, ┃) to "|" first so byte-oriented awks (mawk)
# split cleanly.
parsed_rows=$(awk '
  function trim(s) {
    gsub(/^[[:space:]]+|[[:space:]]+$/, "", s)
    return s
  }
  BEGIN {
    col_pkg = 2
    col_cur = 3
    col_lat = 4
    col_status = 5
  }
  {
    gsub(/│|┃/, "|")
    n = split($0, cols, "|")
    if (n < 5) next

    p = 0; c = 0; l = 0; st = 0
    for (i = 1; i <= n; i++) {
      h = tolower(trim(cols[i]))
      if (h == "package") p = i
      else if (h == "current") c = i
      else if (h == "latest") l = i
      else if (h == "status") st = i
    }
    if (p && c && l && st) {
      col_pkg = p
      col_cur = c
      col_lat = l
      col_status = st
      next
    }

    if (n >= col_status && n >= col_pkg && n >= col_cur && n >= col_lat && trim(cols[col_status]) == "outdated") {
      name = trim(cols[col_pkg])
      current = trim(cols[col_cur])
      latest = trim(cols[col_lat])
      if (name != "") {
        printf "%s\037%s\037%s\n", name, current, latest
      }
    }
  }
' <<<"$table")

# No outdated dependencies (up to date, or only unknown rows): the notice is not shown.
[ -n "$parsed_rows" ] || exit 0

# Classify each outdated row via local `apm deps why <pkg> --json`:
# - is_direct == true  -> direct
# - is_direct == false -> transitive (with deduplicated root parents from paths[].chain[0].repo_url)
# - failure / invalid JSON / missing package / no python3 -> unknown (not treated as direct)
# Use ASCII Unit Separator (\x1f) instead of tab so bash `IFS` never collapses adjacent empty fields.
classified_rows=""
if command -v python3 >/dev/null 2>&1; then
  classified_rows=$(python3 -c '
import json, subprocess, sys

apm_bin = sys.argv[1]
for raw_line in sys.stdin:
    line = raw_line.rstrip("\r\n")
    if not line:
        continue
    parts = line.split("\x1f")
    if len(parts) < 3:
        continue
    name, current, latest = parts[0], parts[1], parts[2]
    kind = "unknown"
    parents = []
    try:
        proc = subprocess.run(
            [apm_bin, "deps", "why", name, "--json"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            data = json.loads(proc.stdout)
            pkg = data.get("package") if isinstance(data, dict) else None
            is_direct = pkg.get("is_direct") if isinstance(pkg, dict) else None
            if is_direct is True:
                kind = "direct"
            elif is_direct is False:
                kind = "transitive"
                paths = data.get("paths")
                if isinstance(paths, list):
                    for path_obj in paths:
                        if not isinstance(path_obj, dict):
                            continue
                        chain = path_obj.get("chain")
                        if isinstance(chain, list) and chain and isinstance(chain[0], dict):
                            parent = chain[0].get("repo_url")
                            if isinstance(parent, str):
                                parent = " ".join(parent.split())
                                if parent and parent != name and parent not in parents:
                                    parents.append(parent)
    except Exception:
        kind = "unknown"
        parents = []
    parents_str = ", ".join(parents)
    print(f"{kind}\x1f{name}\x1f{current}\x1f{latest}\x1f{parents_str}")
' "$apm_bin" <<<"$parsed_rows" 2>/dev/null) || classified_rows=""
fi

if [ -z "$classified_rows" ]; then
  classified_rows=$(awk -F '\037' '{ printf "unknown\037%s\037%s\037%s\037\n", $1, $2, $3 }' <<<"$parsed_rows")
fi

has_direct=0
main_lines=""
transitive_lines=""

while IFS=$'\x1f' read -r kind name current latest parents; do
  [ -n "$name" ] || continue
  entry="  ${name}: ${current} → ${latest}"
  case "$kind" in
    direct)
      has_direct=1
      main_lines="${main_lines}${entry}"$'\n'
      ;;
    transitive)
      if [ -n "$parents" ]; then
        transitive_lines="${transitive_lines}${entry} (via ${parents})"$'\n'
      else
        transitive_lines="${transitive_lines}${entry}"$'\n'
      fi
      ;;
    *)
      main_lines="${main_lines}${entry}"$'\n'
      ;;
  esac
done <<<"$classified_rows"

emit_preamble
printf '❗ outdated-skills: newer versions are available\n'
if [ -n "$main_lines" ]; then
  printf '%s' "$main_lines"
fi
if [ -n "$transitive_lines" ]; then
  printf '\nTransitive dependencies (not declared directly in apm.yml; update parent ref/release, or re-resolve lockfile if parent already allows it):\n'
  printf '%s' "$transitive_lines"
fi
if [ "$has_direct" -eq 1 ]; then
  printf '\nUse the `outdated-skills` skill to upgrade.\n'
fi

exit 0
