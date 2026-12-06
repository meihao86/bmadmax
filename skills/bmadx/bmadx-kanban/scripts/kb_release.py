"""按日期定版（version_scheme = date）：release-plan 列出还没定版的日子和每天的提交，release-apply 按确认过的计划
打标签、写 CHANGELOG.md、只提交这一个文件，不推送。

标签打在哪：更早的日子打在当天最后一个对外改动的提交上，版本说明写进标签注释；最新的一天打在这次的
CHANGELOG 提交上，这样最新标签里的 CHANGELOG 是完整的。分天的算法见 kb_days.py，和看板的「还有几天没定版」一致。

执行：开始前重算计划并逐项比对（日期、标签名、指向的提交、标签和远端），任何一处变了就停下。
进度原子写进 .git/bmadx/release-state.json；中途失败时用同一份计划重跑，重跑也做全部前置检查，只补没做完的步骤，
也认得「提交已完成、进度还没记下」的情况。定版和 ops.py 共用同一把仓库锁。"""

from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path

import ops
from kb_common import fenced_lines, is_plan, read, rel, run, skipped, split_frontmatter
from kb_days import day_groups, on_first_parent
from kb_unreleased import output_matcher, release_branch
from kb_versions import classify_tags, date_key, last_version_tag

ACTIVE_PLAN_STATUSES = ("in-progress", "in-review")  # 正在构建的 plan
UNRELEASED_HEADINGS = ("## 未发布", "## [Unreleased]", "## Unreleased")
REMOTE_TIMEOUT = 20
CHANGELOG = "CHANGELOG.md"


class ReleaseError(Exception):
    def __init__(self, msg: str, code: int = 1):
        super().__init__(msg)
        self.code = code


def g(root: Path, *args: str, check: bool = True) -> str:
    r = run(["git", "-C", str(root), "-c", "core.quotePath=false", *args])
    if r is None:
        raise ReleaseError(f"git {' '.join(args[:2])} 超时", 2)
    if check and r.returncode != 0:
        raise ReleaseError(f"git {' '.join(args[:2])} 失败：{(r.stderr or r.stdout).strip()}", 2)
    return r.stdout if r.returncode == 0 else ""


def bmadx_dir(root: Path) -> Path:
    common = Path(g(root, "rev-parse", "--git-common-dir").strip())
    common = common if common.is_absolute() else root / common
    return common.resolve() / "bmadx"


def state_file(root: Path) -> Path:
    return bmadx_dir(root) / "release-state.json"


def tag_target(root: Path, tag: str) -> str:
    return g(root, "rev-parse", "-q", "--verify", f"refs/tags/{tag}^{{commit}}", check=False).strip()


def tag_map(root: Path, ref: str) -> dict[str, str]:
    """发布分支上可达的 tag -> 指向的提交。"""
    out = g(root, "for-each-ref", "--merged", ref, "--format=%(refname:short)%09%(*objectname)%09%(objectname)",
            "refs/tags")
    tags = {}
    for ln in out.splitlines():
        name, peeled, obj = (ln.split("\t") + ["", ""])[:3]
        tags[name] = peeled or obj
    return tags


def preflight(root: Path, scheme: str, want_branch: str = "") -> tuple[str, str]:
    """硬性检查：在本地发布分支上、git 没被占用、工作区干净、日期方案。返回 (分支名, 提交号)。"""
    if scheme != "date":
        raise ReleaseError(f"项目的版本方案是 {scheme or '未设置'}，不是 date：按日期定版只用于日期方案")
    rb = release_branch(root)
    if rb is None:
        raise ReleaseError("找不到发布分支（main 或 master）")
    name, ref = rb
    if "/" in name:
        raise ReleaseError(f"本地没有 main 或 master，只有远端的 {name}：先建本地分支再定版")
    branch = g(root, "symbolic-ref", "-q", "--short", "HEAD", check=False).strip()
    if branch != (want_branch or name):
        raise ReleaseError(f"当前在 {branch or '游离 HEAD'}，不是发布分支 {want_branch or name}：先切过去再定版", 2)
    gd = Path(g(root, "rev-parse", "--git-dir").strip())
    if (gd if gd.is_absolute() else root / gd).joinpath("index.lock").exists():
        raise ReleaseError("git 正在被别的操作占用（index.lock）：稍后再定版", 2)
    if g(root, "status", "--porcelain").strip():
        raise ReleaseError("工作区有未提交的改动：先提交或处理，再定版", 2)
    return name, ref


