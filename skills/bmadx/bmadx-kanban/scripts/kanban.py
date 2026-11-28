#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6.0.2,<7"]
# ///
"""bmadx-kanban：扫描 BMad 项目的进度、待澄清、暂缓与复盘遗留，并维护根目录 kanban.md。

  scan  [--initiative <名称>]   只读扫描，向 stdout 输出一个 JSON
  write --block <文件|->         把看板正文写进 kanban.md 的 AUTO 区，手写区原样保留

项目根目录取 --project-root，否则从当前目录向上找第一个含 _bmad/ 的文件夹。
退出码：0 成功；1 出错（错误信息在 stderr）；2 kanban.md 的 AUTO 标记不成对，未做任何改动。
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

BEGIN = "<!-- BEGIN AUTO"
END = "<!-- END AUTO"
# 只认代码块外、单独成行的完整标记
BEGIN_RE = re.compile(r"^\s*<!-- BEGIN AUTO\b.*-->\s*$")
END_RE = re.compile(r"^\s*<!-- END AUTO\b.*-->\s*$")
SECTION_CAP = 1500  # 单个段落摘录上限（字符），防止看板素材过大
RECENT = 5
TIMEOUT = 180  # 调用 uv 的子进程超时（秒）

NOTE_KINDS = ("Assumption", "Open question", "Unknown", "Parked", "Decision", "Source conflict", "Dropped", "Waits on")
NOTE_RE = re.compile(r"^\s*[-*]\s+(" + "|".join(re.escape(k) for k in NOTE_KINDS) + r")\b[^:]*:\s*(.*)$")
MEMLOG_RE = re.compile(r"^-\s+\((question|assumption|decision)[^)]*\)\s*(.*)$")
REVIEW_OPEN_RE = re.compile(r"^\s*-\s+\[ \]\s+\[Review\]\[(\w+)\]\s*(.*)$")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*$")
FENCE_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})(.*)$")
COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
TICKET_TYPES = {"initiative", "epic", "story", "bug", "spike"}
ADR_RE = re.compile(r"^adr-.+\.md$")
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "_bmad", ".claude", ".agents", "dist", "build",
             "__pycache__", "target", "coverage", ".next", ".cache"}

# 版本 tag：v 前缀可有可无，可带预发布后缀（如 v1.1.0-rc.1），不认构建元数据（+...）
SEMVER_TAG_RE = re.compile(r"^(v?)(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$")
# 产出目录就是项目根目录时，按这些名字认出 BMad 产出
OUTPUT_DIRS = {"backlog", "party-mode", "raw", "notes", "archive"}
OUTPUT_FILES = {"deferred-work.md", ".memlog.md", "kanban.md"}
MERGE_CHECK_CAP = 50  # 最多检查几个合并提交
CC_RE = re.compile(r"^(\w+)(?:\(([^)]*)\))?(!)?[:：]\s*(.+)$")
BREAKING_RE = re.compile(r"^BREAKING[ -]CHANGE[:：]", re.MULTILINE)
REVERTS_RE = re.compile(r"This reverts commit ([0-9a-f]{7,40})")
# 待发布条目分类：plan 的 type 与 Conventional Commits 的前缀
PLAN_CATEGORY = {"feature": "added", "bugfix": "fixed", "refactor": "changed", "chore": "other"}
COMMIT_CATEGORY = {"feat": "added", "fix": "fixed", "perf": "changed", "refactor": "changed", "revert": "removed",
                   "security": "security"}  # scope 为 security 的提交也归入 security
OFF_FLOW_CAP = 20  # 流程外改动最多列几条
CATEGORIES = ("added", "changed", "fixed", "removed", "security", "other")

# 由文档 frontmatter 的 template 字段决定摘哪几段（bmad-ingest 会议笔记与方法模块文档模板）
TEMPLATE_SECTIONS = {
    # bmad-ingest 的会议与导入笔记（method 和 core-tools 的模板）
    "standup": ("meeting", ["Blockers", "After the standup"]),
    "retrospective": ("meeting", ["Actions agreed", "Discussed, not agreed", "Last retro's actions"]),
    "sprint-review": ("meeting", ["New requests", "Outcome"]),
    "discovery-workshop": ("meeting", ["Open questions", "Risks and concerns"]),
    "meeting": ("meeting", ["Decisions", "Action items", "Open questions"]),
    "thread": ("meeting", ["Decisions", "Commitments"]),
    "one-on-one": ("meeting", ["Commitments", "Follow-ups from last time"]),
    "document": ("meeting", ["Asks and obligations"]),
    "voice-memo": ("meeting", ["To-dos", "Questions"]),
    # bmad-facilitate 的文档模板
    "postmortem": ("postmortem", ["Action items"]),
    "security-review": ("security", ["Risk decisions", "Remediation plan", "Open questions"]),
    # bmad-agent-pm 的规划文档
    "prd": ("prd", ["Non-goals", "MVP scope", "Decisions", "Open questions"]),
    "prd-light": ("prd", ["Non-goals", "Open questions"]),
    "srs": ("prd", ["Open questions"]),
    "agent-spec": ("prd", ["Open questions"]),
    "charter": ("prd", ["Risks and issues"]),
}
BUCKETS = {"meeting": "meetings", "postmortem": "postmortems", "prd": "prd", "security": "security_reviews"}


def fail(msg: str, code: int = 1) -> None:
    print(f"error: {msg}", file=sys.stderr)
    sys.exit(code)


def read(p: Path) -> str:
    """读文本：去掉 UTF-8 BOM，非法字节替换，不因编码问题中断扫描。"""
    return p.read_text(encoding="utf-8-sig", errors="replace")


def run(cmd: list[str]) -> subprocess.CompletedProcess | None:
    """运行子进程；超时返回 None。"""
    try:
        return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              check=False, timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        return None


def find_root(given: str | None) -> Path:
    if given:
        root = Path(given).resolve()
        if not (root / "_bmad").is_dir():
            fail(f"{root} 下没有 _bmad/，先运行 bmad setup")
        return root
    for p in [Path.cwd(), *Path.cwd().parents]:
        if (p / "_bmad").is_dir():
            return p
    fail("当前目录及其上级都没有 _bmad/，先运行 bmad setup")


def load_config(root: Path) -> dict:
    keys = ["core.project_name", "core.output_folder", "core.active_initiative"]
    cmd = ["uv", "run", "-q", str(root / "_bmad/scripts/resolve_config.py"), "--project-root", str(root)]
    for k in keys:
        cmd += ["--key", k]
    r = run(cmd)
    if r is None:
        fail(f"读取 BMad 配置超时（{TIMEOUT} 秒）")
    if r.returncode != 0:
        fail(f"读取 BMad 配置失败：{r.stderr.strip() or r.stdout.strip()}")
    try:
        raw = json.loads(r.stdout or "{}")
    except json.JSONDecodeError:
        fail(f"BMad 配置输出无法解析：{r.stdout.strip()[:300]}")
    out = raw.get("core.output_folder") or "{project-root}/_bmad-output"
    out = Path(out.replace("{project-root}", str(root)))
    if not out.is_absolute():
        out = root / out
    return {
        "project_name": raw.get("core.project_name") or root.name,
        "output_folder": out.resolve(),
        "active_initiative": raw.get("core.active_initiative") or "",
    }


def rel(root: Path, p: Path) -> str:
    try:
        return p.resolve().relative_to(root).as_posix()
    except ValueError:
        return p.as_posix()


def skipped(root: Path, p: Path) -> bool:
    """路径（相对项目根目录）经过依赖、构建产物或 BMad 安装目录时跳过。"""
    try:
        parts = p.resolve().relative_to(root).parts
    except ValueError:
        return False
    return bool(SKIP_DIRS.intersection(parts[:-1]))


def split_frontmatter(text: str) -> tuple[dict, int]:
    """返回 (frontmatter, 正文起始行的下标)。没有或解析失败时返回 ({}, 0)。"""
    text = text.lstrip("﻿")
    if not text.startswith("---"):
        return {}, 0
    lines = text.splitlines()
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            try:
                fm = yaml.safe_load("\n".join(lines[1:i])) or {}
            except yaml.YAMLError:
                return {}, 0
            return (fm if isinstance(fm, dict) else {}), i + 1
    return {}, 0


def fenced_lines(lines: list[str]) -> set[int]:
    """代码块占的行下标（含围栏行）。结束围栏要和开头同一种字符、长度不短于开头、后面不跟文字。"""
    out, opener = set(), ""
    for i, ln in enumerate(lines):
        m = FENCE_RE.match(ln)
        if opener:
            out.add(i)
            if m and m.group(1)[0] == opener[0] and len(m.group(1)) >= len(opener) and not m.group(2).strip():
                opener = ""
        elif m and not (m.group(1)[0] == "`" and "`" in m.group(2)):
            opener = m.group(1)
            out.add(i)
    return out


def headings(lines: list[str]) -> dict[int, tuple[int, str]]:
    """行下标 -> (标题级别, 标题文字)，代码块里的 # 行不算标题。"""
    fenced = fenced_lines(lines)
    out = {}
    for i, ln in enumerate(lines):
        if i not in fenced:
            m = HEADING_RE.match(ln)
            if m:
                out[i] = (len(m.group(1)), m.group(2))
    return out


