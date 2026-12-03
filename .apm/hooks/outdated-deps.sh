#!/usr/bin/env bash
# SessionStart hook: reports the apm.yml dependencies that have a newer version than the one recorded.
# The notice text is built once by check-outdated.sh. It only reports: apm.yml, apm.lock.yaml and
# the installation are not changed, apm install is not run.
# apm outdated goes to the network and takes seconds, and a synchronous SessionStart hook blocks the
# start of the session, so outdated-deps.json runs the hook with "async": true.
#
# Claude Code (CLAUDE_PROJECT_DIR is set) gets the agent text inside the
# hookSpecificOutput.additionalContext JSON envelope. A harness without agent injection, or a
# person running the hook by hand, gets the same notice as plain text without the agent preamble.

check_script="$(dirname "$0")/check-outdated.sh"
[ -f "$check_script" ] || exit 0

if [ -n "${CLAUDE_PROJECT_DIR:-}" ] && command -v jq >/dev/null 2>&1; then
  notice=$("$check_script") || exit 0
  [ -n "$notice" ] || exit 0
  jq -n --arg message "$notice" \
    '{hookSpecificOutput: {hookEventName: "SessionStart", additionalContext: $message}}'
else
  notice=$("$check_script" --plain) || exit 0
  [ -n "$notice" ] || exit 0
  printf '%s\n' "$notice"
fi
