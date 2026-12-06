"""待发布：上一个版本标签以来的改动，按类别分好，附流程外改动和合并提交里另外改的内容。"""

from __future__ import annotations

import re
from pathlib import Path

from kb_common import (
    TIMEOUT,
    GitTimeout,
    git,
    is_plan,
    read,
    rel,
    skipped,
    split_frontmatter,
)
from kb_versions import (
    CATEGORIES,
    PLAN_CATEGORY,
    parse_commit,
    project_version,
    semver_key,
    suggest_bump,
)

# 产出目录就是项目根目录时，按这些名字认出 BMad 产出
OUTPUT_DIRS = {"backlog", "party-mode", "raw", "notes", "archive"}
OUTPUT_FILES = {"deferred-work.md", ".memlog.md", "kanban.md"}
MERGE_CHECK_CAP = 50  # 最多检查几个合并提交
OFF_FLOW_CAP = 20  # 流程外改动最多列几条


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