def section_span(lines: list[str], heads: dict, i: int) -> int:
    """从标题行 i 开始，返回该段结束（不含）的行下标：遇到同级或更高级标题为止。"""
    level = heads[i][0]
    for j in range(i + 1, len(lines)):
        if j in heads and heads[j][0] <= level:
            return j
    return len(lines)


def sections(lines: list[str], names: list[str], start: int = 0) -> list[dict]:
    """按标题名（不区分大小写，前缀匹配）摘出段落正文，带起始行号（1 起）。"""
    wanted = [n.lower() for n in names]
    heads = headings(lines)
    found = []
    i = start
    while i < len(lines):
        if i in heads and any(heads[i][1].lower().startswith(w) for w in wanted):
            end = section_span(lines, heads, i)
            body = COMMENT_RE.sub("", "\n".join(lines[i + 1:end])).strip()
            if body:
                found.append({"heading": heads[i][1], "line": i + 1, "start": i + 1, "end": end,
                              "text": body[:SECTION_CAP], "truncated": len(body) > SECTION_CAP})
            i = end
            continue
        i += 1
    return found


def run_tickets(root: Path, cmd: str, folder: Path, synced: bool = False) -> dict:
    args = ["uv", "run", "-q", str(root / "_bmad/method/scripts/tickets.py"), "--project-root", str(root), cmd]
    if synced:
        args.append("--synced")
    r = run([*args, str(folder)])
    if r is None:
        return {"error": f"tickets.py {cmd} 超时（{TIMEOUT} 秒）"}
    try:
        data = json.loads(r.stdout) if r.stdout.strip() else {}
    except json.JSONDecodeError:
        data = {}
    if r.returncode != 0 or "error" in data or not data:
        return {"error": data.get("error") or r.stderr.strip() or r.stdout.strip() or f"tickets.py {cmd} 失败"}
    return data


def is_plan(p: Path) -> bool:
    """BMad 的 plan 文件：工单 plan 叫 `<type>-<slug>-plan.md`，不挂工单的 build plan 叫 `plan-<slug>.md`。"""
    return p.name.endswith("-plan.md") or p.name.startswith("plan-")


def norm_ticket(t: object) -> str:
    """工单号规范化，和 tickets.py 一致：纯数字按整数比较（'001' 与 1 相同）。"""
    t = str(t).strip()
    return str(int(t)) if t.isdigit() else t


def plan_key(row: dict) -> tuple:
    """工单行对应 plan 的键：(epic 文件夹名, ticket)；没有 id 的工单用文件名（去掉 .md）。"""
    rid = row.get("id")
    return row.get("epic"), norm_ticket(rid) if rid is not None else Path(row.get("file") or "").stem


def plan_index(root: Path, folder: Path) -> dict:
    """(epic 文件夹名, ticket) -> {path, mtime}。plan 放在 epic 的 tickets/ 里，或直接放在 backlog/ 里。"""
    idx = {}
    for p in folder.rglob("*.md"):
        if not is_plan(p):
            continue
        fm, _ = split_frontmatter(read(p))
        ticket = norm_ticket(fm.get("ticket", ""))
        if not ticket:
            continue
        epic = p.parent.parent.name if p.parent.name == "tickets" else p.parent.name
        idx[(epic, ticket)] = {"path": rel(root, p), "mtime": p.stat().st_mtime}
    return idx


def slim(row: dict, plans: dict) -> dict:
    keep = ("ref", "epic", "title", "type", "status", "risk", "assignee", "blocked_reason", "unknown", "waiting_on", "after")
    out = {k: row[k] for k in keep if row.get(k) not in (None, "", [])}
    key = plan_key(row)
    if key in plans:
        out["plan"] = plans[key]["path"]
    return out


def columns_from_status(rows: list[dict]) -> dict:
    """外部看板模式下 `next` 不可用时，只凭 `status` 的行粗分各列。"""
    open_rows = [r for r in rows if r.get("state") not in ("done", "dropped")]
    blocked = [r for r in open_rows if r.get("status") == "blocked" or r.get("blocked_reason") or r.get("unknown")]
    rest = [r for r in open_rows if r not in blocked and r.get("status") != "built"]
    started = [r for r in rest if r.get("status") in ("draft", "ready-for-dev", "in-progress", "in-review")]
    waiting = [r for r in rest if r not in started]
    return {
        "blocked": blocked,
        "in_progress": started,
        "ready_to_start": [r for r in waiting if not r.get("refine")],
        "ready_to_refine": [r for r in waiting if r.get("refine")],
    }


def board(nxt: dict, st: dict, plans: dict) -> dict:
    """把 tickets.py 的 next/status 归成看板列。nxt 带 error 而 st 正常时，退回只用 status。"""
    if "error" in st:
        return {"error": st["error"]}
    if "initiatives" in st:  # 父 initiative：下面挂子 initiative，没有自己的工单
        out = {"parent": True, "initiatives": st.get("initiatives"),
               "ready": nxt.get("ready", []) if "error" not in nxt else []}
        if "error" in nxt:
            out["approximate"] = nxt["error"]
        return out
    rows = st.get("tickets", [])

    def s(r: dict) -> dict:
        return slim(r, plans)

    approx = "error" in nxt
    src = columns_from_status(rows) if approx else nxt
    done = [r for r in rows if r.get("state") == "done"]
    done.sort(key=lambda r: plans.get(plan_key(r), {}).get("mtime", 0), reverse=True)
    unrefined = [
        {"epic": e.get("slug"), "id": e.get("id")}
        for e in st.get("epics", [])
        if e.get("refined") is False and e.get("status") not in ("done", "dropped")
    ]
    cols = {
        "blocked": [s(r) for r in src.get("blocked", [])],
        "to_accept": [s(r) for r in rows if r.get("status") == "built" and r.get("state") not in ("done", "dropped")],
        "in_progress": [s(r) for r in src.get("in_progress", []) if r.get("status") != "built"],
        "ready_to_start": [s(r) for r in src.get("ready_to_start", [])],
        "ready_to_refine": [s(r) for r in src.get("ready_to_refine", [])],
        "unrefined_epics": unrefined,
        "recent_done": [s(r) for r in done[:RECENT]],
    }
    counts = {k: len(v) for k, v in cols.items() if k != "recent_done"}
    counts["done"] = len(done)
    counts["dropped"] = sum(1 for r in rows if r.get("state") == "dropped" or r.get("status") == "dropped")
    counts["total"] = len(rows)
    issues = {k: nxt.get(k) for k in ("unpinned_after", "undeclared_after", "order_conflict", "problems") if nxt.get(k)}
    if st.get("problems"):
        issues["problems"] = st["problems"]
    drift = [r.get("ref") for r in rows if r.get("drift")]
    if drift:
        issues["drift"] = drift
    done_plans = sorted(plans[plan_key(r)]["path"] for r in done if plan_key(r) in plans)
    # plan 路径 -> 工单的全局编号（如 1.2），changelog 用它，不同 epic 的同号工单不会混
    plan_refs = {plans[plan_key(r)]["path"]: r["ref"] for r in rows if plan_key(r) in plans and r.get("ref")}
    out = {"columns": cols, "counts": counts, "issues": issues, "store": st.get("store", "repo"),
           "done_plans": done_plans, "plan_refs": plan_refs}
    if approx:
        out["approximate"] = nxt["error"]
    return out