def next_tag(day: str, existing: list[str]) -> str:
    """这一天的下一个标签：没定过版是 vYY.MM.DD，定过就加序号（新旧写法共用序号）。"""
    y, m, d = (int(x) for x in day.split("-"))
    seqs = [k[3] for t in existing if (k := date_key(t)) and k[:3] == (y, m, d)]
    base = f"v{y % 100:02d}.{m:02d}.{d:02d}"
    return f"{base}.{max(seqs) + 1}" if seqs else base


def remote_name(root: Path) -> str:
    remotes = g(root, "remote", check=False).split()
    return "origin" if "origin" in remotes else (remotes[0] if remotes else "")


def remote_tags(root: Path) -> tuple[dict, str]:
    """远端的标签 {名字: 提交}；没有远端或连不上时返回 ({}, 原因)。"""
    name = remote_name(root)
    if not name:
        return {}, ""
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
    p = root / CHANGELOG
    if not p.is_file():
        return ""
    lines = read(p).splitlines()
    fenced = fenced_lines(lines)
    for i, ln in enumerate(lines):
        if i not in fenced and ln.strip() in UNRELEASED_HEADINGS:
            body = []
            for j in range(i + 1, len(lines)):
                if j not in fenced and lines[j].startswith("## "):
                    break
                body.append(lines[j])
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


def parse_since(root: Path, ref: str, since: str) -> tuple[str, str]:
    """--since：YYYY-MM-DD（从这一天算起，含这一天）或提交号（从这个提交之后算起，不含它）。返回 (base, since_date)。"""
    if len(since) == 10 and since[4] == "-" and since[7] == "-":
        try:
            dt.date.fromisoformat(since)
        except ValueError:
            raise ReleaseError(f"--since {since} 不是真实存在的日期") from None
        return "", since
    sha = g(root, "rev-parse", "-q", "--verify", f"{since}^{{commit}}", check=False).strip()
    if not sha:
        raise ReleaseError(f"--since {since} 既不是 YYYY-MM-DD 日期，也找不到这个提交")
    if not on_first_parent(root, ref, sha):
        raise ReleaseError(f"--since {since} 不在发布分支的主线（第一父链）上", 2)
    return sha, ""


def compute(root: Path, out_dir: Path, scheme: str, since: str, ref: str) -> dict:
    """按当前仓库算出计划（不做前置检查）。plan 和 apply 都用它，保证两边一致。"""
    tags = tag_map(root, ref)
    cls = classify_tags(list(tags), scheme)
    if cls["scheme"] != "date":
        raise ReleaseError("发布分支上已经有语义化版本标签，日期定版已停用；把 modules.bmadx.version_scheme 改成 semver")
    last = last_version_tag(cls)
    if since:
        base, since_date = parse_since(root, ref, since)
    elif last:
        base, since_date = tags[last], ""
        if not on_first_parent(root, ref, base):
            raise ReleaseError(f"上一个日期标签 {last} 不在发布分支的主线（第一父链）上：先人工确认从哪里算起，"
                               "再加 --since 指定", 2)
    else:
        raise ReleaseError("还没有任何日期标签：第一次定版要指定从哪里算起，加 --since <YYYY-MM-DD 或提交号>")
    grouped = day_groups(root, ref, base, since_date, output_matcher(root, out_dir))
    if grouped["error"]:
        raise ReleaseError(grouped["error"], 2)
    existing = list(tags)
    planned = []
    for d in grouped["days"]:
        t = next_tag(d["date"], existing)
        existing.append(t)
        planned.append({**d, "tag": t})
    if planned:
        planned[-1]["latest"] = True
    return {"tags": tags, "cls": cls, "last": last, "days": planned}


