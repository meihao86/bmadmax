#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6.0.2,<7"]
# ///
"""bmad-max-kanban：扫描 BMad 项目的进度、待澄清、暂缓与复盘遗留，并维护根目录 kanban.md。

  scan  [--initiative <名称>]   只读扫描，向 stdout 输出一个 JSON
  write --block <文件|->         把看板正文写进 kanban.md 的 AUTO 区，手写区原样保留

项目根目录取 --project-root，否则从当前目录向上找第一个含 _bmad/ 的文件夹。
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import subprocess
import sys
from pathlib import Path

import yaml

BEGIN = "<!-- BEGIN AUTO"
END = "<!-- END AUTO"
SECTION_CAP = 1500  # 单个段落摘录上限（字符），防止看板素材过大
RECENT = 5

NOTE_KINDS = ("Assumption", "Open question", "Unknown", "Parked", "Decision", "Source conflict", "Dropped", "Waits on")
NOTE_RE = re.compile(r"^\s*[-*]\s+(" + "|".join(re.escape(k) for k in NOTE_KINDS) + r")\b[^:]*:\s*(.*)$")
MEMLOG_RE = re.compile(r"^-\s+\((question|assumption|decision)[^)]*\)\s*(.*)$")
REVIEW_OPEN_RE = re.compile(r"^\s*-\s+\[ \]\s+\[Review\]\[(\w+)\]\s*(.*)$")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*$")
COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
TICKET_TYPES = {"initiative", "epic", "story", "bug", "spike"}
ADR_RE = re.compile(r"^adr-.+\.md$")
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "_bmad", ".claude", ".agents", "dist", "build", "__pycache__"}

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
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", check=False)
    if r.returncode != 0:
        fail(f"读取 BMad 配置失败：{r.stderr.strip() or r.stdout.strip()}")
    raw = json.loads(r.stdout or "{}")
    out = raw.get("core.output_folder") or "{project-root}/_bmad-output"
    out = Path(out.replace("{project-root}", str(root)))
    if not out.is_absolute():
        out = root / out
    return {
        "project_name": raw.get("core.project_name") or root.name,
        "output_folder": out,
        "active_initiative": raw.get("core.active_initiative") or "",
    }


def rel(root: Path, p: Path) -> str:
    try:
        return p.resolve().relative_to(root).as_posix()
    except ValueError:
        return p.as_posix()


def split_frontmatter(text: str) -> tuple[dict, int]:
    """返回 (frontmatter, 正文起始行号的偏移)。没有或解析失败时返回 ({}, 0)。"""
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


def sections(lines: list[str], names: list[str], start: int = 0) -> list[dict]:
    """按标题名（不区分大小写，前缀匹配）摘出段落正文，带起始行号。"""
    wanted = [n.lower() for n in names]
    found = []
    i = start
    while i < len(lines):
        m = HEADING_RE.match(lines[i])
        if m and any(m.group(2).lower().startswith(w) for w in wanted):
            level, title, body_start = len(m.group(1)), m.group(2), i + 1
            j = body_start
            while j < len(lines):
                n = HEADING_RE.match(lines[j])
                if n and len(n.group(1)) <= level:
                    break
                j += 1
            body = COMMENT_RE.sub("", "\n".join(lines[body_start:j])).strip()
            if body:
                found.append({"heading": title, "line": i + 1, "text": body[:SECTION_CAP],
                              "truncated": len(body) > SECTION_CAP})
            i = j
            continue
        i += 1
    return found


def run_tickets(root: Path, cmd: str, folder: str) -> dict:
    r = subprocess.run(
        ["uv", "run", "-q", str(root / "_bmad/method/scripts/tickets.py"), "--project-root", str(root), cmd, folder],
        capture_output=True, text=True, encoding="utf-8", check=False,
    )
    try:
        data = json.loads(r.stdout) if r.stdout.strip() else {}
    except json.JSONDecodeError:
        data = {}
    if r.returncode != 0 or "error" in data or not data:
        return {"error": data.get("error") or r.stderr.strip() or r.stdout.strip() or f"tickets.py {cmd} 失败"}
    return data


def plan_index(root: Path, folder: Path) -> dict:
    """(epic 文件夹名, ticket) -> {path, mtime}。plan 放在 epic 的 tickets/ 里，或直接放在 backlog/ 里。"""
    idx = {}
    for p in folder.rglob("*-plan.md"):
        fm, _ = split_frontmatter(p.read_text(encoding="utf-8", errors="replace"))
        ticket = str(fm.get("ticket", "")).strip()
        if not ticket:
            continue
        epic = p.parent.parent.name if p.parent.name == "tickets" else p.parent.name
        idx[(epic, ticket)] = {"path": rel(root, p), "mtime": p.stat().st_mtime}
    return idx


def slim(row: dict, plans: dict) -> dict:
    keep = ("ref", "epic", "title", "type", "status", "risk", "assignee", "blocked_reason", "unknown", "waiting_on", "after")
    out = {k: row[k] for k in keep if row.get(k) not in (None, "", [])}
    key = (row.get("epic"), str(row["id"]) if row.get("id") is not None else Path(row.get("file") or "").stem)
    if key in plans:
        out["plan"] = plans[key]["path"]
    return out


def board(nxt: dict, st: dict, plans: dict) -> dict:
    """把 tickets.py 的 next/status 归成看板列。"""
    if "error" in nxt or "error" in st:
        return {"error": nxt.get("error") or st.get("error")}
    if "initiatives" in st:  # 父 initiative：下面挂子 initiative，没有自己的工单
        return {"parent": True, "initiatives": st.get("initiatives"), "ready": nxt.get("ready", [])}
    rows = st.get("tickets", [])
    s = lambda r: slim(r, plans)
    done = [r for r in rows if r.get("state") == "done"]
    done.sort(key=lambda r: plans.get((r.get("epic"), str(r.get("id"))), {}).get("mtime", 0), reverse=True)
    unrefined = [
        {"epic": e.get("slug"), "id": e.get("id")}
        for e in st.get("epics", [])
        if e.get("refined") is False and e.get("status") not in ("done", "dropped")
    ]
    cols = {
        "blocked": [s(r) for r in nxt.get("blocked", [])],
        "to_accept": [s(r) for r in rows if r.get("status") == "built"],
        "in_progress": [s(r) for r in nxt.get("in_progress", []) if r.get("status") != "built"],
        "ready_to_start": [s(r) for r in nxt.get("ready_to_start", [])],
        "ready_to_refine": [s(r) for r in nxt.get("ready_to_refine", [])],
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
    return {"columns": cols, "counts": counts, "issues": issues}


def doc_title(fm: dict, lines: list[str], fallback: str) -> str:
    if fm.get("title"):
        return str(fm["title"])
    for ln in lines:
        m = HEADING_RE.match(ln)
        if m and len(m.group(1)) == 1:
            return m.group(2)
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
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        lines = text.splitlines()
        fm, body = split_frontmatter(text)
        f = rel(root, p)
        name = p.name

        if "party-mode" in p.parts:  # 讨论组记忆只进资料索引，不当待办扫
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

        if name.endswith("-plan.md"):
            for i, ln in enumerate(lines, 1):
                m = REVIEW_OPEN_RE.match(ln)
                if m:
                    out["plan_reviews"].append({"kind": m.group(1), "text": m.group(2), "file": f, "line": i,
                                                "plan_status": fm.get("status", "")})
            for sec in sections(lines, ["Open Questions"], body):
                out["plan_open_questions"].append({**sec, "file": f})
            for item in fm.get("deferred") or []:
                out["plan_deferred"].append({"item": item, "file": f, "plan_status": fm.get("status", "")})
            for sec in sections(lines, ["Implementation Notes"], body):
                out["plan_notes"].append({"title": fm.get("title", ""), "ticket": str(fm.get("ticket", "")),
                                          "status": fm.get("status", ""), "line": sec["line"],
                                          "entries": sum(1 for ln in sec["text"].splitlines() if ln.strip()),
                                          "updated": mtime_date(p), "file": f})
            continue

        if name.endswith("-retrospective.md") and p.parent.name.startswith("epic-"):
            secs = sections(lines, ["Action items", "Acceptance verdict", "Verdict"], body)
            if secs:
                out["epic_retrospectives"].append({"file": f, "sections": secs})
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
                for k, ln in enumerate(lines[sec["line"]:], sec["line"] + 1):
                    if HEADING_RE.match(ln):
                        break
                    m = NOTE_RE.match(ln)
                    if m:
                        out["notes"].append({"kind": m.group(1), "text": m.group(2).strip() or ln.strip(),
                                             "ticket_type": ftype, "title": fm.get("title", ""), "file": f, "line": k})
            continue

        folder = p.parent.name
        if (folder.startswith("research-") and name == f"{folder}.md") or \
                (name.startswith("research-") and not folder.startswith("research-")):
            out["research"].append({"title": doc_title(fm, lines, p.stem), "updated": mtime_date(p), "file": f})
            continue
        if folder.startswith("architecture-") and name == f"{folder}.md":
            for sec in sections(lines, ["Deferred"], body):
                out["architecture_deferred"].append({**sec, "file": f})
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
            secs = sections(lines, names, body)
            if secs:
                key = {"meeting": "meetings", "postmortem": "postmortems", "prd": "prd"}[bucket]
                out[key].append({"template": template, "title": fm.get("title", ""), "file": f, "sections": secs})
    return {k: v for k, v in out.items() if v}


def pitfalls(root: Path) -> dict | None:
    for name in ("AGENTS.md", "CLAUDE.md"):
        p = root / name
        if not p.is_file():
            continue
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        for i, ln in enumerate(lines):
            m = HEADING_RE.match(ln)
            if m and "pitfall" in m.group(2).lower():
                level = len(m.group(1))
                bullets = []
                for ln2 in lines[i + 1:]:
                    n = HEADING_RE.match(ln2)
                    if n and len(n.group(1)) <= level:
                        break
                    if re.match(r"^\s*[-*]\s+\S", ln2):
                        bullets.append(ln2.strip()[2:])
                return {"file": name, "line": i + 1, "count": len(bullets), "items": bullets[:20]}
    return None


def find_adrs(root: Path) -> list[dict]:
    """全仓库找 adr-*.md：放在相关代码旁边，或 docs/decisions/ 下。"""
    paths: list[Path] = []
    if (root / ".git").exists():
        r = subprocess.run(["git", "-C", str(root), "ls-files", "--cached", "--others", "--exclude-standard"],
                           capture_output=True, text=True, encoding="utf-8", check=False)
        if r.returncode == 0:
            paths = [root / ln for ln in r.stdout.splitlines() if ADR_RE.match(Path(ln).name)]
    if not paths:
        paths = [p for p in root.rglob("adr-*.md") if not SKIP_DIRS.intersection(p.relative_to(root).parts)]
    out = []
    for p in sorted(set(paths)):
        if not p.is_file():
            continue
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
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
    for skills in (root / ".claude/skills", root / ".agents/skills"):
        skill = skills / "bmad-party-mode"
        if skill.is_dir():
            r = subprocess.run(["uv", "run", "-q", str(root / "_bmad/scripts/resolve_customization.py"),
                                "--skill", str(skill), "--project-root", str(root), "--key", "workflow.memory_dir"],
                               capture_output=True, text=True, encoding="utf-8", check=False)
            try:
                val = json.loads(r.stdout).get("workflow.memory_dir") or ""
            except (json.JSONDecodeError, AttributeError):
                val = ""
            if val:
                val = val.replace("{output_folder}", str(out_dir)).replace("{project-root}", str(root))
                base = Path(val) if Path(val).is_absolute() else root / val
            break
    out = []
    if base.is_dir():
        for m in sorted(base.glob("*/.memlog.md")):
            n = sum(1 for ln in m.read_text(encoding="utf-8", errors="replace").splitlines() if ln.startswith("- "))
            out.append({"party": m.parent.name, "entries": n, "updated": mtime_date(m), "file": rel(root, m)})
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
        "index": {"adrs": find_adrs(root), "party_memories": []},
        "warnings": [],
    }
    if not out_dir.is_dir():
        result["warnings"].append(f"产出目录 {rel(root, out_dir)} 不存在：还没有任何 BMad 产出")
        print(json.dumps(result, ensure_ascii=False, indent=1))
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
        fm, _ = split_frontmatter(own.read_text(encoding="utf-8", errors="replace")) if own.is_file() else ({}, 0)
        plans = plan_index(root, d)
        has_tree = (d / "tickets" / "tickets.toml").is_file()
        b = board(run_tickets(root, "next", d.name), run_tickets(root, "status", d.name), plans) if has_tree \
            else {"unsliced": True}
        result["initiatives"].append({
            "folder": d.name,
            "title": fm.get("title", ""),
            "status": fm.get("status", ""),
            "parent": fm.get("parent", "") if fm.get("parent") not in (None, "none") else "",
            "active": d.name == cfg["active_initiative"],
            "board": b,
            "items": collect(root, [p for p in d.rglob("*.md")]),
        })
    # active 的排第一，其余按文件夹名
    result["initiatives"].sort(key=lambda x: (not x["active"], x["folder"]))

    if not args.initiative:
        loose = [p for p in out_dir.rglob("*.md")
                 if not p.relative_to(out_dir).parts[0].startswith("initiative-")]
        backlog = out_dir / "backlog"
        b = None
        if backlog.is_dir():
            b = board(run_tickets(root, "next", "backlog"), run_tickets(root, "status", "backlog"),
                      plan_index(root, backlog))
        result["unassigned"] = {"backlog": b, "items": collect(root, loose)}
    print(json.dumps(result, ensure_ascii=False, indent=1))


def cmd_write(args) -> None:
    root = find_root(args.project_root)
    cfg = load_config(root)
    block = sys.stdin.read() if args.block == "-" else Path(args.block).read_text(encoding="utf-8")
    block = block.strip("\n")
    if BEGIN in block or END in block:
        fail("看板正文里不能包含 AUTO 标记")
    ts = dt.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M")
    auto = (f"{BEGIN} · 以下内容由 bmad-max-kanban 每次整体重写，请勿手改 -->\n"
            f"> 生成于 {ts}，来源 `/bmad-max-kanban`。改状态请找 Sofia（bmad-agent-po），改完重新生成。\n\n"
            f"{block}\n{END} -->")
    path = root / "kanban.md"
    created = not path.exists()
    if created:
        text = (f"# 看板 · {cfg['project_name']}\n\n## 我的备注\n\n"
                f"<!-- 手写区：这里的内容每次生成都原样保留 -->\n\n{auto}\n")
    else:
        old = path.read_text(encoding="utf-8")
        lines = old.splitlines(keepends=True)
        b = [i for i, ln in enumerate(lines) if ln.lstrip().startswith(BEGIN)]
        e = [i for i, ln in enumerate(lines) if ln.lstrip().startswith(END)]
        if len(b) != 1 or len(e) != 1 or b[0] > e[0]:
            fail("kanban.md 已存在，但找不到唯一一对 BEGIN AUTO / END AUTO 标记；未做任何改动", 2)
        text = "".join(lines[:b[0]]) + auto + "\n" + "".join(lines[e[0] + 1:])
    path.write_text(text, encoding="utf-8")

    gi = root / ".gitignore"
    if not (root / ".git").exists() and not gi.exists():
        gitignore = "skipped（不是 git 仓库）"
    else:
        existing = gi.read_text(encoding="utf-8").splitlines() if gi.exists() else []
        if any(ln.strip() in ("kanban.md", "/kanban.md") for ln in existing):
            gitignore = "present"
        else:
            prefix = "" if not existing or gi.read_text(encoding="utf-8").endswith("\n") else "\n"
            with gi.open("a", encoding="utf-8") as fh:
                fh.write(f"{prefix}/kanban.md\n")
            gitignore = "added"
    print(json.dumps({"kanban": rel(root, path), "created": created, "gitignore": gitignore}, ensure_ascii=False))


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
