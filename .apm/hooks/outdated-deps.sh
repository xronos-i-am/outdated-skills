#!/usr/bin/env bash
# SessionStart hook: reports the apm.yml dependencies that have a newer version than the one recorded.
# The notice text is built once by check-outdated.sh. It only reports: apm.yml, apm.lock.yaml and
# the installation are not changed, apm install is not run.
# apm outdated goes to the network and takes seconds, and a synchronous SessionStart hook blocks the
# start of the session, so outdated-deps.json runs the hook with "async": true.
#
# APM deploys this script to whichever targets the project enables (.claude, .agents, .codex,
# .cursor, .gemini, .github). Each harness sends its own documented JSON payload on stdin and
# expects a matching envelope on stdout, so the script detects the harness from stdin JSON (never
# from its own filesystem path) and emits the corresponding envelope.

script_dir="$(cd "$(dirname "$0")" && pwd)"
check_script="$script_dir/check-outdated.sh"
[ -f "$check_script" ] || exit 0

emit_json() {
  local mode="$1"
  local msg="$2"
  if command -v jq >/dev/null 2>&1; then
    case "$mode" in
      agy)
        jq -n --arg message "$msg" '{injectSteps: [{systemMessage: {systemMessage: $message}}]}'
        ;;
      cursor)
        jq -n --arg message "$msg" '{additional_context: $message}'
        ;;
      claude)
        jq -n --arg message "$msg" '{hookSpecificOutput: {hookEventName: "SessionStart", additionalContext: $message}}'
        ;;
    esac
  elif command -v python3 >/dev/null 2>&1; then
    python3 -c '
import json, sys
mode, msg = sys.argv[1], sys.argv[2]
if mode == "agy":
    out = {"injectSteps": [{"systemMessage": {"systemMessage": msg}}]}
elif mode == "cursor":
    out = {"additional_context": msg}
else:
    out = {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": msg}}
print(json.dumps(out, ensure_ascii=False))
' "$mode" "$msg"
  else
    printf '%s\n' "$msg"
  fi
}

# Detect harness and workspace path from the stdin JSON payload sent by the harness.
harness="plain"
ws=""
stdin_payload=""
if [ ! -t 0 ]; then
  stdin_payload=$(cat)
fi

if [ -n "$stdin_payload" ]; then
  parsed=""
  if command -v jq >/dev/null 2>&1; then
    parsed=$(printf '%s' "$stdin_payload" | jq -r '
      if type != "object" then ""
      else
        (
          if has("workspacePaths") or has("hookEventName") then "agy"
          elif has("workspace_roots") or (.hook_event_name == "sessionStart") then "cursor"
          elif .hook_event_name == "SessionStart" then "claude"
          else "plain"
          end
        ) as $h
        | (
          (.workspacePaths[0]? // .workspace_roots[0]? // .cwd // "")
          | if type == "string" then . else "" end
        ) as $w
        | "\($h)\t\($w)"
      end
    ' 2>/dev/null || true)
  elif command -v python3 >/dev/null 2>&1; then
    parsed=$(printf '%s' "$stdin_payload" | python3 -c '
import json, sys
try:
    p = json.load(sys.stdin)
except Exception:
    sys.exit(0)
if not isinstance(p, dict):
    sys.exit(0)
if "workspacePaths" in p or "hookEventName" in p:
    h = "agy"
elif "workspace_roots" in p or p.get("hook_event_name") == "sessionStart":
    h = "cursor"
elif p.get("hook_event_name") == "SessionStart":
    h = "claude"
else:
    h = "plain"
ws = ""
for k in ("workspacePaths", "workspace_roots", "cwd"):
    v = p.get(k)
    if isinstance(v, list) and v and isinstance(v[0], str) and v[0]:
        ws = v[0]; break
    if isinstance(v, str) and v:
        ws = v; break
print(f"{h}\t{ws}")
' 2>/dev/null || true)
  fi
  if [ -n "$parsed" ]; then
    harness="${parsed%%$'\t'*}"
    ws="${parsed#*$'\t'}"
  fi
fi

if [ "$harness" = "plain" ] && [ -n "${CLAUDE_PROJECT_DIR:-}" ]; then
  harness="claude"
fi

# For agy, the hook process starts in the directory containing hooks.json.
# Yield to the native outdated-skills entry if both exist in ./hooks.json.
if [ "$harness" = "agy" ] && [ -f "./hooks.json" ]; then
  has_native=""
  if command -v jq >/dev/null 2>&1; then
    has_native=$(jq -r 'if (."outdated-skills" | type == "object") and (."outdated-skills".enabled // true) then "1" else "" end' "./hooks.json" 2>/dev/null || true)
  elif command -v python3 >/dev/null 2>&1; then
    has_native=$(python3 -c '
import json, sys
try:
    d = json.load(open(sys.argv[1], encoding="utf-8"))
    entry = d.get("outdated-skills")
    if isinstance(entry, dict) and entry.get("enabled", True) is not False:
        print("1")
except Exception:
    pass
' "./hooks.json" 2>/dev/null || true)
  fi
  if [ "$has_native" = "1" ]; then
    printf '{}\n'
    exit 0
  fi
fi

if [ -n "$ws" ] && [ -d "$ws" ]; then
  cd "$ws" || true
fi

case "$harness" in
  agy|cursor)
    notice=$("$check_script") || { printf '{}\n'; exit 0; }
    if [ -z "$notice" ]; then
      printf '{}\n'
      exit 0
    fi
    emit_json "$harness" "$notice"
    ;;
  claude)
    if command -v jq >/dev/null 2>&1 || command -v python3 >/dev/null 2>&1; then
      notice=$("$check_script") || { printf '{}\n'; exit 0; }
      if [ -z "$notice" ]; then
        printf '{}\n'
        exit 0
      fi
      emit_json "claude" "$notice"
    else
      notice=$("$check_script" --plain) || exit 0
      [ -n "$notice" ] || exit 0
      printf '%s\n' "$notice"
    fi
    ;;
  *)
    notice=$("$check_script" --plain) || exit 0
    [ -n "$notice" ] || exit 0
    printf '%s\n' "$notice"
    ;;
esac
