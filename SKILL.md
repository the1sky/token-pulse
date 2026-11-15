---
name: token-pulse
description: Use when the user asks to check daily or historical token usage, estimate API-equivalent cost, inspect cache hit rates or context bloat, or track token efficiency scores and optimization recommendations.
---

# Token Pulse (`token-pulse`)

Standalone per-host token usage, **context-window data-type attribution (`窗口数据`)**, cache-leak audit (`计费漏损`), and efficiency monitor. Automatically detects its installed host (**Antigravity**, **Claude Code**, or **OpenAI Codex**) from `<skill-dir>` and strictly analyzes **only that host's** local session logs.

## Quick Reference

| Scenario | Command |
| :--- | :--- |
| Recent 30 active days + interactive HTML | `python3 <skill-dir>/scripts/token_pulse.py --days 30 --html ~/.cache/token-pulse/monitor.html` |
| Full history (`--days 0`) JSON summary | `python3 <skill-dir>/scripts/token_pulse.py --days 0 --json` |
| Open dashboard in default browser (CLI/TUI) | `python3 <skill-dir>/scripts/token_pulse.py --days 30 --html ~/.cache/token-pulse/monitor.html --open` |

> Isolated per-host incremental cache (`~/.cache/token-pulse/cache_<host>.json`, keyed by `mtime_ns:size`) keeps warm runs under `0.15s`.

## Delivery Protocol

- **Google Antigravity (`~/.gemini/config/skills/token-pulse`)**:
  1. Run `python3 ~/.gemini/config/skills/token-pulse/scripts/token_pulse.py --days 30 --html ~/.cache/token-pulse/agy_monitor.html`.
  2. Read the generated HTML and write it to `<Artifact Directory Path>/token_pulse_monitor.html` via native `write_file` (`ArtifactMetadata: {UserFacing: true, RequestFeedback: false}`).
  3. Embed inline with `<agent-embed src="file:///<Artifact Directory Path>/token_pulse_monitor.html"></agent-embed>` and keep chat reply strictly `≤ 250` characters (escape every `$` as `\$`).

- **Claude Code (`~/.claude/skills/token-pulse`) & OpenAI Codex (`~/.codex/skills/token-pulse`)**:
  1. Run `<skill-dir>/scripts/token_pulse.py --days 30 --html ~/.cache/token-pulse/<host>_monitor.html --open` (omit `--open` over SSH/headless).
  2. Report the CLI summary (`Efficiency Score`, `Uncached Cost Share`, `TTL/Switch Busts`, `≥160K Deep Ratio`) and local HTML path concisely.
