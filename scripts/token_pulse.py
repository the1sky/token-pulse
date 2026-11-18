#!/usr/bin/env python3
"""
token-pulse — Per-Host Standalone Token Usage & Efficiency Monitor
Automatically detects its installed host (`agy` / `claude` / `codex`) and strictly
analyzes ONLY that host's local session logs with an isolated incremental cache:
  - Google Antigravity (`agy`): ~/.gemini/antigravity*/brain/*/.system_generated/logs/transcript.jsonl
  - Claude Code (`claude`):     ~/.claude/projects/**/*.jsonl (main + subagents, streaming dedup)
  - OpenAI Codex (`codex`):     ~/.codex/{sessions,archived_sessions}/**/*.jsonl(.zst)
"""
from __future__ import annotations

import argparse
import glob
import io
import json
import os
import re
import sqlite3
import subprocess
import sys
import webbrowser
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

TZ = timezone(timedelta(hours=8))
SCRIPT_DIR = Path(__file__).resolve().parent
PRICING_PATH = SCRIPT_DIR.parent / "data" / "pricing.json"
CACHE_DIR = Path.home() / ".cache" / "token-pulse"


def detect_host(explicit: str) -> str:
    if explicit in ("agy", "claude", "codex"):
        return explicit
    raw_paths = f"{os.path.abspath(sys.argv[0])} {os.path.abspath(__file__)}"
    if "/.claude/" in raw_paths:
        return "claude"
    if "/.codex/" in raw_paths:
        return "codex"
    if "/.gemini/" in raw_paths:
        return "agy"
    env = os.environ
    if env.get("CLAUDECODE") or env.get("CLAUDE_CODE_ENTRYPOINT"):
        return "claude"
    if env.get("CODEX_SANDBOX") or env.get("CODEX_CI") or env.get("CODEX_THREAD_ID"):
        return "codex"
    return "agy"


HOST_META: Dict[str, Dict[str, Any]] = {
    "agy": {
        "name": "Google Antigravity",
        "tips": [
            ["P0 · 严禁深水区中途切模 + >5分钟离席前先 /compact", "var(--error)", "缓存 TTL 约 5 分钟；>80K 上下文切模或隔夜续聊会按 10-20 倍全价重算整窗历史，恢复前先 <code>/compact</code> 或新开会话。"],
            ["P1 · 主动压缩水位前移至 150K（勿等 256K 自动压缩线）", "var(--warning)", "完成阶段闭环即执行 <code>/compact</code>，避开 >200K 阶梯涨价与后半程深水重复计费。"],
            ["P2 · 探索与多文件检索下沉轻量级子代理", "var(--foreground)", "浏览器操作、日志排查与 ≥5 文件检索固定委派轻量级子智能体，主会话仅收精炼结论。"],
        ],
        "tips_en": [
            ["P0 · Avoid Mid-Session Model Switches & >5m Idle Cache Breaks", "var(--error)", "Prompt cache TTL is ~5 min; switching models or resuming stale >80K threads re-bills context at 10-20x uncached rates. Run <code>/compact</code> first."],
            ["P1 · Compact Proactively at ~150K (Before 256K Auto-Limit)", "var(--warning)", "Run <code>/compact</code> after each milestone to avoid >200K long-context surcharges and compounding deep-window drag."],
            ["P2 · Offload Search & Browser Flows to Lightweight Subagents", "var(--foreground)", "Delegate ≥5-file exploration, log triage, and web UI steps to lightweight subagents; return concise summaries only."],
        ],
    },
    "claude": {
        "name": "Claude Code",
        "tips": [
            ["P0 · 严禁深水区切模 + >5分钟离席前先 /compact", "var(--error)", "5m/1h 缓存过期或中途切模会触发 1.25x-2.0x 写缓存与全量重算，隔夜续聊务必先 <code>/compact</code> 或 <code>/clear</code>。"],
            ["P1 · 140K-160K 阶段断点主动 /compact", "var(--warning)", "放任上下文无限膨胀会导致旗舰模型单步等效成本飙升至 $0.30+。"],
            ["P2 · 广度探索委派 Haiku / Sonnet 子代理（Task）", "var(--foreground)", "优先 <code>Grep</code> 切片读取替代全量 <code>Read</code>，大日志与代码检索隔离在轻量 <code>Task</code> 子窗口。"],
        ],
        "tips_en": [
            ["P0 · Prevent >5m TTL Expiry & Mid-Thread Model Switches", "var(--error)", "Expired 5m/1h caches or model switches trigger 1.25x-2.0x cache-write rebuilds. Run <code>/compact</code> or <code>/clear</code> before resuming."],
            ["P1 · Compact Proactively at 140K–160K Milestones", "var(--warning)", "Unbounded context growth drives flagship per-step cost past $0.30+; compact between distinct coding phases."],
            ["P2 · Delegate Broad Exploration to Haiku / Sonnet Subagents", "var(--foreground)", "Prefer targeted <code>Grep</code> + sliced <code>Read</code> and isolate noisy test/search loops inside <code>Task</code> subagents."],
        ],
    },
    "codex": {
        "name": "OpenAI Codex",
        "tips": [
            ["P0 · 严禁深水区中途切模 + >5分钟离席前先 /compact", "var(--error)", "缓存断档或切换模型会触发高单价未命中重算，长任务中断恢复前先执行 <code>/compact</code>。"],
            ["P1 · 严守 <250K 水位主动 /compact（避开 >272K 翻倍线）", "var(--warning)", "超 272K 上下文将触发 2x 输入 / 1.5x 输出倍率，切勿拖到默认窗口上限才压缩。"],
            ["P2 · 常规编码用轻量/主力模型，复杂攻坚再用旗舰档", "var(--foreground)", "检索、单测验证与常规实现优先使用高性价比模型，仅复杂架构与疑难排障启用旗舰推理。"],
        ],
        "tips_en": [
            ["P0 · Avoid Stale Resume & Mid-Session Model Switching", "var(--error)", "Cache breaks force full uncached prompt reprocessing; run <code>/compact</code> before resuming after idle breaks."],
            ["P1 · Stay Under 250K Context (Avoid >272K 2x Multiplier)", "var(--warning)", "Crossing 272K context triggers 2x input / 1.5x output pricing tiers—compact well before hitting the max window."],
            ["P2 · Route Routine Coding & Tests to Efficient Tiers", "var(--foreground)", "Use fast/standard tiers for search, boilerplate, and test loops; reserve flagship reasoning tiers for hard debugging."],
        ],
    },
}


def load_pricing() -> Dict[str, Any]:
    if PRICING_PATH.is_file():
        return json.loads(PRICING_PATH.read_text(encoding="utf-8"))
    return {"rules": [], "default": {"vendor": "other", "tier": "L2", "in": 2.0, "cache_read": 0.1, "cache_write": 2.0, "out": 10.0}}


PRICING_DATA = load_pricing()


def match_price(model: str) -> Dict[str, Any]:
    m = (model or "").lower()
    for rule in PRICING_DATA.get("rules", []):
        if rule["match"] in m:
            return rule
    return PRICING_DATA["default"]


def parse_iso_ts(ts: Any) -> Optional[datetime]:
    if not ts or not isinstance(ts, str):
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(TZ)
    except Exception:
        return None


def compute_step_cost(
    rule: Dict[str, Any],
    uncached_in: int,
    cache_read: int,
    cache_write: int,
    out_tok: int,
    cache_write_1h: int = 0,
) -> Tuple[float, float, float]:
    """Returns (total_cost, uncached_plus_write_cost, out_cost)."""
    ctx = uncached_in + cache_read + cache_write
    long_lim = rule.get("long_ctx", 0)
    m_in, m_out = (2.0, 1.5) if (long_lim and ctx > long_lim) else (1.0, 1.0)
    cw_5m = max(0, cache_write - cache_write_1h)
    c_un = (uncached_in * rule["in"] + cw_5m * rule["cache_write"] + cache_write_1h * rule["in"] * 2.0) * m_in / 1e6
    c_rd = (cache_read * rule["cache_read"]) * m_in / 1e6
    c_out = (out_tok * rule["out"]) * m_out / 1e6
    return c_un + c_rd + c_out, c_un, c_out


CTX_CAT_META: List[Tuple[str, str, str]] = [
    ("file_read", "文件与代码读取", "var(--chart-1)"),
    ("shell_log", "终端命令与日志", "var(--warning)"),
    ("sys_base", "系统·规则·技能底座", "var(--chart-3)"),
    ("code_diff", "代码编辑与补丁", "var(--chart-2)"),
    ("mcp_agent", "MCP·子代理·检索", "var(--chart-4)"),
    ("chat_media", "对话指令·多模态", "var(--primary)"),
    ("search_grep", "Grep·目录精准索引", "var(--success)"),
]
CTX_CAT_KEYS = tuple(x[0] for x in CTX_CAT_META)
CAT_PRIOR_WEIGHT: Dict[str, float] = {
    "file_read": 5.0,
    "shell_log": 3.5,
    "code_diff": 3.0,
    "mcp_agent": 3.0,
    "chat_media": 1.5,
    "search_grep": 1.0,
    "sys_base": 1.0,
}

_RE_SHELL_GREP = re.compile(r"^\s*(?:cd\s+[^;&|]+&&\s*)?(?:rg|grep|egrep|fgrep|find|fd)\b")
_RE_SHELL_READ = re.compile(r"^\s*(?:cd\s+[^;&|]+&&\s*)?(?:cat|sed|nl|head|tail)\b")
_RE_SHELL_HEAVY = re.compile(r"\b(?:pytest|npm|pnpm|yarn|cargo|go\s+test|tsc|vite|webpack|docker|curl|python3?)\b")


def classify_shell_cmd(cmd: str) -> str:
    if not cmd:
        return "shell_log"
    c = cmd.strip()
    if _RE_SHELL_GREP.search(c) and not _RE_SHELL_HEAVY.search(c):
        return "search_grep"
    if _RE_SHELL_READ.search(c) and ">" not in c and "|" not in c and not _RE_SHELL_HEAVY.search(c):
        return "file_read"
    return "shell_log"


def classify_tool(name: str, cmd: str = "") -> str:
    nl = name.lower().strip()
    if nl in ("read_file", "read", "view_file", "view_file_outline", "view_code_item", "read_notebook"):
        return "file_read"
    if nl in ("grep_search", "find_by_name", "list_dir", "grep", "glob", "ls", "file_search"):
        return "search_grep"
    if nl in ("write_file", "edit_file", "replace_file_content", "multi_replace_file_content", "write", "edit", "multiedit", "notebookedit", "apply_patch"):
        return "code_diff"
    if nl in ("run_command", "command_status", "manage_task", "send_command_input", "bash", "exec", "exec_command", "write_stdin", "taskoutput", "kill_shell"):
        return classify_shell_cmd(cmd)
    if nl.startswith("mcp_") or nl in (
        "call_mcp_tool", "list_resources", "read_resource", "invoke_subagent", "send_message",
        "manage_subagents", "define_subagent", "swarm", "run_workflow", "agent", "task",
        "skill", "toolsearch", "webfetch", "websearch", "search_web", "read_url_content",
        "spawn_agent", "send_input", "wait", "close_agent", "search_marketplace", "list_plugin_accounts",
    ):
        return "mcp_agent"
    return "chat_media"


def empty_bucket() -> Dict[str, Any]:
    return {
        "s": 0, "in": 0, "cw": 0, "cr": 0, "out": 0,
        "cost": 0.0, "un_cost": 0.0, "out_cost": 0.0,
        "ttl": 0, "ttl_cost": 0.0,
        "sw": 0, "sw_cost": 0.0,
        "deep": 0, "deep_cost": 0.0,
        "big": 0, "l3": 0,
        "models": {},
        "cats": {k: [0, 0, 0] for k in CTX_CAT_KEYS},
        "sys_res": 0,
        "sys_convs": 0,
    }


def merge_bucket(dst: Dict[str, Any], src: Dict[str, Any]) -> None:
    for k in ("s", "in", "cw", "cr", "out", "cost", "un_cost", "out_cost", "ttl", "ttl_cost", "sw", "sw_cost", "deep", "deep_cost", "big", "l3", "sys_res", "sys_convs"):
        dst[k] = dst.get(k, 0) + src.get(k, 0)
    for m, c in src.get("models", {}).items():
        dst["models"][m] = dst["models"].get(m, 0.0) + c
    scats = src.get("cats") or {}
    dcats = dst.setdefault("cats", {k: [0, 0, 0] for k in CTX_CAT_KEYS})
    for ck in CTX_CAT_KEYS:
        sv = scats.get(ck)
        if sv:
            dv = dcats.setdefault(ck, [0, 0, 0])
            dv[0] += sv[0]
            dv[1] += sv[1]
            dv[2] += sv[2]