def fingerprint(ref: str, tags: dict, days: list[dict]) -> str:
    h = hashlib.sha256(ref.encode())
    for k in sorted(tags):
        h.update(f"\n{k}={tags[k]}".encode())
    for d in days:
        h.update(f"\n{d['date']} {d['tag']} {d['sha']}".encode())
    return h.hexdigest()[:16]


def check_tags_free(root: Path, days: list[dict]) -> list[str]:
    """标签名在本地和远端都还没被占用；返回远端核对的警告。"""
    local = [d["tag"] for d in days if tag_target(root, d["tag"])]
    if local:
        raise ReleaseError(f"本地已经有同名标签（不在发布分支上）：{'、'.join(local)}", 2)
    remote, why = remote_tags(root)
    clash = [d["tag"] for d in days if d["tag"] in remote]
    if clash:
        raise ReleaseError(f"远端已经有同名标签：{'、'.join(clash)}。先 git fetch --tags 同步再定版", 2)
    return [why] if why else []


def release_plan(root: Path, out_dir: Path, scheme: str, since: str = "") -> dict:
    name, ref = preflight(root, scheme)
    c = compute(root, out_dir, scheme, since, ref)
    warnings = list(c["cls"]["warnings"]) + check_tags_free(root, c["days"])
    try:
        _, pending, _ = ops.load_all(root)
    except ops.OpsError:
        pending = []
    return {"ok": True, "release_branch": name, "release_commit": ref, "last_tag": c["last"], "since": since,
            "days": c["days"], "unreleased_notes": unreleased_notes(root),
            "changelog_exists": (root / CHANGELOG).is_file(), "active_plans": active_plans(root, out_dir),
            "ops_pending": len(pending), "remote": remote_name(root),
            "token": fingerprint(ref, c["tags"], c["days"]), "warnings": warnings}


def check_notes(text: str, tag: str) -> str:
    text = str(text).strip("\n")
    if not text.strip():
        raise ReleaseError(f"{tag} 的版本说明是空的")
    lines = text.splitlines()
    fenced = fenced_lines(lines)
    if any(i not in fenced and ln.startswith("## ") for i, ln in enumerate(lines)):
        raise ReleaseError(f"{tag} 的版本说明里不能有二级标题（## …）：分类用 ### 新增 这样的三级标题")
    return text


def make_tag(root: Path, tag: str, sha: str, notes: str) -> None:
    fd, tmp = tempfile.mkstemp(prefix="bmadx-tag-", suffix=".md")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(f"## {tag}\n\n{notes}\n")
        g(root, "tag", "-a", "--cleanup=verbatim", "-F", tmp, tag, sha)
    finally:
        os.unlink(tmp)


def safe_target(root: Path, name: str) -> Path:
    """要写的文件必须是仓库根目录下的普通文件（或还不存在），不跟随符号链接写到别处。"""
    p = root / name
    if p.is_symlink() or (p.exists() and not p.is_file()):
        raise ReleaseError(f"{name} 是符号链接或不是普通文件，不写入；请改成普通文件后再定版", 2)
    return p


def atomic_write(p: Path, data: bytes) -> None:
    fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=f".{p.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp, p)
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp)


def new_changelog(old: bytes | None, sections: list[tuple[str, str]]) -> bytes:
    """在「## 未发布」下面插入新版本段落（新的在前），清空「未发布」里已经用掉的手写内容。
    其余每一行原样保留（含 BOM、CRLF 和代码块里的内容）。"""
    if old is None:
        old = "# Changelog\n\n格式参考 Keep a Changelog，版本号按日期：vYY.MM.DD，同一天再定一版加 .N。\n\n## 未发布\n".encode()
    bom = old.startswith(b"\xef\xbb\xbf")
    text = old[3:].decode("utf-8") if bom else old.decode("utf-8")
    nl = "\r\n" if "\r\n" in text else "\n"
    lines = text.split(nl)
    fenced = fenced_lines(lines)
    block = []
    for tag, notes in reversed(sections):
        block += [f"## {tag}", "", *notes.splitlines(), ""]
    idx = next((i for i, ln in enumerate(lines) if i not in fenced and ln.strip() in UNRELEASED_HEADINGS), None)
    if idx is None:  # 没有「未发布」：放在一级标题后面，再补一个空的「未发布」
        top = next((i for i, ln in enumerate(lines) if i not in fenced and ln.startswith("# ")), -1)
        out = lines[:top + 1] + ["", "## 未发布", ""] + block + lines[top + 1:]
    else:
        end = next((j for j in range(idx + 1, len(lines)) if j not in fenced and lines[j].startswith("## ")),
                   len(lines))
        out = lines[:idx + 1] + [""] + block + lines[end:]
    data = nl.join(out)
    if not data.endswith(nl):
        data += nl
    return (b"\xef\xbb\xbf" if bom else b"") + data.encode("utf-8")


