#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6.0.2,<7"]
# ///
"""bmad-max-kanban：扫描 BMad 项目的进度、待澄清、暂缓与复盘遗留，并维护根目录 kanban.md。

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
SECTION_CAP = 1500  # 单个段落摘录上限（字符），防止看板素材过大
RECENT = 5
TIMEOUT = 180  # 调用 uv 的子进程超时（秒）

NOTE_KINDS = ("Assumption", "Open question", "Unknown", "Parked", "Decision", "Source conflict", "Dropped", "Waits on")
NOTE_RE = re.compile(r"^\s*[-*]\s+(" + "|".join(re.escape(k) for k in NOTE_KINDS) + r")\b[^:]*:\s*(.*)$")
MEMLOG_RE = re.compile(r"^-\s+\((question|assumption|decision)[^)]*\)\s*(.*)$")
REVIEW_OPEN_RE = re.compile(r"^\s*-\s+\[ \]\s+\[Review\]\[(\w+)\]\s*(.*)$")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*$")
FENCE_RE = re.compile(r"^\s*(```|~~~)")
COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
TICKET_TYPES = {"initiative", "epic", "story", "bug", "spike"}
ADR_RE = re.compile(r"^adr-.+\.md$")
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "_bmad", ".claude", ".agents", "dist", "build",
             "__pycache__", "target", "coverage", ".next", ".cache"}

SEMVER_TAG_RE = re.compile(r"^(v?)(\d+)\.(\d+)\.(\d+)$")
CC_RE = re.compile(r"^(\w+)(?:\(([^)]*)\))?(!)?:\s*(.+)$")
# 待发布条目分类：plan 的 type 与 Conventional Commits 的前缀
PLAN_CATEGORY = {"feature": "added", "bugfix": "fixed", "refactor": "changed", "chore": "other"}
COMMIT_CATEGORY = {"feat": "added", "fix": "fixed", "perf": "changed", "refactor": "changed", "revert": "removed",
                   "security": "security"}
CATEGORIES = ("added", "changed", "fixed", "removed", "security", "other")

# 由文档 frontmatter 的 template 字段决定摘哪几段（bmad-ingest 会议笔记与方法模块文档模板）
TEMPLATE_SECTIONS = {
    "standup": ("meeting", ["Blockers", "After the standup"]),
    "retrospective": ("meeting", ["Actions agreed", "Discussed, not agreed"]),
    "sprint-review": ("meeting", ["New requests", "Outcome"]),
    "discovery-workshop": ("meeting", ["Open questions", "Risks and concerns"]),
    "postmortem": ("postmortem", ["Action items"]),
    "prd": ("prd", ["Non-goals", "MVP scope", "Decisions", "Open questions"]),
}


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


def headings(lines: list[str]) -> dict[int, tuple[int, str]]:
    """行下标 -> (标题级别, 标题文字)，代码块里的 # 行不算标题。"""
    out, fenced = {}, False
    for i, ln in enumerate(lines):
        if FENCE_RE.match(ln):
            fenced = not fenced
            continue
        if not fenced:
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


def plan_key(row: dict) -> tuple:
    """工单行对应 plan 的键：(epic 文件夹名, ticket)；没有 id 的工单用文件名（去掉 .md）。"""
    rid = row.get("id")
    return row.get("epic"), str(rid) if rid is not None else Path(row.get("file") or "").stem


