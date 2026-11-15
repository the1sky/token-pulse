#!/usr/bin/env bash
# Token Pulse Per-Host Standalone Installer
# Installs independent, self-contained skill copies into Antigravity, Claude Code, and OpenAI Codex.
# Each host skill strictly computes ONLY its own local token usage & efficiency metrics.

set -euo pipefail

SRC_DIR="$(cd "$(dirname "$0")" && pwd)"
chmod +x "$SRC_DIR/scripts/token_pulse.py"

write_param_section() {
  cat <<'EOF'
> **Read-Only Runtime Rule**: Never modify `scripts/token_pulse.py` or `data/pricing.json` during usage queries. Translate the user's natural-language intent exclusively into CLI flags.

## Intent-Driven CLI Parameters

Infer exact flags and values from the user's prompt (resolve relative dates against current local date):

- **Time Window**:
  - Unspecified / default: `--days 30` (rolling 30 calendar days)
  - Today ("今天 / today"): `--days 1`
  - Past `N` calendar days ("近 7 天 / past 14 days"): `--days <N>`
  - Exact calendar span ("近一个月 / 本月 / 10月 / 昨天 / YYYY-MM-DD..YYYY-MM-DD"): `--since <YYYY-MM-DD> --until <YYYY-MM-DD>`
  - Recent `N` active days ("最近 15 个活跃日"): `--active-days <N>`
  - Full all-time history ("全部历史 / all time"): `--days 0`
- **Initial Tab (`--mode`)**: `ctx` (context bloat, default) | `audit` (cache & leaks) | `eff` (efficiency score) | `cost` (daily spend) | `unit` (per-step cost) | `table` (daily ledger)
- **Language (`--lang`)**: `zh` (Chinese prompt) | `en` (English prompt) | `auto`
EOF
}