def validate_plan(plan: dict) -> list[dict]:
    days = plan.get("days")
    if not isinstance(days, list) or not days:
        raise ReleaseError("计划里没有要定版的日子")
    for d in days:
        if not isinstance(d, dict) or not all(isinstance(d.get(k), str) for k in ("date", "tag", "sha")):
            raise ReleaseError("计划格式不对：每一天都要有 date、tag、sha")
        k = date_key(d["tag"])
        if not k or k[:3] != tuple(int(x) for x in d["date"].split("-")):
            raise ReleaseError(f"标签名 {d['tag']} 不是 {d['date']} 这一天的日期版本号")
    return days


def adopt_commit(root: Path, state: dict) -> None:
    """提交已经完成、进度还没记下：HEAD 正是本次的定版提交（父提交是发布分支原来的位置，只改了 CHANGELOG.md，
    提交说明对得上）就认下它。"""
    head = g(root, "rev-parse", "HEAD").strip()
    if state["changelog_commit"] or head == state["release_commit"]:
        return
    parent = g(root, "rev-parse", "-q", "--verify", "HEAD^", check=False).strip()
    files = g(root, "show", "--name-only", "--format=", "HEAD").split()
    subject = g(root, "log", "-1", "--format=%s").strip()
    if parent == state["release_commit"] and files == [CHANGELOG] \
            and subject == f"chore(release): 定版 {state['latest']}":
        state["changelog_commit"] = head


def release_apply(root: Path, out_dir: Path, scheme: str, plan: dict) -> dict:
    days = validate_plan(plan)
    notes = {d["tag"]: check_notes(d.get("notes", ""), d["tag"]) for d in days}
    with ops.locked(bmadx_dir(root)):
        return _apply(root, out_dir, scheme, plan, days, notes)


def _apply(root: Path, out_dir: Path, scheme: str, plan: dict, days: list[dict], notes: dict) -> dict:
    sf = state_file(root)
    try:
        state = json.loads(sf.read_text(encoding="utf-8")) if sf.is_file() else None
    except (OSError, json.JSONDecodeError):
        raise ReleaseError(f"进度文件 {sf} 读不出来：请人工核对后删掉它再重跑", 2) from None
    resume = bool(state and state.get("token") == plan.get("token"))
    if resume:
        preflight_resume(root, scheme, state)
    else:
        if state:
            raise ReleaseError(f"还有一次没做完的定版（进度文件 {sf}）：先用那次的计划重跑做完，"
                               "或人工核对后删掉进度文件", 2)
        name, ref = preflight(root, scheme)
        c = compute(root, out_dir, scheme, plan.get("since", ""), ref)
        mine = [(d["date"], d["tag"], d["sha"]) for d in days]
        if ref != plan.get("release_commit") or fingerprint(ref, c["tags"], c["days"]) != plan.get("token") \
                or mine != [(d["date"], d["tag"], d["sha"]) for d in c["days"]]:
            raise ReleaseError("生成计划之后发布分支、标签或计划内容变了：重新运行 release-plan", 2)
        check_tags_free(root, days)
        state = {"token": plan["token"], "branch": name, "release_commit": ref, "latest": days[-1]["tag"],
                 "tags": {}, "changelog_commit": ""}
    sf.parent.mkdir(parents=True, exist_ok=True)

    def save() -> None:
        atomic_write(sf, json.dumps(state, ensure_ascii=False).encode("utf-8"))

    save()
    *earlier, latest = days
    try:
        for d in earlier:
            cur = tag_target(root, d["tag"])
            if cur and cur != d["sha"]:
                raise ReleaseError(f"标签 {d['tag']} 已经存在，但指向 {cur[:7]}，不是计划里的 {d['sha'][:7]}", 2)
            if not cur:
                make_tag(root, d["tag"], d["sha"], notes[d["tag"]])
            state["tags"][d["tag"]] = d["sha"]
            save()
        adopt_commit(root, state)
        if not state["changelog_commit"]:
            commit_changelog(root, days, notes, latest["tag"])
            state["changelog_commit"] = g(root, "rev-parse", "HEAD").strip()
            save()
        cur = tag_target(root, latest["tag"])
        if cur and cur != state["changelog_commit"]:
            raise ReleaseError(f"标签 {latest['tag']} 已经存在，但指向 {cur[:7]}，不是定版提交", 2)
        if not cur:
            make_tag(root, latest["tag"], state["changelog_commit"], notes[latest["tag"]])
        state["tags"][latest["tag"]] = state["changelog_commit"]
    except OSError as e:
        raise ReleaseError(f"定版中途出错（{e}）：已完成的步骤记在 {sf}，问题解决后用同一份计划重跑", 2) from e
    with contextlib.suppress(FileNotFoundError):
        sf.unlink()
    remote = remote_name(root)
    return {"ok": True, "tags": state["tags"], "changelog_commit": state["changelog_commit"][:7],
            "remote": remote, "push_tags": list(state["tags"]),
            "push": f"git push {remote} {state['branch']} && git push {remote} " + " ".join(state["tags"])
            if remote else ""}


