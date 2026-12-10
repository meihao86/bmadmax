"""日期方案按天分组：看板的「还有几天没定版」和定版的 release-plan 用同一套算法，两边结果一致。

只看发布分支的第一父链（合并进来的分支按合并那天算），按提交时间的本地日期分天。
只改 BMad 产出、只改服务器记录 SERVER-LOG.md（或旧名 STAGING-LOG.md、0.3.x 的 OPS.md）、定版提交（chore(release)）
都不算对外改动：
它们不让某一天成为一个版本，也不决定标签打在哪个提交上。"""

from __future__ import annotations

import itertools
from collections.abc import Callable
from pathlib import Path

from kb_common import git, is_plan
from kb_versions import parse_commit


def first_parent_shas(root: Path, ref: str) -> list[str]:
    return (git(root, "rev-list", "--first-parent", ref, "--") or "").split()


def on_first_parent(root: Path, ref: str, sha: str) -> bool:
    return sha in set(first_parent_shas(root, ref))


def is_bookkeeping(info: dict, files: list[str], in_out: Callable[[str], bool]) -> bool:
    if info["type"] == "chore" and info["scope"] == "release":
        return True
    return not files or all(in_out(f) for f in files)


def base_for_date(root: Path, ref: str, since_date: str) -> tuple[str, str]:
    """把「从某天算起」换成主线上的起点：第一个日期不早于这一天的主线提交的父提交（返回 (基准, 错误)）。
    先换成提交再分天，这样起点之后日期被调回去的提交也会被交错检查发现，不会悄悄漏掉。"""
    out = git(root, "log", ref, "--first-parent", "--reverse", "--date=format-local:%Y-%m-%d", "--format=%H %cd")
    if out is None:
        return "", "读取发布分支的提交失败"
    for ln in out.splitlines():
        sha, _, date = ln.partition(" ")
        if date >= since_date:
            parent = (git(root, "rev-parse", "-q", "--verify", f"{sha}^1") or "").strip()
            return parent, ""
    return ref, ""  # 这一天以后没有提交：从发布分支当前位置算起，结果是没有要定版的日子


def day_groups(root: Path, ref: str, base: str, since_date: str, in_out: Callable[[str], bool]) -> dict:
    """返回 {"days": [...], "error": ""}。days 从旧到新，每天带 date、sha（当天最后一个对外改动的提交）、
    short、commits（当天的对外改动）。对外改动的日期前后交错（时钟不准）时 error 写明是哪两个提交。
    不做改名识别：文件从产品目录挪进产出目录，要算成删除了产品文件。"""
    if since_date:
        base, err = base_for_date(root, ref, since_date)
        if err:
            return {"days": [], "error": err}
    rng = f"{base}..{ref}" if base else ref
    out = git(root, "log", rng, "--first-parent", "--reverse", "--date=format-local:%Y-%m-%d",
              "--diff-merges=first-parent", "--no-renames", "--relative", "--name-only",
              "--format=%x1e%H%x1f%h%x1f%cd%x1f%s%x1f%b%x1f", "--", ".")
    if out is None:
        return {"days": [], "error": "读取发布分支的提交失败"}
    commits: list[dict] = []
    for chunk in out.split("\x1e"):
        parts = chunk.split("\x1f")
        if len(parts) < 6:
            continue
        c = {"sha": parts[0].strip(), "short": parts[1].strip(), "date": parts[2].strip(), "subject": parts[3].strip(),
             "body": parts[4], "files": [x for x in parts[5].splitlines() if x.strip()]}
        if commits and commits[-1]["sha"] == c["sha"]:  # 合并提交按每个父提交各出一次时合在一起
            commits[-1]["files"] = sorted(set(commits[-1]["files"]) | set(c["files"]))
            continue
        commits.append(c)
    product = []
    for c in commits:
        info = parse_commit(c["subject"], c["body"])
        if not is_bookkeeping(info, c["files"], in_out):
            product.append({**c, "info": info})
    for prev, cur in itertools.pairwise(product):
        if cur["date"] < prev["date"]:
            return {"days": [], "error": f"发布分支上对外改动的提交日期前后交错（{prev['short']} {prev['date']} 之后是 "
                                         f"{cur['short']} {cur['date']}），可能是机器时钟不准：先人工确认怎么分天"}
    days: dict[str, dict] = {}
    for c in product:
        info = c["info"]
        d = days.setdefault(c["date"], {"date": c["date"], "commits": []})
        d["sha"], d["short"] = c["sha"], c["short"]
        d["commits"].append({"short": c["short"], "subject": c["subject"], "type": info["type"],
                             "description": info["description"], "category": info["category"],
                             "breaking": info["breaking"],
                             "plans": sorted(f for f in c["files"] if is_plan(Path(f)))})
    return {"days": [days[k] for k in sorted(days)], "error": ""}
