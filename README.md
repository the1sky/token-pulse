# Token Pulse (`token-pulse`)

**English** | [简体中文](README.zh-CN.md)

**Standalone per-host token usage, context-window data-type profiler, cache-leak auditor, and daily efficiency monitor (`0–100`)** for **Google Antigravity**, **Claude Code**, and **OpenAI Codex**.

![Token Pulse Dashboard Preview](assets/preview-en.png)

> *Sanitized synthetic demo snapshot above. Built-in 1-click **`EN / 中文`** toggle and light/dark theme adaptation included.*

- **100% Local & Offline**: Parses only local session transcripts on your machine. Zero network telemetry, zero API keys, zero Python third-party package requirements (`Python 3.9+` standard library; optional `zstandard` or `zstd` CLI for compressed Codex `.jsonl.zst` archives).
- **Strict Per-Host Isolation**: Installs an independent, self-contained skill folder into each coding agent (`~/.gemini/config/skills/token-pulse`, `~/.claude/skills/token-pulse`, `~/.codex/skills/token-pulse`). Each agent strictly analyzes **only its own** local logs using an isolated incremental cache (`< 0.25s` warm runs).
- **Interactive Bilingual Dashboard**: Generates a theme-adaptive HTML dashboard (`<agent-embed>` inline widget in Antigravity or standalone browser tab in Claude Code / Codex) with **Executive Summary**, **Context-Window Data-Type Breakdown**, **Billing Leak Audit**, **Daily Efficiency Score (`0–100`)**, **Full Token Ledger (`Input` / `Cache` / `Output` / `Total`)**, and instant **`EN / 中文`** switching.

---

## Natural-Language Installation Prompts

Copy and paste any of the prompts below directly into **Claude Code**, **OpenAI Codex**, or **Google Antigravity** to let the agent install `token-pulse` automatically.

### 1. Universal Install (All Detected Local Agents)

**English Prompt:**
```text
Install the token-pulse skill from https://github.com/the1sky/token-pulse.git by cloning it to ~/.agents/skills/token-pulse (or pulling the latest changes if it already exists) and running `bash ~/.agents/skills/token-pulse/install.sh`, then verify the installed skill on my current client.
```

**中文安装提示词：**
```text
请帮我从 https://github.com/the1sky/token-pulse.git 安装 token-pulse 技能：将其克隆到 ~/.agents/skills/token-pulse（若已存在则 git pull 更新），执行 `bash ~/.agents/skills/token-pulse/install.sh` 完成各端独立安装，并在当前端运行一次验证。
```

### 2. Single-Client Install (Current Agent Only)

- **Claude Code (`~/.claude/skills/token-pulse`)**:
  ```text
  Clone https://github.com/the1sky/token-pulse.git to ~/.agents/skills/token-pulse and run `bash ~/.agents/skills/token-pulse/install.sh claude` to install the standalone token-pulse skill for Claude Code only.
  ```
- **OpenAI Codex (`~/.codex/skills/token-pulse`)**:
  ```text
  Clone https://github.com/the1sky/token-pulse.git to ~/.agents/skills/token-pulse and run `bash ~/.agents/skills/token-pulse/install.sh codex` to install the standalone token-pulse skill for Codex only.
  ```
- **Google Antigravity (`~/.gemini/config/skills/token-pulse`)**:
  ```text
  Clone https://github.com/the1sky/token-pulse.git to ~/.agents/skills/token-pulse and run `bash ~/.agents/skills/token-pulse/install.sh agy` to install the standalone token-pulse skill for Antigravity only.
  ```

### 3. Natural-Language Usage Prompts (After Installation)

Once installed, trigger the skill naturally in conversation:

- `"Check my daily token usage, context window data-type breakdown, and optimization tips for the last 30 days."`
- `"Audit my prompt cache busting and deep-context (>=160K) token leaks across all historical sessions."`
- `"查看每日 token 用量、上下文窗口加载数据类型占比及优化建议。"`

---

## Manual CLI Quick Start

### Install

```bash
git clone https://github.com/the1sky/token-pulse.git ~/.agents/skills/token-pulse

# Auto-detect and install standalone copies for all present agents (~/.gemini, ~/.claude, ~/.codex)
bash ~/.agents/skills/token-pulse/install.sh

# Or install for specific host(s) only:
bash ~/.agents/skills/token-pulse/install.sh claude
bash ~/.agents/skills/token-pulse/install.sh codex
bash ~/.agents/skills/token-pulse/install.sh agy
```

### Run Directly

When executed from an installed skill folder, `token_pulse.py` automatically detects its host from its path/environment:

```bash
# Rolling 30 calendar days + open interactive HTML dashboard
python3 ~/.claude/skills/token-pulse/scripts/token_pulse.py --days 30 --html ~/.cache/token-pulse/claude_monitor.html --open

# Exact calendar range + initial Daily Cost tab (driven by user intent)
python3 ~/.gemini/config/skills/token-pulse/scripts/token_pulse.py --since 2026-10-16 --until 2026-11-15 --mode cost --lang zh --html ~/.cache/token-pulse/agy_monitor.html

# Full all-time history (--days 0) as structured JSON
python3 ~/.codex/skills/token-pulse/scripts/token_pulse.py --days 0 --json
```

### CLI Options