def doc_title(fm: dict, lines: list[str], fallback: str) -> str:
    if fm.get("title"):
        return str(fm["title"])
    heads = headings(lines)
    for i in sorted(heads):
        if heads[i][0] == 1:
            return heads[i][1]
    return fallback


def mtime_date(p: Path) -> str:
    return dt.datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d")


def collect(root: Path, files: list[Path]) -> dict:
    """扫描一组 markdown 文件，按类别收集待澄清、暂缓、复盘等素材。"""
    out = {k: [] for k in ("notes", "memlog", "plan_reviews", "plan_open_questions", "plan_deferred",
                           "deferred_work", "architecture_deferred", "prd", "walkthrough",
                           "epic_retrospectives", "meetings", "postmortems", "decision_records",
                           "research", "plan_notes", "plan_unsettled", "architecture", "ux",
                           "standalone_plans", "plan_followups", "security_reviews", "unreadable")}
    for p in sorted(files):
        if skipped(root, p):
            continue
        try:
            text = read(p)
        except (OSError, UnicodeDecodeError) as e:  # 读不到的文件要报出来，不能当成没有内容
            try:
                where = p.relative_to(root).as_posix()  # 报链接本身的路径，不解析到链接目标
            except ValueError:
                where = rel(root, p)
            out["unreadable"].append({"file": where, "error": type(e).__name__})
            continue
        lines = text.splitlines()
        # 注释换成同样行数的空行，行号不变；评审项、分诊记录只看注释外的内容
        masked = COMMENT_RE.sub(lambda m: "\n" * m.group().count("\n"), text).splitlines()
        fm, body = split_frontmatter(text)
        f = rel(root, p)
        name = p.name
        parts = Path(f).parts

        if "party-mode" in parts:  # 讨论组记忆只进资料索引，不当待办扫
            continue

        if name.endswith(".memlog.md"):
            if p.parent.name.startswith("research-") or (p.parent / "brief.md").is_file():
                # 研究过程的问题由研究报告回答，不算待办
                continue
            for i, ln in enumerate(lines, 1):
                m = MEMLOG_RE.match(ln)
                if m:
                    out["memlog"].append({"kind": m.group(1), "text": m.group(2), "file": f, "line": i})
            continue

        if name == "deferred-work.md":
            heading, cur = "", None
            for i, ln in enumerate(lines, 1):
                h = HEADING_RE.match(ln)
                if h:
                    heading, cur = h.group(2), None
                elif re.match(r"^[-*]\s+", ln):
                    cur = {"heading": heading, "text": ln[2:].strip(), "file": f, "line": i}
                    out["deferred_work"].append(cur)
                elif cur and ln.startswith((" ", "\t")) and ln.strip():
                    cur["text"] += " " + ln.strip()
            continue

        if is_plan(p):
            status = fm.get("status", "")
            fenced = fenced_lines(lines)
            for sec in sections(lines, ["Code Review"], body):
                for k in range(sec["start"], sec["end"]):
                    m = REVIEW_OPEN_RE.match(masked[k]) if k < len(masked) else None
                    if m and k not in fenced:
                        out["plan_reviews"].append({"kind": m.group(1), "text": m.group(2).strip(), "file": f,
                                                    "line": k + 1, "plan_status": status})
            for sec in sections(lines, ["Open Questions"], body):
                out["plan_open_questions"].append({**_public(sec), "file": f})
            deferred = fm.get("deferred") or []
            for item in deferred if isinstance(deferred, list) else [deferred]:
                out["plan_deferred"].append({"item": item, "file": f, "plan_status": status})
            for sec in sections(lines, ["Implementation Notes"], body):
                out["plan_notes"].append({"title": fm.get("title", ""), "ticket": str(fm.get("ticket", "")),
                                          "status": status, "line": sec["line"],
                                          "entries": sum(1 for ln in sec["text"].splitlines() if ln.strip()),
                                          "text": sec["text"], "truncated": sec["truncated"],
                                          "updated": mtime_date(p), "file": f})
            # 评审分诊记录里没定论的发现（maybe-false）：每行写着要查什么才能下结论
            for sec in sections(lines, ["Review Triage Log"], body):
                for k in range(sec["start"], sec["end"]):
                    if k in fenced or k >= len(masked):
                        continue
                    ln = masked[k].strip()
                    if re.match(r"^([-*|]|\d+\.)\s*", ln) and "maybe-false" in ln \
                            and not re.search(r"maybe-false\s*[:=]\s*\d|\d+\s*maybe-false", ln):
                        out["plan_unsettled"].append({"text": ln, "file": f, "line": k + 1,
                                                      "ticket": str(fm.get("ticket", "")), "plan_status": status})
            if fm.get("followup_review_recommended") is True:
                out["plan_followups"].append({"title": fm.get("title", ""), "ticket": str(fm.get("ticket", "")),
                                              "status": status, "file": f})
            if not str(fm.get("ticket", "")).strip() and status not in ("built", "done", "dropped"):
                # 不挂工单的 build 不在工单树里，进度要单独列
                out["standalone_plans"].append({"title": fm.get("title", "") or p.stem, "status": status,
                                                "blocked_reason": fm.get("blocked_reason", ""),
                                                "updated": mtime_date(p), "file": f})
            continue

        if name.endswith("-retrospective.md") and p.parent.name.startswith("epic-"):
            secs = [_public(s) for s in sections(lines, ["Action items", "Acceptance verdict", "Open questions",
                                                          "Previous-retro follow-through"], body)]
            deferred = []
            for sec in sections(lines, ["Findings"], body):
                for k in range(sec["start"], sec["end"]):
                    if re.search(r"\bdefer", lines[k], re.IGNORECASE):
                        deferred.append({"text": lines[k].strip(), "line": k + 1})
            if secs or deferred or fm.get("verdict"):
                out["epic_retrospectives"].append({"file": f, "verdict": fm.get("verdict", ""),
                                                   "sections": secs, "deferred_findings": deferred})
            continue

        if re.match(r"^walkthrough-.+-log\.md$", name):
            entry = ""
            for i, ln in enumerate(lines, 1):
                h = HEADING_RE.match(ln)
                if h and h.group(1) == "##":
                    entry = h.group(2)
                s = ln.strip()
                if s.startswith(("- Open:", "- Result:")):  # 关闭的处理结果也交出去，按每条发现的最后一条判断
                    closed = s.startswith("- Result:") and not re.search(r"\b(deferred|open)\b", s, re.IGNORECASE)
                    out["walkthrough"].append({"entry": entry, "text": s[2:], "closed": closed, "file": f, "line": i})
            continue

        ftype = str(fm.get("type", "")).lower()
        if ftype in TICKET_TYPES:
            for sec in sections(lines, ["Notes"], body):
                for k in range(sec["start"], sec["end"]):
                    m = NOTE_RE.match(lines[k])
                    if m:
                        out["notes"].append({"kind": m.group(1), "text": m.group(2).strip() or lines[k].strip(),
                                             "ticket_type": ftype, "title": fm.get("title", ""), "file": f,
                                             "line": k + 1})
            continue

        folder = p.parent.name
        main = name == f"{folder}.md"  # BMad 的运行文件夹：主文件和文件夹同名
        if (folder.startswith("research-") and main) or (main and (p.parent / "brief.md").is_file()) or \
                (name.startswith("research-") and not folder.startswith("research-")):
            out["research"].append({"title": doc_title(fm, lines, p.stem), "updated": mtime_date(p), "file": f,
                                    "open_questions": [_public(x) for x in sections(lines, ["Open questions"], body)]})
            continue
        if (folder.startswith("architecture-") and main) or str(fm.get("type", "")) == "architecture-spine":
            out["architecture"].append({"title": str(fm.get("name") or "") or doc_title(fm, lines, p.stem),
                                        "status": fm.get("status", ""), "updated": mtime_date(p), "file": f})
            for sec in sections(lines, ["Deferred"], body):
                out["architecture_deferred"].append({**_public(sec), "file": f})
            continue
        if (folder.startswith("ux-") and main) or (name in ("DESIGN.md", "EXPERIENCE.md")
                                                   and not (p.parent / f"{folder}.md").is_file()):
            item = {"title": doc_title(fm, lines, p.stem), "updated": mtime_date(p), "file": f, "open_questions": []}
            for extra in [p] + ([p.parent / "DESIGN.md", p.parent / "EXPERIENCE.md"] if main else []):
                if extra.is_file():
                    if extra != p:
                        item[extra.stem.lower()] = rel(root, extra)
                    xl = read(extra).splitlines()
                    item["open_questions"] += [{**_public(x), "file": rel(root, extra)}
                                               for x in sections(xl, ["Open questions"], split_frontmatter("\n".join(xl))[1])]
            out["ux"].append(item)
            continue
        if name in ("DESIGN.md", "EXPERIENCE.md"):
            continue  # 已随 ux-<slug>.md 一起收
        if "template" in name.lower():
            continue  # 模板文件（adr-template.md、x.template.md）不是真的文档

        template = str(fm.get("template", "")).lower()
        if template == "decision-record":
            out["decision_records"].append({"title": fm.get("title", ""), "status": fm.get("status", ""),
                                            "updated": str(fm.get("updated") or fm.get("created") or ""), "file": f})
            continue
        if folder.startswith("prd-") and name == f"{folder}.md" and not template:
            template = "prd"
        if template in TEMPLATE_SECTIONS:
            bucket, names = TEMPLATE_SECTIONS[template]
            secs = [_public(s) for s in sections(lines, names, body)]
            if secs:
                key = BUCKETS[bucket]
                out[key].append({"template": template, "title": fm.get("title", ""), "file": f, "sections": secs})
    return {k: v for k, v in out.items() if v}


