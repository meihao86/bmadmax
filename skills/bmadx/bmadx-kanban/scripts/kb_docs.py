"""BMad 产出文档：待澄清、暂缓、复盘、会议等素材，以及资料索引（ADR、讨论组记忆、项目记忆、Claude Code 记忆）。"""

from __future__ import annotations

import contextlib
import json
import os
import re
from pathlib import Path

from kb_common import (
    COMMENT_RE,
    HEADING_RE,
    _public,
    bmad_dir,
    doc_title,
    fenced_lines,
    headings,
    is_plan,
    mtime_date,
    read,
    rel,
    run,
    section_span,
    sections,
    skipped,
    split_frontmatter,
)

NOTE_KINDS = ("Assumption", "Open question", "Unknown", "Parked", "Decision", "Source conflict", "Dropped", "Waits on")
NOTE_RE = re.compile(r"^\s*[-*]\s+(" + "|".join(re.escape(k) for k in NOTE_KINDS) + r")\b[^:]*:\s*(.*)$")
MEMLOG_RE = re.compile(r"^-\s+\((question|assumption|decision)[^)]*\)\s*(.*)$")
REVIEW_OPEN_RE = re.compile(r"^\s*-\s+\[ \]\s+\[Review\]\[(\w+)\]\s*(.*)$")
# program 是 BMad 7 新增的顶层容器
TICKET_TYPES = {"program", "initiative", "epic", "story", "bug", "spike"}
ADR_RE = re.compile(r"^adr-.+\.md$")
# 由文档 frontmatter 的 template 字段决定摘哪几段（bmad-ingest 会议笔记与方法模块文档模板）。
# 标题按前缀匹配；6.13 的旧模板和旧标题保留，7.x 的新标题一并列出。
TEMPLATE_SECTIONS = {
    # bmad-ingest 的会议与导入笔记（method 和 core-tools 的模板）
    "standup": ("meeting", ["Blockers", "After the standup"]),
    "retrospective": ("meeting", ["Actions agreed", "Discussed, not agreed", "Last retro's actions"]),
    "sprint-review": ("meeting", ["New requests", "Outcome"]),
    "discovery-workshop": ("meeting", ["Open questions", "Risks and concerns", "Decisions", "Out of scope"]),
    "meeting": ("meeting", ["Decisions", "Action items", "Open questions"]),
    "thread": ("meeting", ["Decisions", "Commitments", "Waiting on an answer"]),
    "one-on-one": ("meeting", ["Commitments", "Follow-ups from last time"]),
    "document": ("meeting", ["Asks and obligations"]),
    "voice-memo": ("meeting", ["To-dos", "Questions"]),
    # bmad-facilitate 的文档模板
    "postmortem": ("postmortem", ["Action items"]),
    "security-review": ("security", ["Risk decisions", "Remediation plan", "Open questions"]),
    # bmad-agent-pm 的规划文档（7.x 的 prd 改成 Scope and non-goals、Deferred decisions and risks）
    "prd": ("prd", ["Non-goals", "MVP scope", "Decisions", "Open questions", "Scope and non-goals",
                    "Deferred decisions and risks"]),
    "prd-program": ("prd", ["Scope and non-goals", "Deferred decisions and risks"]),
    "prd-epic": ("prd", ["Changes to the parent", "Open questions"]),
    "prd-light": ("prd", ["Non-goals", "Open questions"]),
    "brd": ("prd", ["Constraints and assumptions", "Open questions"]),
    "srs": ("prd", ["Open questions"]),
    "agent-spec": ("prd", ["Open questions"]),
    "charter": ("prd", ["Risks and issues"]),
}
BUCKETS = {"meeting": "meetings", "postmortem": "postmortems", "prd": "prd", "security": "security_reviews"}
# BMad 7 起架构和 UX 文档由 bmad-facilitate 按模板写，路径可以任意指定，只能靠 template 认：模板 -> 摘哪几段
ARCH_TEMPLATES = {
    "arch-spine": ["Explicitly deferred decisions", "Open questions"],
    "arch-epic": ["Spine impact and deferred", "Open questions"],
    "arch-enterprise": ["Explicitly deferred decisions", "Open questions"],
    "solution-design": ["Rollout and risks", "Open questions"],
    "migration-plan": ["Rollback and point of no return", "Open questions"],
    "api-design": ["Open questions"],
    "production-readiness": ["Launch blockers and verdict"],
    "agent-readiness": ["Remediation backlog"],
}
UX_TEMPLATES = {
    "ux-system": ["Open questions"],
    "ux-epic": ["System impact and deferred", "Open questions"],
    "ux-quick": ["Open questions"],
    "ux-audit": ["Remediation backlog"],
    "design-direction": ["Open questions"],
    "brand-identity": ["Open questions"],
    "website-design": ["Open questions"],
    "trigger-map": ["Open questions"],
}
KNOWN_TEMPLATES = set(TEMPLATE_SECTIONS) | set(ARCH_TEMPLATES) | set(UX_TEMPLATES) | {"decision-record"}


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

        # 文件名像 plan、但 frontmatter 写的是已知文档模板（如 migration-plan.md）的，按文档处理
        if is_plan(p) and str(fm.get("template", "")).lower() not in KNOWN_TEMPLATES:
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
        template = str(fm.get("template", "")).lower()
        # 6.13：architecture-<slug>/ 运行文件夹或 type: architecture-spine；7.x：按 template 认（arch-spine 等）
        if (folder.startswith("architecture-") and main) or str(fm.get("type", "")) == "architecture-spine" \
                or template in ARCH_TEMPLATES:
            out["architecture"].append({"title": str(fm.get("name") or "") or doc_title(fm, lines, p.stem),
                                        "template": template, "status": fm.get("status", ""),
                                        "updated": mtime_date(p), "file": f})
            for sec in sections(lines, ARCH_TEMPLATES.get(template, ["Deferred"]), body):
                out["architecture_deferred"].append({**_public(sec), "template": template, "file": f})
            continue
        if (folder.startswith("ux-") and main) or template in UX_TEMPLATES or (
                name in ("DESIGN.md", "EXPERIENCE.md") and not (p.parent / f"{folder}.md").is_file()):
            item = {"title": doc_title(fm, lines, p.stem), "template": template, "updated": mtime_date(p), "file": f,
                    "open_questions": []}
            for extra in [p] + ([p.parent / "DESIGN.md", p.parent / "EXPERIENCE.md"] if main else []):
                if extra.is_file():
                    if extra != p:
                        item[extra.stem.lower()] = rel(root, extra)
                    xl = read(extra).splitlines()
                    names = UX_TEMPLATES.get(template, ["Open questions"]) if extra == p else ["Open questions"]
                    item["open_questions"] += [{**_public(x), "file": rel(root, extra)}
                                               for x in sections(xl, names, split_frontmatter("\n".join(xl))[1])]
            out["ux"].append(item)
            continue
        if name in ("DESIGN.md", "EXPERIENCE.md"):
            continue  # 已随 ux-<slug>.md 一起收
        if "template" in name.lower():
            continue  # 模板文件（adr-template.md、x.template.md）不是真的文档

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
    """bmad-party-mode 的讨论组记忆：默认在 {output_folder}/party-mode/memories/<讨论组>/memory.md（6.13 是 .memlog.md）。"""
    base = out_dir / "party-mode" / "memories"
    # 技能装在项目里（.claude/skills、.agents/skills）或用 -g 装在用户目录
    cands = sorted(root.glob(".*/skills/bmad-party-mode")) + [Path.home() / d / "skills/bmad-party-mode"
                                                              for d in (".claude", ".agents")]
    skill = next((d for d in cands if d.is_dir()), None)
    if skill:
        r = run(["uv", "run", "-q", str(bmad_dir(root) / "scripts/resolve_customization.py"),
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
        # BMad 7 改名为 memory.md（首次读写时把 .memlog.md 改名过去）；两个都在时以新文件为准
        for party in sorted(d for d in base.iterdir() if d.is_dir()):
            m = next((party / n for n in ("memory.md", ".memlog.md") if (party / n).is_file()), None)
            if m is None:
                continue
            n = sum(1 for ln in read(m).splitlines() if ln.startswith("- "))
            out.append({"party": party.name, "entries": n, "updated": mtime_date(m), "file": rel(root, m)})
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
            if common.resolve().name == ".git":  # 裸仓库没有主检出目录，不往它外面找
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