def plan_index(root: Path, folder: Path) -> dict:
    """(epic 文件夹名, ticket) -> {path, mtime}。plan 放在 epic 的 tickets/ 里，或直接放在 backlog/ 里。"""
    idx = {}
    for p in folder.rglob("*.md"):
        if not is_plan(p):
            continue
        fm, _ = split_frontmatter(read(p))
        ticket = str(fm.get("ticket", "")).strip()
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
        return {"parent": True, "initiatives": st.get("initiatives"),
                "ready": nxt.get("ready", []) if "error" not in nxt else []}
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
        "to_accept": [s(r) for r in rows if r.get("status") == "built"],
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
    out = {"columns": cols, "counts": counts, "issues": issues, "store": st.get("store", "repo")}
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
                           "research", "plan_notes")}
    for p in sorted(files):
        if skipped(root, p):
            continue
        try:
            text = read(p)
        except OSError:
            continue
        lines = text.splitlines()
        fm, body = split_frontmatter(text)
        f = rel(root, p)
        name = p.name
        parts = Path(f).parts

        if "party-mode" in parts:  # 讨论组记忆只进资料索引，不当待办扫
            continue

        if name.endswith(".memlog.md"):
            if p.parent.name.startswith("research-"):  # 研究过程的问题由研究报告回答，不算待办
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
            for i, ln in enumerate(lines, 1):
                m = REVIEW_OPEN_RE.match(ln)
                if m:
                    out["plan_reviews"].append({"kind": m.group(1), "text": m.group(2), "file": f, "line": i,
                                                "plan_status": status})
            for sec in sections(lines, ["Open Questions"], body):
                out["plan_open_questions"].append({**_public(sec), "file": f})
            deferred = fm.get("deferred") or []
            for item in deferred if isinstance(deferred, list) else [deferred]:
                out["plan_deferred"].append({"item": item, "file": f, "plan_status": status})
            for sec in sections(lines, ["Implementation Notes"], body):
                out["plan_notes"].append({"title": fm.get("title", ""), "ticket": str(fm.get("ticket", "")),
                                          "status": status, "line": sec["line"],
                                          "entries": sum(1 for ln in sec["text"].splitlines() if ln.strip()),
                                          "updated": mtime_date(p), "file": f})
            continue

        if name.endswith("-retrospective.md") and p.parent.name.startswith("epic-"):
            secs = [_public(s) for s in sections(lines, ["Action items", "Acceptance verdict", "Open questions"], body)]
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
                if s.startswith("- Open:") or (s.startswith("- Result:") and re.search(r"\b(deferred|open)\b", s, re.IGNORECASE)):
                    out["walkthrough"].append({"entry": entry, "text": s[2:], "file": f, "line": i})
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
        if (folder.startswith("research-") and name == f"{folder}.md") or \
                (name.startswith("research-") and not folder.startswith("research-")):
            out["research"].append({"title": doc_title(fm, lines, p.stem), "updated": mtime_date(p), "file": f})
            continue
        if folder.startswith("architecture-") and name == f"{folder}.md":
            for sec in sections(lines, ["Deferred"], body):
                out["architecture_deferred"].append({**_public(sec), "file": f})
            continue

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
                key = {"meeting": "meetings", "postmortem": "postmortems", "prd": "prd"}[bucket]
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
        paths = [root / ln for ln in git.stdout.split("\0") if ln and ADR_RE.match(Path(ln).name)]
    if paths is None:  # 不是 git 仓库或 git 不可用时才遍历目录
        paths = [p for p in root.rglob("adr-*.md") if not skipped(root, p)]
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


def parse_commit(subject: str, body: str = "") -> dict:
    """按 Conventional Commits 解析提交标题，返回 {type, scope, breaking, description, category}。"""
    m = CC_RE.match(subject.strip())
    if not m:
        return {"type": "", "scope": "", "breaking": False, "description": subject.strip(), "category": "other"}
    ctype = m.group(1).lower()
    breaking = bool(m.group(3)) or "BREAKING CHANGE" in body or "BREAKING-CHANGE" in body
    return {"type": ctype, "scope": m.group(2) or "", "breaking": breaking, "description": m.group(4).strip(),
            "category": COMMIT_CATEGORY.get(ctype, "other")}


