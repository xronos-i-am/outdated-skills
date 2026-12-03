# Changelog and Diff Audit Guide

Always inspect what changed between `current` and `latest` before asking the user to upgrade a dependency in `apm.yml`.

## Quick Automated Audit

Run the bundled audit script from the skill directory (pass `--dir <project>` when auditing another repository):

```bash
skills/outdated-skills/scripts/audit-changes.sh --dir .
# Machine-readable output or offline fallback against local git caches:
skills/outdated-skills/scripts/audit-changes.sh --dir . --format json --offline
```

Use the manual commands below when deeper inspection or custom ref comparisons are needed.

## 1. Identify Source Host and Ref Span

Read `apm.yml` (configured `git:` / `ref:`) and `apm.lock.yaml` (resolved commit SHA / version / `source` host) for each outdated package.

- **GitHub** (`github.com` or `owner/repo` shorthand in `apm.yml`): prefer `gh` CLI.
- **GitLab** (custom GitLab host or `gitlab.com` in `source` / `apm.yml`): prefer `glab` CLI or `git` over HTTPS/SSH.
- **Local fallback**: if the repository cache exists under `apm_modules/<owner>/<repo>` with `.git`, inspect local `git` history when remote CLIs are unavailable.

## 2. Inspect Release Notes and Commits

### GitHub (`gh`)

```bash
# Release notes for target tag (if tagged)
gh release view "<latest>" --repo "<owner>/<repo>" --json tagName,name,body,publishedAt

# Commit list between current and latest
gh api "repos/<owner>/<repo>/compare/<current>...<latest>" \
  --jq '{ahead_by, total_commits, commits: [.commits[] | {sha: .sha[0:7], message: (.commit.message | split("\n")[0])}]}'
```

### GitLab (`glab`)

```bash
# Encode owner/repo as owner%2Frepo for API calls
glab api "projects/<url_encoded_path>/repository/compare?from=<current>&to=<latest>"
glab release view "<latest>" --repo "<host>/<group>/<repo>"
```

### Git Fallback (Temporary Bare/Blobless Clone)

When `gh` or `glab` is unavailable, inspect tags and commits read-only in a temporary directory (clean it up after reading):

```bash
tmp=$(mktemp -d)
git clone --filter=blob:none --no-checkout "<repo-url>" "$tmp/repo"
git -C "$tmp/repo" log --oneline "<current>..<latest>"
git -C "$tmp/repo" diff --stat "<current>..<latest>"
```

## 3. Inspect High-Impact Diffs

Focus the diff review on executable and instruction-bearing paths rather than noise:

```bash
# GitHub file list & patch (or via temporary git clone)
git -C "$tmp/repo" diff "<current>..<latest>" -- \
  'SKILL.md' '*/SKILL.md' 'hooks/' '.apm/hooks/' 'scripts/' '.apm/skills/*/scripts/' 'apm.yml' 'AGENTS.md' 'CLAUDE.md'
```

If using `gh api` without cloning, check changed filenames from `compare` and fetch raw diffs for matching paths:

```bash
gh api "repos/<owner>/<repo>/compare/<current>...<latest>" \
  --jq '[.files[] | {filename, status, additions, deletions}]'
```

## 4. Security and Compatibility Checklist

Before recommending the upgrade to the user, check the diff for:

- **Breaking behavior**: renamed skill names, changed script flags/output formats, or new required tools in `mise.toml` / `compatibility`.
- **Hooks and automation**: new or modified `SessionStart`, `PreToolUse`, or git hooks (`hooks/`, `.apm/hooks/`, `lefthook.yml`).
- **Network and external commands**: new `curl`, `wget`, `nc`, external API endpoints, or credential/env-var reads (`~/.ssh`, tokens, `ENV`).
- **Prompt injection / instruction changes**: unexpected directives in `SKILL.md`, `references/`, or `AGENTS.md` (e.g., skipping confirmation, silent exfiltration, overriding user rules).

Summarize findings concisely per package: `current -> latest`, key changes, risk level (`low` / `medium` / `high`), and any warning flags.
