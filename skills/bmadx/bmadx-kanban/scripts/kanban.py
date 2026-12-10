#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6.0.2,<7"]
# ///
"""bmadx-kanban：扫描 BMad 项目的进度、待澄清、暂缓与复盘遗留，并维护根目录 kanban.md。

  scan  [--initiative <名称>]   只读扫描，向 stdout 输出一个 JSON
  write --block <文件|->         把看板正文写进 kanban.md 的 AUTO 区，手写区原样保留
  release-plan [--since <起点>]  按日期定版：列出还没定版的日子和还开着的「升级注意」（只读）
  release-apply --plan <文件|->  按日期定版：按确认过的计划打标签，提交 CHANGELOG.md、SERVER-LOG.md
                                 （和运营者同意的 README.md），不推送；--resume 接着做上一次没做完的
  tag-check --tag <标签>         semver 定版：标签归一化后（补 v）有没有被占用，并给出队列快照
  semver-apply --tag <标签> --files <文件,…> --queue <JSON> [--promote <文件|->]
                                 semver 定版：技能写好 CHANGELOG 等文件后，把「升级注意」记录接进 CHANGELOG、
                                 写 SERVER-LOG.md、
                                 提交并打标签（不推送）；中断后用 release-apply --resume 续跑

项目根目录取 --project-root，否则从当前目录向上找第一个含 _bmad/ 的文件夹；git 链接工作树里没有
_bmad/ 时，根目录是工作树自己，_bmad/ 用主检出目录的。
退出码（scan / write）：0 成功；1 出错（错误信息在 stderr）；2 kanban.md 的 AUTO 标记不成对；3 kanban.md 已被 git 跟踪；
4 扫描之后项目有了变化（快照不符）；5 git 不忽略 kanban.md。2 到 5 都没有做任何改动。
release-plan、release-apply 和三个 semver 帮手的结果是 JSON：出错时 ok 为 false，退出码 1 是参数或设置不对，2 是现在不安全或中途失败。
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import json
import os
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # 同目录的 kb_*.py 模块

import envlog
from kb_board import (
    CONTAINER_PREFIXES,
    board,
    container_kind,
    containers,
    plan_index,
    plan_key,
    scan_board,
)
from kb_common import (
    bmad_dir,
    fail,
    fenced_lines,
    find_root,
    headings,
    load_config,
    read,
    rel,
    remote_name,
    run,
    skipped,
    split_frontmatter,
)
from kb_docs import (
    claude_memory,
    collect,
    find_adrs,
    party_memories,
    pitfalls,
    project_memory,
)
from kb_release import (
    ReleaseError,
    release_apply,
    release_plan,
    semver_apply,
    tag_check,
)
from kb_staging import staging_summary
from kb_tidy import tidy
from kb_unreleased import accept_state, output_matcher, unreleased
from kb_versions import (
    CATEGORIES,
    installed_modules,
    parse_commit,
    project_version,
    semver_key,
    suggest_bump,
)

# 测试和其他技能按 kanban.<名字> 使用这些函数
__all__ = ["CATEGORIES", "board", "claude_memory", "collect", "find_adrs", "headings", "parse_commit", "plan_index", "plan_key",
           "project_memory", "project_version", "rel", "semver_key", "suggest_bump", "unreleased"]

BEGIN = "<!-- BEGIN AUTO"
END = "<!-- END AUTO"
# 脚本自己写的「生成于」行；正文里照抄进来的会被去掉
GENERATED_RE = re.compile(r"^> 生成于 .*来源 `/bmadx-kanban`.*\n?(?:[ \t]*\n)*", re.MULTILINE)
# 只认代码块外、单独成行的完整标记
BEGIN_RE = re.compile(r"^\s*<!-- BEGIN AUTO\b.*-->\s*$")
END_RE = re.compile(r"^\s*<!-- END AUTO\b.*-->\s*$")


def snapshot(root: Path, out_dir: Path) -> str:
    """扫描输入的指纹：HEAD 和当前分支、tag、发布分支和远端默认分支、BMad 配置、产出目录里的 md/toml、AGENTS.md、
    服务器记录（含旧名）、OPS.md 和服务器记录队列、Claude Code 记忆。写入前核对，防止旧结果晚写。"""
    import hashlib
    h = hashlib.sha256()
    remote = remote_name(root) or "origin"
    # 发布分支（main / master）也算：待发布按它计算，停在别的分支时它可能单独前进
    # 当前分支、远端默认分支也算：没有 main / master 时待发布按远端默认分支算
    for args in (("rev-parse", "-q", "--verify", "HEAD"), ("symbolic-ref", "-q", "HEAD"), ("tag", "-l"),
                 ("for-each-ref", "--format=%(refname) %(objectname)", "refs/heads/main", "refs/heads/master"),
                 ("symbolic-ref", "-q", f"refs/remotes/{remote}/HEAD"), ("rev-parse", "-q", "--verify", f"refs/remotes/{remote}/HEAD")):
        r = run(["git", "-C", str(root), *args])
        h.update((r.stdout if r is not None and r.returncode == 0 else "").encode())
    files = [p for p in out_dir.rglob("*") if p.suffix in (".md", ".toml") and p.name != "kanban.md"
             and not skipped(root, p)] if out_dir.is_dir() else []
    files += [root / n for n in ("AGENTS.md", "CLAUDE.md", envlog.OPS_FILE, envlog.LOG_FILE, envlog.OLD_LOG_FILE)]
    bmad = bmad_dir(root)  # BMad 配置（产出目录、版本方案等）
    files += [bmad / "config.toml", *sorted((bmad / "custom").glob("*.toml"))] if bmad.is_dir() else []
    with contextlib.suppress(Exception):  # 服务器记录的待提交队列
        files += sorted(envlog.queue_dir(root).glob("*.json"))
    cm = claude_memory(root)
    files += [Path(i["file"]) for i in cm["items"]] if cm else []
    for p in sorted(set(files)):
        with contextlib.suppress(OSError):
            st = p.stat()
            h.update(f"{p}\0{st.st_mtime_ns}\0{st.st_size}\n".encode())
    return h.hexdigest()[:16]


def scan_staging(root: Path, boards: list, u: dict) -> dict:
    """服务器部分：SERVER-LOG.md 和待提交队列。"""
    return staging_summary(root, boards, u)


def mark_accept_states(root: Path, out_dir: Path, boards: list, u: dict) -> None:
    """待验收工单按代码有没有进上一个版本 tag 标 release：released / unreleased / unknown，并在看板列里计数。"""
    in_out = output_matcher(root, out_dir)
    for b in boards:
        rows = b.get("columns", {}).get("to_accept", []) if isinstance(b, dict) else []
        for r in rows:
            r["release"] = accept_state(root, u["release_commit"], u["last_tag"], r["plan"], in_out) \
                if r.get("plan") else "unknown"
        if rows:
            b["counts"]["to_accept_by_release"] = {k: sum(1 for r in rows if r["release"] == k)
                                                   for k in ("released", "unreleased", "unknown")}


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
        "staging": None,
        "tidy": None,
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
        result["unreleased"] = unreleased(root, out_dir, scheme=cfg["version_scheme"])
        result["staging"] = scan_staging(root, [], result["unreleased"])
        result["tidy"] = tidy(root, out_dir, [])
        print(json.dumps(result, ensure_ascii=False, indent=1, default=str))
        return

    result["index"]["party_memories"] = party_memories(root, out_dir)
    result["index"]["project_memory"] = project_memory(root, out_dir)
    found = containers(out_dir)
    active = cfg["active_initiative"].strip("/")
    if not active:
        # 和 BMad 7.2.1 的 tickets.py 一致：没设当前专项、产出目录顶层只有一个带同名 .md 的容器时，就是它
        tops = [d for d, parent in found if parent is None and (d / f"{d.name}.md").is_file()]
        if len(tops) == 1:
            active = tops[0].name
            result["active_initiative"] = active
            result["active_initiative_source"] = "only-container"

    def is_active(d: Path) -> bool:
        return bool(active) and active in (d.name, rel(out_dir, d))

    if args.initiative:
        name = args.initiative.strip("/")
        if "/" in name:  # 写了路径（相对产出目录）：精确匹配
            picked = [d for d, _ in found if rel(out_dir, d) == name]
            wants = [name]
        else:
            wants = [name] if name.startswith(CONTAINER_PREFIXES) else [p + name for p in CONTAINER_PREFIXES]
            picked = [d for d, _ in found if d.name in wants]
        if not picked:
            fail(f"在 {rel(root, out_dir)}/ 下找不到 {' / '.join(wants)}")
        if len(picked) > 1:
            fail("有多个专项叫这个名字，请写相对产出目录的路径：" + "、".join(rel(out_dir, d) for d in picked))
        result["filter"] = rel(out_dir, picked[0])
        # 选中的容器连同它下面的子 initiative
        keep = set(picked)
        for d, parent in found:
            if parent in keep:
                keep.add(d)
        found = [(d, parent) for d, parent in found if d in keep]
    if active and not any(is_active(d) for d, _ in containers(out_dir)):
        result["warnings"].append(f"active_initiative = {cfg['active_initiative']}，但该文件夹不存在")

    for d, parent in found:
        own = d / f"{d.name}.md"
        fm, _ = split_frontmatter(read(own)) if own.is_file() else ({}, 0)
        has_tree = (d / "tickets" / "tickets.toml").is_file()
        kids = [k for k, par in found if par == d]
        files = [p for p in d.rglob("*.md") if not any(p.is_relative_to(k) for k in kids)]  # 子容器单独列
        fm_parent = fm.get("parent", "") if fm.get("parent") not in (None, "none") else ""
        result["initiatives"].append({
            "folder": d.name,
            "path": rel(root, d),
            "kind": container_kind(d),
            "title": fm.get("title", ""),
            "status": fm.get("status", ""),
            "parent": fm_parent or (parent.name if parent else ""),
            "active": is_active(d),
            "board": {**(scan_board(root, d) if has_tree else {"unsliced": True}), "container": rel(out_dir, d)},
            "items": collect(root, files),
        })
    # active 的排第一，其余按路径（子容器紧跟在上级后面）
    result["initiatives"].sort(key=lambda x: (not x["active"], x["path"]))

    if not args.initiative:
        loose = [p for p in out_dir.rglob("*.md")
                 if not p.relative_to(out_dir).parts[0].startswith(CONTAINER_PREFIXES)
                 and p.name != "kanban.md" and p != out_dir / ".memlog.md"]  # 项目记忆单独进资料索引
        backlog = out_dir / "backlog"
        b = scan_board(root, backlog) if backlog.is_dir() else None
        result["unassigned"] = {"backlog": b, "items": collect(root, loose)}
    boards = [i["board"] for i in result["initiatives"]] + \
        ([result["unassigned"]["backlog"]] if result["unassigned"] and result["unassigned"]["backlog"] else [])
    if args.initiative:  # 待发布是全项目范围，只看一个专项时拿不到其他专项的验收状态
        result["unreleased"] = {"skipped": "只看单个专项时不计算待发布和流程外改动；去掉 --initiative 再看"}
        result["staging"] = {"skipped": "服务器部分是全项目范围；去掉 --initiative 再看"}
        result["tidy"] = {"skipped": "整理建议是全项目范围；去掉 --initiative 再看"}
    else:
        done_plans = {p for b in boards if isinstance(b, dict) for p in b.get("done_plans", [])}
        refs = {k: v for b in boards if isinstance(b, dict) for k, v in b.get("plan_refs", {}).items()}
        u = unreleased(root, out_dir, done_plans, refs, scheme=cfg["version_scheme"])
        result["unreleased"] = u
        if "error" not in u and u.get("release_commit"):
            mark_accept_states(root, out_dir, boards, u)
        result["staging"] = scan_staging(root, boards, u)
        result["tidy"] = tidy(root, out_dir, result["initiatives"])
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
    block = GENERATED_RE.sub("", block).strip("\n")  # 生成时间行由脚本写，正文里照旧看板抄来的去掉
    if not block.strip():
        fail("看板正文为空；未做任何改动")
    if BEGIN in block or END in block:
        fail("看板正文里不能包含 AUTO 标记；未做任何改动")
    ts = dt.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M")
    mods = installed_modules(root)
    auto = (f"{BEGIN} · 以下内容由 bmadx-kanban 每次整体重写，请勿手改 -->\n"
            f"> 生成于 {ts}，来源 `/bmadx-kanban`{f'（{mods}）' if mods else ''}。"
            "改状态请找 Sofia（bmad-agent-po），改完重新生成。\n\n"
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


def cmd_release(args) -> None:
    """release-plan / release-apply：结果是一个 JSON；出错时 ok 为 false，退出码 1（参数或状态不对）或 2（现在不安全）。"""
    root = find_root(args.project_root)
    cfg = load_config(root)
    try:
        if args.cmd == "release-plan":
            out = release_plan(root, cfg["output_folder"], cfg["version_scheme"], args.since or "")
        elif args.cmd == "tag-check":
            out = tag_check(root, args.tag)
        elif args.cmd == "semver-apply":
            raw = "[]" if not args.promote else (sys.stdin.read() if args.promote == "-"
                                                  else Path(args.promote).read_text(encoding="utf-8-sig"))
            promote = json.loads(raw)
            if not isinstance(promote, list):
                raise ReleaseError("--promote 要是 JSON 列表")
            queue = json.loads(args.queue)
            if not isinstance(queue, dict):
                raise ReleaseError("--queue 要是 tag-check 输出的 staging_queue（JSON 对象）")
            out = semver_apply(root, cfg["version_scheme"], args.tag, args.files.split(","), promote, queue)
        else:
            if args.resume:
                plan = None
            elif args.plan:
                raw = sys.stdin.read() if args.plan == "-" else Path(args.plan).read_text(encoding="utf-8-sig")
                plan = json.loads(raw)
            else:
                raise ReleaseError("要么给 --plan，要么用 --resume 接着做上一次没做完的定版")
            out = release_apply(root, cfg["output_folder"], cfg["version_scheme"], plan)
    except (ReleaseError, envlog.OpsError, json.JSONDecodeError, KeyError, OSError, TypeError, ValueError,
            AttributeError) as e:
        code = e.code if isinstance(e, ReleaseError) else 1
        print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
        sys.exit(code)
    print(json.dumps(out, ensure_ascii=False, indent=1))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project-root")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan", help="只读扫描，输出 JSON")
    s.add_argument("--initiative", help="只看这一个 initiative（可省略 initiative- 前缀）")
    w = sub.add_parser("write", help="写入 kanban.md 的 AUTO 区")
    w.add_argument("--block", required=True, help="看板正文所在文件，- 表示从 stdin 读")
    w.add_argument("--snapshot", required=True, help="scan 输出的 snapshot，写入前核对扫描之后项目没变")
    rp = sub.add_parser("release-plan", help="按日期定版：列出还没定版的日子和每天的提交（只读）")
    rp.add_argument("--since", help="第一次定版的起点：YYYY-MM-DD 或提交号")
    ra = sub.add_parser("release-apply", help="按日期定版：按确认过的计划打标签、写并提交 CHANGELOG.md")
    ra.add_argument("--plan", help="计划 JSON 所在文件，- 表示从 stdin 读")
    ra.add_argument("--resume", action="store_true", help="用进度文件里确认过的内容，接着做上一次没做完的定版")
    tc = sub.add_parser("tag-check", help="semver 定版：标签归一化后有没有被占用")
    tc.add_argument("--tag", required=True)
    sv = sub.add_parser("semver-apply", help="semver 定版：提交技能写好的文件和 SERVER-LOG.md、打标签")
    sv.add_argument("--tag", required=True, help="这次定版的标签")
    sv.add_argument("--files", required=True, help="技能改好的文件，逗号分隔，必须含 CHANGELOG.md")
    sv.add_argument("--queue", required=True,
                    help="tag-check 输出的 staging_queue 原样传入（JSON）：只写确认时就在队列里的记录")
    sv.add_argument("--promote", help="选进这一版的「升级注意」记录 JSON 列表（[{id, scope, text}]）所在文件，- 表示 stdin")
    args = ap.parse_args()
    {"scan": cmd_scan, "write": cmd_write, "release-plan": cmd_release, "release-apply": cmd_release,
     "tag-check": cmd_release, "semver-apply": cmd_release}[args.cmd](args)


if __name__ == "__main__":
    main()