def suggest_bump(last_tag: str, entries: dict, breaking: list) -> tuple[str, str]:
    """返回 (建议的升级级别, 建议的版本号)。没有可发布的改动时返回 ("", "")。"""
    if not breaking and not any(entries[c] for c in CATEGORIES if c != "other"):
        return "", ""
    m = SEMVER_TAG_RE.match(last_tag or "")
    prefix, major, minor, patch = (m.group(1), int(m.group(2)), int(m.group(3)), int(m.group(4))) if m \
        else ("v", 0, 0, 0)
    if breaking:
        bump = "minor" if major == 0 else "major"  # 0.x 阶段破坏性改动只升中版本
    elif entries["added"]:
        bump = "minor"
    else:
        bump = "patch"
    if not m:
        return bump, f"{prefix}0.1.0"
    if bump == "major":
        major, minor, patch = major + 1, 0, 0
    elif bump == "minor":
        minor, patch = minor + 1, 0
    else:
        patch += 1
    return bump, f"{prefix}{major}.{minor}.{patch}"


def git(root: Path, *args: str) -> str | None:
    r = run(["git", "-C", str(root), *args])
    return r.stdout if r is not None and r.returncode == 0 else None


def unreleased(root: Path, out_dir: Path) -> dict:
    """上一个版本 tag 以来已验收（done）的 plan，加上不挂 plan 的提交，按类别分好，并建议下一个版本号。"""
    if git(root, "rev-parse", "--show-toplevel") is None:
        return {"error": "不是 git 仓库，无法确定上次发版"}
    tags = git(root, "tag", "-l", "--sort=-v:refname") or ""
    last_tag = next((t for t in tags.splitlines() if SEMVER_TAG_RE.match(t.strip())), "")
    has_head = git(root, "rev-parse", "--verify", "HEAD") is not None
    rng = f"{last_tag}..HEAD" if last_tag else "HEAD"
    entries: dict[str, list] = {c: [] for c in CATEGORIES}
    breaking: list[dict] = []

    for p in sorted(out_dir.rglob("*.md")) if out_dir.is_dir() else []:
        if not is_plan(p) or skipped(root, p):
            continue
        fm, _ = split_frontmatter(read(p))
        if fm.get("status") != "done":
            continue
        f = rel(root, p)
        if last_tag:  # 打 tag 时已经是 done 的 plan 属于之前的版本
            old = git(root, "show", f"{last_tag}:{f}")
            if old is not None and split_frontmatter(old)[0].get("status") == "done":
                continue
        cat = PLAN_CATEGORY.get(str(fm.get("type", "")).lower(), "changed")
        entries[cat].append({"source": "plan", "title": str(fm.get("title", "")) or p.stem,
                             "type": fm.get("type", ""), "ticket": str(fm.get("ticket", "")), "file": f})

    if has_head:
        log = git(root, "log", rng, "--no-merges", "--name-only", "--format=%x1e%h%x1f%s%x1f%b%x1f") or ""
        for chunk in log.split("\x1e"):
            if not chunk.strip():
                continue
            parts = chunk.split("\x1f")
            if len(parts) < 4:
                continue
            sha, subject, body, files = parts[0].strip(), parts[1], parts[2], parts[3].split()
            if any(is_plan(Path(x)) for x in files):  # bmad-build 的提交，已由 plan 代表
                continue
            c = parse_commit(subject, body)
            if c["type"] == "chore" and c["scope"] == "release":
                continue
            item = {"source": "commit", "sha": sha, "title": c["description"], "type": c["type"],
                    "scope": c["scope"], "subject": subject.strip()}
            entries[c["category"]].append(item)
            if c["breaking"]:
                breaking.append(item)

    bump, version = suggest_bump(last_tag, entries, breaking)
    return {"last_tag": last_tag, "range": rng if has_head else "", "entries": entries, "breaking": breaking,
            "suggested_bump": bump, "suggested_version": version,
            "count": sum(len(entries[c]) for c in CATEGORIES if c != "other")}


