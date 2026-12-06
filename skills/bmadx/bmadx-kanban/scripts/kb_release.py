"""按日期定版（version_scheme = date）：release-plan 列出还没定版的日子和每天的提交，release-apply 按确认过的计划
打标签、写 CHANGELOG.md、只提交这一个文件，不推送。

标签打在哪：更早的日子打在当天最后一个提交上，版本说明写进标签注释；最新的一天打在这次的 CHANGELOG 提交上，
这样最新标签里的 CHANGELOG 是完整的。执行进度存在 .git/bmadx/release-state.json，中途失败重跑时只补没做完的步骤。"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

from kb_common import is_plan, read, rel, run, skipped, split_frontmatter
from kb_unreleased import OPS_FILE, release_branch
from kb_versions import classify_tags, date_key, last_version_tag, parse_commit

ACTIVE_PLAN_STATUSES = ("in-progress", "in-review")  # 正在构建的 plan
UNRELEASED_HEADINGS = ("## 未发布", "## [Unreleased]", "## Unreleased")
REMOTE_TIMEOUT = 20


class ReleaseError(Exception):
    def __init__(self, msg: str, code: int = 1):
        super().__init__(msg)
        self.code = code


def g(root: Path, *args: str, check: bool = True) -> str:
    r = run(["git", "-C", str(root), "-c", "core.quotePath=false", *args])
    if r is None:
        raise ReleaseError(f"git {' '.join(args[:2])} 超时")
    if check and r.returncode != 0:
        raise ReleaseError(f"git {' '.join(args[:2])} 失败：{(r.stderr or r.stdout).strip()}")
    return r.stdout if r.returncode == 0 else ""


def state_file(root: Path) -> Path:
    common = Path(g(root, "rev-parse", "--git-common-dir").strip())
    common = common if common.is_absolute() else root / common
    return common.resolve() / "bmadx" / "release-state.json"


def tag_target(root: Path, tag: str) -> str:
    return g(root, "rev-parse", "-q", "--verify", f"refs/tags/{tag}^{{commit}}", check=False).strip()


def date_tags(root: Path, ref: str, scheme: str) -> tuple[list[str], dict]:
    tags = [t.strip() for t in g(root, "tag", "--merged", ref, "-l").splitlines() if t.strip()]
    return tags, classify_tags(tags, scheme)


def preflight(root: Path, scheme: str) -> tuple[str, str]:
    """硬性检查：发布分支、工作区干净、git 没被占用、日期方案。返回 (分支名, 提交号)。"""
    rb = release_branch(root)
    if rb is None:
        raise ReleaseError("找不到发布分支（main、master 或远端默认分支）")
    name, ref = rb
    branch = g(root, "symbolic-ref", "-q", "--short", "HEAD", check=False).strip()
    if branch != name:
        raise ReleaseError(f"当前在 {branch or '游离 HEAD'}，不是发布分支 {name}：先切到 {name} 再定版", 2)
    gd = Path(g(root, "rev-parse", "--git-dir").strip())
    if (gd if gd.is_absolute() else root / gd).joinpath("index.lock").exists():
        raise ReleaseError("git 正在被别的操作占用（index.lock）：稍后再定版", 2)
    if g(root, "status", "--porcelain").strip():
        raise ReleaseError("工作区有未提交的改动：先提交或处理，再定版", 2)
    if scheme != "date":
        raise ReleaseError(f"项目的版本方案是 {scheme or '未设置'}，不是 date：按日期定版只用于日期方案")
    return name, ref


def first_parent_commits(root: Path, ref: str, base: str, since_date: str) -> list[dict]:
    """发布分支第一父链上的提交，从旧到新：base 之后的，或 since_date（含）以来的。"""
    rng = f"{base}..{ref}" if base else ref
    out = g(root, "log", rng, "--first-parent", "--reverse", "--date=format-local:%Y-%m-%d", "-m", "--relative",
            "--name-only", "--format=%x1e%H%x1f%h%x1f%cd%x1f%s%x1f%b%x1f", "--", ".")
    commits = []
    for chunk in out.split("\x1e"):
        parts = chunk.split("\x1f")
        if len(parts) < 6:
            continue
        c = {"sha": parts[0].strip(), "short": parts[1].strip(), "date": parts[2].strip(), "subject": parts[3].strip(),
             "body": parts[4], "files": [x for x in parts[5].splitlines() if x.strip()]}
        if since_date and c["date"] < since_date:
            continue
        if commits and commits[-1]["sha"] == c["sha"]:  # -m 时合并提交会按每个父提交各出一次
            commits[-1]["files"] = sorted(set(commits[-1]["files"]) | set(c["files"]))
            continue
        commits.append(c)
    return commits


def next_tag(day: str, existing: list[str]) -> str:
    """这一天的下一个标签：没定过版是 vYY.MM.DD，定过就加序号（新旧写法共用序号）。"""
    y, m, d = (int(x) for x in day.split("-"))
    seqs = [k[3] for t in existing if (k := date_key(t)) and k[:3] == (y, m, d)]
    base = f"v{y % 100:02d}.{m:02d}.{d:02d}"
    return f"{base}.{max(seqs) + 1}" if seqs else base


def remote_tags(root: Path) -> tuple[dict, str]:
    """远端的标签 {名字: 提交}；没有远端或连不上时返回 ({}, 原因)。"""
    remote = g(root, "remote", check=False).split()
    if not remote:
        return {}, ""
    name = "origin" if "origin" in remote else remote[0]
    try:
        r = subprocess.run(["git", "-C", str(root), "ls-remote", "--tags", name], capture_output=True, text=True,
                           timeout=REMOTE_TIMEOUT, check=False)
    except subprocess.TimeoutExpired:
        return {}, f"连不上远端 {name}（{REMOTE_TIMEOUT} 秒超时），没能核对远端的标签"
    if r.returncode != 0:
        return {}, f"读不到远端 {name} 的标签：{r.stderr.strip()[:200]}"
    tags: dict[str, str] = {}
    for ln in r.stdout.splitlines():
        sha, _, refname = ln.partition("\t")
        t = refname.removeprefix("refs/tags/")
        if t.endswith("^{}"):
            tags[t[:-3]] = sha  # 带说明的标签：^{} 那行才是它指向的提交
        else:
            tags.setdefault(t, sha)
    return tags, ""


def unreleased_notes(root: Path) -> str:
    p = root / "CHANGELOG.md"
    if not p.is_file():
        return ""
    lines = read(p).splitlines()
    for i, ln in enumerate(lines):
        if ln.strip() in UNRELEASED_HEADINGS:
            body = []
            for x in lines[i + 1:]:
                if x.startswith("## "):
                    break
                body.append(x)
            return "\n".join(body).strip()
    return ""


def active_plans(root: Path, out_dir: Path) -> list[dict]:
    out = []
    for p in sorted(out_dir.rglob("*.md")) if out_dir.is_dir() else []:
        if is_plan(p) and not skipped(root, p):
            fm, _ = split_frontmatter(read(p))
            if str(fm.get("status", "")) in ACTIVE_PLAN_STATUSES:
                out.append({"file": rel(root, p), "title": str(fm.get("title", "")), "status": fm["status"]})
    return out


def token(ref: str, tags: list[str]) -> str:
    return hashlib.sha256((ref + "\n" + "\n".join(sorted(tags))).encode()).hexdigest()[:16]


def release_plan(root: Path, out_dir: Path, scheme: str, since: str = "") -> dict:
    name, ref = preflight(root, scheme)
    tags, cls = date_tags(root, ref, scheme)
    if cls["scheme"] != "date":
        raise ReleaseError("发布分支上已经有语义化版本标签，日期定版已停用；把 modules.bmadx.version_scheme 改成 semver")
    last = last_version_tag(cls)
    base, since_date = last, ""
    if since:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", since):
            since_date = since
            base = ""
        else:
            base = g(root, "rev-parse", "--verify", f"{since}^{{commit}}").strip()
    elif not last:
        raise ReleaseError("还没有任何日期标签：第一次定版要指定从哪里算起，加 --since <YYYY-MM-DD 或提交号>")
    commits = first_parent_commits(root, ref, base, since_date)
    warnings = list(cls["warnings"])
    order = [c["date"] for c in commits]
    if order != sorted(order):
        bad = next(i for i in range(1, len(order)) if order[i] < order[i - 1])
        raise ReleaseError(f"发布分支上提交的日期前后交错（{commits[bad - 1]['short']} {order[bad - 1]} 之后是 "
                           f"{commits[bad]['short']} {order[bad]}），可能是机器时钟不准：先人工确认怎么分天", 2)
    days: dict[str, dict] = {}
    for c in commits:
        info = parse_commit(c["subject"], c["body"])
        day = days.setdefault(c["date"], {"date": c["date"], "sha": c["sha"], "short": c["short"], "commits": []})
        day["sha"], day["short"] = c["sha"], c["short"]  # 当天最后一个提交
        bookkeeping = (info["type"] == "chore" and info["scope"] == "release") or c["files"] == [OPS_FILE]
        if not bookkeeping and c["files"]:
            day["commits"].append({"short": c["short"], "subject": c["subject"], "type": info["type"],
                                   "description": info["description"], "category": info["category"],
                                   "breaking": info["breaking"],
                                   "plans": sorted(x for x in c["files"] if is_plan(Path(x)))})
    planned, existing = [], list(tags)
    for d in sorted(days):
        if not days[d]["commits"]:
            continue  # 这一天只有定版或线上记录的提交
        t = next_tag(d, existing)
        existing.append(t)
        planned.append({**days[d], "tag": t})
    if planned:
        planned[-1]["latest"] = True
    remote, why = remote_tags(root)
    if why:
        warnings.append(why)
    clash = [p["tag"] for p in planned if p["tag"] in remote]
    if clash:
        raise ReleaseError(f"远端已经有同名标签：{'、'.join(clash)}。先 git fetch --tags 同步再定版", 2)
    local_clash = [p["tag"] for p in planned if tag_target(root, p["tag"])]
    if local_clash:
        raise ReleaseError(f"本地已经有同名标签（不在发布分支上）：{'、'.join(local_clash)}", 2)
    return {"ok": True, "release_branch": name, "release_commit": ref, "last_tag": last, "days": planned,
            "unreleased_notes": unreleased_notes(root), "changelog_exists": (root / "CHANGELOG.md").is_file(),
            "active_plans": active_plans(root, out_dir), "token": token(ref, tags), "warnings": warnings}


def check_notes(text: str, tag: str) -> str:
    text = text.strip("\n")
    if not text.strip():
        raise ReleaseError(f"{tag} 的版本说明是空的")
    if any(re.match(r"^##(?!#)", ln) for ln in text.splitlines()):
        raise ReleaseError(f"{tag} 的版本说明里不能有二级标题（## …）：分类用 ### 新增 这样的三级标题")
    return text


def make_tag(root: Path, tag: str, sha: str, notes: str) -> None:
    fd, tmp = tempfile.mkstemp(prefix="bmadx-tag-", suffix=".md")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(f"## {tag}\n\n{notes}\n")
        g(root, "tag", "-a", tag, sha, "--cleanup=verbatim", "-F", tmp)
    finally:
        os.unlink(tmp)


def new_changelog(old: str | None, sections: list[tuple[str, str]]) -> str:
    """在「## 未发布」下面插入新版本段落（新的在前），并清空「未发布」里已经用掉的手写内容。"""
    text = old if old is not None else "# Changelog\n\n格式参考 Keep a Changelog，版本号按日期：vYY.MM.DD，同一天再定一版加 .N。\n\n## 未发布\n"
    lines = text.splitlines()
    block = []
    for tag, notes in reversed(sections):
        block += [f"## {tag}", "", notes, ""]
    idx = next((i for i, ln in enumerate(lines) if ln.strip() in UNRELEASED_HEADINGS), None)
    if idx is None:  # 没有「未发布」：放在标题后面，再补一个空的「未发布」
        top = next((i for i, ln in enumerate(lines) if ln.startswith("# ")), -1)
        out = lines[:top + 1] + ["", "## 未发布", ""] + block + lines[top + 1:]
    else:
        end = next((j for j in range(idx + 1, len(lines)) if lines[j].startswith("## ")), len(lines))
        out = lines[:idx + 1] + [""] + block + lines[end:]
    return "\n".join(out).rstrip("\n") + "\n"