def _public(sec: dict) -> dict:
    """去掉内部用的行范围字段。"""
    return {k: v for k, v in sec.items() if k not in ("start", "end")}


def pitfalls(root: Path) -> dict | None:
    for name in ("AGENTS.md", "CLAUDE.md"):
        p = root / name
        if not p.is_file():
            continue
        lines = read(p).splitlines()
        heads = headings(lines)
        for i in sorted(heads):
            if "pitfall" in heads[i][1].lower():
                end = section_span(lines, heads, i)
                bullets = [ln.strip()[2:] for ln in lines[i + 1:end] if re.match(r"^\s*[-*]\s+\S", ln)]
                return {"file": name, "line": i + 1, "count": len(bullets), "items": bullets[:20]}
    return None


def find_adrs(root: Path) -> list[dict]:
    """全仓库找 adr-*.md：放在相关代码旁边，或 docs/decisions/ 下。"""
    paths: list[Path] | None = None
    git = run(["git", "-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard"])
    if git is not None and git.returncode == 0:
        paths = [root / ln for ln in git.stdout.split("\0") if ln and ADR_RE.match(Path(ln).name)
                 and "template" not in Path(ln).name.lower()]
    if paths is None:  # 不是 git 仓库或 git 不可用时才遍历目录
        paths = [p for p in root.rglob("adr-*.md") if not skipped(root, p) and "template" not in p.name.lower()]
    out = []
    for p in sorted(set(paths)):
        if not p.is_file() or skipped(root, p):
            continue
        lines = read(p).splitlines()
        fm, body = split_frontmatter("\n".join(lines))
        status = str(fm.get("status", ""))
        if not status:
            sec = sections(lines, ["Status"], body)
            status = sec[0]["text"].splitlines()[0][:40] if sec else ""
        out.append({"title": doc_title(fm, lines, p.stem), "status": status, "updated": mtime_date(p),
                    "file": rel(root, p)})
    return out


def party_memories(root: Path, out_dir: Path) -> list[dict]:
    """bmad-party-mode 的讨论组记忆：默认在 {output_folder}/party-mode/memories/<讨论组>/.memlog.md。"""
    base = out_dir / "party-mode" / "memories"
    skill = next((d for d in sorted(root.glob(".*/skills/bmad-party-mode")) if d.is_dir()), None)
    if skill:
        r = run(["uv", "run", "-q", str(root / "_bmad/scripts/resolve_customization.py"),
                 "--skill", str(skill), "--project-root", str(root), "--key", "workflow.memory_dir"])
        val = ""
        if r is not None and r.returncode == 0:
            with contextlib.suppress(json.JSONDecodeError, AttributeError):
                val = json.loads(r.stdout).get("workflow.memory_dir") or ""
        if val:
            val = val.replace("{output_folder}", str(out_dir)).replace("{project-root}", str(root))
            base = Path(val) if Path(val).is_absolute() else root / val
    out = []
    if base.is_dir():
        for m in sorted(base.glob("*/.memlog.md")):
            n = sum(1 for ln in read(m).splitlines() if ln.startswith("- "))
            out.append({"party": m.parent.name, "entries": n, "updated": mtime_date(m), "file": rel(root, m)})
    return out


def project_memory(root: Path, out_dir: Path) -> dict | None:
    """「记住：……」写入的项目记忆 {output_folder}/.memlog.md：各 agent 共用，列出全部条目。"""
    p = out_dir / ".memlog.md"
    if not p.is_file():
        return None
    entries = []
    for i, ln in enumerate(read(p).splitlines(), 1):
        if not ln.startswith("- "):
            continue
        m = re.match(r"^-\s+\(([^)]*)\)\s*(.*)$", ln)
        label = m.group(1) if m else ""
        kind, _, by = label.partition(" by ")
        if label.startswith("by "):
            kind, by = "", label[3:]
        entries.append({"kind": kind.strip(), "by": by.strip(), "text": m.group(2) if m else ln[2:].strip(),
                        "line": i})
    return {"file": rel(root, p), "updated": mtime_date(p), "count": len(entries), "entries": entries}