def scan_board(root: Path, folder: Path) -> dict:
    st = run_tickets(root, "status", folder)
    store = st.get("store", "repo")
    nxt = run_tickets(root, "next", folder) if store == "repo" else \
        {"error": f"工单存在外部看板（{store}），列为近似分组；准确结果要先让 Sofia 同步"}
    return board(nxt, st, plan_index(root, folder))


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
        "index": {"adrs": find_adrs(root), "party_memories": []},
        "unreleased": unreleased(root, out_dir),
        "warnings": [],
    }
    if out_dir == root:
        result["warnings"].append("output_folder 就是项目根目录：未归属部分会扫描整个仓库（已跳过依赖和构建目录）")
    if not out_dir.is_dir():
        result["warnings"].append(f"产出目录 {rel(root, out_dir)} 不存在：还没有任何 BMad 产出")
        print(json.dumps(result, ensure_ascii=False, indent=1, default=str))
        return

    result["index"]["party_memories"] = party_memories(root, out_dir)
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
                 if not p.relative_to(out_dir).parts[0].startswith("initiative-") and p.name != "kanban.md"]
        backlog = out_dir / "backlog"
        b = scan_board(root, backlog) if backlog.is_dir() else None
        result["unassigned"] = {"backlog": b, "items": collect(root, loose)}
    print(json.dumps(result, ensure_ascii=False, indent=1, default=str))


def merge_auto(old: str | None, auto: str, title: str) -> str:
    """把 AUTO 区换成新内容；old 为 None 时新建整份文件。标记不成对时抛 ValueError。"""
    if old is None:
        return f"# 看板 · {title}\n\n## 我的备注\n\n<!-- 手写区：这里的内容每次生成都原样保留 -->\n\n{auto}\n"
    lines = old.lstrip("﻿").splitlines(keepends=True)
    b = [i for i, ln in enumerate(lines) if ln.lstrip().startswith(BEGIN)]
    e = [i for i, ln in enumerate(lines) if ln.lstrip().startswith(END)]
    if len(b) != 1 or len(e) != 1 or b[0] > e[0]:
        raise ValueError("markers")
    return "".join(lines[:b[0]]) + auto + "\n" + "".join(lines[e[0] + 1:])


def ensure_gitignored(root: Path) -> str:
    """确保 kanban.md 被 git 忽略。返回 added / present / unignored / skipped。"""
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
    prefix = "" if not existing or existing.endswith("\n") else "\n"
    with gi.open("a", encoding="utf-8") as fh:
        fh.write(f"{prefix}/kanban.md\n")
    return "added"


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
    auto = (f"{BEGIN} · 以下内容由 bmad-max-kanban 每次整体重写，请勿手改 -->\n"
            f"> 生成于 {ts}，来源 `/bmad-max-kanban`。改状态请找 Sofia（bmad-agent-po），改完重新生成。\n\n"
            f"{block}\n{END} -->")
    path = root / "kanban.md"
    with locked(root):
        created = not path.exists()
        try:
            text = merge_auto(None if created else read(path), auto, cfg["project_name"])
        except ValueError:
            fail("kanban.md 已存在，但找不到唯一一对 BEGIN AUTO / END AUTO 标记；未做任何改动", 2)
        fd, tmp = tempfile.mkstemp(dir=root, prefix=".kanban.", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(text)
            os.replace(tmp, path)
        finally:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(tmp)
    print(json.dumps({"kanban": rel(root, path), "created": created, "gitignore": ensure_gitignored(root)},
                     ensure_ascii=False))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project-root")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan", help="只读扫描，输出 JSON")
    s.add_argument("--initiative", help="只看这一个 initiative（可省略 initiative- 前缀）")
    w = sub.add_parser("write", help="写入 kanban.md 的 AUTO 区")
    w.add_argument("--block", required=True, help="看板正文所在文件，- 表示从 stdin 读")
    args = ap.parse_args()
    {"scan": cmd_scan, "write": cmd_write}[args.cmd](args)


if __name__ == "__main__":
    main()