def release_apply(root: Path, scheme: str, plan: dict) -> dict:
    sf = state_file(root)
    state = json.loads(sf.read_text(encoding="utf-8")) if sf.is_file() else None
    days = plan.get("days") or []
    if not days:
        raise ReleaseError("计划里没有要定版的日子")
    notes = {d["tag"]: check_notes(d.get("notes", ""), d["tag"]) for d in days}
    if state and state.get("token") == plan.get("token"):
        head = g(root, "rev-parse", "HEAD").strip()
        if head not in (state["release_commit"], state.get("changelog_commit")):
            raise ReleaseError("上次定版没做完，但发布分支已经变了：请人工核对 .git/bmadx/release-state.json 后再处理", 2)
        if g(root, "status", "--porcelain").strip():
            raise ReleaseError("工作区有未提交的改动：先处理再接着定版", 2)
    else:
        _, ref = preflight(root, scheme)
        tags, _ = date_tags(root, ref, scheme)
        if ref != plan.get("release_commit") or token(ref, tags) != plan.get("token"):
            raise ReleaseError("生成计划之后发布分支或标签变了：重新运行 release-plan", 2)
        state = {"token": plan["token"], "release_commit": ref, "tags": {}, "changelog_commit": ""}
    sf.parent.mkdir(parents=True, exist_ok=True)

    def save() -> None:
        sf.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")

    save()
    *earlier, latest = days
    for d in earlier:
        cur = tag_target(root, d["tag"])
        if cur and cur != d["sha"]:
            raise ReleaseError(f"标签 {d['tag']} 已经存在，但指向 {cur[:7]}，不是计划里的 {d['sha'][:7]}", 2)
        if not cur:
            make_tag(root, d["tag"], d["sha"], notes[d["tag"]])
        state["tags"][d["tag"]] = d["sha"]
        save()
    if not state["changelog_commit"]:
        p = root / "CHANGELOG.md"
        old_bytes = p.read_bytes() if p.exists() else None
        old = old_bytes.decode("utf-8-sig") if old_bytes is not None else None
        p.write_text(new_changelog(old, [(d["tag"], notes[d["tag"]]) for d in days]), encoding="utf-8", newline="\n")
        try:
            g(root, "add", "--", "CHANGELOG.md")
            g(root, "commit", "-q", "-m", f"chore(release): 定版 {latest['tag']}", "--", "CHANGELOG.md")
        except ReleaseError as e:
            if old_bytes is None:
                p.unlink(missing_ok=True)
            else:
                p.write_bytes(old_bytes)
            g(root, "reset", "-q", "--", "CHANGELOG.md", check=False)
            raise ReleaseError(f"提交 CHANGELOG.md 失败，已恢复原样（已打的标签保留，重跑会接着做）：{e}", 2) from e
        state["changelog_commit"] = g(root, "rev-parse", "HEAD").strip()
        save()
    cur = tag_target(root, latest["tag"])
    if cur and cur != state["changelog_commit"]:
        raise ReleaseError(f"标签 {latest['tag']} 已经存在，但指向 {cur[:7]}，不是定版提交", 2)
    if not cur:
        make_tag(root, latest["tag"], state["changelog_commit"], notes[latest["tag"]])
    state["tags"][latest["tag"]] = state["changelog_commit"]
    with contextlib.suppress(FileNotFoundError):
        sf.unlink()
    return {"ok": True, "tags": state["tags"], "changelog_commit": state["changelog_commit"][:7],
            "push": "git push && git push origin " + " ".join(state["tags"])}