def claude_memory(root: Path) -> dict | None:
    """Claude Code 的本机自动记忆：~/.claude/projects/<编码路径>/memory/，只列标题和链接。

    编码规则（路径里非字母数字字符换成 -）不是公开接口；按 git 仓库根、主工作树、项目根依次找。
    """
    base = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"
    cands = []
    top = run(["git", "-C", str(root), "rev-parse", "--show-toplevel", "--git-common-dir"])
    if top is not None and top.returncode == 0:
        lines = top.stdout.splitlines()
        if lines:
            cands.append(Path(lines[0]))
        if len(lines) > 1:
            common = Path(lines[1]) if Path(lines[1]).is_absolute() else root / lines[1]
            cands.append(common.resolve().parent)
    cands.append(root)
    for c in dict.fromkeys(cands):
        d = base / re.sub(r"[^A-Za-z0-9]", "-", str(c)) / "memory"
        if not d.is_dir():
            continue
        items = []
        for f in sorted(d.glob("*.md")):
            if f.name == "MEMORY.md":
                continue
            fm, _ = split_frontmatter(read(f))
            meta = fm.get("metadata") if isinstance(fm.get("metadata"), dict) else {}
            items.append({"name": str(fm.get("name") or f.stem), "description": str(fm.get("description", "")),
                          "type": str(meta.get("type") or fm.get("type", "")), "updated": mtime_date(f),
                          "file": str(f)})
        items.sort(key=lambda x: x["updated"], reverse=True)
        return {"dir": str(d), "items": items}
    return None


def parse_commit(subject: str, body: str = "") -> dict:
    """按 Conventional Commits 解析提交，返回 {type, scope, breaking, description, category, reverts}。"""
    subject = subject.strip()
    breaking_footer = bool(BREAKING_RE.search(body))
    reverts = (REVERTS_RE.search(body) or [None, ""])[1] if body else ""
    rm = re.match(r'^Revert "(.+)"$', subject)
    if rm:  # git revert 生成的默认标题
        return {"type": "revert", "scope": "", "breaking": breaking_footer, "description": rm.group(1),
                "category": "removed", "reverts": reverts}
    m = CC_RE.match(subject)
    if not m:
        return {"type": "", "scope": "", "breaking": breaking_footer, "description": subject, "category": "other",
                "reverts": reverts}
    ctype, scope = m.group(1).lower(), (m.group(2) or "")
    category = "security" if scope.lower() == "security" else COMMIT_CATEGORY.get(ctype, "other")
    return {"type": ctype, "scope": scope, "breaking": bool(m.group(3)) or breaking_footer,
            "description": m.group(4).strip(), "category": category, "reverts": reverts}


def semver_key(tag: str) -> tuple | None:
    """按语义化版本排序用的键：预发布排在同号正式版之前；不是版本 tag 时返回 None。"""
    m = SEMVER_TAG_RE.match(tag)
    if not m:
        return None
    pre = m.group(5)
    ids = tuple((0, int(x), "") if x.isdigit() else (1, 0, x) for x in pre.split(".")) if pre else ()
    return int(m.group(2)), int(m.group(3)), int(m.group(4)), 0 if pre else 1, ids


def suggest_bump(last_tag: str, entries: dict, breaking: list, base: str = "") -> tuple[str, str]:
    """返回 (建议的升级级别, 建议的版本号)。没有可发布的改动时返回 ("", "")。

    没有 tag 时，以版本号文件里的版本（base）为起点；两者都没有时建议首个版本 0.1.0。"""
    if not breaking and not any(entries[c] for c in CATEGORIES if c != "other"):
        return "", ""
    m = SEMVER_TAG_RE.match(last_tag or "") or SEMVER_TAG_RE.match(base or "")
    if m:
        prefix = m.group(1) if last_tag else "v"
        major, minor, patch = int(m.group(2)), int(m.group(3)), int(m.group(4))
        if m.group(5):  # 上一个是预发布（如 v1.1.0-rc.1）：建议定稿成同号正式版
            return "release", f"{prefix}{major}.{minor}.{patch}"
    if breaking:
        bump = "minor" if m and major == 0 else "major"  # 0.x 阶段破坏性改动只升次版本号
    elif entries["added"]:
        bump = "minor"
    else:
        bump = "patch"
    if not m:
        return (bump if bump != "major" else "minor"), "v0.1.0"
    if bump == "major":
        major, minor, patch = major + 1, 0, 0
    elif bump == "minor":
        minor, patch = minor + 1, 0
    else:
        patch += 1
    return bump, f"{prefix}{major}.{minor}.{patch}"


class GitTimeout(Exception):
    pass


def git(root: Path, *args: str) -> str | None:
    """在项目根目录运行 git；失败返回 None，超时抛 GitTimeout。"""
    r = run(["git", "-C", str(root), "-c", "core.quotePath=false", *args])
    if r is None:
        raise GitTimeout(" ".join(args[:2]))
    return r.stdout if r.returncode == 0 else None


def project_version(root: Path) -> tuple[str, str]:
    """读项目版本号文件，返回 (版本号, 文件名)；找不到返回 ("", "")。"""
    import tomllib
    pj = root / "package.json"
    if pj.is_file():
        with contextlib.suppress(json.JSONDecodeError, OSError):
            v = json.loads(read(pj)).get("version")
            if v:
                return str(v), "package.json"
    for name, table in (("pyproject.toml", "project"), ("Cargo.toml", "package")):
        p = root / name
        if p.is_file():
            with contextlib.suppress(tomllib.TOMLDecodeError, OSError):
                data = tomllib.loads(read(p)).get(table, {})
                if data.get("version"):
                    return str(data["version"]), name
    vf = root / "VERSION"
    if vf.is_file():
        v = read(vf).strip().splitlines()
        if v and v[0].strip():
            return v[0].strip(), "VERSION"
    # BMad 模块的记录：bmod-<code>/bmod.toml 的 [bmod] version（不看点号开头的目录，那是装好的副本）
    for b in sorted(root.rglob("bmod-*/bmod.toml")):
        parts = b.relative_to(root).parts
        if any(x.startswith(".") for x in parts) or skipped(root, b):
            continue
        with contextlib.suppress(tomllib.TOMLDecodeError, OSError):
            v = tomllib.loads(read(b)).get("bmod", {}).get("version")
            if v:
                return str(v), rel(root, b)
    return "", ""


def releasable(fm: dict, done_plans: set, f: str) -> bool:
    """plan 是否算「可发布」：已验收（done，含外部看板同步来的），或不挂工单的 build 已构建完成。"""
    status = fm.get("status", "")
    if f in done_plans or status == "done":
        return True
    return not str(fm.get("ticket", "")).strip() and status in ("built", "done")


def read_log(root: Path, rng: str) -> list[dict]:
    """读取范围内的提交（只看项目目录），带文件变更与改名。路径相对项目根目录。"""
    out = git(root, "log", rng, "--no-merges", "--relative", "-M", "--name-status",
              "--format=%x1e%H%x1f%h%x1f%s%x1f%b%x1f", "--", ".") or ""
    commits = []
    for chunk in out.split("\x1e"):
        if not chunk.strip():
            continue
        parts = chunk.split("\x1f")
        if len(parts) < 5:
            continue
        files, renames = [], []
        for ln in parts[4].splitlines():
            cols = ln.split("\t")
            if len(cols) >= 3 and cols[0].startswith(("R", "C")):
                renames.append((cols[1], cols[2]))
                files += [cols[1], cols[2]]
            elif len(cols) >= 2:
                files.append(cols[1])
        commits.append({"sha": parts[0].strip(), "short": parts[1].strip(), "subject": parts[2], "body": parts[3],
                        "files": files, "renames": renames})
    return commits


