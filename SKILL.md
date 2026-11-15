---
name: token-pulse
description: Use when the user asks to check daily or historical token usage, estimate API-equivalent cost, inspect cache hit rates or context bloat, or track token efficiency scores and optimization recommendations.
---

# Token Pulse (`token-pulse`)

Standalone per-host token usage, **context-window data-type attribution (`窗口数据`)**, cache-leak audit (`计费漏损`), and efficiency monitor. Automatically detects its installed host (**Antigravity**, **Claude Code**, or **OpenAI Codex**) from `<skill-dir>` and strictly analyzes **only that host's** local session logs.

> **Read-Only Runtime Rule**: Never modify `scripts/token_pulse.py` or `data/pricing.json` when answering a usage query. Translate the user's intent (time window, focus tab, language, output format) exclusively into CLI flags.

## Intent-Driven CLI Parameters

Infer exact flags and values from the user's prompt (resolving relative dates against current local date):

| Intent Dimension | User Intent Examples | CLI Flag & Value |
| :--- | :--- | :--- |
| **Time Window** | Unspecified / default | `--days 30` (rolling 30 calendar days) |
| | Today ("今天 / today") | `--days 1` |
| | Past `N` calendar days ("近 7 天 / last 14 days") | `--days <N>` |
| | Exact calendar span ("近一个月 / 本月 / 10月 / 昨天") | `--since <YYYY-MM-DD> --until <YYYY-MM-DD>` |
| | Recent `N` active days ("最近 15 个活跃日") | `--active-days <N>` |
| | All-time history ("全部历史 / all time") | `--days 0` |
| **Initial View** | Context bloat / window payload (default) | `--mode ctx` |
| | Cache misses / billing leaks ("缓存 / 为什么贵") | `--mode audit` |
| | Efficiency trend ("能效趋势 / 评分") | `--mode eff` |
| | Daily spend / consumption ("消耗 / 每日费用") | `--mode cost` |
| | Per-step unit cost ("单步均费") | `--mode unit` |
| | Daily breakdown table ("明细表 / 每日数字") | `--mode table` |
| **Language** | Chinese / English prompt | `--lang zh` / `--lang en` (default `auto`) |
| **Output** | Interactive HTML / Browser / Raw JSON | `--html <path>` / `--open` / `--json` |

## Delivery Protocol

- **Google Antigravity (`~/.gemini/config/skills/token-pulse`)**:
  1. Run `python3 ~/.gemini/config/skills/token-pulse/scripts/token_pulse.py <intent-flags> --html ~/.cache/token-pulse/agy_monitor.html`.
  2. Read the generated HTML and write it to `<Artifact Directory Path>/token_pulse_monitor.html` via native `write_file` (`ArtifactMetadata: {UserFacing: true, RequestFeedback: false}`).
  3. Embed inline with `<agent-embed src="file:///<Artifact Directory Path>/token_pulse_monitor.html"></agent-embed>` and keep chat reply strictly `≤ 250` characters (escape every `$` as `\$`).

- **Claude Code (`~/.claude/skills/token-pulse`) & OpenAI Codex (`~/.codex/skills/token-pulse`)**:
  1. Run `python3 <skill-dir>/scripts/token_pulse.py <intent-flags> --html ~/.cache/token-pulse/<host>_monitor.html --open` (omit `--open` over SSH/headless).
  2. Report the CLI summary (`window`, `Efficiency Score`, `Uncached Cost Share`, `TTL/Switch Busts`, `≥160K Deep Ratio`) and local HTML path concisely.