def preflight_resume(root: Path, scheme: str, state: dict) -> None:
    """接着做上一次没做完的定版：分支、锁、工作区、方案照样检查，HEAD 只能是原来的位置或本次的定版提交。"""
    if scheme != "date":
        raise ReleaseError("项目的版本方案已经不是 date：上一次没做完的定版请人工核对后处理", 2)
    branch = g(root, "symbolic-ref", "-q", "--short", "HEAD", check=False).strip()
    if branch != state.get("branch"):
        raise ReleaseError(f"上一次没做完的定版在 {state.get('branch')} 分支上，当前在 {branch or '游离 HEAD'}：先切回去", 2)
    gd = Path(g(root, "rev-parse", "--git-dir").strip())
    if (gd if gd.is_absolute() else root / gd).joinpath("index.lock").exists():
        raise ReleaseError("git 正在被别的操作占用（index.lock）：稍后再接着定版", 2)
    if g(root, "status", "--porcelain").strip():
        raise ReleaseError("工作区有未提交的改动：先处理再接着定版", 2)
    adopt_commit(root, state)
    head = g(root, "rev-parse", "HEAD").strip()
    if head not in (state["release_commit"], state.get("changelog_commit")):
        raise ReleaseError("上次定版没做完，但发布分支已经变了：请人工核对 .git/bmadx/release-state.json 后再处理", 2)


def commit_changelog(root: Path, days: list[dict], notes: dict, latest: str) -> None:
    p = safe_target(root, CHANGELOG)
    old = p.read_bytes() if p.exists() else None
    try:
        data = new_changelog(old, [(d["tag"], notes[d["tag"]]) for d in days])
    except UnicodeDecodeError:
        raise ReleaseError(f"{CHANGELOG} 不是 UTF-8 编码，没有改动", 2) from None
    atomic_write(p, data)
    try:
        g(root, "add", "--", CHANGELOG)
        g(root, "commit", "-q", "-m", f"chore(release): 定版 {latest}", "--", CHANGELOG)
    except ReleaseError as e:
        problems = []
        try:
            if old is None:
                p.unlink(missing_ok=True)
            else:
                atomic_write(p, old)
        except OSError as oe:
            problems.append(f"恢复 {CHANGELOG} 失败（{oe}）")
        r = run(["git", "-C", str(root), "reset", "-q", "--", CHANGELOG])
        if r is None or r.returncode != 0:
            problems.append(f"取消暂存 {CHANGELOG} 失败")
        extra = "；" + "；".join(problems) + "，请人工处理" if problems else "，已恢复原样"
        raise ReleaseError(f"提交 {CHANGELOG} 失败{extra}（已打的标签保留，重跑会接着做）：{e}", 2) from e