| Flag | Default | Description |
| :--- | :--- | :--- |
| `--days <N>` | `30` | Rolling `<N>` **calendar** days ending today/`--until` (`1` = today, `0` = all-time history). |
| `--since <YYYY-MM-DD>` | `""` | Inclusive start date (e.g., `--since 2026-10-16` for exact month/custom span). |
| `--until <YYYY-MM-DD>` | `""` | Inclusive end date (defaults to today when `--since` is set). |
| `--active-days <N>` | `0` | Slice the most recent `<N>` **active** days with recorded sessions (`0` = unlimited). |
| `--mode <tab>` | `ctx` | Initial active tab (`ctx` \| `audit` \| `eff` \| `cost` \| `unit` \| `table`). |
| `--host <auto\|agy\|claude\|codex>` | `auto` | Target host (`auto` resolves from installed `<skill-dir>` path or agent env vars). |
| `--lang <auto\|en\|zh>` | `auto` | Initial dashboard UI language (`auto` follows browser locale; toggleable live in UI). |
| `--html <path>` | `""` | Write self-contained interactive HTML dashboard to `<path>`. |
| `--open` | `false` | Open the generated HTML file in the system default browser. |
| `--json` | `false` | Emit structured JSON (`kpi` + `ctx` breakdown) to `stdout`. |

---

## What It Measures & Optimizes

### 1. Context-Window Data-Type Attribution (`窗口数据`)
Uses server-billed marginal context growth (`Δctx = ctx_k - ctx_{k-1}`) plus Turn-1 fixed base isolation—remaining accurate even when local logs truncate large tool outputs:

- **File & Code Reads (`file_read`)**: `read_file` / `Read` / shell `cat/sed/head/tail`, tracking average tokens per read, `>8K` full-file dump spikes, and empirical contrast against `Grep` (`search_grep`).
- **Shell & Build Logs (`shell_log`)**: `run_command` / `Bash` / `exec` test suites, build logs, and stdout dumps (`>8K` spike tracking).
- **System · Rules · Skills · MCP Base (`sys_base`)**: Measures both **Turn-1 initial base load (`K` tokens/session)** from `GEMINI.md` / `CLAUDE.md` / `AGENTS.md` + skill metadata + eager MCP tool schemas AND its **cumulative resident share (`%`)** re-billed across every subsequent step in the session.
- **Code Edits & Patches (`code_diff`)**: `edit_file` / `write_file` / `Edit` / `Write` / `apply_patch` echo overhead.
- **MCP · Subagents · Web (`mcp_agent`)**: MCP tool payloads, subagent handoffs, and web fetches.
- **Chat & Multimodal Media (`chat_media`)**: User prompts, pasted logs, images/PDFs, and assistant replies.
- **Grep & Targeted Search (`search_grep`)**: `grep_search` / `Grep` / `Glob` / `rg` / `find` index lookups.

### 2. Billing Leak Audit (`计费漏损`)
- **Prompt Cache Busting**: Distinguishes **`>5 min` idle TTL expirations** from **in-session model switches / history rewinds** when `prev_ctx > 30K` drops below a `30%` cache-read ratio.
- **Deep-Context Drag (`≥160K`)**: Tracks the fraction of steps and API-equivalent spend operating above `160K` tokens (including `>200K` and `>272K` long-context tier multipliers).
- **Output & Model Tiering**: Tracks output/reasoning token cost share and lightweight/subagent model adoption (`L3` / `Flash` / `Haiku` / `Mini` / `Medium`).

### 3. Daily Efficiency Score (`0–100`) & Token Ledger (`明细表`)
- Composite `0–100` score penalizing cache-bust frequency (`35 pts`), `≥160K` deep-context ratio (`35 pts`), and per-step unit cost anomalies (`30 pts`).
- Daily & cumulative ledger with exact **`Input (Uncached + Cache Write)`**, **`Cache Read`**, **`Output`**, **`Total Tokens`**, cache-bust counts, `≥160K` share, unit cost, and calibrated API-equivalent USD (`$0` cash within subscription quota).

---

## Supported Hosts & Local Data Sources

| Host | Standalone Skill Directory | Local Session Log Source | Incremental Cache |
| :--- | :--- | :--- | :--- |
| **Google Antigravity** (`agy`) | `~/.gemini/config/skills/token-pulse` | `~/.gemini/antigravity*/brain/*/.system_generated/logs/transcript.jsonl` + parent model inheritance via `conversation_summaries.db` | `~/.cache/token-pulse/cache_agy.json` |
| **Claude Code** (`claude`) | `~/.claude/skills/token-pulse` | `~/.claude/projects/**/*.jsonl` (main sessions + subagents, `message.id:requestId` streaming deduplication, `5m`/`1h` ephemeral cache writes) | `~/.cache/token-pulse/cache_claude.json` |
| **OpenAI Codex** (`codex`) | `~/.codex/skills/token-pulse` | `~/.codex/{sessions,archived_sessions}/**/*.jsonl(.zst)` (UUID rollout deduplication, `token_usage_record` + `token_count` fallback) | `~/.cache/token-pulse/cache_codex.json` |

---

## Customizing Model Pricing

API-equivalent list rates (`USD / 1M tokens` for `in`, `cache_read`, `cache_write`, `out`, and optional `long_ctx` threshold) live in [`data/pricing.json`](data/pricing.json). Rules are matched top-down by case-insensitive substring against the step's model name; after editing `data/pricing.json`, re-run `bash install.sh` to sync updated rates to your installed host skill directories.

## Repository Layout

```text
token-pulse/
├── README.md               # English documentation & natural-language prompts
├── README.zh-CN.md         # Simplified Chinese documentation
├── SKILL.md                # Canonical skill instructions
├── install.sh              # Per-host standalone skill installer
├── LICENSE                 # MIT License
├── assets/
│   ├── preview-en.png      # Sanitized English dashboard preview
│   └── preview-zh.png      # Sanitized Chinese dashboard preview
├── data/
│   └── pricing.json        # Calibrated per-1M token pricing rules
└── scripts/
    └── token_pulse.py      # Standalone log parser, attribution engine & HTML generator
```

## License

[MIT](LICENSE)
