"""工单进度：调用 BMad 的 tickets.py，把 next/status 归成看板列。"""

from __future__ import annotations

import json
from pathlib import Path

from kb_common import TIMEOUT, bmad_dir, is_plan, read, rel, run, split_frontmatter

RECENT = 5


def run_tickets(root: Path, cmd: str, folder: Path, synced: bool = False) -> dict:
    args = ["uv", "run", "-q", str(bmad_dir(root) / "method/scripts/tickets.py"), "--project-root", str(root), cmd]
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


# 顶层容器：program（BMad 7 新增）、initiative、独立的 epic（BMad 7 起可以不挂在 initiative 下）
CONTAINER_PREFIXES = ("program-", "initiative-", "epic-")
CHILD_DEPTH = 3  # program 或父 initiative 下的子 initiative 最多往下找几层


def containers(out_dir: Path) -> list[tuple[Path, Path | None]]:
    """产出目录里的容器，按 (文件夹, 上级容器文件夹) 列出，上级在前。

    program 和父 initiative 把子 initiative 放在自己的 tickets/initiative-*；早期布局里放在产出目录顶层，
    那时它们本身就是顶层容器，靠 frontmatter 的 parent 关联。"""
    found: list[tuple[Path, Path | None]] = []

    def walk(d: Path, parent: Path | None, depth: int) -> None:
        found.append((d, parent))
        if depth < CHILD_DEPTH:
            for k in sorted((d / "tickets").glob("initiative-*")):
                if k.is_dir():
                    walk(k, d, depth + 1)

    if out_dir.is_dir():
        for d in sorted(x for x in out_dir.iterdir() if x.is_dir() and x.name.startswith(CONTAINER_PREFIXES)):
            walk(d, None, 0)
    return found


def container_kind(d: Path) -> str:
    return next(p[:-1] for p in CONTAINER_PREFIXES if d.name.startswith(p))