install_host_skill() {
  local host_key="$1"
  local dst="$2"

  rm -rf "$dst"
  mkdir -p "$dst/scripts" "$dst/data"
  cp -f "$SRC_DIR/scripts/token_pulse.py" "$dst/scripts/token_pulse.py"
  chmod +x "$dst/scripts/token_pulse.py"
  cp -f "$SRC_DIR/data/pricing.json" "$dst/data/pricing.json"

  if [ "$host_key" = "agy" ]; then
    {
      cat <<'EOF'
---
name: token-pulse
description: Use when the user asks to check daily or historical token usage, estimate API-equivalent cost, inspect cache hit rates or context bloat, or track token efficiency scores and optimization recommendations.
---

# Token Pulse (`token-pulse` · Antigravity)

Analyzes **Google Antigravity** local transcripts (`~/.gemini/antigravity*/brain`) with deduplicated step pricing, **context-window data-type attribution (`窗口数据`)**, cache-bust attribution (`计费漏损`), daily efficiency scoring (0–100), and tailored optimization prescriptions.

EOF
      write_param_section
      cat <<'EOF'

## Execution & Delivery

1. Run `token_pulse.py` passing CLI flags derived from user intent (`< 0.1s` incremental cache at `~/.cache/token-pulse/cache_agy.json`):
   ```bash
   python3 ~/.gemini/config/skills/token-pulse/scripts/token_pulse.py <intent-flags> --html ~/.cache/token-pulse/agy_monitor.html
   ```
   *(Pass `--json` instead of `--html` if the user only asks for raw numbers.)*
2. Read `~/.cache/token-pulse/agy_monitor.html` and write it into `<Artifact Directory Path>/token_pulse_monitor.html` via native `write_file` with `ArtifactMetadata: {UserFacing: true, RequestFeedback: false}`.
3. Embed with `<agent-embed src="file:///<Artifact Directory Path>/token_pulse_monitor.html"></agent-embed>` (no `height` attribute) and keep chat prose strictly `≤ 250` characters (core conclusion + anomalies + clickable `file://` link; escape `$` as `\$`).
EOF
    } > "$dst/SKILL.md"
  elif [ "$host_key" = "claude" ]; then
    {
      cat <<'EOF'
---
name: token-pulse
description: Use when the user asks to check daily or historical token usage, estimate API-equivalent cost, inspect cache hit rates or context bloat, or track token efficiency scores and optimization recommendations.
---

# Token Pulse (`token-pulse` · Claude Code)

Analyzes **Claude Code** local session & subagent logs (`~/.claude/projects/**/*.jsonl`) with streaming-chunk deduplication, `5m`/`1h` cache-write pricing, **context-window data-type attribution (`窗口数据`)**, daily efficiency scoring (0–100), and tailored optimization prescriptions.

EOF
      write_param_section
      cat <<'EOF'

## Execution & Delivery

1. Generate and open the standalone interactive dashboard passing CLI flags derived from user intent (`< 0.15s` incremental cache at `~/.cache/token-pulse/cache_claude.json`):
   ```bash
   python3 ~/.claude/skills/token-pulse/scripts/token_pulse.py <intent-flags> --html ~/.cache/token-pulse/claude_monitor.html --open
   ```
   *(Omit `--open` in headless/SSH sessions; pass `--json` for raw JSON.)*
2. Summarize the CLI output (`window`, `Efficiency Score`, `Uncached+Write Cost Share`, `TTL/Switch Busts`, `≥160K Deep Ratio`, and top prescription) concisely alongside the `.html` path.
EOF
    } > "$dst/SKILL.md"
  elif [ "$host_key" = "codex" ]; then
    {
      cat <<'EOF'
---
name: token-pulse
description: Use when the user asks to check daily or historical token usage, estimate API-equivalent cost, inspect cache hit rates or context bloat, or track token efficiency scores and optimization recommendations.
---

# Token Pulse (`token-pulse` · OpenAI Codex)

Analyzes **OpenAI Codex** local sessions & `.jsonl.zst` archives (`~/.codex/{sessions,archived_sessions}`) with rollout deduplication, `>272K` long-context pricing, **context-window data-type attribution (`窗口数据`)**, daily efficiency scoring (0–100), and tailored optimization prescriptions.

EOF
      write_param_section
      cat <<'EOF'

## Execution & Delivery

1. Generate and open the standalone interactive dashboard passing CLI flags derived from user intent (`< 0.1s` incremental cache at `~/.cache/token-pulse/cache_codex.json`):
   ```bash
   python3 ~/.codex/skills/token-pulse/scripts/token_pulse.py <intent-flags> --html ~/.cache/token-pulse/codex_monitor.html --open
   ```
   *(Omit `--open` in headless/SSH sessions; pass `--json` for raw JSON.)*
2. Summarize the CLI output (`window`, `Efficiency Score`, `Uncached Cost Share`, `TTL/Switch Busts`, `≥160K Deep Ratio`, and top prescription) concisely alongside the `.html` path.
EOF
    } > "$dst/SKILL.md"
  fi
}

TARGETS=("$@")

should_install() {
  local key="$1"
  local probe_dir="$2"
  if [ "${#TARGETS[@]}" -eq 0 ]; then
    [ -d "$probe_dir" ]
    return
  fi
  for t in "${TARGETS[@]}"; do
    case "$t" in
      all|--all) return 0 ;;
      "$key"|"--$key") return 0 ;;
      antigravity|--antigravity|gemini|--gemini) [ "$key" = "agy" ] && return 0 ;;
    esac
  done
  return 1
}

installed_any=0

if should_install "agy" "$HOME/.gemini"; then
  install_host_skill "agy" "$HOME/.gemini/config/skills/token-pulse"
  echo "  [✔] Antigravity standalone skill -> ~/.gemini/config/skills/token-pulse"
  installed_any=1
fi

if should_install "claude" "$HOME/.claude"; then
  install_host_skill "claude" "$HOME/.claude/skills/token-pulse"
  echo "  [✔] Claude Code standalone skill -> ~/.claude/skills/token-pulse"
  installed_any=1
fi

if should_install "codex" "$HOME/.codex"; then
  install_host_skill "codex" "$HOME/.codex/skills/token-pulse"
  echo "  [✔] OpenAI Codex standalone skill -> ~/.codex/skills/token-pulse"
  installed_any=1
fi

if [ "$installed_any" -eq 0 ]; then
  echo "  [!] No target host directory (~/.gemini, ~/.claude, ~/.codex) detected. Pass explicit target(s): bash install.sh [agy|claude|codex|all]" >&2
  exit 1
fi
