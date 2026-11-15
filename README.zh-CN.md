# Token Pulse (`token-pulse`)

[English](README.md) | **简体中文**

面向 **Google Antigravity**、**Claude Code** 与 **OpenAI Codex** 的**各端独立 Token 用量统计、上下文窗口数据类型归因、缓存漏损审计与每日能效监测（`0–100`）技能**。

![Token Pulse 监测看板预览](assets/preview-zh.png)

> *上图为脱敏演示数据快照。看板内置一键 **`EN / 中文`** 双语切换，自动适配亮色/暗色主题。*

- **100% 本地离线解析**：仅读取本机会话日志，零网络上报、无需 API Key、无第三方 Python 强依赖（基于 `Python 3.9+` 标准库；Codex `.jsonl.zst` 归档支持可选 `zstandard` 或系统 `zstd`）。
- **各端完全独立隔离**：向本机各客户端分别安装独立完整的技能副本（`~/.gemini/config/skills/token-pulse`、`~/.claude/skills/token-pulse`、`~/.codex/skills/token-pulse`），各端仅统计本端本地日志，拥有独立增量缓存（热启动 `< 0.25s`）。
- **单文件双语交互看板**：输出包含**区间总结横幅**、**上下文窗口数据类型分析与瘦身处方**、**缓存破损与深水漏损审计**、**每日能效分（`0–100`）趋势图**与**四列完整 Token 台账（`输入` / `缓存` / `输出` / `Token总量`）**。

---

## 自然语言安装提示词（直接复制发给 Agent）

将下方提示词直接粘贴至 **Claude Code**、**OpenAI Codex** 或 **Google Antigravity** 对话框，即可让 Agent 自动完成克隆、安装与验证。

### 1. 全端自动检测安装（推荐）

```text
请帮我从 https://github.com/the1sky/token-pulse.git 安装 token-pulse 技能：将其克隆到 ~/.agents/skills/token-pulse（若已存在则 git pull 更新），执行 `bash ~/.agents/skills/token-pulse/install.sh` 为本机已安装的各客户端部署独立技能，并在当前端运行一次验证。
```

**English Prompt:**
```text
Install the token-pulse skill from https://github.com/the1sky/token-pulse.git by cloning it to ~/.agents/skills/token-pulse (or pulling the latest changes if it already exists) and running `bash ~/.agents/skills/token-pulse/install.sh`, then verify the installed skill on my current client.
```

### 2. 仅安装至指定单端

- **仅安装 Claude Code (`~/.claude/skills/token-pulse`)**：
  ```text
  请将 https://github.com/the1sky/token-pulse.git 克隆到 ~/.agents/skills/token-pulse，并执行 `bash ~/.agents/skills/token-pulse/install.sh claude` 仅为 Claude Code 安装独立版 token-pulse 技能。
  ```
- **仅安装 OpenAI Codex (`~/.codex/skills/token-pulse`)**：
  ```text
  请将 https://github.com/the1sky/token-pulse.git 克隆到 ~/.agents/skills/token-pulse，并执行 `bash ~/.agents/skills/token-pulse/install.sh codex` 仅为 Codex 安装独立版 token-pulse 技能。
  ```
- **仅安装 Google Antigravity (`~/.gemini/config/skills/token-pulse`)**：
  ```text
  请将 https://github.com/the1sky/token-pulse.git 克隆到 ~/.agents/skills/token-pulse，并执行 `bash ~/.agents/skills/token-pulse/install.sh agy` 仅为 Antigravity 安装独立版 token-pulse 技能。
  ```

### 3. 日常使用自然语言提示词

安装完成后，在任意客户端直接输入以下问题即可触发技能：

- `查看每日 token 用量、上下文窗口加载数据类型占比及优化建议。`
- `统计近 30 天缓存破损重算与 ≥160K 深水拖尾漏损，生成交互看板。`
- `"Check my daily token usage, context window data-type breakdown, and optimization tips."`

---

## 命令行快速上手（手动安装与直跑）

### 安装

```bash
git clone https://github.com/the1sky/token-pulse.git ~/.agents/skills/token-pulse

# 自动识别本机已存在的 ~/.gemini / ~/.claude / ~/.codex 并分别安装独立技能目录
bash ~/.agents/skills/token-pulse/install.sh

# 或仅安装指定客户端：
bash ~/.agents/skills/token-pulse/install.sh claude
bash ~/.agents/skills/token-pulse/install.sh codex
bash ~/.agents/skills/token-pulse/install.sh agy
```

### 直接运行

从已安装的技能目录执行时，脚本会自动识别所属宿主端：

```bash
# 统计近 30 个自然日并在默认浏览器打开交互看板
python3 ~/.claude/skills/token-pulse/scripts/token_pulse.py --days 30 --html ~/.cache/token-pulse/claude_monitor.html --open

# 按用户意图传入精确起止日期、默认视图与语言（如“近一个月消耗”）
python3 ~/.gemini/config/skills/token-pulse/scripts/token_pulse.py --since 2026-10-16 --until 2026-11-15 --mode cost --lang zh --html ~/.cache/token-pulse/agy_monitor.html

# 全量历史（--days 0）导出结构化 JSON
python3 ~/.codex/skills/token-pulse/scripts/token_pulse.py --days 0 --json
```

### CLI 参数说明