def unreleased(root: Path, out_dir: Path, done_plans: set | None = None, refs: dict | None = None) -> dict:
    """上一个版本 tag（当前分支上可达的）以来的待发布改动，按类别分好，并建议下一个版本号。

    plan 归属：在范围内有「实现提交」（同一提交里还改了产出目录外的文件）的可发布 plan 算本版；
    范围内没有实现提交时，上一个 tag 之前找得到它的实现提交才标 shipped_earlier，找不到标 no_impl。
    不受版本管理的 plan 无法和提交对应，单独列在 untracked_plans，条目按提交列出。"""
    done_plans = done_plans or set()
    refs = refs or {}
    warnings: list[str] = []
    try:
        if git(root, "rev-parse", "--show-toplevel") is None:
            return {"error": "不是 git 仓库，无法确定上次发版"}
        has_head = git(root, "rev-parse", "--verify", "HEAD") is not None
        tags = (git(root, "tag", "--merged", "HEAD", "-l") or "") if has_head else ""
        versions = [t.strip() for t in tags.splitlines() if semver_key(t.strip())]
        last_tag = max(versions, key=semver_key, default="")
        rng = f"{last_tag}..HEAD" if last_tag else "HEAD"
        commits = read_log(root, rng) if has_head else []
        tracked = set((git(root, "ls-files", "-z", "--", ".") or "").split("\0")) - {""}
        merges = (git(root, "log", rng, "--merges", "--format=%H%x1f%h%x1f%s") or "") if has_head else ""
    except GitTimeout as e:
        return {"error": f"git 超时（{TIMEOUT} 秒）：{e}"}

    if out_dir == root:  # 产出目录就是项目根目录：按名字认出 BMad 产出
        def in_out(x: str) -> bool:
            parts = Path(x).parts
            return is_plan(Path(x)) or Path(x).name in OUTPUT_FILES or bool(parts) and (
                parts[0].startswith("initiative-") or parts[0] in OUTPUT_DIRS)
    else:
        out_rel = rel(root, out_dir).rstrip("/") + "/"

        def in_out(x: str) -> bool:
            return (x + "/").startswith(out_rel)

    # 改名：把旧路径映射到当前路径（git log 新的在前，倒着处理）
    to_now: dict[str, str] = {}
    for c in reversed(commits):
        for old, new in c["renames"]:
            for k, v in list(to_now.items()):
                if v == old:
                    to_now[k] = new
            to_now[old] = new

    def now(x: str) -> str:
        return to_now.get(x, x)

    at_tag = {v: k for k, v in to_now.items()}

    # 撤销链：从旧到新结算，撤销一次关掉原提交，再撤销一次又打开；范围内的撤销提交本身不列
    full = [c["sha"] for c in commits]

    def find(prefix: str) -> str:
        return next((x for x in full if prefix and x.startswith(prefix)), "")

    info_of = {c["sha"]: parse_commit(c["subject"], c["body"]) for c in commits}
    applied = dict.fromkeys(full, True)
    hidden: set[str] = set()
    for c in reversed(commits):
        target = find(info_of[c["sha"]]["reverts"])
        if not target:
            continue
        hidden.add(c["sha"])
        seen = {c["sha"]}
        while (nxt := find(info_of[target]["reverts"])) and target not in seen:
            seen.add(target)
            target = nxt
        applied[target] = not applied[target]

    entries: dict[str, list] = {c: [] for c in CATEGORIES}
    breaking: list[dict] = []
    impl: dict[str, list] = {}
    plain = []
    for c in commits:
        if c["sha"] in hidden or not applied[c["sha"]]:
            continue
        info = info_of[c["sha"]]
        outside = [x for x in c["files"] if not in_out(x)]
        if not outside:  # 只改了 BMad 产出（工单、标 done 等），不是对外的改动
            continue
        if info["type"] == "chore" and info["scope"] == "release":
            continue
        plans = sorted({now(x) for x in c["files"] if in_out(x) and is_plan(Path(x))})
        live = [p for p in plans if (root / p).is_file()]
        if live:  # 实现提交：代码和 plan 一起提交（bmad-build 的做法）
            for p in live:
                impl.setdefault(p, []).append({**c, **info})
            continue
        extra = {"plan_deleted": plans} if plans else {}  # plan 已删，按提交列出
        plain.append({**c, **info, "outside": outside, **extra})

    # 流程外改动：改了产出目录外的文件、却没有 plan 一起提交（没走 bmad-build），最新的在前
    off_flow = [{"sha": c["short"], "subject": c["subject"].strip(), "files": c["outside"][:5],
                 "file_count": len(c["outside"])} for c in plain if "plan_deleted" not in c]
    for c in plain:
        item = {"source": "commit", "sha": c["short"], "title": c["description"], "type": c["type"],
                "scope": c["scope"], "subject": c["subject"].strip(), "breaking": c["breaking"]}
        if "plan_deleted" in c:
            item["plan_deleted"] = c["plan_deleted"]
        entries[c["category"]].append(item)
        if c["breaking"]:
            breaking.append(item)

    try:
        old_changelog = git(root, "show", f"{last_tag}:./CHANGELOG.md") if last_tag else None
    except GitTimeout:
        old_changelog = None

    def released_at_tag(f: str, fm_now: dict) -> bool:
        """上一个 tag 时这个 plan 已经可发布，或那时的 CHANGELOG 已经写过它的工单。"""
        try:
            old = git(root, "show", f"{last_tag}:./{at_tag.get(f, f)}")
        except GitTimeout:
            warnings.append(f"读取 {f} 在 {last_tag} 时的状态超时，暂按未发布处理")
            return False
        if old is not None and releasable(split_frontmatter(old)[0], set(), f):
            return True
        ref = refs.get(f, "")  # 只认全局编号：epic 内的局部编号在不同 epic 之间会重复
        return bool(ref and old_changelog and re.search(rf"工单\s*{re.escape(ref)}(?![\w.])", old_changelog))

    def shipped_before(f: str) -> bool:
        """上一个 tag 之前有它的实现提交（plan 和产出目录外的文件一起提交）。"""
        try:
            out = git(root, "log", last_tag, "--full-diff", "--relative", "--name-only", "--format=%x1e",
                      "--", at_tag.get(f, f)) or ""
        except GitTimeout:
            return False
        return any(any(ln and not in_out(ln) for ln in chunk.splitlines()) for chunk in out.split("\x1e"))

    untracked = []
    for p in sorted(out_dir.rglob("*.md")) if out_dir.is_dir() else []:
        if not is_plan(p) or skipped(root, p):
            continue
        f = rel(root, p)
        fm, _ = split_frontmatter(read(p))
        commits_for = impl.get(f, [])
        if not releasable(fm, done_plans, f):
            for c in commits_for:  # 工单还没验收，但破坏性的代码已经在发布范围里
                if c["breaking"]:
                    breaking.append({"source": "commit", "sha": c["short"], "title": c["description"],
                                     "type": c["type"], "subject": c["subject"].strip(), "breaking": True,
                                     "plan": f, "plan_status": fm.get("status", ""), "unaccepted": True})
            continue
        if f not in tracked:
            untracked.append({"title": str(fm.get("title", "")) or p.stem, "type": fm.get("type", ""),
                              "ticket": str(fm.get("ticket", "")), "status": fm.get("status", ""), "file": f})
            continue
        flags = {}
        if not commits_for:
            if last_tag and released_at_tag(f, fm):
                continue  # 上一版已经包含
            if last_tag and shipped_before(f):
                flags["shipped_earlier"] = True  # 代码已随上一版发出，这次补记
            else:
                flags["no_impl"] = True  # 找不到实现提交，要人核对
        elif last_tag and released_at_tag(f, fm):
            flags["rework"] = True  # 已发布的工单又有改动
        ptype = str(fm.get("type", "")).lower()
        cat = PLAN_CATEGORY.get(ptype, "changed")
        if ptype not in PLAN_CATEGORY:
            flags["type_unknown"] = ptype or "(空)"
        is_breaking = any(c["breaking"] for c in commits_for)
        item = {"source": "plan", "title": str(fm.get("title", "")) or p.stem, "type": fm.get("type", ""),
                "ticket": str(fm.get("ticket", "")), "ref": refs.get(f, ""), "status": fm.get("status", ""), "file": f,
                "commits": [c["short"] for c in commits_for], "breaking": is_breaking, **flags}
        entries[cat].append(item)
        if is_breaking:
            breaking.append(item)
    if untracked:
        warnings.append(f"{len(untracked)} 份可发布的 plan 不受版本管理（产出目录被 git 忽略或还没提交），"
                        "无法和提交对应：待发布按提交列出，这些 plan 见 untracked_plans，只作参考")

    # 合并提交：只检查合并时另外改动的内容（--remerge-diff），普通提交已经在上面算过
    merge_changes = []
    mlines = [ln for ln in merges.splitlines() if ln.strip()]
    if len(mlines) > MERGE_CHECK_CAP:
        warnings.append(f"范围内有 {len(mlines)} 个合并提交，只检查了最近 {MERGE_CHECK_CAP} 个")
    for ln in mlines[:MERGE_CHECK_CAP]:
        msha, mshort, msubj = (ln.split("\x1f") + ["", ""])[:3]
        try:
            out = git(root, "show", "--remerge-diff", "--format=", "--name-only", "--relative", msha, "--", ".")
        except GitTimeout:
            out = None
        if out is None:
            warnings.append("无法检查合并提交里另外改动的内容（需要 git 2.36 以上）")
            break
        files = [x for x in out.splitlines() if x and not in_out(x)]
        if files:
            merge_changes.append({"sha": mshort, "subject": msubj.strip(), "files": files[:5],
                                  "file_count": len(files)})

    base, base_file = ("", "") if last_tag else project_version(root)
    bump, version = suggest_bump(last_tag, entries, breaking, base)
    return {"last_tag": last_tag, "range": rng if has_head else "", "first_release": not last_tag,
            "base_version": base, "base_version_file": base_file, "entries": entries, "breaking": breaking,
            "suggested_bump": bump, "suggested_version": version,
            "count": sum(len(entries[c]) for c in CATEGORIES if c != "other"),
            "untracked_plans": untracked, "merge_changes": merge_changes,
            "off_flow": off_flow[:OFF_FLOW_CAP], "off_flow_total": len(off_flow), "warnings": warnings}