def record_step(
    days_map: Dict[str, Dict[str, Any]],
    dt: datetime,
    model: str,
    uncached_in: int,
    cache_write: int,
    cache_read: int,
    out_tok: int,
    prev_ts: Optional[datetime],
    prev_ctx: int,
    cache_write_1h: int = 0,
    prev_cats: Optional[List[str]] = None,
    user_chars: int = 0,
    has_media: bool = False,
    session_sys_base: int = 0,
) -> Tuple[datetime, int, int]:
    rule = match_price(model)
    cost, un_cost, out_cost = compute_step_cost(rule, uncached_in, cache_read, cache_write, out_tok, cache_write_1h)
    ctx = uncached_in + cache_write + cache_read
    fresh = uncached_in + cache_write
    day_s = dt.strftime("%Y-%m-%d")
    b = days_map.setdefault(day_s, empty_bucket())
    b["s"] += 1
    b["in"] += uncached_in
    b["cw"] += cache_write
    b["cr"] += cache_read
    b["out"] += out_tok
    b["cost"] += cost
    b["un_cost"] += un_cost
    b["out_cost"] += out_cost
    b["models"][model] = b["models"].get(model, 0.0) + cost

    if rule.get("tier") == "L3" or "medium" in model.lower():
        b["l3"] += 1
    if ctx >= 160000:
        b["deep"] += 1
        b["deep_cost"] += cost

    if prev_ctx > 30000 and cache_read < prev_ctx * 0.30 and fresh > 25000:
        if prev_ts and (dt - prev_ts).total_seconds() > 300:
            b["ttl"] += 1
            b["ttl_cost"] += un_cost
        else:
            b["sw"] += 1
            b["sw_cost"] += un_cost
    elif fresh > 15000 and prev_ctx > 0:
        b["big"] += 1

    # Context Window Data-Type Attribution (Turn-1 base + marginal delta)
    cats_acc = b["cats"]
    if prev_ctx == 0 and ctx > 0:
        u_est = min(ctx, int(user_chars * 0.45) + (1500 if has_media else 0))
        if u_est <= 0:
            u_est = min(ctx, 180)
        sys_tok = max(0, ctx - u_est)
        session_sys_base = sys_tok
        b["sys_res"] += sys_tok
        if sys_tok > 0:
            cats_acc["sys_base"][0] += sys_tok
            cats_acc["sys_base"][1] += 1
            if sys_tok > 8000:
                cats_acc["sys_base"][2] += 1
            b["sys_convs"] += 1
        if u_est > 0:
            cats_acc["chat_media"][0] += u_est
            cats_acc["chat_media"][1] += 1
            if u_est > 8000:
                cats_acc["chat_media"][2] += 1
    elif prev_ctx > 0:
        b["sys_res"] += min(ctx, session_sys_base)
        delta = ctx - prev_ctx
        if delta > 0:
            if prev_cats:
                u_tok = min(delta // 2, int(user_chars * 0.45) + (1500 if has_media else 0)) if (user_chars > 0 or has_media) else 0
                if u_tok > 0:
                    cats_acc["chat_media"][0] += u_tok
                    cats_acc["chat_media"][1] += 1
                    if u_tok > 8000:
                        cats_acc["chat_media"][2] += 1
                rem = max(0, delta - u_tok)
                w_sum = sum(CAT_PRIOR_WEIGHT.get(c, 1.0) for c in prev_cats) or float(len(prev_cats))
                used = 0
                for idx_c, ck in enumerate(prev_cats):
                    c_key = ck if ck in cats_acc else "chat_media"
                    if idx_c == len(prev_cats) - 1:
                        share_tok = max(0, rem - used)
                    else:
                        share_tok = int(round(rem * (CAT_PRIOR_WEIGHT.get(c_key, 1.0) / w_sum)))
                        used += share_tok
                    cats_acc[c_key][0] += share_tok
                    cats_acc[c_key][1] += 1
                    if share_tok > 8000:
                        cats_acc[c_key][2] += 1
            else:
                cats_acc["chat_media"][0] += delta
                cats_acc["chat_media"][1] += 1
                if delta > 8000:
                    cats_acc["chat_media"][2] += 1
        elif prev_cats:
            for ck in prev_cats:
                c_key = ck if ck in cats_acc else "chat_media"
                cats_acc[c_key][1] += 1

    return dt, ctx, session_sys_base


# ---------------------------------------------------------------------------
# 1. Antigravity Parser
# ---------------------------------------------------------------------------

def _strip_agy_quotes(val: Any) -> str:
    if val is None:
        return ""
    s = str(val).strip()
    if len(s) >= 2 and s[0] == '"' and s[-1] == '"':
        try:
            dec = json.loads(s)
            if isinstance(dec, str):
                return dec.strip()
        except Exception:
            return s[1:-1].strip()
    return s


_AGY_SLUG_DISPLAY: Dict[str, str] = {
    "flash": "Gemini Flash",
    "flash_lite": "Gemini Flash Lite",
    "gemini-4-carbon-high": "Gemini 4 Carbon (High)",
    "gemini-4-carbon-medium": "Gemini 4 Carbon (Medium)",
    "gemini-4-carbon-low": "Gemini 4 Carbon (Low)",
    "gemini-4-argon-high": "Gemini 4 Argon (High)",
    "gemini-4-argon-medium": "Gemini 4 Argon (Medium)",
    "gemini-4-argon-low": "Gemini 4 Argon (Low)",
    "gemini-4-hydrogen-high": "Gemini 4 Hydrogen (High)",
    "gemini-4-hydrogen-medium": "Gemini 4 Hydrogen (Medium)",
    "gemini-4-hydrogen-low": "Gemini 4 Hydrogen (Low)",
    "gemini-3.8-flash-high": "Gemini 3.8 Flash (High)",
    "gemini-3.8-flash-medium": "Gemini 3.8 Flash (Medium)",
    "gemini-3.8-flash-low": "Gemini 3.8 Flash (Low)",
    "claude-opus-5-5-high": "Claude Opus 5.5 (High)",
    "claude-opus-5-5-medium": "Claude Opus 5.5 (Medium)",
    "claude-opus-5-5-low": "Claude Opus 5.5 (Low)",
    "claude-sonnet-5-5-high": "Claude Sonnet 5.5 (High)",
    "claude-sonnet-5-5-medium": "Claude Sonnet 5.5 (Medium)",
    "claude-sonnet-5-5-low": "Claude Sonnet 5.5 (Low)",
    "gpt-oss-120b-high": "GPT-OSS 120B (High)",
    "gpt-oss-120b-medium": "GPT-OSS 120B (Medium)",
    "gpt-oss-120b-low": "GPT-OSS 120B (Low)",
}


def normalize_agy_model(raw: str) -> str:
    s = _strip_agy_quotes(raw)
    if not s:
        return ""
    low = s.lower()
    if low == "inherit":
        return "inherit"
    if low == "pro":
        return "Gemini 4 Carbon (Medium)"
    if low in _AGY_SLUG_DISPLAY:
        return _AGY_SLUG_DISPLAY[low]
    # Generic slug pattern like `gemini-4-argon-medium` or `claude-haiku-5-medium`
    m = re.match(r"^([a-z0-9.-]+)-(high|medium|low)$", low)
    if m and " " not in s:
        base, eff = m.group(1), m.group(2).capitalize()
        parts = [p.upper() if p in ("gpt", "oss") else p.capitalize() for p in base.split("-")]
        return f"{' '.join(parts)} ({eff})"
    return s


def _extract_agy_members_models(content: str) -> Dict[str, str]:
    """Extract {member_name_lower: display_model} from swarm status JSON blocks."""
    out: Dict[str, str] = {}
    if '"members"' not in content:
        return out
    for raw_line in content.splitlines():
        if '"members"' not in raw_line:
            continue
        idx = raw_line.find("{")
        if idx == -1:
            continue
        try:
            obj = json.loads(raw_line[idx:])
        except Exception:
            continue
        if not isinstance(obj, dict):
            continue
        members = obj.get("members")
        if not isinstance(members, list):
            continue
        for m in members:
            if not isinstance(m, dict):
                continue
            mname = str(m.get("name") or "").strip().lower()
            mmod = str(m.get("model_display_name") or m.get("model") or "").strip()
            if mname and mmod:
                out[mname] = normalize_agy_model(mmod)
    return out


def load_agy_hierarchy() -> Tuple[Dict[str, str], Dict[str, str]]:
    parents: Dict[str, str] = {}
    agents: Dict[str, str] = {}
    for db in glob.glob(os.path.expanduser("~/.gemini/antigravity*/conversation_summaries.db")):
        try:
            conn = sqlite3.connect(db)
            for cid, pid, ag in conn.execute(
                "SELECT conversation_id, parent_conversation_id, agent_name FROM conversation_summaries"
            ):
                if cid:
                    if pid:
                        parents[str(cid)] = str(pid)
                    if ag:
                        agents[str(cid)] = str(ag)
            conn.close()
        except Exception:
            pass
    return parents, agents


def load_agy_parents() -> Dict[str, str]:
    parents, _ = load_agy_hierarchy()
    return parents


def parse_agy_file(path: str) -> Dict[str, Any]:
    first_m: Optional[str] = None
    raw_steps: List[Tuple[str, Optional[str], int, int, int, int, List[str], int, int]] = []
    model_timeline: List[Tuple[str, str]] = []
    swarm_models: Dict[str, List[Tuple[str, str]]] = {}
    swarm_status_models: Dict[str, str] = {}
    subagent_models: Dict[str, str] = {}
    pending_subagents: List[str] = []
    seen_sidx = set()
    cur_m: Optional[str] = None
    pend_u_chars = 0
    pend_media = 0
    last_ts = ""
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                has_ui = "USER_INPUT" in line
                has_pr = "PLANNER_RESPONSE" in line
                has_gen = (not has_ui and not has_pr and '"GENERIC"' in line and ('"conversationId"' in line or '"members"' in line))
                if not has_ui and not has_pr and not has_gen:
                    continue
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                if not isinstance(d, dict):
                    continue
                t = d.get("type")
                ts_cur = str(d.get("created_at") or last_ts or "")
                if ts_cur:
                    last_ts = ts_cur

                if t == "USER_INPUT":
                    txt = d.get("content") or ""
                    if isinstance(txt, str):
                        m = re.search(r"changed setting `Model Selection` from .*? to ([^\n.`]+)", txt)
                        if m:
                            cur_m = m.group(1).strip()
                            if first_m is None:
                                first_m = cur_m
                            if ts_cur:
                                model_timeline.append((ts_cur, cur_m))
                        else:
                            pend_u_chars += len(txt)
                    if d.get("media"):
                        pend_media = 1

                elif t == "GENERIC":
                    cnt = d.get("content")
                    if isinstance(cnt, str):
                        if '"members"' in cnt:
                            for mname, mmod in _extract_agy_members_models(cnt).items():
                                swarm_status_models.setdefault(mname, mmod)
                        if '"conversationId"' in cnt and pending_subagents:
                            for raw_line in cnt.splitlines():
                                if '"conversationId"' not in raw_line:
                                    continue
                                idx = raw_line.find("{")
                                if idx == -1:
                                    continue
                                try:
                                    obj = json.loads(raw_line[idx:])
                                except Exception:
                                    continue
                                if isinstance(obj, dict) and obj.get("conversationId") and pending_subagents:
                                    sub_cid = str(obj["conversationId"])
                                    subagent_models[sub_cid] = pending_subagents.pop(0)

                elif t == "PLANNER_RESPONSE":
                    tcalls = d.get("tool_calls") or []
                    step_cats: List[str] = []
                    for tc in tcalls:
                        if not isinstance(tc, dict):
                            continue
                        tname = str(tc.get("name") or "")
                        args = tc.get("args") if isinstance(tc.get("args"), dict) else (
                            tc.get("arguments") if isinstance(tc.get("arguments"), dict) else {}
                        )
                        cmd = ""
                        if args:
                            cmd = _strip_agy_quotes(args.get("CommandLine") or args.get("command") or "")
                        if tname:
                            step_cats.append(classify_tool(tname, cmd))

                        tl = tname.lower()
                        if tl == "swarm" and args:
                            act = _strip_agy_quotes(args.get("action")).lower()
                            wname = _strip_agy_quotes(args.get("name")).lower()
                            wmod_raw = _strip_agy_quotes(args.get("model"))
                            wmod = normalize_agy_model(wmod_raw) if wmod_raw else "inherit"
                            if act == "add" and wname:
                                tasks_arg = args.get("tasks")
                                n_raw = _strip_agy_quotes(args.get("n"))
                                shard_cnt = 0
                                if isinstance(tasks_arg, list) and len(tasks_arg) > 0:
                                    shard_cnt = len(tasks_arg)
                                elif n_raw.isdigit() and int(n_raw) > 1:
                                    shard_cnt = int(n_raw)
                                targets = [f"{wname}-{i}" for i in range(1, shard_cnt + 1)] if shard_cnt > 0 else [wname]
                                for t_w in targets:
                                    swarm_models.setdefault(t_w, []).append((ts_cur, wmod))
                            elif act == "model" and wmod and wmod != "inherit":
                                if not wname or wname == "coordinator":
                                    cur_m = wmod
                                    if first_m is None:
                                        first_m = cur_m
                                    if ts_cur:
                                        model_timeline.append((ts_cur, cur_m))
                                else:
                                    swarm_models.setdefault(wname, []).append((ts_cur, wmod))
                        elif tl == "invoke_subagent" and args:
                            stype = _strip_agy_quotes(args.get("TypeName")).lower()
                            smod_raw = _strip_agy_quotes(args.get("Model"))
                            if smod_raw and smod_raw.lower() != "inherit":
                                smod = normalize_agy_model(smod_raw)
                            elif stype == "browser":
                                smod = "Gemini Flash"
                            else:
                                smod = "inherit"
                            pending_subagents.append(smod)

                    if "input_tokens" not in d and "output_tokens" not in d:
                        continue
                    sidx = d.get("step_index")
                    if sidx in seen_sidx or not d.get("created_at"):
                        continue
                    seen_sidx.add(sidx)
                    raw_steps.append((
                        d["created_at"],
                        cur_m,
                        int(d.get("input_tokens") or 0),
                        int(d.get("cache_read_tokens") or 0),
                        int(d.get("output_tokens") or 0),
                        int(sidx or 0),
                        step_cats,
                        pend_u_chars,
                        pend_media,
                    ))
                    pend_u_chars = 0
                    pend_media = 0
    except OSError:
        pass
    for mname, mmod in swarm_status_models.items():
        if mname not in swarm_models:
            swarm_models[mname] = [("", mmod)]
    return {
        "first_m": first_m,
        "timeline": model_timeline,
        "swarm_models": swarm_models,
        "subagent_models": subagent_models,
        "steps": raw_steps,
    }


def _lookup_timeline_model(timeline: List[Tuple[str, str]], ts_str: str) -> Optional[str]:
    if not timeline:
        return None
    chosen: Optional[str] = None
    for t_ts, t_mod in timeline:
        if not t_ts or not ts_str or t_ts <= ts_str:
            chosen = t_mod
        elif chosen is None:
            chosen = t_mod
            break
    return chosen


def aggregate_agy(cache_entries: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    parents, agents = load_agy_hierarchy()
    paths = glob.glob(os.path.expanduser("~/.gemini/antigravity*/brain/*/.system_generated/logs/transcript.jsonl"))
    parsed_by_cid: Dict[str, Dict[str, Any]] = {}

    # Prune legacy agy_v2 cache keys once upgraded to agy_v3
    for old_k in [k for k in list(cache_entries.keys()) if k.startswith("agy_v2:")]:
        cache_entries.pop(old_k, None)

    for p in paths:
        try:
            st = os.stat(p)
        except OSError:
            continue
        sig = f"{st.st_mtime_ns}:{st.st_size}"
        ckey = f"agy_v3:{p}"
        cached = cache_entries.get(ckey)
        if cached and cached.get("sig") == sig:
            pdata = cached["data"]
        else:
            pdata = parse_agy_file(p)
            cache_entries[ckey] = {"sig": sig, "data": pdata}
        cid = p.split("/brain/")[1].split("/")[0]
        parsed_by_cid[cid] = pdata

    def resolve_session_model_at(cid: str, ts_str: str, visited: Optional[set] = None) -> str:
        if visited is None:
            visited = set()
        if not cid or cid in visited:
            return "Gemini Pro"
        visited.add(cid)
        pdata = parsed_by_cid.get(cid) or {}

        # 1. Own explicit UI / self-switch timeline
        own_tl = pdata.get("timeline") or []
        m_own = _lookup_timeline_model(own_tl, ts_str)
        if m_own and m_own != "inherit":
            return m_own
        if pdata.get("first_m"):
            return str(pdata["first_m"])

        # 2. Check parent's Swarm roster or invoke_subagent model map
        pid = parents.get(cid, "")
        ag_name = (agents.get(cid) or "").strip().lower()
        if pid:
            ppdata = parsed_by_cid.get(pid) or {}
            if ag_name:
                sw_tl = (ppdata.get("swarm_models") or {}).get(ag_name) or []
                sw_m = _lookup_timeline_model(sw_tl, ts_str)
                if sw_m and sw_m != "inherit":
                    return sw_m
            sub_m = (ppdata.get("subagent_models") or {}).get(cid)
            if sub_m and sub_m != "inherit":
                return str(sub_m)
            if ag_name == "browser":
                return "Gemini Flash"
            return resolve_session_model_at(pid, ts_str, visited)

        return "Gemini Pro"

    days_map: Dict[str, Dict[str, Any]] = {}
    for cid, pdata in parsed_by_cid.items():
        pid = parents.get(cid, "")
        ag_name = (agents.get(cid) or "").strip().lower()
        has_dynamic_swarm_tl = bool(
            pid and ag_name and len(((parsed_by_cid.get(pid) or {}).get("swarm_models") or {}).get(ag_name) or []) > 1
        )
        steps = pdata.get("steps", [])
        first_ts = steps[0][0] if steps else ""
        base_m = resolve_session_model_at(cid, first_ts)
        prev_ts: Optional[datetime] = None
        prev_ctx = 0
        sys_base = 0
        prev_cats: List[str] = []
        for step in steps:
            ts_str, step_m, i_tok, cr_tok, o_tok = step[0], step[1], step[2], step[3], step[4]
            step_cats = step[6] if len(step) > 6 else []
            u_chars = step[7] if len(step) > 7 else 0
            has_med = bool(step[8]) if len(step) > 8 else False
            dt = parse_iso_ts(ts_str)
            if not dt:
                continue
            eff_m = step_m or (resolve_session_model_at(cid, ts_str) if has_dynamic_swarm_tl else base_m)
            prev_ts, prev_ctx, sys_base = record_step(
                days_map, dt, eff_m, i_tok, 0, cr_tok, o_tok,
                prev_ts, prev_ctx, 0, prev_cats, u_chars, has_med, sys_base,
            )
            prev_cats = step_cats
    return days_map


# ---------------------------------------------------------------------------
# 2. Claude Code Parser
# ---------------------------------------------------------------------------

def parse_claude_file(path: str) -> Dict[str, Dict[str, Any]]:
    by_msg: Dict[str, List[Any]] = {}
    msg_tu_seen: Dict[str, set] = {}
    anon = 0
    pend_u_chars = 0
    pend_media = False
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                has_asst = '"assistant"' in line
                has_user = '"user"' in line
                if not has_asst and not has_user:
                    continue
                if has_user and not has_asst and '"tool_result"' in line and '"image"' not in line:
                    continue
                if has_asst and '"usage"' not in line and '"tool_use"' not in line:
                    continue
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                dtype = d.get("type")
                if dtype == "user":
                    msg = d.get("message")
                    if not isinstance(msg, dict):
                        continue
                    cnt = msg.get("content")
                    if isinstance(cnt, str):
                        if not cnt.startswith(("<system-reminder>", "<local-command", "<command-")):
                            pend_u_chars += len(cnt)
                    elif isinstance(cnt, list):
                        for blk in cnt:
                            if not isinstance(blk, dict):
                                continue
                            bt = blk.get("type")
                            if bt == "text":
                                tx = blk.get("text") or ""
                                if isinstance(tx, str) and not tx.startswith(("<system-reminder>", "<local-command", "<command-")):
                                    pend_u_chars += len(tx)
                            elif bt in ("image", "document"):
                                pend_media = True
                    continue

                if dtype != "assistant":
                    continue
                msg = d.get("message")
                if not isinstance(msg, dict):
                    continue
                model = str(msg.get("model") or "")
                if not model or model == "<synthetic>":
                    continue
                ts_str = d.get("timestamp")
                if not ts_str:
                    continue
                mid = msg.get("id")
                req = d.get("requestId") or ""
                if mid:
                    dedup_k = f"{mid}:{req}"
                else:
                    anon += 1
                    dedup_k = f"_anon_{anon}"

                rec = by_msg.get(dedup_k)
                if rec is None:
                    rec = [ts_str, model, 0, 0, 0, 0, 0, [], pend_u_chars, pend_media]
                    by_msg[dedup_k] = rec
                    msg_tu_seen[dedup_k] = set()
                    pend_u_chars = 0
                    pend_media = False

                cnt = msg.get("content")
                if isinstance(cnt, list):
                    seen_set = msg_tu_seen[dedup_k]
                    for blk in cnt:
                        if isinstance(blk, dict) and blk.get("type") == "tool_use":
                            tname = str(blk.get("name") or "")
                            tuid = str(blk.get("id") or f"{tname}:{len(seen_set)}")
                            if tname and tuid not in seen_set:
                                seen_set.add(tuid)
                                inp = blk.get("input")
                                cmd = str(inp.get("command") or "") if isinstance(inp, dict) else ""
                                rec[7].append(classify_tool(tname, cmd))

                u = msg.get("usage")
                if isinstance(u, dict):
                    cc = u.get("cache_creation") or {}
                    cw_1h = int(cc.get("ephemeral_1h_input_tokens") or 0) if isinstance(cc, dict) else 0
                    rec[0] = ts_str
                    rec[1] = model
                    rec[2] = int(u.get("input_tokens") or 0)
                    rec[3] = int(u.get("cache_creation_input_tokens") or 0)
                    rec[4] = int(u.get("cache_read_input_tokens") or 0)
                    rec[5] = int(u.get("output_tokens") or 0)
                    rec[6] = cw_1h
    except OSError:
        pass

    days_map: Dict[str, Dict[str, Any]] = {}
    records = sorted(by_msg.values(), key=lambda x: x[0])
    prev_ts: Optional[datetime] = None
    prev_ctx = 0
    sys_base = 0
    prev_cats: List[str] = []
    for ts_str, model, i_tok, cw_tok, cr_tok, o_tok, cw_1h, step_cats, u_chars, has_med in records:
        if i_tok + cw_tok + cr_tok + o_tok == 0:
            if step_cats:
                prev_cats.extend(step_cats)
            continue
        dt = parse_iso_ts(ts_str)
        if not dt:
            continue
        prev_ts, prev_ctx, sys_base = record_step(
            days_map, dt, model, i_tok, cw_tok, cr_tok, o_tok,
            prev_ts, prev_ctx, cw_1h, prev_cats, u_chars, has_med, sys_base,
        )
        prev_cats = step_cats
    return days_map


def aggregate_claude(cache_entries: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    root = os.path.expanduser("~/.claude/projects")
    days_map: Dict[str, Dict[str, Any]] = {}
    if not os.path.isdir(root):
        return days_map
    for r, _, fs in os.walk(root):
        for fn in fs:
            if not fn.endswith(".jsonl"):
                continue
            fp = os.path.join(r, fn)
            try:
                st = os.stat(fp)
            except OSError:
                continue
            sig = f"{st.st_mtime_ns}:{st.st_size}"
            ckey = f"claude_v2:{fp}"
            cached = cache_entries.get(ckey)
            if cached and cached.get("sig") == sig:
                f_days = cached["days"]
            else:
                f_days = parse_claude_file(fp)
                cache_entries[ckey] = {"sig": sig, "days": f_days}
            for d_str, b in f_days.items():
                merge_bucket(days_map.setdefault(d_str, empty_bucket()), b)
    return days_map


# ---------------------------------------------------------------------------
# 3. OpenAI Codex Parser (.jsonl + .jsonl.zst)
# ---------------------------------------------------------------------------

def read_codex_bytes(path: str) -> bytes:
    with open(path, "rb") as f:
        raw = f.read()
    if not path.endswith(".zst"):
        return raw
    try:
        import zstandard  # type: ignore
        with zstandard.ZstdDecompressor().stream_reader(io.BytesIO(raw)) as reader:
            return reader.read()
    except Exception:
        try:
            res = subprocess.run(["zstd", "-dc", path], capture_output=True, check=False, timeout=10)
            if res.returncode == 0:
                return res.stdout
        except Exception:
            pass
    return b""


_RE_CODEX_CMD = re.compile(r'cmd\s*:\s*["\']([^"\']+)["\']|"cmd"\s*:\s*"([^"]+)"|"command"\s*:\s*"([^"]+)"')
_CODEX_SYS_PREFIXES = (
    "<environment_context>", "<turn_aborted>", "<external_codex", "# AGENTS.md",
    "<permissions", "<subagent_notification>", "<instructions>",
)


def classify_codex_call(tname: str, raw_in: str) -> str:
    nl = tname.lower()
    if nl == "apply_patch" or "apply_patch" in raw_in:
        return "code_diff"
    if nl in ("spawn_agent", "send_input", "wait", "close_agent") or "spawn_agent" in raw_in or "mcp__" in nl or "mcp__" in raw_in:
        return "mcp_agent"
    m = _RE_CODEX_CMD.search(raw_in)
    cmd = (m.group(1) or m.group(2) or m.group(3) or "") if m else ""
    return classify_tool(tname, cmd)


def parse_codex_file(path: str) -> Tuple[str, Dict[str, Dict[str, Any]]]:
    raw = read_codex_bytes(path)
    if not raw:
        return "", {}
    events = []
    sid = ""
    contexts: Dict[str, str] = {}
    has_native = False
    for line in raw.splitlines():
        try:
            e = json.loads(line)
        except Exception:
            continue
        if not isinstance(e, dict):
            continue
        events.append(e)
        t = e.get("type")
        pl = e.get("payload") or {}
        if t == "session_meta" and isinstance(pl, dict):
            sid = str(pl.get("id") or pl.get("session_id") or sid)
        elif t == "turn_context" and isinstance(pl, dict) and pl.get("turn_id") and pl.get("model"):
            contexts[str(pl["turn_id"])] = str(pl["model"])
        elif t == "token_usage_record":
            has_native = True

    days_map: Dict[str, Dict[str, Any]] = {}
    prev_ts: Optional[datetime] = None
    prev_ctx = 0
    sys_base = 0
    cur_model = "gpt-5"
    prev_cats: List[str] = []
    cur_cats: List[str] = []
    pend_u_chars = 0
    pend_media = False

    def collect_codex_item(e: Dict[str, Any]) -> None:
        nonlocal pend_u_chars, pend_media
        if e.get("type") != "response_item":
            return
        pl = e.get("payload") or {}
        if not isinstance(pl, dict):
            return
        pt = pl.get("type")
        if pt in ("custom_tool_call", "function_call"):
            tname = str(pl.get("name") or "exec")
            rin = str(pl.get("input") or pl.get("arguments") or "")
            cur_cats.append(classify_codex_call(tname, rin))
        elif pt == "message" and pl.get("role") == "user":
            for blk in (pl.get("content") or []):
                if not isinstance(blk, dict):
                    continue
                bt = blk.get("type")
                if bt == "input_text":
                    tx = (blk.get("text") or "").lstrip()
                    if tx and not tx.startswith(_CODEX_SYS_PREFIXES):
                        pend_u_chars += len(tx)
                elif bt in ("input_image", "image"):
                    pend_media = True

    if has_native:
        seen_resp = set()
        for e in events:
            collect_codex_item(e)
            pl = e.get("payload") or {}
            if e.get("type") == "turn_context" and pl.get("model"):
                cur_model = str(pl["model"])
            elif e.get("type") == "token_usage_record":
                rid = pl.get("response_id")
                if rid and rid in seen_resp:
                    continue
                if rid:
                    seen_resp.add(rid)
                u = pl.get("usage") or {}
                raw_in = int(u.get("input_tokens") or 0)
                cr = int(u.get("cached_input_tokens") or 0)
                cw = int(u.get("cache_write_input_tokens") or 0)
                out_t = int(u.get("output_tokens") or 0)
                if raw_in + out_t == 0:
                    continue
                un_in = max(0, raw_in - cr - cw)
                m = contexts.get(str(pl.get("turn_id") or "")) or cur_model
                dt = parse_iso_ts(e.get("timestamp"))
                if dt:
                    prev_ts, prev_ctx, sys_base = record_step(
                        days_map, dt, m, un_in, cw, cr, out_t,
                        prev_ts, prev_ctx, 0, prev_cats, pend_u_chars, pend_media, sys_base,
                    )
                    prev_cats = cur_cats
                    cur_cats = []
                    pend_u_chars = 0
                    pend_media = False
    else:
        fields = ("input_tokens", "cached_input_tokens", "cache_write_input_tokens", "output_tokens", "total_tokens")
        prev_tot = dict.fromkeys(fields, 0)
        for e in events:
            collect_codex_item(e)
            pl = e.get("payload") or {}
            if e.get("type") == "turn_context" and pl.get("model"):
                cur_model = str(pl["model"])
            elif e.get("type") == "event_msg" and pl.get("type") == "token_count":
                info = pl.get("info") or {}
                cum = info.get("total_token_usage")
                if not isinstance(cum, dict):
                    continue
                c_vals = {k: int(cum.get(k) or 0) for k in fields}
                if c_vals["total_tokens"] <= 0:
                    continue
                inc = {k: c_vals[k] - prev_tot[k] for k in fields}
                if inc["total_tokens"] == 0:
                    continue
                last_u = info.get("last_token_usage") or {}
                if any(v < 0 for v in inc.values()) or (not prev_tot["total_tokens"] and not last_u.get("input_tokens") and not last_u.get("output_tokens")):
                    if last_u.get("total_tokens"):
                        inc = {k: int(last_u.get(k) or 0) for k in fields}
                    else:
                        prev_tot = c_vals
                        continue
                prev_tot = c_vals
                raw_in = inc["input_tokens"]
                cr = inc["cached_input_tokens"]
                cw = inc["cache_write_input_tokens"]
                out_t = inc["output_tokens"]
                if raw_in + out_t <= 0:
                    continue
                un_in = max(0, raw_in - cr - cw)
                dt = parse_iso_ts(e.get("timestamp"))
                if dt:
                    prev_ts, prev_ctx, sys_base = record_step(
                        days_map, dt, cur_model, un_in, cw, cr, out_t,
                        prev_ts, prev_ctx, 0, prev_cats, pend_u_chars, pend_media, sys_base,
                    )
                    prev_cats = cur_cats
                    cur_cats = []
                    pend_u_chars = 0
                    pend_media = False

    return sid, days_map


def aggregate_codex(cache_entries: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    candidates: Dict[str, Tuple[int, int, str]] = {}
    for sub in ("~/.codex/sessions", "~/.codex/archived_sessions"):
        root = os.path.expanduser(sub)
        if not os.path.isdir(root):
            continue
        for r, _, fs in os.walk(root):
            for fn in fs:
                if not (fn.endswith(".jsonl") or fn.endswith(".jsonl.zst")):
                    continue
                fp = os.path.join(r, fn)
                try:
                    st = os.stat(fp)
                except OSError:
                    continue
                stem = fn[:-10] if fn.endswith(".jsonl.zst") else fn[:-6]
                uid_m = re.search(r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})$", stem)
                dedup_id = uid_m.group(1) if uid_id_ok(uid_m) else stem
                prev = candidates.get(dedup_id)
                if not prev or (st.st_size, st.st_mtime_ns) > (prev[0], prev[1]):
                    candidates[dedup_id] = (st.st_size, st.st_mtime_ns, fp)

    days_map: Dict[str, Dict[str, Any]] = {}
    for _, (sz, mtime_ns, fp) in candidates.items():
        sig = f"{mtime_ns}:{sz}"
        ckey = f"codex_v2:{fp}"
        cached = cache_entries.get(ckey)
        if cached and cached.get("sig") == sig:
            f_days = cached["days"]
        else:
            _, f_days = parse_codex_file(fp)
            cache_entries[ckey] = {"sig": sig, "days": f_days}
        for d_str, b in f_days.items():
            merge_bucket(days_map.setdefault(d_str, empty_bucket()), b)
    return days_map


def uid_id_ok(m: Any) -> bool:
    return m is not None


# ---------------------------------------------------------------------------
# Payload Assembly & Efficiency Scoring
# ---------------------------------------------------------------------------

def parse_ymd(val: str) -> date:
    return datetime.strptime(val.strip(), "%Y-%m-%d").date()


def build_host_summary(
    days_map: Dict[str, Dict[str, Any]],
    days_limit: Optional[int] = None,
    active_days: int = 0,
    since_str: str = "",
    until_str: str = "",
) -> Dict[str, Any]:
    sorted_days = sorted(days_map.keys())
    today_d = datetime.now(TZ).date()
    win_start: Optional[date] = None
    win_end: Optional[date] = None

    if since_str and until_str:
        win_start = parse_ymd(since_str)
        win_end = parse_ymd(until_str)
    elif since_str:
        win_start = parse_ymd(since_str)
        win_end = (win_start + timedelta(days=days_limit - 1)) if (days_limit is not None and days_limit > 0) else today_d
    elif until_str:
        win_end = parse_ymd(until_str)
        win_start = (win_end - timedelta(days=days_limit - 1)) if (days_limit is not None and days_limit > 0) else None
    else:
        if days_limit is not None:
            if days_limit > 0:
                win_end = today_d
                win_start = today_d - timedelta(days=days_limit - 1)
        elif active_days <= 0:
            win_end = today_d
            win_start = today_d - timedelta(days=29)

    if win_start and win_end and win_start > win_end:
        raise ValueError(f"--since ({win_start}) cannot be later than --until ({win_end})")

    if win_start is not None:
        s_iso = win_start.strftime("%Y-%m-%d")
        sorted_days = [d for d in sorted_days if d >= s_iso]
    if win_end is not None:
        e_iso = win_end.strftime("%Y-%m-%d")
        sorted_days = [d for d in sorted_days if d <= e_iso]
    if active_days > 0:
        sorted_days = sorted_days[-active_days:]

    rows = []
    tot = empty_bucket()
    best_bench = None

    for d_str in sorted_days:
        b = days_map[d_str]
        merge_bucket(tot, b)
        s = max(1, b["s"])
        ctx_tot = b["in"] + b["cw"] + b["cr"]
        rate = (b["cr"] / ctx_tot * 100.0) if ctx_tot else 0.0
        unit = b["cost"] / s
        bust_cnt = b["ttl"] + b["sw"]
        p_bust = 35.0 * min(1.0, (bust_cnt / s) / 0.06)
        p_deep = 35.0 * min(1.0, (b["deep"] / s) / 0.55)
        p_unit = 30.0 * min(1.0, max(0.0, unit - 0.03) / 0.14)
        eff = max(8, round(100.0 - p_bust - p_deep - p_unit))
        top_m = max(b["models"].items(), key=lambda kv: kv[1])[0] if b["models"] else "-"
        inp_tok = b["in"] + b["cw"]
        cr_tok = b["cr"]
        out_tok = b["out"]
        tot_tok = inp_tok + cr_tok + out_tok
        row = [
            d_str,
            b["s"],
            round(b["cost"], 2),
            round(unit, 4),
            b["ttl"],
            b["sw"],
            round(b["deep"] / s * 100.0, 1),
            eff,
            top_m,
            inp_tok,
            cr_tok,
            out_tok,
            tot_tok,
        ]
        rows.append(row)
        if b["s"] >= 200 and (best_bench is None or eff > best_bench["eff"]):
            best_bench = {"d": d_str[5:], "eff": eff}

    ts = max(1, tot["s"])
    t_in = tot["in"] + tot["cw"]
    t_cr = tot["cr"]
    t_out = tot["out"]
    t_ctx = t_in + t_cr
    t_cost = max(0.01, tot["cost"])
    un_share = round(tot["un_cost"] / t_cost * 100.0, 1)
    deep_pct = round(tot["deep"] / ts * 100.0, 1)
    bust_cost = round(tot["ttl_cost"] + tot["sw_cost"], 1)
    l3_pct = round(tot["l3"] / ts * 100.0, 1)
    avg_eff = round(sum(r[7] * r[1] for r in rows) / ts) if rows else 0
    est_save_pct = min(45, max(12, round(
        (tot["ttl_cost"] * 0.70 + tot["sw_cost"] * 0.75 + tot["deep_cost"] * 0.28 + tot["out_cost"] * 0.22) / t_cost * 100.0
    ))) if tot["s"] > 0 else 0

    cats_tot = tot.get("cats") or {}
    tot_added = max(1, sum(v[0] for v in cats_tot.values()))
    ctx_items = []
    for ckey, label, color in CTX_CAT_META:
        tok, calls, spikes = cats_tot.get(ckey, [0, 0, 0])
        share = round(tok / tot_added * 100.0, 1)
        avg_k = round(tok / max(1, calls) / 1000.0, 1) if calls > 0 else 0.0
        ctx_items.append([ckey, label, color, tok, share, calls, avg_k, spikes])
    ctx_items.sort(key=lambda x: x[3], reverse=True)

    fr = cats_tot.get("file_read", [0, 0, 0])
    sh = cats_tot.get("shell_log", [0, 0, 0])
    sb = cats_tot.get("sys_base", [0, 0, 0])
    gr = cats_tot.get("search_grep", [0, 0, 0])
    cd = cats_tot.get("code_diff", [0, 0, 0])
    ma = cats_tot.get("mcp_agent", [0, 0, 0])
    sys_convs = max(1, tot.get("sys_convs", 0))

    ctx_summary = {
        "totalAdded": sum(v[0] for v in cats_tot.values()),
        "sysInitAvgK": round(sb[0] / sys_convs / 1000.0, 1) if sb[0] else 0.0,
        "sysShare": round(sb[0] / tot_added * 100.0, 1),
        "sysResTok": tot.get("sys_res", 0),
        "sysResPct": round(tot.get("sys_res", 0) / max(1, t_ctx) * 100.0, 1),
        "readShare": round(fr[0] / tot_added * 100.0, 1),
        "readAvgK": round(fr[0] / max(1, fr[1]) / 1000.0, 1) if fr[1] else 0.0,
        "readSpikes": fr[2],
        "shellShare": round(sh[0] / tot_added * 100.0, 1),
        "shellAvgK": round(sh[0] / max(1, sh[1]) / 1000.0, 1) if sh[1] else 0.0,
        "shellSpikes": sh[2],
        "grepAvgK": round(gr[0] / max(1, gr[1]) / 1000.0, 1) if gr[1] else 0.8,
        "diffSpikes": cd[2],
        "mcpSpikes": ma[2],
        "items": ctx_items,
    }

    return {
        "rows": rows,
        "bench": best_bench,
        "ctx": ctx_summary,
        "kpi": {
            "days": len(rows),
            "steps": tot["s"],
            "inTok": t_in,
            "crTok": t_cr,
            "outTok": t_out,
            "tokens": t_ctx + t_out,
            "cacheRate": round((t_cr / t_ctx * 100.0) if t_ctx else 0.0, 2),
            "cost": round(tot["cost"], 2),
            "unitCost": round(tot["cost"] / ts, 4),
            "unShare": un_share,
            "unCost": round(tot["un_cost"], 1),
            "bustSteps": tot["ttl"] + tot["sw"],
            "bustCost": bust_cost,
            "ttlCost": round(tot["ttl_cost"], 1),
            "swCost": round(tot["sw_cost"], 1),
            "deepPct": deep_pct,
            "deepCost": round(tot["deep_cost"], 1),
            "outCost": round(tot["out_cost"], 1),
            "l3Pct": l3_pct,
            "savePct": est_save_pct,
            "saveUsd": round(tot["cost"] * est_save_pct / 100.0, 1),
            "avgEff": avg_eff,
            "latestEff": rows[-1][7] if rows else 0,
            "startDate": rows[0][0] if rows else "-",
            "latestDate": rows[-1][0] if rows else "-",
            "winStart": win_start.strftime("%Y-%m-%d") if win_start else (rows[0][0] if rows else "-"),
            "winEnd": win_end.strftime("%Y-%m-%d") if win_end else (rows[-1][0] if rows else "-"),
            "latestCost": rows[-1][2] if rows else 0.0,
        },
    }


# ---------------------------------------------------------------------------
# Cross-Platform Adaptive HTML Generator
# ---------------------------------------------------------------------------

HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Token Pulse · Efficiency &amp; Context Monitor</title>
  <script src="https://www.gstatic.com/antigravity/web/dev/tailwindcss.min.js"></script>
  <style id="standalone-fallback">
    code { color: var(--code-foreground); }
  </style>
</head>
<body class="bg-transparent text-[var(--foreground)] antialiased p-0 m-0 select-none">
  <div id="root-wrap" class="py-2 px-1 space-y-2">
    <div class="grid grid-cols-4 gap-2 pb-2 border-b border-[var(--card-border)]" id="kpi-strip"></div>

    <!-- Executive Summary Banner -->
    <div id="summary-banner" class="rounded border border-[var(--card-border)] border-l-2 border-l-[var(--primary)] bg-[var(--card)] px-2.5 py-1.5 text-xs leading-relaxed space-y-0.5"></div>

    <div class="flex flex-wrap items-center justify-between gap-2 text-xs">
      <div class="inline-flex flex-wrap rounded-md border border-[var(--card-border)] bg-[var(--card)] p-0.5 gap-0.5" id="mode-tabs">
        <button type="button" data-mode="ctx" class="px-2 py-1 rounded font-medium transition-colors"></button>
        <button type="button" data-mode="audit" class="px-2 py-1 rounded font-medium transition-colors"></button>
        <button type="button" data-mode="eff" class="px-2 py-1 rounded font-medium transition-colors"></button>
        <button type="button" data-mode="cost" class="px-2 py-1 rounded font-medium transition-colors"></button>
        <button type="button" data-mode="unit" class="px-2 py-1 rounded font-medium transition-colors"></button>
        <button type="button" data-mode="table" class="px-2 py-1 rounded font-medium transition-colors"></button>
      </div>
      <div class="inline-flex items-center gap-1.5">
        <span id="host-badge" class="px-2 py-1 rounded border border-[var(--card-border)] bg-[var(--card)] text-[var(--muted-foreground)] font-mono"></span>
        <button type="button" id="lang-btn" class="px-2 py-1 rounded border border-[var(--card-border)] bg-[var(--card)] text-[var(--foreground)] font-mono font-medium cursor-pointer"></button>
      </div>
    </div>

    <div id="ctx-panel" class="grid grid-cols-12 gap-2.5"></div>
    <div id="audit-panel" class="hidden grid grid-cols-12 gap-2.5"></div>
    <div id="inspector" class="hidden flex-wrap items-center justify-between gap-2 px-2.5 py-1.5 rounded border border-[var(--card-border)] bg-[var(--card)] text-xs font-mono tabular-nums"></div>

    <div id="chart-panel" class="hidden space-y-1.5">
      <div class="relative w-full">
        <svg id="svg-chart" viewBox="0 0 740 185" class="w-full h-[185px] overflow-visible"></svg>
      </div>
      <div id="legend-bar" class="flex flex-wrap items-center justify-between gap-2 pt-1 border-t border-[var(--card-border)] text-xs text-[var(--muted-foreground)]"></div>
    </div>

    <div id="table-panel" class="hidden space-y-1.5">
      <div class="flex items-center justify-between text-xs">
        <span id="table-note" class="text-[var(--muted-foreground)]"></span>
        <button type="button" id="toggle-all-rows" class="px-2 py-0.5 rounded border border-[var(--card-border)] bg-[var(--card)] text-[var(--foreground)]"></button>
      </div>
      <div class="max-h-[190px] overflow-auto rounded border border-[var(--card-border)]">
        <table class="w-full text-xs font-mono tabular-nums border-collapse whitespace-nowrap">
          <thead id="table-head" class="sticky top-0 z-10 bg-[var(--card)] border-b border-[var(--card-border)] text-[var(--muted-foreground)]"></thead>
          <tbody id="table-body" class="divide-y divide-[var(--card-border)]"></tbody>
          <tfoot id="table-foot" class="sticky bottom-0 z-10 bg-[var(--card)] border-t border-[var(--card-border)] font-semibold"></tfoot>
        </table>
      </div>
    </div>
  </div>

  <script>
    (function ensureStandaloneTheme() {
      const probe = getComputedStyle(document.documentElement).getPropertyValue('--foreground').trim();
      if (!probe) {
        document.getElementById('standalone-fallback').textContent += `
          :root {
            --background: #0b0e14; --card: #131722; --card-border: #252b3b; --border: #252b3b;
            --foreground: #e6e9f0; --muted-foreground: #8f96a8; --code-foreground: #93c5fd;
            --primary: #3b82f6; --primary-foreground: #ffffff;
            --secondary: #232836; --secondary-foreground: #e6e9f0;
            --success: #22c55e; --warning: #f59e0b; --error: #ef4444;
            --chart-1: #3b82f6; --chart-2: #14b8a6; --chart-3: #8b5cf6; --chart-4: #ec4899;
          }
          body { background: var(--background) !important; font-family: -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", Roboto, sans-serif; }
          #root-wrap { max-width: 940px; margin: 16px auto; padding: 14px 18px; background: var(--card); border: 1px solid var(--card-border); border-radius: 10px; box-shadow: 0 12px 32px rgba(0,0,0,0.35); }
        `;
      }
    })();

    const DATA = __PAYLOAD_JSON__;
    const S = DATA.summary;
    S.rows = S.rows.map(a => ({
      d: a[0].slice(5), full: a[0], s: a[1], cost: a[2], unit: a[3],
      ttl: a[4], sw: a[5], deepPct: a[6], eff: a[7], top: a[8],
      inp: a[9], cr: a[10], out: a[11], tot: a[12]
    }));

    const initLang = DATA.lang === "en" || DATA.lang === "zh"
      ? DATA.lang
      : ((navigator.language || "").toLowerCase().startsWith("zh") ? "zh" : "en");
    const validModes = ["ctx", "audit", "eff", "cost", "unit", "table"];
    const initMode = validModes.includes(DATA.mode) ? DATA.mode : "ctx";
    let state = { mode: initMode, lang: initLang, pinnedIdx: null, hoverIdx: -1, showAllTable: false };

    const CAT_EN = {
      file_read: "File & Code Reads",
      shell_log: "Shell & Build Logs",
      sys_base: "System · Rules · Skills Base",
      code_diff: "Code Edits & Patches",
      mcp_agent: "MCP · Subagents · Web",
      chat_media: "Chat & Multimodal Media",
      search_grep: "Grep & Index Search"
    };
    const TAB_LBL = {
      en: { ctx: "Context Load", audit: "Cache & Leaks", eff: "Efficiency", cost: "Daily Cost", unit: "Unit Cost", table: "Ledger" },
      zh: { ctx: "窗口数据", audit: "计费漏损", eff: "能效分", cost: "每日费用", unit: "单步均费", table: "明细表" }
    };

    const fmtTok = (n) => {
      if (state.lang === "en") {
        if (n >= 1e9) return (n / 1e9).toFixed(2) + "B";
        if (n >= 1e6) return (n / 1e6).toFixed(n >= 1e8 ? 0 : 1) + "M";
        if (n >= 1e3) return (n / 1e3).toFixed(1) + "K";
        return n.toLocaleString();
      }
      if (n >= 1e8) return (n / 1e8).toFixed(2) + "亿";
      if (n >= 1e4) return (n / 1e4).toFixed(n >= 1e6 ? 0 : 1) + "万";
      return n.toLocaleString();
    };
    const catName = (ckey, zhLbl) => state.lang === "en" ? (CAT_EN[ckey] || ckey) : zhLbl;
    const scoreColor = (s) => s >= 75 ? "var(--success)" : (s >= 58 ? "var(--warning)" : "var(--error)");

    const fmtShortD = (s) => (s && s.length >= 10) ? s.slice(5) : (s || "-");

    function renderKPIs() {
      const k = S.kpi, b = S.bench, c = S.ctx, en = state.lang === "en";
      const ws = k.winStart || k.startDate, we = k.winEnd || k.latestDate;
      const winSpan = (ws && ws !== "-") ? (ws === we ? fmtShortD(ws) : `${fmtShortD(ws)}~${fmtShortD(we)}`) : "-";
      const benchTxt = b ? (en ? `Best ${b.d}: ${b.eff}` : `标杆${b.d}: ${b.eff}分`) : (en ? `Avg ${k.avgEff}` : `均值 ${k.avgEff}分`);
      const statusLbl = k.latestEff >= 75 ? (en ? "Healthy" : "健康") : (k.latestEff >= 58 ? (en ? "Watch" : "亚健康") : (en ? "Alert" : "低效告警"));
      document.getElementById("host-badge").textContent = en ? `${DATA.meta.name} · ${winSpan} (${k.days} active d)` : `${DATA.meta.name} · ${winSpan} (${k.days}活跃日)`;
      document.getElementById("lang-btn").textContent = en ? "中文" : "EN";
      document.getElementById("kpi-strip").innerHTML = `
        <div class="pr-2 border-r border-[var(--card-border)]">
          <div class="text-xs text-[var(--muted-foreground)] flex items-center justify-between">
            <span>${en ? `Efficiency (${fmtShortD(k.latestDate)})` : `最新能效 (${fmtShortD(k.latestDate)})`}</span>
            <span class="px-1.5 py-0.5 rounded bg-[var(--card)] font-medium" style="color:${scoreColor(k.latestEff)}">${statusLbl}</span>
          </div>
          <div class="mt-0.5 flex items-baseline gap-1.5">
            <span class="text-base font-semibold font-mono tabular-nums">${k.latestEff}<span class="text-xs font-normal text-[var(--muted-foreground)]">/100</span></span>
            <span class="text-xs text-[var(--muted-foreground)] font-mono tabular-nums">${benchTxt}</span>
          </div>
        </div>
        <div class="px-1 border-r border-[var(--card-border)]">
          <div class="text-xs text-[var(--muted-foreground)] flex items-center justify-between">
            <span>${en ? "Total Throughput" : "Token 总吞吐"}</span>
            <span class="font-mono tabular-nums">${en ? `Cache ${k.cacheRate}%` : `缓存 ${k.cacheRate}%`}</span>
          </div>
          <div class="mt-0.5 flex items-baseline gap-1.5">
            <span class="text-base font-semibold font-mono tabular-nums">${fmtTok(k.tokens)}</span>
            <span class="text-xs text-[var(--muted-foreground)] font-mono tabular-nums">${en ? `Out ${fmtTok(k.outTok)}` : `出 ${fmtTok(k.outTok)}`}</span>
          </div>
        </div>
        <div class="px-1 border-r border-[var(--card-border)]">
          <div class="text-xs text-[var(--muted-foreground)] flex items-center justify-between">
            <span>${en ? "Uncached / Deep ≥160K" : "未命中费比 / 深水率"}</span>
            <span class="text-[var(--warning)] font-mono">${en ? "Goal &lt;30%/≤15%" : "目标 &lt;30%/≤15%"}</span>
          </div>
          <div class="mt-0.5 flex items-baseline gap-1.5">
            <span class="text-base font-semibold font-mono tabular-nums">${k.unShare}%</span>
            <span class="text-xs text-[var(--muted-foreground)] font-mono tabular-nums">${en ? `Deep ${k.deepPct}%` : `深水 ${k.deepPct}%`}</span>
          </div>
        </div>
        <div class="pl-1">
          <div class="text-xs text-[var(--muted-foreground)] flex items-center justify-between">
            <span>${en ? "API Equiv & Savings" : "区间等效与可省"}</span>
            <span class="font-mono tabular-nums">${en ? `${k.steps.toLocaleString()} steps` : `${k.steps.toLocaleString()}步`}</span>
          </div>
          <div class="mt-0.5 flex items-baseline gap-1.5">
            <span class="text-base font-semibold font-mono tabular-nums">$${k.cost.toFixed(0)}</span>
            <span class="text-xs text-[var(--success)] font-mono tabular-nums font-medium">${en ? `Save ~${k.savePct}%` : `可省~${k.savePct}%`}</span>
          </div>
        </div>
      `;

      const dailyAvg = (k.cost / Math.max(1, k.days)).toFixed(1);
      const top3 = (c.items || []).slice(0, 3).map(x => `${catName(x[0], x[1])} <span class="font-mono text-[var(--foreground)]">${x[4]}%</span>`).join(" · ");
      if (en) {
        let bEn = `weighted efficiency avg ${k.avgEff}/100`;
        if (k.unShare >= 35 && k.unShare >= k.deepPct) {
          bEn = `primary billing leak is <strong>uncached input &amp; cache busts</strong> (${k.unShare}% of cost, ${k.bustSteps} breaks = $${k.bustCost})`;
        } else if (k.deepPct >= 25) {
          bEn = `primary billing leak is <strong>≥160K deep-context drag</strong> (${k.deepPct}% of steps = $${k.deepCost})`;
        }
        document.getElementById("summary-banner").innerHTML = `
          <div>
            <span class="font-semibold text-[var(--foreground)]">📊 Executive Summary (${winSpan}):</span>
            <span class="text-[var(--muted-foreground)]"><strong class="text-[var(--foreground)] font-mono">${k.steps.toLocaleString()}</strong> steps, <strong class="text-[var(--foreground)] font-mono">${fmtTok(k.tokens)}</strong> total (In <span class="font-mono text-[var(--foreground)]">${fmtTok(k.inTok)}</span> · Cache <span class="font-mono text-[var(--foreground)]">${fmtTok(k.crTok)}</span> · Out <span class="font-mono text-[var(--foreground)]">${fmtTok(k.outTok)}</span>), API-equiv <strong class="text-[var(--foreground)] font-mono">$${k.cost.toFixed(2)}</strong> ($${dailyAvg}/day · $${k.unitCost.toFixed(4)}/step).</span>
          </div>
          <div class="text-[var(--muted-foreground)]">
            <span class="font-semibold text-[var(--foreground)]">🧬 Context Profile &amp; Audit:</span> Top window loads: ${top3}; Turn-1 base <strong class="text-[var(--foreground)] font-mono">${c.sysInitAvgK}K</strong> (resident across <strong class="text-[var(--foreground)] font-mono">${c.sysResPct}%</strong> of all ctx); ${bEn} — est. savings <strong class="text-[var(--success)] font-mono">~${k.savePct}% ($${k.saveUsd})</strong>.
          </div>
        `;
      } else {
        let bottleneck = `计费能效均值 ${k.avgEff}分`;
        if (k.unShare >= 35 && k.unShare >= k.deepPct) {
          bottleneck = `计费侧受<strong>未命中与缓存破损</strong>拖累（占费 ${k.unShare}%，${k.bustSteps} 次断档/切模损耗 $${k.bustCost}）`;
        } else if (k.deepPct >= 25) {
          bottleneck = `计费侧受<strong>≥160K 深水拖尾</strong>拖累（${k.deepPct}% 步耗 $${k.deepCost}）`;
        }
        document.getElementById("summary-banner").innerHTML = `
          <div>
            <span class="font-semibold text-[var(--foreground)]">📊 区间总结（${winSpan}）：</span>
            <span class="text-[var(--muted-foreground)]">共 <strong class="text-[var(--foreground)] font-mono">${k.steps.toLocaleString()}</strong> 步，总量 <strong class="text-[var(--foreground)] font-mono">${fmtTok(k.tokens)}</strong>（输入 <span class="font-mono text-[var(--foreground)]">${fmtTok(k.inTok)}</span> · 缓存 <span class="font-mono text-[var(--foreground)]">${fmtTok(k.crTok)}</span> · 输出 <span class="font-mono text-[var(--foreground)]">${fmtTok(k.outTok)}</span>），等效 <strong class="text-[var(--foreground)] font-mono">$${k.cost.toFixed(2)}</strong>（日均 $${dailyAvg} · 单步 $${k.unitCost.toFixed(4)}）。</span>
          </div>
          <div class="text-[var(--muted-foreground)]">
            <span class="font-semibold text-[var(--foreground)]">🧬 窗口构成与诊断：</span>新增入窗前三为 ${top3}，首轮底座均 <strong class="text-[var(--foreground)] font-mono">${c.sysInitAvgK}K</strong>（复利驻留占全窗 <strong class="text-[var(--foreground)] font-mono">${c.sysResPct}%</strong>）；${bottleneck}，预计可省 <strong class="text-[var(--success)] font-mono">~${k.savePct}% ($${k.saveUsd})</strong>。
          </div>
        `;
      }
    }

    function buildCtxTips(host, c) {
      const en = state.lang === "en";
      if (en) {
        const readTool = host === "claude"
          ? "<code>Grep</code> + sliced <code>Read(offset/limit ≤120)</code>"
          : (host === "codex" ? "<code>rg -n</code> + sliced <code>sed -n 'L1,L2p'</code>" : "<code>grep</code> + sliced <code>read_file(StartLine/EndLine)</code>");
        const sysTarget = host === "claude"
          ? "<code>CLAUDE.md</code> &amp; always-on MCP schemas"
          : (host === "codex" ? "<code>AGENTS.md</code> &amp; resident MCP servers" : "<code>GEMINI.md</code> &amp; eager MCP plugins");
        const subTool = host === "claude"
          ? "minimal <code>Edit</code> + <code>Task</code> subagents"
          : (host === "codex" ? "minimal <code>apply_patch</code> + <code>spawn_agent</code>" : "minimal <code>edit_file</code> + <code>research/browser</code> subagents");

        const coreEn = [
          {
            w: c.readShare,
            title: `Slice File Reads (${c.readShare}% of load · ${c.readSpikes} spikes >8K)`,
            body: `Reads average <code>${c.readAvgK}K/call</code>; locate lines via ${readTool} first (Grep averages only <code>${c.grepAvgK}K</code>) instead of full-file dumps.`
          },
          {
            w: c.shellShare,
            title: `Cap Shell & Build Logs (${c.shellShare}% · ${c.shellSpikes} spikes >8K)`,
            body: `Run tests/builds with <code>--quiet</code> / <code>--tb=short</code> / <code>| tail -n 60</code>; validate large artifacts via <code>diff/wc</code> instead of <code>cat</code>.`
          },
          {
            w: Math.max(c.sysShare, c.sysResPct * 0.85),
            title: `Trim Resident Base (Turn-1 ${c.sysInitAvgK}K · ${c.sysResPct}% of all ctx)`,
            body: `Turn-1 base overhead compounds on every step; prune idle ${sysTarget} and move long guides into on-demand <code>SKILL.md</code> files.`
          }
        ].sort((a, b) => b.w - a.w);
        coreEn.push({
          w: 0,
          title: `Isolate Patches, MCP & Media (${c.diffSpikes + c.mcpSpikes} spikes >8K)`,
          body: `Use ${subTool} rather than full-file rewrites; isolate DOM snapshots, screenshots, and ≥5-file searches inside subagents.`
        });
        const colors = ["var(--error)", "var(--warning)", "var(--chart-3)", "var(--foreground)"];
        return coreEn.map((item, i) => [`P${i} · ${item.title}`, colors[i], item.body]);
      }

      const readTool = host === "claude"
        ? "<code>Grep</code> 定行号 + <code>Read(offset/limit)</code> 切片 ≤120行"
        : (host === "codex" ? "<code>rg -n</code> 定行号 + <code>sed -n 'L1,L2p'</code> 切片" : "<code>grep</code> 定行号 + <code>read_file(StartLine/EndLine)</code> 切片 ≤120行");
      const sysTarget = host === "claude"
        ? "<code>CLAUDE.md</code> 与常驻 MCP 工具"
        : (host === "codex" ? "<code>AGENTS.md</code> 与常驻 MCP Server" : "<code>GEMINI.md</code> 与低频 Eager MCP 插件");
      const subTool = host === "claude"
        ? "局部 <code>Edit</code> + <code>Task</code> 轻量窗口"
        : (host === "codex" ? "最小 <code>apply_patch</code> + <code>spawn_agent</code>" : "最小块 <code>edit_file</code> + <code>research/browser</code> 子代理");

      const core = [
        {
          w: c.readShare,
          title: `文件读取瘦身（占入窗 ${c.readShare}% · ${c.readSpikes}次 >8K）`,
          body: `实测读文件均耗 <code>${c.readAvgK}K/次</code>；强制先用 ${readTool}（实测 Grep 均耗仅 <code>${c.grepAvgK}K</code>），严禁整文件盲读。`
        },
        {
          w: c.shellShare,
          title: `终端日志截流（占入窗 ${c.shellShare}% · ${c.shellSpikes}次 >8K）`,
          body: `单测与构建加 <code>--quiet</code> / <code>--tb=short</code> / <code>| tail -n 60</code>；大产物落盘后用 <code>diff/wc</code> 校验，禁 <code>cat</code> 全量打印。`
        },
        {
          w: Math.max(c.sysShare, c.sysResPct * 0.85),
          title: `系统底座减重（首轮 ${c.sysInitAvgK}K · 常驻占全窗 ${c.sysResPct}%）`,
          body: `首轮底座在每步对话被重复计费；停用非必需 ${sysTarget}，将长规范拆为按需读取的 <code>SKILL.md</code>。`
        }
      ].sort((a, b) => b.w - a.w);

      core.push({
        w: 0,
        title: `补丁·MCP·多模态隔离（${c.diffSpikes + c.mcpSpikes}次 >8K 激增）`,
        body: `采用 ${subTool} 替代整文件重写回显；网页快照、大图与跨 ≥5 文件探索隔离在子代理，主窗只收结论。`
      });

      const colors = ["var(--error)", "var(--warning)", "var(--chart-3)", "var(--foreground)"];
      return core.map((item, i) => [`P${i} · ${item.title}`, colors[i], item.body]);
    }

    function renderCtx() {
      const c = S.ctx, en = state.lang === "en";
      const items = c.items || [];
      const maxShare = Math.max(25, items.length ? items[0][4] : 40);
      const barsHtml = items.map(it => {
        const [ckey, label, color, tok, share, calls, avgK, spikes] = it;
        const dispLbl = catName(ckey, label);
        const unitTxt = ckey === "sys_base" ? (en ? `${avgK}K/sess` : `${avgK}K/会话`) : (en ? `${avgK}K/call` : `${avgK}K/次`);
        let badge = "";
        if (spikes > 0) {
          badge = `<span class="px-1 rounded bg-[var(--background)] text-[var(--error)]">&gt;8K×${spikes}</span>`;
        } else if (ckey === "search_grep" && calls > 0) {
          badge = `<span class="px-1 rounded bg-[var(--background)] text-[var(--success)]">${en ? "0 spikes" : "0爆窗"}</span>`;
        }
        const wPct = Math.max(3, Math.min(100, Math.round((share / maxShare) * 100)));
        const tip = en
          ? `Added ${fmtTok(tok)} (${tok.toLocaleString()} tok) · ${calls.toLocaleString()} calls · ${spikes} spikes >8K`
          : `累计新增入窗 ${fmtTok(tok)} (${tok.toLocaleString()} tok) · 调用 ${calls.toLocaleString()} 次 · 单步>8K激增 ${spikes} 次`;
        return `
          <div title="${tip}">
            <div class="flex items-center justify-between gap-1 mb-0.5">
              <span class="truncate font-sans text-[var(--foreground)]">${dispLbl}</span>
              <span class="flex items-center gap-1 shrink-0 text-[var(--muted-foreground)]">
                <strong class="text-[var(--foreground)]">${share}%</strong>
                <span>(${unitTxt})</span>
                ${badge}
              </span>
            </div>
            <div class="w-full h-1.5 rounded bg-[var(--background)] overflow-hidden">
              <div style="width:${wPct}%;background:${color}" class="h-full rounded"></div>
            </div>
          </div>
        `;
      }).join("");

      const ctxTips = buildCtxTips(DATA.host, c).map((t, idx) => `
        <div class="${idx < 3 ? 'pb-1 border-b border-[var(--card-border)]' : ''}">
          <div class="font-semibold" style="color:${t[1]}">${t[0]}</div>
          <p class="text-[var(--muted-foreground)] leading-snug mt-0.5">${t[2]}</p>
        </div>
      `).join("");

      document.getElementById("ctx-panel").innerHTML = `
        <div class="col-span-5 rounded border border-[var(--card-border)] bg-[var(--card)] p-2.5 space-y-1.5">
          <div class="flex items-center justify-between text-xs pb-1 border-b border-[var(--card-border)]">
            <span class="font-semibold">${en ? "Context Window Payload Share" : "窗口加载数据类型占比"}</span>
            <span class="text-[var(--muted-foreground)] font-mono">${en ? `Resident ${c.sysResPct}%` : `常驻底座占窗 ${c.sysResPct}%`}</span>
          </div>
          <div class="space-y-1 text-xs font-mono tabular-nums">
            ${barsHtml}
          </div>
        </div>
        <div class="col-span-7 rounded border border-[var(--card-border)] bg-[var(--card)] p-2.5 space-y-1 text-xs">
          <div class="flex items-center justify-between pb-1 border-b border-[var(--card-border)]">
            <span class="font-semibold">${en ? "Targeted Context Slimming Prescriptions" : "上下文窗口靶向瘦身建议"}</span>
            <span class="text-[var(--success)] font-mono">${en ? `Grep ${c.grepAvgK}K vs Read ${c.readAvgK}K` : `Grep ${c.grepAvgK}K vs 读文件 ${c.readAvgK}K`}</span>
          </div>
          ${ctxTips}
        </div>
      `;
    }

    function renderAudit() {
      const k = S.kpi, en = state.lang === "en";
      const bustPct = Math.min(100, Math.round((k.bustCost / Math.max(1, k.cost)) * 100));
      const deepCostPct = Math.min(100, Math.round((k.deepCost / Math.max(1, k.cost)) * 100));
      const outCostPct = Math.min(100, Math.round((k.outCost / Math.max(1, k.cost)) * 100));
      const tipSrc = en && DATA.meta.tips_en ? DATA.meta.tips_en : DATA.meta.tips;
      const tipsHtml = tipSrc.map((t, idx) => `
        <div class="flex items-start justify-between gap-2 ${idx < 2 ? 'pb-1.5 border-b border-[var(--card-border)]' : ''}">
          <div>
            <span class="font-semibold" style="color:${t[1]}">${t[0]}</span>
            <p class="text-[var(--muted-foreground)] leading-snug mt-0.5">${t[2]}</p>
          </div>
        </div>
      `).join("");

      document.getElementById("audit-panel").innerHTML = `
        <div class="col-span-5 rounded border border-[var(--card-border)] bg-[var(--card)] p-2.5 space-y-2">
          <div class="flex items-center justify-between text-xs">
            <span class="font-semibold">${en ? "Billing Leak Attribution" : "本端成本漏损归因"}</span>
            <span class="text-[var(--muted-foreground)] font-mono">${en ? `In ${fmtTok(k.inTok)} · Cache ${fmtTok(k.crTok)}` : `入 ${fmtTok(k.inTok)} · 缓 ${fmtTok(k.crTok)}`}</span>
          </div>
          <div class="space-y-1.5 pt-0.5 text-xs font-mono tabular-nums">
            <div>
              <div class="flex justify-between mb-0.5">
                <span>${en ? `1. Cache Bust Rebuilds (${k.bustSteps})` : `1. 缓存破损重算 (${k.bustSteps}步)`}</span>
                <span class="text-[var(--error)] font-semibold">$${k.bustCost} (${bustPct}%)</span>
              </div>
              <div class="w-full h-2 rounded bg-[var(--background)] overflow-hidden flex">
                <div style="width:${Math.max(8, bustPct)}%;background:var(--error)"></div>
              </div>
              <div class="flex justify-between text-[var(--muted-foreground)] mt-0.5 font-sans">
                <span>${en ? `&gt;5m TTL $${k.ttlCost}` : `&gt;5m断档 $${k.ttlCost}`}</span>
                <span>${en ? `Model/Rewind $${k.swCost}` : `切模/重绕 $${k.swCost}`}</span>
              </div>
            </div>
            <div>
              <div class="flex justify-between mb-0.5">
                <span>${en ? `2. ≥160K Deep Drag (${k.deepPct}%)` : `2. ≥160K 深水拖尾 (${k.deepPct}%步)`}</span>
                <span class="text-[var(--warning)] font-semibold">$${k.deepCost} (${deepCostPct}%)</span>
              </div>
              <div class="w-full h-2 rounded bg-[var(--background)] overflow-hidden">
                <div style="width:${Math.max(8, deepCostPct)}%;background:var(--warning)" class="h-full"></div>
              </div>
            </div>
            <div>
              <div class="flex justify-between mb-0.5">
                <span>${en ? "3. Output & Tier Mix" : "3. 输出思考与模型分级"}</span>
                <span>$${k.outCost} (${outCostPct}%)</span>
              </div>
              <div class="w-full h-2 rounded bg-[var(--background)] overflow-hidden">
                <div style="width:${Math.max(8, outCostPct)}%;background:var(--chart-1)" class="h-full"></div>
              </div>
              <div class="flex justify-between text-[var(--muted-foreground)] mt-0.5 font-sans">
                <span>${en ? `Lightweight tier ${k.l3Pct}%` : `轻量/Medium 占比 ${k.l3Pct}%`}</span>
                <span>${en ? "Goal ≥35%" : "目标 ≥35%"}</span>
              </div>
            </div>
          </div>
        </div>

        <div class="col-span-7 rounded border border-[var(--card-border)] bg-[var(--card)] p-2.5 space-y-1.5 text-xs">
          <div class="flex items-center justify-between pb-1 border-b border-[var(--card-border)]">
            <span class="font-semibold">${en ? `${DATA.meta.name} Caching Playbook` : `${DATA.meta.name} 持续优化处方`}</span>
            <span class="text-[var(--success)] font-mono font-semibold">${en ? `Est. Save ~${k.savePct}% ($${k.saveUsd})` : `预计可省 ~${k.savePct}% ($${k.saveUsd})`}</span>
          </div>
          ${tipsHtml}
        </div>
      `;
    }

    function renderInspector() {
      if (state.mode === "audit" || state.mode === "ctx") return;
      const rows = S.rows, en = state.lang === "en";
      if (!rows.length) {
        document.getElementById("inspector").innerHTML = `<span>${en ? "No local records found" : "当前端暂无记录"}</span>`;
        return;
      }
      const idx = state.pinnedIdx !== null && rows[state.pinnedIdx] ? state.pinnedIdx : (rows[state.hoverIdx] ? state.hoverIdx : rows.length - 1);
      const r = rows[idx];
      const pinTag = state.pinnedIdx !== null
        ? `<button type="button" id="unpin-btn" class="px-1.5 py-0.5 rounded bg-[var(--secondary)] text-[var(--secondary-foreground)]">${en ? "Pinned · Unlock" : "已锁定 · 解锁"}</button>`
        : `<span class="text-[var(--muted-foreground)]">${en ? "Hover to inspect · Click to pin" : "悬停检视 · 点击锁定"}</span>`;

      document.getElementById("inspector").innerHTML = `
        <div class="flex flex-wrap items-center gap-2">
          <span class="font-semibold">${r.full}</span>
          <span class="px-1.5 py-0.5 rounded border border-[var(--card-border)]" style="color:${scoreColor(r.eff)}">${en ? `Score ${r.eff}` : `能效 ${r.eff}分`}</span>
          <span class="text-[var(--muted-foreground)]">${r.top}</span>
        </div>
        <div class="flex flex-wrap items-center gap-2">
          <span>${en ? "Total" : "总量"} <strong>${fmtTok(r.tot)}</strong> <span class="text-[var(--muted-foreground)]">(${fmtTok(r.inp)}/${fmtTok(r.cr)}/${fmtTok(r.out)})</span></span>
          <span>${en ? "Busts" : "破损"} <strong style="color:${(r.ttl+r.sw) >= 35 ? 'var(--error)' : 'inherit'}">${r.ttl + r.sw}</strong></span>
          <span>${en ? "Cost" : "费用"} <strong>$${r.cost.toFixed(2)}</strong></span>
          ${pinTag}
        </div>
      `;
      const unpin = document.getElementById("unpin-btn");
      if (unpin) unpin.onclick = () => { state.pinnedIdx = null; render(); };
    }

    function renderChart() {
      const svg = document.getElementById("svg-chart");
      const rows = S.rows;
      if (!rows.length) { svg.innerHTML = ""; return; }
      const W = 740, H = 185, padL = 48, padR = 14, padT = 14, padB = 24;
      const plotW = W - padL - padR, plotH = H - padT - padB;
      const n = rows.length, slotW = plotW / n;
      const barW = Math.min(24, Math.max(8, slotW * 0.66));

      const en = state.lang === "en";
      let maxY = 100, yFmt = v => en ? String(Math.round(v)) : Math.round(v) + "分", alertY = 75, alertLbl = en ? "Healthy 75" : "健康线 75分", alertCol = "var(--success)";
      if (state.mode === "cost") {
        const peak = Math.max(40, ...rows.map(r => r.cost));
        maxY = Math.ceil(peak / 40) * 40;
        yFmt = v => "$" + Math.round(v);
        alertY = Math.round(maxY * 0.5);
        alertLbl = (en ? "High $" : "高负载 $") + alertY;
        alertCol = "var(--warning)";
      } else if (state.mode === "unit") {
        const peakU = Math.max(0.12, ...rows.map(r => r.unit));
        maxY = Math.min(0.60, Math.ceil(peakU * 20) / 20);
        yFmt = v => "$" + v.toFixed(2);
        alertY = 0.08;
        alertLbl = en ? "Spike $0.08" : "异动线 $0.08";
        alertCol = "var(--error)";
      }

      const yPos = v => padT + plotH - Math.min(1, Math.max(0, v / maxY)) * plotH;
      const selIdx = state.pinnedIdx !== null && rows[state.pinnedIdx] ? state.pinnedIdx : (rows[state.hoverIdx] ? state.hoverIdx : rows.length - 1);

      let out = "";
      for (let i = 0; i <= 4; i++) {
        const val = (maxY / 4) * i, y = yPos(val);
        out += `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="var(--card-border)" stroke-width="1" />`;
        out += `<text x="${padL - 6}" y="${y + 4}" text-anchor="end" font-size="12" fill="var(--muted-foreground)" font-family="ui-monospace, monospace">${yFmt(val)}</text>`;
      }

      if (alertY < maxY) {
        const ay = yPos(alertY);
        out += `<line x1="${padL}" y1="${ay}" x2="${W - padR}" y2="${ay}" stroke="${alertCol}" stroke-width="1" stroke-dasharray="4 3" opacity="0.9" />`;
        out += `<text x="${W - padR - 2}" y="${ay - 4}" text-anchor="end" font-size="12" fill="${alertCol}">${alertLbl}</text>`;
      }

      rows.forEach((r, i) => {
        const cx = padL + slotW * i + slotW / 2, bx = cx - barW / 2, isSel = i === selIdx;
        if (isSel) out += `<rect x="${padL + slotW * i + 1}" y="${padT}" width="${slotW - 2}" height="${plotH}" rx="3" fill="var(--card)" opacity="0.85" />`;

        if (state.mode === "eff") {
          const bh = Math.max(3, (r.eff / maxY) * plotH), by = padT + plotH - bh;
          out += `<rect x="${bx}" y="${by}" width="${barW}" height="${bh}" rx="2" fill="${r.s < 20 ? 'var(--muted-foreground)' : scoreColor(r.eff)}" opacity="${isSel ? 1 : (r.s < 20 ? 0.35 : 0.86)}" />`;
        } else {
          const val = state.mode === "cost" ? r.cost : Math.min(maxY, r.unit);
          const bh = Math.max(2, (val / maxY) * plotH), by = padT + plotH - bh;
          const fill = state.mode === "cost" ? (r.cost >= alertY ? "var(--warning)" : "var(--chart-1)") : (r.unit >= 0.08 ? "var(--error)" : "var(--chart-2)");
          out += `<rect x="${bx}" y="${by}" width="${barW}" height="${bh}" rx="2" fill="${fill}" opacity="${isSel ? 1 : 0.86}" />`;
        }

        const step = Math.max(1, Math.ceil(n / 9));
        if (i === 0 || i === n - 1 || i % step === 0) {
          out += `<text x="${cx}" y="${H - 5}" text-anchor="middle" font-size="12" fill="${isSel ? 'var(--foreground)' : 'var(--muted-foreground)'}" font-weight="${isSel ? '600' : '400'}" font-family="ui-monospace, monospace">${r.d}</text>`;
        }
        out += `<rect data-idx="${i}" x="${padL + slotW * i}" y="${padT}" width="${slotW}" height="${plotH + padB}" fill="transparent" class="cursor-pointer" />`;
      });

      svg.innerHTML = out;
      svg.querySelectorAll("rect[data-idx]").forEach(el => {
        const idx = Number(el.dataset.idx);
        el.onmouseenter = () => { state.hoverIdx = idx; renderInspector(); renderChart(); };
        el.onclick = () => { state.pinnedIdx = state.pinnedIdx === idx ? null : idx; state.hoverIdx = idx; render(); };
      });

      document.getElementById("legend-bar").innerHTML = en
        ? `<span>Generated: ${DATA.generated_at} · Hover bars to inspect, click to pin</span><span>Basis: Calibrated API-equivalent list rates ($0 in-quota cash)</span>`
        : `<span>生成时间：${DATA.generated_at} · 悬停检视明细，点击柱体锁定</span><span>口径：API刊例等效估值（订阅配额内现金支出 $0）</span>`;
    }

    function renderTable() {
      const k = S.kpi, en = state.lang === "en";
      const rows = [...S.rows].reverse();
      const filtered = state.showAllTable ? rows : rows.slice(0, 10);
      document.getElementById("table-note").innerHTML = en
        ? `Basis: <code class="font-mono">Input(Uncached+Write) + Cache + Output = Total</code> (hover cells for exact integers)`
        : `口径：<code class="font-mono">输入(未命中+写缓) + 缓存 + 输出 = Token总量</code>（悬停单元格可看精确整数）`;
      document.getElementById("toggle-all-rows").textContent = state.showAllTable
        ? (en ? "Last 10 Days" : "仅看近 10 日")
        : (en ? `Show All (${rows.length}d)` : `显示全部 (${rows.length}日)`);
      document.getElementById("table-head").innerHTML = en ? `
        <tr>
          <th class="text-left py-1.5 px-1.5 font-medium">Date</th>
          <th class="text-right py-1.5 px-1.5 font-medium">Score</th>
          <th class="text-right py-1.5 px-1.5 font-medium">Steps</th>
          <th class="text-right py-1.5 px-1.5 font-medium">Input</th>
          <th class="text-right py-1.5 px-1.5 font-medium">Cache</th>
          <th class="text-right py-1.5 px-1.5 font-medium">Output</th>
          <th class="text-right py-1.5 px-1.5 font-medium">Total</th>
          <th class="text-right py-1.5 px-1.5 font-medium">Busts</th>
          <th class="text-right py-1.5 px-1.5 font-medium">≥160K</th>
          <th class="text-right py-1.5 px-1.5 font-medium">$/Step</th>
          <th class="text-right py-1.5 px-1.5 font-medium">API Equiv</th>
        </tr>` : `
        <tr>
          <th class="text-left py-1.5 px-1.5 font-medium">日期</th>
          <th class="text-right py-1.5 px-1.5 font-medium">能效</th>
          <th class="text-right py-1.5 px-1.5 font-medium">步数</th>
          <th class="text-right py-1.5 px-1.5 font-medium">输入</th>
          <th class="text-right py-1.5 px-1.5 font-medium">缓存</th>
          <th class="text-right py-1.5 px-1.5 font-medium">输出</th>
          <th class="text-right py-1.5 px-1.5 font-medium">Token总量</th>
          <th class="text-right py-1.5 px-1.5 font-medium">破损</th>
          <th class="text-right py-1.5 px-1.5 font-medium">≥160K</th>
          <th class="text-right py-1.5 px-1.5 font-medium">单步</th>
          <th class="text-right py-1.5 px-1.5 font-medium">等效</th>
        </tr>`;
      document.getElementById("table-body").innerHTML = filtered.map(r => `
        <tr class="hover:bg-[var(--card)]">
          <td class="py-1 px-1.5 font-medium" title="${r.full} · ${r.top}">${r.d}</td>
          <td class="py-1 px-1.5 text-right font-semibold" style="color:${scoreColor(r.eff)}">${r.eff}</td>
          <td class="py-1 px-1.5 text-right">${r.s.toLocaleString()}</td>
          <td class="py-1 px-1.5 text-right" title="${r.inp.toLocaleString()} tokens">${fmtTok(r.inp)}</td>
          <td class="py-1 px-1.5 text-right" title="${r.cr.toLocaleString()} tokens">${fmtTok(r.cr)}</td>
          <td class="py-1 px-1.5 text-right" title="${r.out.toLocaleString()} tokens">${fmtTok(r.out)}</td>
          <td class="py-1 px-1.5 text-right font-semibold" title="${r.tot.toLocaleString()} tokens">${fmtTok(r.tot)}</td>
          <td class="py-1 px-1.5 text-right">${r.ttl + r.sw} (${r.ttl}/${r.sw})</td>
          <td class="py-1 px-1.5 text-right">${r.deepPct}%</td>
          <td class="py-1 px-1.5 text-right">$${r.unit.toFixed(4)}</td>
          <td class="py-1 px-1.5 text-right font-semibold">$${r.cost.toFixed(2)}</td>
        </tr>
      `).join("");
      document.getElementById("table-foot").innerHTML = `
        <tr>
          <td class="py-1.5 px-1.5">${en ? `Total(${k.days}d)` : `合计(${k.days}日)`}</td>
          <td class="py-1.5 px-1.5 text-right" style="color:${scoreColor(k.avgEff)}">${en ? `${k.avgEff} avg` : `${k.avgEff}均`}</td>
          <td class="py-1.5 px-1.5 text-right">${k.steps.toLocaleString()}</td>
          <td class="py-1.5 px-1.5 text-right" title="${k.inTok.toLocaleString()} tokens">${fmtTok(k.inTok)}</td>
          <td class="py-1.5 px-1.5 text-right" title="${k.crTok.toLocaleString()} tokens">${fmtTok(k.crTok)}</td>
          <td class="py-1.5 px-1.5 text-right" title="${k.outTok.toLocaleString()} tokens">${fmtTok(k.outTok)}</td>
          <td class="py-1.5 px-1.5 text-right" title="${k.tokens.toLocaleString()} tokens">${fmtTok(k.tokens)}</td>
          <td class="py-1.5 px-1.5 text-right">${k.bustSteps}</td>
          <td class="py-1.5 px-1.5 text-right">${k.deepPct}%</td>
          <td class="py-1.5 px-1.5 text-right">$${k.unitCost.toFixed(4)}</td>
          <td class="py-1.5 px-1.5 text-right">$${k.cost.toFixed(2)}</td>
        </tr>
      `;
    }

    function render() {
      const lbls = TAB_LBL[state.lang] || TAB_LBL.en;
      document.querySelectorAll("#mode-tabs button").forEach(b => {
        const on = b.dataset.mode === state.mode;
        b.textContent = lbls[b.dataset.mode] || b.dataset.mode;
        b.style.background = on ? "var(--primary)" : "transparent";
        b.style.color = on ? "var(--primary-foreground)" : "var(--muted-foreground)";
      });

      const isChart = state.mode === "eff" || state.mode === "cost" || state.mode === "unit";
      const showInsp = state.mode !== "audit" && state.mode !== "ctx";
      document.getElementById("ctx-panel").classList.toggle("hidden", state.mode !== "ctx");
      document.getElementById("audit-panel").classList.toggle("hidden", state.mode !== "audit");
      document.getElementById("inspector").classList.toggle("hidden", !showInsp);
      document.getElementById("inspector").classList.toggle("flex", showInsp);
      document.getElementById("chart-panel").classList.toggle("hidden", !isChart);
      document.getElementById("table-panel").classList.toggle("hidden", state.mode !== "table");

      renderKPIs();
      if (state.mode === "ctx") renderCtx();
      else if (state.mode === "audit") renderAudit();
      else {
        renderInspector();
        if (isChart) renderChart();
        else renderTable();
      }
    }

    document.querySelectorAll("#mode-tabs button").forEach(b => b.onclick = () => { state.mode = b.dataset.mode; render(); });
    document.getElementById("lang-btn").onclick = () => { state.lang = state.lang === "en" ? "zh" : "en"; render(); };
    document.getElementById("toggle-all-rows").onclick = () => { state.showAllTable = !state.showAllTable; renderTable(); };
    window.addEventListener("themechange", render);
    render();
  </script>
</body>
</html>
"""


def fmt_cn_tok(n: int) -> str:
    if n >= 100_000_000:
        return f"{n / 1e8:.2f}亿"
    if n >= 10_000:
        return f"{n / 1e4:.1f}万"
    return f"{n:,}"


def main() -> int:
    ap = argparse.ArgumentParser(description="Per-host Token Usage & Efficiency Monitor (auto-detects Antigravity / Claude Code / Codex)")
    ap.add_argument("--days", type=int, default=None, help="Rolling N calendar days ending today/--until (0 = all history; default: 30 when no range flag is set)")
    ap.add_argument("--active-days", type=int, default=0, help="Keep most recent N active days with recorded sessions (0 = unlimited)")
    ap.add_argument("--since", type=str, default="", help="Inclusive start date YYYY-MM-DD (e.g. 2026-10-16)")
    ap.add_argument("--until", type=str, default="", help="Inclusive end date YYYY-MM-DD (e.g. 2026-11-15)")
    ap.add_argument("--mode", choices=["ctx", "audit", "eff", "cost", "unit", "table"], default="ctx", help="Initial dashboard tab matching user intent")
    ap.add_argument("--host", choices=["auto", "agy", "claude", "codex"], default="auto", help="Host to analyze (default: auto-detect from installed skill path/env)")
    ap.add_argument("--lang", choices=["auto", "en", "zh"], default="auto", help="Dashboard UI language (auto / en / zh)")
    ap.add_argument("--html", type=str, default="", help="Output path for interactive HTML dashboard")
    ap.add_argument("--json", action="store_true", help="Emit JSON summary to stdout")
    ap.add_argument("--open", action="store_true", help="Open generated HTML in default browser (useful in Claude Code / Codex)")
    args = ap.parse_args()

    host = detect_host(args.host)
    cache_file = CACHE_DIR / f"cache_{host}.json"
    cache_entries: Dict[str, Any] = {}
    if cache_file.is_file():
        try:
            cache_entries = json.loads(cache_file.read_text(encoding="utf-8"))
        except Exception:
            cache_entries = {}

    if host == "agy":
        days_map = aggregate_agy(cache_entries)
    elif host == "claude":
        days_map = aggregate_claude(cache_entries)
    else:
        days_map = aggregate_codex(cache_entries)

    v2_prefix = f"{host}_v2:"
    cache_entries = {ck: cv for ck, cv in cache_entries.items() if ck.startswith(v2_prefix)}
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(json.dumps(cache_entries, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass

    try:
        summary = build_host_summary(
            days_map,
            days_limit=args.days,
            active_days=args.active_days,
            since_str=args.since,
            until_str=args.until,
        )
    except ValueError as exc:
        ap.error(str(exc))

    payload = {
        "generated_at": datetime.now(TZ).strftime("%Y-%m-%d %H:%M"),
        "host": host,
        "lang": args.lang,
        "mode": args.mode,
        "meta": HOST_META[host],
        "summary": summary,
    }

    if args.html:
        out_p = Path(args.html).expanduser().resolve()
        out_p.parent.mkdir(parents=True, exist_ok=True)
        html_doc = HTML_TEMPLATE.replace("__PAYLOAD_JSON__", json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
        out_p.write_text(html_doc, encoding="utf-8")
        if args.open:
            webbrowser.open(out_p.as_uri())

    if args.json:
        print(json.dumps({
            "generated_at": payload["generated_at"],
            "host": host,
            "host_name": HOST_META[host]["name"],
            "kpi": summary["kpi"],
            "ctx": summary["ctx"],
        }, ensure_ascii=False, indent=2))
    else:
        k = summary["kpi"]
        c = summary["ctx"]
        top_ctx = " / ".join(f"{it[1]} {it[4]}% (>8K×{it[7]})" for it in c["items"][:3])
        print(
            f"[token-pulse {payload['generated_at']}] host={HOST_META[host]['name']} ({host}) | "
            f"window={k['winStart']}~{k['winEnd']} ({k['days']} active d) | "
            f"steps={k['steps']:,} | tokens={fmt_cn_tok(k['tokens'])} "
            f"(in={fmt_cn_tok(k['inTok'])} / cache={fmt_cn_tok(k['crTok'])} [{k['cacheRate']}%] / out={fmt_cn_tok(k['outTok'])}) | "
            f"cost=${k['cost']:,.2f} (${k['unitCost']:.4f}/step) | uncached_share={k['unShare']}% | "
            f"bust=${k['bustCost']} ({k['bustSteps']} steps) | deep>=160K={k['deepPct']}% | "
            f"avg_eff={k['avgEff']}/100 (latest={k['latestEff']}) | est_save=~{k['savePct']}%"
        )
        print(
            f"[ctx-window] sys_base_init={c['sysInitAvgK']}K (resident={c['sysResPct']}% of all ctx) | "
            f"top_loads: {top_ctx} | grep_avg={c['grepAvgK']}K vs read_avg={c['readAvgK']}K"
        )
        if args.html:
            print(f"Dashboard: {Path(args.html).expanduser().resolve()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
