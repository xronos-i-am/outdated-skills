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

# Parse table rows whose 4th cell (status) is exactly "outdated"; Source column (5th cell)
# is optional. Rows with status "unknown" are ignored: they are not an outdated dependency
# and must not produce a notice on their own.
# Normalize Unicode box-drawing borders (│, ┃) to "|" first so byte-oriented awks (mawk)
# split cleanly.
parsed_tsv=$(awk '
  function trim(s) {
    gsub(/^[[:space:]]+|[[:space:]]+$/, "", s)
    return s
  }
  {
    gsub(/│|┃/, "|")
    n = split($0, cols, "|")
    if (n >= 5 && trim(cols[5]) == "outdated") {
      name = trim(cols[2])
      current = trim(cols[3])
      latest = trim(cols[4])
      source = (n >= 6) ? trim(cols[6]) : ""
      printf "%s\t%s\t%s\t%s\n", name, current, latest, source
    }
  }
' <<<"$table")

# No outdated dependencies (up to date, or only unknown rows): the notice is not shown.
[ -n "$parsed_tsv" ] || exit 0

emit_preamble
printf '❗ outdated-skills: newer versions are available\n'
while IFS=$'\t' read -r name current latest _source; do
  [ -n "$name" ] || continue
  printf '  %s: %s → %s\n' "$name" "$current" "$latest"
done <<<"$parsed_tsv"

printf '\nThe apm outdated rows:\n'
while IFS=$'\t' read -r name current latest source; do
  [ -n "$name" ] || continue
  if [ -n "$source" ]; then
    printf '| %s | %s | %s | outdated | %s |\n' "$name" "$current" "$latest" "$source"
  else
    printf '| %s | %s | %s | outdated |\n' "$name" "$current" "$latest"
  fi
done <<<"$parsed_tsv"

printf '\nUse the `outdated-skills` skill to upgrade.\n'

exit 0