def snapshot(root: Path, out_dir: Path) -> str:
    """扫描输入的指纹：HEAD、tag、产出目录里的 md/toml、AGENTS.md、Claude Code 记忆。写入前核对，防止旧结果晚写。"""
    import hashlib
    h = hashlib.sha256()
    for args in (("rev-parse", "-q", "--verify", "HEAD"), ("tag", "-l")):
        r = run(["git", "-C", str(root), *args])
        h.update((r.stdout if r is not None and r.returncode == 0 else "").encode())
    files = [p for p in out_dir.rglob("*") if p.suffix in (".md", ".toml") and p.name != "kanban.md"
             and not skipped(root, p)] if out_dir.is_dir() else []
    files += [root / n for n in ("AGENTS.md", "CLAUDE.md")]
    cm = claude_memory(root)
    files += [Path(i["file"]) for i in cm["items"]] if cm else []
    for p in sorted(set(files)):
        with contextlib.suppress(OSError):
            st = p.stat()
            h.update(f"{p}\0{st.st_mtime_ns}\0{st.st_size}\n".encode())
    return h.hexdigest()[:16]


def scan_board(root: Path, folder: Path) -> dict:
    st = run_tickets(root, "status", folder)
    store = st.get("store", "repo")
    if store == "repo":
        return board(run_tickets(root, "next", folder), st, plan_index(root, folder))
    # 外部看板：按本地镜像算下一步（含依赖），镜像可能不是最新
    out = board(run_tickets(root, "next", folder, synced=True), st, plan_index(root, folder))
    if isinstance(out, dict) and "error" not in out:
        out["mirror"] = f"工单存在外部看板（{store}），按本地镜像计算；要准确结果先让 Sofia 同步"
    return out


def cmd_scan(args) -> None:
    root = find_root(args.project_root)
    cfg = load_config(root)
    out_dir: Path = cfg["output_folder"]
    result = {
        "project_root": str(root),
        "project_name": cfg["project_name"],
        "output_folder": rel(root, out_dir),
        "active_initiative": cfg["active_initiative"],
        "generated_at": dt.datetime.now().astimezone().isoformat(timespec="minutes"),
        "filter": None,
        "initiatives": [],
        "unassigned": None,
        "pitfalls": pitfalls(root),
        "index": {"adrs": find_adrs(root), "party_memories": [], "project_memory": None,
                  "claude_memory": claude_memory(root)},
        "unreleased": None,
        "snapshot": None,
        "warnings": [],
    }
    if not args.initiative:  # 单专项扫描不给快照：它的结果只在对话里显示，不写 kanban.md
        result["snapshot"] = snapshot(root, out_dir)
    if out_dir == root:
        result["warnings"].append("output_folder 就是项目根目录：未归属部分会扫描整个仓库（已跳过依赖和构建目录）")
    if not out_dir.is_dir():
        if args.initiative:
            fail(f"找不到 {rel(root, out_dir)}/：还没有任何 BMad 产出，也就没有专项")
        result["warnings"].append(f"产出目录 {rel(root, out_dir)} 不存在：还没有任何 BMad 产出")
        result["unreleased"] = unreleased(root, out_dir)
        print(json.dumps(result, ensure_ascii=False, indent=1, default=str))
        return

    result["index"]["party_memories"] = party_memories(root, out_dir)
    result["index"]["project_memory"] = project_memory(root, out_dir)
    inits = sorted(d for d in out_dir.iterdir() if d.is_dir() and d.name.startswith("initiative-"))
    if args.initiative:
        want = args.initiative if args.initiative.startswith("initiative-") else f"initiative-{args.initiative}"
        inits = [d for d in inits if d.name == want]
        result["filter"] = want
        if not inits:
            fail(f"找不到 {rel(root, out_dir)}/{want}/")
    if cfg["active_initiative"] and not (out_dir / cfg["active_initiative"]).is_dir():
        result["warnings"].append(f"active_initiative = {cfg['active_initiative']}，但该文件夹不存在")

    for d in inits:
        own = d / f"{d.name}.md"
        fm, _ = split_frontmatter(read(own)) if own.is_file() else ({}, 0)
        has_tree = (d / "tickets" / "tickets.toml").is_file()
        result["initiatives"].append({
            "folder": d.name,
            "title": fm.get("title", ""),
            "status": fm.get("status", ""),
            "parent": fm.get("parent", "") if fm.get("parent") not in (None, "none") else "",
            "active": d.name == cfg["active_initiative"],
            "board": scan_board(root, d) if has_tree else {"unsliced": True},
            "items": collect(root, list(d.rglob("*.md"))),
        })
    # active 的排第一，其余按文件夹名
    result["initiatives"].sort(key=lambda x: (not x["active"], x["folder"]))

    if not args.initiative:
        loose = [p for p in out_dir.rglob("*.md")
                 if not p.relative_to(out_dir).parts[0].startswith("initiative-")
                 and p.name != "kanban.md" and p != out_dir / ".memlog.md"]  # 项目记忆单独进资料索引
        backlog = out_dir / "backlog"
        b = scan_board(root, backlog) if backlog.is_dir() else None
        result["unassigned"] = {"backlog": b, "items": collect(root, loose)}
    boards = [i["board"] for i in result["initiatives"]] + \
        ([result["unassigned"]["backlog"]] if result["unassigned"] and result["unassigned"]["backlog"] else [])
    if args.initiative:  # 待发布是全项目范围，只看一个专项时拿不到其他专项的验收状态
        result["unreleased"] = {"skipped": "只看单个专项时不计算待发布和流程外改动；去掉 --initiative 再看"}
    else:
        done_plans = {p for b in boards if isinstance(b, dict) for p in b.get("done_plans", [])}
        refs = {k: v for b in boards if isinstance(b, dict) for k, v in b.get("plan_refs", {}).items()}
        result["unreleased"] = unreleased(root, out_dir, done_plans, refs)
    print(json.dumps(result, ensure_ascii=False, indent=1, default=str))