| 参数 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `--days <N>` | `30` | 统计最近 `<N>` 个**自然日**（`1` 为今日，`0` 表示全量历史）。 |
| `--since <YYYY-MM-DD>` | `""` | 精确起始日期（闭区间，如 `--since 2026-10-16`）。 |
| `--until <YYYY-MM-DD>` | `""` | 精确结束日期（闭区间，仅传 `--since` 时默认截至今日）。 |
| `--active-days <N>` | `0` | 按最近 `<N>` 个有消耗的**活跃日**切片（`0` 表示不限）。 |
| `--mode <tab>` | `ctx` | 看板默认激活页签（`ctx` \| `audit` \| `eff` \| `cost` \| `unit` \| `table`）。 |
| `--host <auto\|agy\|claude\|codex>` | `auto` | 目标宿主端（`auto` 根据技能安装路径或环境变量自动识别）。 |
| `--lang <auto\|en\|zh>` | `auto` | 看板初始语言（`auto` 跟随浏览器语言，页面右上角支持实时切换 `EN / 中文`）。 |
| `--html <path>` | `""` | 输出零外部依赖的交互式 HTML 监测看板文件。 |
| `--open` | `false` | 生成 HTML 后自动调用系统默认浏览器打开（适合 CLI 终端）。 |
| `--json` | `false` | 向标准输出打印包含 `kpi` 与 `ctx` 窗口归因的 JSON 数据。 |

---

## 核心诊断维度与优化建议机制

### 1. 上下文窗口加载数据类型分析（`窗口数据`）
基于服务端真实计费的边际窗口增量（`Δctx = ctx_k - ctx_{k-1}`）与首轮底座剥离算法，即使本地日志对超长输出做了截断也能精准还原真实入窗载荷：

- **文件与代码读取（`file_read`）**：追踪 `read_file` / `Read` / 终端文件查看的均耗、单步 `>8K` 全文灌入次数，并与 `Grep`（`search_grep`）均耗直接对比。
- **终端命令与日志（`shell_log`）**：识别单测、构建与标准输出全量打印引发的 `>8K` 爆窗。
- **系统·规则·技能底座（`sys_base`）**：同时度量每会话**首轮固定挂载量（`K` tokens/会话）**（含 `GEMINI.md` / `CLAUDE.md` / `AGENTS.md`、技能列表与常驻 MCP Schema）及其在后续每一步重复计费占全部上下文吞吐的**复利常驻占比（`%`）**。
- **代码编辑与补丁（`code_diff`）**、**MCP·子代理·检索（`mcp_agent`）**、**对话指令·多模态（`chat_media`）**、**Grep·目录精准索引（`search_grep`）**。

### 2. 成本漏损归因（`计费漏损`）
- **缓存破损重算**：精准区分 **`>5 分钟`离席 TTL 过期断档** 与 **会话内切模/重绕历史** 导致的高单价未命中重算。
- **深水拖尾（`≥160K`）**：量化超长上下文步数占比与等效损耗（含 `>200K` / `>272K` 阶梯翻倍计费修正）。
- **输出思考与模型分级**：跟踪推理输出费比及轻量级/子代理模型分流率。

### 3. 每日能效分（`0–100`）与完整明细台账（`明细表`）
- 综合缓存破损率（`35 分`）、`≥160K` 深水占比（`35 分`）与单步等效成本异动（`30 分`）计算每日能效分。
- 明细表完整展示每日与合计的 **`输入（未命中+写缓存）`**、**`缓存`**、**`输出`**、**`Token总量`**、破损次数、深水率、单步均费与 API 刊例等效金额（订阅配额内实际现金支出为 `$0`）。

---

## 各客户端本地数据源与隔离缓存

| 客户端 | 独立技能安装目录 | 本地日志解析范围 | 独立增量缓存 |
| :--- | :--- | :--- | :--- |
| **Google Antigravity** (`agy`) | `~/.gemini/config/skills/token-pulse` | `~/.gemini/antigravity*/brain/*/.system_generated/logs/transcript.jsonl` + `conversation_summaries.db` 父子模型继承 | `~/.cache/token-pulse/cache_agy.json` |
| **Claude Code** (`claude`) | `~/.claude/skills/token-pulse` | `~/.claude/projects/**/*.jsonl`（主会话 + 子代理，按 `message.id:requestId` 流式去重，区分 `5m`/`1h` 写缓存） | `~/.cache/token-pulse/cache_claude.json` |
| **OpenAI Codex** (`codex`) | `~/.codex/skills/token-pulse` | `~/.codex/{sessions,archived_sessions}/**/*.jsonl(.zst)`（UUID 去重，支持 `token_usage_record` 与 `token_count`） | `~/.cache/token-pulse/cache_codex.json` |

---

## 自定义模型单价与目录结构

模型等效刊例价配置位于 [`data/pricing.json`](data/pricing.json)（单位：`USD / 1M tokens`）。修改后重新执行 `bash install.sh` 即可同步至各端独立技能目录。

```text
token-pulse/
├── README.md               # 英文主文档与自然语言安装提示词
├── README.zh-CN.md         # 简体中文完整文档
├── SKILL.md                # 技能定义与交付规范
├── install.sh              # 多端独立副本安装脚本
├── LICENSE                 # MIT 开源协议
├── assets/
│   ├── preview-en.png      # 英文脱敏效果预览图
│   └── preview-zh.png      # 中文脱敏效果预览图
├── data/
│   └── pricing.json        # API 刊例等效单价规则表
└── scripts/
    └── token_pulse.py      # 本地日志解析、归因计算与双语看板生成器
```

## 开源协议

[MIT](LICENSE)
