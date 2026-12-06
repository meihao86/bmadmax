"""日期方案按天分组：看板的「还有几天没定版」和定版的 release-plan 用同一套算法，两边结果一致。

只看发布分支的第一父链（合并进来的分支按合并那天算），按提交时间的本地日期分天。
只改 BMad 产出、只改线上记录 OPS.md、定版提交（chore(release)）都不算对外改动：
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


def day_groups(root: Path, ref: str, base: str, since_date: str, in_out: Callable[[str], bool]) -> dict:
    """返回 {"days": [...], "error": ""}。days 从旧到新，每天带 date、sha（当天最后一个对外改动的提交）、
    short、commits（当天的对外改动）。对外改动的日期前后交错（时钟不准）时 error 写明是哪两个提交。"""
    rng = f"{base}..{ref}" if base else ref
    out = git(root, "log", rng, "--first-parent", "--reverse", "--date=format-local:%Y-%m-%d", "-m", "--relative",
              "--name-only", "--format=%x1e%H%x1f%h%x1f%cd%x1f%s%x1f%b%x1f", "--", ".") or ""
    commits: list[dict] = []
    for chunk in out.split("\x1e"):
        parts = chunk.split("\x1f")
        if len(parts) < 6:
            continue
        c = {"sha": parts[0].strip(), "short": parts[1].strip(), "date": parts[2].strip(), "subject": parts[3].strip(),
             "body": parts[4], "files": [x for x in parts[5].splitlines() if x.strip()]}
        if since_date and c["date"] < since_date:
            continue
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