def merge_auto(old: str | None, auto: str, title: str) -> str:
    """把 AUTO 区换成新内容；old 为 None 时新建整份文件。标记不成对时抛 ValueError。"""
    if old is None:
        return f"# 看板 · {title}\n\n## 我的备注\n\n<!-- 手写区：这里的内容每次生成都原样保留 -->\n\n{auto}\n"
    bom = "﻿" if old.startswith("﻿") else ""
    body = old[len(bom):]
    nl = "\r\n" if "\r\n" in body else "\n"  # 保留原文件的 BOM 和换行风格，标记外的内容一字不改
    lines = body.splitlines(keepends=True)
    plain = [ln.rstrip("\r\n") for ln in lines]
    fenced = fenced_lines(plain)
    b = [i for i, ln in enumerate(plain) if i not in fenced and BEGIN_RE.match(ln)]
    e = [i for i, ln in enumerate(plain) if i not in fenced and END_RE.match(ln)]
    if len(b) != 1 or len(e) != 1 or b[0] > e[0]:
        raise ValueError("markers")
    return bom + "".join(lines[:b[0]]) + auto.replace("\n", nl) + nl + "".join(lines[e[0] + 1:])


def ensure_gitignored(root: Path) -> str:
    """确保 kanban.md 不进 git：写本地的 .git/info/exclude，不改受版本管理的 .gitignore，
    这样不会在 bmad-build 提交之后留下未提交的改动。返回 added / present / unignored / skipped / failed。"""
    top = run(["git", "-C", str(root), "rev-parse", "--show-toplevel"])
    if top is None or top.returncode != 0:
        return "skipped"
    gi = root / ".gitignore"
    existing = gi.read_text(encoding="utf-8-sig", errors="replace") if gi.exists() else ""
    if any(ln.strip() in ("!kanban.md", "!/kanban.md") for ln in existing.splitlines()):
        return "unignored"
    chk = run(["git", "-C", str(root), "check-ignore", "-q", "kanban.md"])
    if chk is not None and chk.returncode == 0:
        return "present"
    ex = run(["git", "-C", str(root), "rev-parse", "--git-path", "info/exclude"])
    pre = run(["git", "-C", str(root), "rev-parse", "--show-prefix"])
    if ex is None or ex.returncode != 0 or pre is None or pre.returncode != 0:
        return "skipped"
    path = Path(ex.stdout.strip())
    path = path if path.is_absolute() else root / path
    path.parent.mkdir(parents=True, exist_ok=True)
    old = path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""
    prefix = "" if not old or old.endswith("\n") else "\n"
    pattern = re.sub(r"([*?\[\]\\!#])", r"\\\1", pre.stdout.strip())  # 路径里的通配字符要转义
    with path.open("a", encoding="utf-8") as fh:
        fh.write(f"{prefix}/{pattern}kanban.md\n")
    chk = run(["git", "-C", str(root), "check-ignore", "-q", "kanban.md"])
    return "added" if chk is not None and chk.returncode == 0 else "failed"


@contextlib.contextmanager
def locked(directory: Path):
    """同一时间只允许一个 write：对项目根目录加排他锁，不留锁文件（不支持 fcntl 的平台不加锁）。"""
    try:
        import fcntl
    except ImportError:
        yield
        return
    fd = os.open(directory, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def cmd_write(args) -> None:
    root = find_root(args.project_root)
    cfg = load_config(root)
    block = sys.stdin.read() if args.block == "-" else Path(args.block).read_text(encoding="utf-8-sig")
    block = block.strip("\n")
    if not block.strip():
        fail("看板正文为空；未做任何改动")
    if BEGIN in block or END in block:
        fail("看板正文里不能包含 AUTO 标记；未做任何改动")
    ts = dt.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M")
    auto = (f"{BEGIN} · 以下内容由 bmadx-kanban 每次整体重写，请勿手改 -->\n"
            f"> 生成于 {ts}，来源 `/bmadx-kanban`。改状态请找 Sofia（bmad-agent-po），改完重新生成。\n\n"
            f"{block}\n{END} -->")
    path = root / "kanban.md"
    if snapshot(root, cfg["output_folder"]) != args.snapshot:
        fail("扫描之后项目有了变化（或正文来自单专项扫描、旧的扫描）；重新运行 scan 再写。未做任何改动", 4)
    tracked = run(["git", "-C", str(root), "ls-files", "--error-unmatch", "--", "kanban.md"])
    if tracked is not None and tracked.returncode == 0:
        fail("kanban.md 已被 git 跟踪，写入会让工作区出现未提交的改动（挡住下一次 bmad-build）；"
             "先运行 git rm --cached kanban.md 并提交。未做任何改动", 3)
    with locked(root):
        created = not path.exists()
        try:
            old = None if created else path.read_bytes().decode("utf-8")
            text = merge_auto(old, auto, cfg["project_name"])
        except UnicodeDecodeError:
            fail("kanban.md 不是 UTF-8 编码；未做任何改动")
        except ValueError:
            fail("kanban.md 已存在，但在代码块外找不到唯一一对 BEGIN AUTO / END AUTO 标记；未做任何改动", 2)
        try:  # 先处理忽略规则，失败时看板还没动
            ignored = ensure_gitignored(root)
        except OSError as e:
            fail(f"无法写本地忽略规则（{e}）；未做任何改动")
        if ignored in ("unignored", "failed"):
            why = ("项目的 .gitignore 明确写了不忽略 kanban.md" if ignored == "unignored"
                   else "已在本地 .git/info/exclude 加了规则，但 git 仍不忽略 kanban.md（可能被上级 .gitignore 取消忽略）")
            fail(f"{why}；写入会让工作区出现未提交的改动，挡住下一次 bmad-build。看板未写入", 5)
        fd, tmp = tempfile.mkstemp(dir=root, prefix=".kanban.", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
                fh.write(text)
            os.replace(tmp, path)
        finally:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(tmp)
    print(json.dumps({"kanban": rel(root, path), "created": created, "gitignore": ignored}, ensure_ascii=False))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project-root")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan", help="只读扫描，输出 JSON")
    s.add_argument("--initiative", help="只看这一个 initiative（可省略 initiative- 前缀）")
    w = sub.add_parser("write", help="写入 kanban.md 的 AUTO 区")
    w.add_argument("--block", required=True, help="看板正文所在文件，- 表示从 stdin 读")
    w.add_argument("--snapshot", required=True, help="scan 输出的 snapshot，写入前核对扫描之后项目没变")
    args = ap.parse_args()
    {"scan": cmd_scan, "write": cmd_write}[args.cmd](args)


if __name__ == "__main__":
    main()
