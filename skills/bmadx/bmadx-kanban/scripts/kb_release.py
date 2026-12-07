"""按日期定版（version_scheme = date）：release-plan 列出还没定版的日子和每天的提交，release-apply 按确认过的计划
打标签、写 CHANGELOG.md、只提交这一个文件，不推送。

标签打在哪：更早的日子打在当天最后一个对外改动的提交上，版本说明写进标签注释；最新的一天打在这次的
CHANGELOG 提交上，这样最新标签里的 CHANGELOG 是完整的。分天的算法见 kb_days.py，和看板的「还有几天没定版」一致。

执行（第一次）：先做完全部检查和计算，再动手：重算计划并逐项比对（日期、标签名、指向的提交），核对本地和远端标签，
算好新的 CHANGELOG（结构判断不了就拒绝），这些都通过才开始打标签。确认过的内容（每天的标签和提交、说明的摘要、
分支、远端、预期的 CHANGELOG 内容）原子写进 .git/bmadx/release-state.json。
续跑：只能用同一份确认过的内容（release-apply --resume），重做前置检查，重查剩下的标签在远端有没有被占用；
认「定版提交已经完成」时比对提交里 CHANGELOG 的实际内容。最新的标签打好后才删进度文件。
定版和 ops.py 共用同一把仓库锁。"""

from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import json
import re
import subprocess
import tempfile
from pathlib import Path

import ops
from kb_common import GitTimeout, is_plan, read, rel, run, skipped, split_frontmatter
from kb_days import day_groups, on_first_parent
from kb_docs import KNOWN_TEMPLATES
from kb_unreleased import output_matcher, release_branch
from kb_versions import classify_tags, date_key, last_version_tag

ACTIVE_PLAN_STATUSES = ("in-progress", "in-review")  # 正在构建的 plan
UNRELEASED_NAMES = ("未发布", "[Unreleased]", "Unreleased")
REMOTE_TIMEOUT = 20
CHANGELOG = "CHANGELOG.md"
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
H2_RE = re.compile(r"^ {0,3}##(?=[ \t]|$)(?!#)")  # 二级 ATX 标题：行首最多 3 个空格
FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
LINK_DEF_RE = re.compile(r"^ {0,3}\[[^\]]+\]:\s*\S")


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


def git_bytes(root: Path, *args: str) -> bytes | None:
    try:
        r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, timeout=60, check=False)
    except subprocess.TimeoutExpired:
        raise ReleaseError(f"git {' '.join(args[:2])} 超时", 2) from None
    return r.stdout if r.returncode == 0 else None


def bmadx_dir(root: Path) -> Path:
    common = Path(g(root, "rev-parse", "--git-common-dir").strip())
    common = common if common.is_absolute() else root / common
    return common.resolve() / "bmadx"


def tmp_dir(root: Path) -> Path:
    return Path(g(root, "rev-parse", "--absolute-git-dir").strip()) / "bmadx-tmp"


def state_file(root: Path) -> Path:
    return bmadx_dir(root) / "release-state.json"


def tag_target(root: Path, tag: str) -> str:
    """标签指向的提交；标签存在但不指向提交时返回特殊值，当成冲突处理。"""
    if not g(root, "rev-parse", "-q", "--verify", f"refs/tags/{tag}", check=False).strip():
        return ""
    return g(root, "rev-parse", "-q", "--verify", f"refs/tags/{tag}^{{commit}}", check=False).strip() or "(不是提交)"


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
    if Path(g(root, "rev-parse", "--absolute-git-dir").strip()).joinpath("index.lock").exists():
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


def remote_info(root: Path) -> tuple[str, str]:
    """(远端名, 推送地址)；没有远端时返回 ("", "")。"""
    remotes = g(root, "remote", check=False).split()
    name = "origin" if "origin" in remotes else (remotes[0] if remotes else "")
    url = g(root, "remote", "get-url", "--push", name, check=False).strip() if name else ""
    return name, url


def remote_tags(root: Path, url: str) -> tuple[dict, str]:
    """推送地址上的标签 {名字: 提交}；连不上时返回 ({}, 原因)。"""
    if not url:
        return {}, ""
    try:
        r = subprocess.run(["git", "-C", str(root), "ls-remote", "--tags", url], capture_output=True, text=True,
                           timeout=REMOTE_TIMEOUT, check=False)
    except subprocess.TimeoutExpired:
        return {}, f"连不上远端（{REMOTE_TIMEOUT} 秒超时），没能核对远端的标签"
    if r.returncode != 0:
        return {}, f"读不到远端的标签：{r.stderr.strip()[:200]}"
    tags: dict[str, str] = {}
    for ln in r.stdout.splitlines():
        sha, _, refname = ln.partition("\t")
        t = refname.removeprefix("refs/tags/")
        if t.endswith("^{}"):
            tags[t[:-3]] = sha  # 带说明的标签：^{} 那行才是它指向的提交
        else:
            tags.setdefault(t, sha)
    return tags, ""


def check_tags_free(root: Path, names: list[str], url: str) -> list[str]:
    """标签名在本地和远端都还没被占用；返回远端核对的警告（连不上时）。"""
    local = [t for t in names if tag_target(root, t)]
    if local:
        raise ReleaseError(f"本地已经有同名标签（不在发布分支上）：{'、'.join(local)}", 2)
    remote, why = remote_tags(root, url)
    clash = [t for t in names if t in remote]
    if clash:
        raise ReleaseError(f"远端已经有同名标签：{'、'.join(clash)}。先 git fetch --tags 同步再定版", 2)
    return [why] if why else []


def h2_name(line: str) -> str | None:
    """二级标题的文字（去掉收尾的 #）；不是二级标题返回 None。"""
    if not H2_RE.match(line):
        return None
    text = line.strip()[2:].strip()
    return re.sub(r"\s+#+\s*$", "", " " + text).strip() if text.endswith("#") else text


def scan_fences(lines: list[str]) -> tuple[set[int], bool]:
    """代码块占的行和「文件结束时还有没闭合的代码块」。"""
    out, opener = set(), ""
    for i, ln in enumerate(lines):
        m = FENCE_RE.match(ln.rstrip("\r\n"))
        if opener:
            out.add(i)
            if m and m.group(1)[0] == opener[0] and len(m.group(1)) >= len(opener) and not m.group(2).strip():
                opener = ""
        elif m and not (m.group(1)[0] == "`" and "`" in m.group(2)):
            opener = m.group(1)
            out.add(i)
    return out, bool(opener)


def unreleased_notes(root: Path) -> str:
    p = root / CHANGELOG
    if not p.is_file() or p.is_symlink():
        return ""
    lines = read(p).splitlines()
    fenced, _ = scan_fences(lines)
    for i, ln in enumerate(lines):
        if i not in fenced and h2_name(ln) in UNRELEASED_NAMES:
            body = []
            for j in range(i + 1, len(lines)):
                if j not in fenced and h2_name(lines[j]) is not None:
                    break
                body.append(lines[j])
            return "\n".join(body).strip()
    return ""


def new_changelog(old: bytes | None, sections: list[tuple[str, str]]) -> bytes:
    """在「## 未发布」下面插入新版本段落（新的在前），清空「未发布」里已经用掉的手写内容（链接定义保留）。
    其余每一行原样保留，包括 BOM、每一行自己的换行符和代码块里的内容。判断不了结构时抛 ReleaseError，不写入。"""
    if old is None:
        old = "# Changelog\n\n格式参考 Keep a Changelog，版本号按日期：vYY.MM.DD，同一天再定一版加 .N。\n\n## 未发布\n".encode()
    bom = old.startswith(b"\xef\xbb\xbf")
    try:
        text = (old[3:] if bom else old).decode("utf-8")
    except UnicodeDecodeError:
        raise ReleaseError(f"{CHANGELOG} 不是 UTF-8 编码，没有改动", 2) from None
    lines = text.splitlines(keepends=True)
    if lines and not lines[-1].endswith(("\n", "\r")):
        lines[-1] += "\r\n" if text.count("\r\n") > text.count("\n") / 2 else "\n"
    nl = "\r\n" if text.count("\r\n") > text.count("\n") / 2 else "\n"
    fenced, unclosed = scan_fences(lines)
    if unclosed:
        raise ReleaseError(f"{CHANGELOG} 里有没闭合的代码块（```），看不清段落边界：先修好再定版", 2)
    heads = [i for i, ln in enumerate(lines) if i not in fenced and h2_name(ln) is not None]
    unrel = [i for i in heads if h2_name(lines[i]) in UNRELEASED_NAMES]
    if len(unrel) > 1:
        raise ReleaseError(f"{CHANGELOG} 里有不止一个「未发布」段落：先合并成一个再定版", 2)
    block = []
    for tag, notes in reversed(sections):
        block += [f"## {tag}{nl}", nl, *[ln + nl for ln in notes.splitlines()], nl]
    if unrel:
        idx = unrel[0]
        end = next((j for j in heads if j > idx), len(lines))
        keep = [ln for ln in lines[idx + 1:end] if LINK_DEF_RE.match(ln)]  # 链接定义不随「未发布」一起清掉
        out = lines[:idx + 1] + [nl] + block + (keep + ([nl] if lines[end:] else []) if keep else []) + lines[end:]
    else:  # 没有「未发布」：放在第一个二级标题前面（没有就放在末尾），并补一个空的「未发布」
        at = heads[0] if heads else len(lines)
        out = lines[:at] + [f"## 未发布{nl}", nl] + block + lines[at:]
    return (b"\xef\xbb\xbf" if bom else b"") + "".join(out).encode("utf-8")


def active_plans(root: Path, out_dir: Path) -> list[dict]:
    out = []
    for p in sorted(out_dir.rglob("*.md")) if out_dir.is_dir() else []:
        if is_plan(p) and not skipped(root, p):
            fm, _ = split_frontmatter(read(p))
            if str(fm.get("template", "")).lower() in KNOWN_TEMPLATES:
                continue  # 名字像 plan 的文档（如 migration-plan.md）
            if str(fm.get("status", "")) in ACTIVE_PLAN_STATUSES:
                out.append({"file": rel(root, p), "title": str(fm.get("title", "")), "status": fm["status"]})
    return out


def parse_since(root: Path, ref: str, since: str) -> tuple[str, str]:
    """--since：YYYY-MM-DD（从这一天算起，含这一天）或提交号（从这个提交之后算起，不含它）。返回 (base, since_date)。"""
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", since):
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
    try:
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
    except GitTimeout as e:
        raise ReleaseError(f"git 超时：{e}", 2) from None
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


def triplets(days: list[dict]) -> list[list[str]]:
    return [[d["date"], d["tag"], d["sha"]] for d in days]


def fingerprint(ref: str, branch: str, tags: dict, days: list[dict]) -> str:
    h = hashlib.sha256(f"{ref}\n{branch}".encode())
    for k in sorted(tags):
        h.update(f"\n{k}={tags[k]}".encode())
    for t in triplets(days):
        h.update(("\n" + " ".join(t)).encode())
    return h.hexdigest()[:16]


def notes_digest(days: list[dict]) -> str:
    h = hashlib.sha256()
    for d in days:
        h.update(f"\n{d['tag']}\n{d['notes']}".encode())
    return h.hexdigest()


def pending_state(root: Path) -> dict | None:
    sf = state_file(root)
    if not sf.is_file():
        return None
    try:
        state = json.loads(sf.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        raise ReleaseError(f"进度文件 {sf} 读不出来：请人工核对后删掉它", 2) from None
    if not isinstance(state, dict) or not state.get("days"):
        raise ReleaseError(f"进度文件 {sf} 内容不完整：请人工核对后删掉它", 2)
    return state


def release_plan(root: Path, out_dir: Path, scheme: str, since: str = "") -> dict:
    state = pending_state(root)
    if state:
        raise ReleaseError(f"还有一次没做完的定版（{'、'.join(t[1] for t in state['days'])}）：先运行 "
                           "release-apply --resume 接着做完，再生成新计划", 2)
    name, ref = preflight(root, scheme)
    c = compute(root, out_dir, scheme, since, ref)
    remote, url = remote_info(root)
    warnings = list(c["cls"]["warnings"]) + check_tags_free(root, [d["tag"] for d in c["days"]], url)
    try:
        _, pending, _ = ops.load_all(root)
    except ops.OpsError:
        pending = []
    return {"ok": True, "release_branch": name, "release_commit": ref, "last_tag": c["last"], "since": since,
            "days": c["days"], "unreleased_notes": unreleased_notes(root),
            "changelog_exists": (root / CHANGELOG).is_file(), "active_plans": active_plans(root, out_dir),
            "ops_pending": len(pending), "remote": remote, "remote_checked": bool(url) and not any(
                w.startswith(("连不上远端", "读不到远端")) for w in warnings),
            "token": fingerprint(ref, name, c["tags"], c["days"]), "warnings": warnings}


def check_notes(text: object, tag: str) -> str:
    if not isinstance(text, str) or not text.strip():
        raise ReleaseError(f"{tag} 的版本说明是空的或不是文字")
    text = text.strip("\n")
    lines = text.splitlines()
    fenced, unclosed = scan_fences(lines)
    if unclosed:
        raise ReleaseError(f"{tag} 的版本说明里有没闭合的代码块")
    if any(i not in fenced and (h2_name(ln) is not None or ln.lstrip().startswith("# ")) for i, ln in enumerate(lines)):
        raise ReleaseError(f"{tag} 的版本说明里不能有一级、二级标题：分类用 ### 新增 这样的三级标题")
    return text


def validate_plan(plan: object) -> list[dict]:
    if not isinstance(plan, dict):
        raise ReleaseError("计划格式不对：应该是 release-plan 输出的 JSON 对象")
    days = plan.get("days")
    if not isinstance(days, list) or not days:
        raise ReleaseError("计划里没有要定版的日子")
    for d in days:
        if not isinstance(d, dict) or not all(isinstance(d.get(k), str) for k in ("date", "tag", "sha")):
            raise ReleaseError("计划格式不对：每一天都要有 date、tag、sha")
        try:
            day = dt.date.fromisoformat(d["date"])
        except ValueError:
            raise ReleaseError(f"计划里的日期 {d['date']!r} 不对") from None
        k = date_key(d["tag"])
        if not k or k[:3] != (day.year, day.month, day.day):
            raise ReleaseError(f"标签名 {d['tag']} 不是 {d['date']} 这一天的日期版本号")
        if not SHA_RE.match(d["sha"]):
            raise ReleaseError(f"计划里 {d['tag']} 的提交号不对")
        d["notes"] = check_notes(d.get("notes"), d["tag"])
    if not isinstance(plan.get("token"), str) or not isinstance(plan.get("since", ""), str):
        raise ReleaseError("计划格式不对：缺 token")
    return days


def safe_target(root: Path) -> Path:
    """CHANGELOG.md 必须是仓库里的普通文件（或还不存在），不跟随符号链接读写。"""
    p = root / CHANGELOG
    if p.is_symlink() or (p.exists() and not p.is_file()):
        raise ReleaseError(f"{CHANGELOG} 是符号链接或不是普通文件：请改成普通文件后再定版", 2)
    return p


def release_apply(root: Path, out_dir: Path, scheme: str, plan: object | None) -> dict:
    """plan 为 None 表示 --resume：用进度文件里确认过的内容接着做。"""
    days = None if plan is None else validate_plan(plan)
    with ops.locked(bmadx_dir(root)):
        return _apply(root, out_dir, scheme, plan, days)


def _apply(root: Path, out_dir: Path, scheme: str, plan: dict | None, days: list[dict] | None) -> dict:
    sf = state_file(root)
    state = pending_state(root)
    if state:
        if plan is not None and (plan.get("token") != state.get("token") or triplets(days) != state["days"]
                                 or notes_digest(days) != state.get("notes_digest")):
            raise ReleaseError("还有一次没做完的定版，而这份计划和那次确认的不一样：用 release-apply --resume 接着做完", 2)
        preflight_resume(root, scheme, state)
    else:
        if plan is None:
            raise ReleaseError("没有要接着做的定版（找不到进度文件）")
        name, ref = preflight(root, scheme)
        c = compute(root, out_dir, scheme, plan.get("since", ""), ref)
        if ref != plan.get("release_commit") or name != plan.get("release_branch") \
                or fingerprint(ref, name, c["tags"], c["days"]) != plan.get("token") \
                or triplets(days) != triplets(c["days"]):
            raise ReleaseError("生成计划之后发布分支、标签或计划内容变了：重新运行 release-plan", 2)
        remote, url = remote_info(root)
        warnings = check_tags_free(root, [d["tag"] for d in days], url)
        p = safe_target(root)
        new = new_changelog(p.read_bytes() if p.exists() else None, [(d["tag"], d["notes"]) for d in days])
        state = {"token": plan["token"], "branch": name, "release_commit": ref, "days": triplets(days),
                 "notes": {d["tag"]: d["notes"] for d in days}, "notes_digest": notes_digest(days),
                 "remote": remote, "remote_url": url, "changelog_sha256": hashlib.sha256(new).hexdigest(),
                 "changelog_new": new.decode("utf-8", errors="surrogateescape"), "tags": {},
                 "changelog_commit": "", "warnings": warnings}

    def save() -> None:
        ops.atomic_write(sf, json.dumps(state, ensure_ascii=False).encode("utf-8"), tmp_dir(root))

    try:
        save()
        *earlier, latest = state["days"]
        for date, tag, sha in earlier:
            cur = tag_target(root, tag)
            if cur and cur != sha:
                raise ReleaseError(f"标签 {tag} 已经存在，但指向 {cur[:7]}，不是计划里的 {sha[:7]}", 2)
            if not cur:
                make_tag(root, tag, sha, state["notes"][tag])
            state["tags"][tag] = sha
            save()
        adopt_commit(root, state)
        if not state["changelog_commit"]:
            commit_changelog(root, state)
            state["changelog_commit"] = g(root, "rev-parse", "HEAD").strip()
            save()
        tag = latest[1]
        cur = tag_target(root, tag)
        if cur and cur != state["changelog_commit"]:
            raise ReleaseError(f"标签 {tag} 已经存在，但指向 {cur[:7]}，不是定版提交", 2)
        if not cur:
            make_tag(root, tag, state["changelog_commit"], state["notes"][tag])
        state["tags"][tag] = state["changelog_commit"]
        save()
        sf.unlink(missing_ok=True)
    except OSError as e:
        raise ReleaseError(f"定版中途出错（{e}）：已完成的步骤记在 {sf}，问题解决后运行 release-apply --resume", 2) from e
    remote, branch = state["remote"], state["branch"]
    refspecs = [f"refs/heads/{branch}:refs/heads/{branch}"] + [f"refs/tags/{t}:refs/tags/{t}" for t in state["tags"]]
    return {"ok": True, "tags": state["tags"], "changelog_commit": state["changelog_commit"][:7], "remote": remote,
            "push": f"git push --atomic {remote} " + " ".join(refspecs) if remote else "",
            "warnings": state.get("warnings", [])}


def make_tag(root: Path, tag: str, sha: str, notes: str) -> None:
    d = tmp_dir(root)
    d.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=d, prefix="tag-", suffix=".md", delete=False) as fh:
        fh.write(f"## {tag}\n\n{notes}\n")
        name = fh.name
    try:
        g(root, "tag", "-a", "--cleanup=verbatim", "-F", name, tag, sha)
    finally:
        Path(name).unlink(missing_ok=True)


def adopt_commit(root: Path, state: dict) -> None:
    """提交已经完成、进度还没记下：HEAD 的父提交是发布分支原来的位置、只改了 CHANGELOG.md、
    提交说明对得上，并且提交里 CHANGELOG.md 的内容和这次算好的完全一样，才认下它。"""
    head = g(root, "rev-parse", "HEAD").strip()
    if state["changelog_commit"] or head == state["release_commit"]:
        return
    parent = g(root, "rev-parse", "-q", "--verify", "HEAD^1", check=False).strip()
    files = g(root, "show", "--relative", "--name-only", "--format=", "HEAD").split()
    subject = g(root, "log", "-1", "--format=%s").strip()
    prefix = g(root, "rev-parse", "--show-prefix").strip()
    content = git_bytes(root, "show", f"HEAD:{prefix}{CHANGELOG}")
    if parent == state["release_commit"] and files == [CHANGELOG] \
            and subject == f"chore(release): 定版 {state['days'][-1][1]}" and content is not None \
            and hashlib.sha256(content).hexdigest() == state["changelog_sha256"]:
        state["changelog_commit"] = head


def preflight_resume(root: Path, scheme: str, state: dict) -> None:
    """接着做上一次没做完的定版：分支、锁、工作区、方案照样检查，HEAD 只能是原来的位置或本次的定版提交，
    剩下还没打的标签重查本地和远端。"""
    if scheme != "date":
        raise ReleaseError("项目的版本方案已经不是 date：上一次没做完的定版请人工核对后处理", 2)
    branch = g(root, "symbolic-ref", "-q", "--short", "HEAD", check=False).strip()
    if branch != state.get("branch"):
        raise ReleaseError(f"上一次没做完的定版在 {state.get('branch')} 分支上，当前在 {branch or '游离 HEAD'}：先切回去", 2)
    if Path(g(root, "rev-parse", "--absolute-git-dir").strip()).joinpath("index.lock").exists():
        raise ReleaseError("git 正在被别的操作占用（index.lock）：稍后再接着定版", 2)
    if g(root, "status", "--porcelain").strip():
        raise ReleaseError("工作区有未提交的改动：先处理再接着定版", 2)
    adopt_commit(root, state)
    head = g(root, "rev-parse", "HEAD").strip()
    if head not in (state["release_commit"], state.get("changelog_commit")):
        raise ReleaseError("上次定版没做完，但发布分支已经变了：请人工核对 .git/bmadx/release-state.json 后再处理", 2)
    remaining = [t for _, t, _ in state["days"] if t not in state["tags"] and not tag_target(root, t)]
    _, url = remote_info(root)
    if url != state.get("remote_url"):
        raise ReleaseError("远端地址和上次确认时不一样了：请人工核对后再接着定版", 2)
    remote, why = remote_tags(root, url)
    clash = [t for t in remaining if t in remote]
    if clash:
        raise ReleaseError(f"远端已经有同名标签：{'、'.join(clash)}。请人工核对后再处理", 2)
    if why:
        state.setdefault("warnings", []).append(why)


def commit_changelog(root: Path, state: dict) -> None:
    p = safe_target(root)
    old = p.read_bytes() if p.exists() else None
    new = state["changelog_new"].encode("utf-8", errors="surrogateescape")
    ops.atomic_write(p, new, tmp_dir(root))
    latest = state["days"][-1][1]
    try:
        g(root, "add", "--", CHANGELOG)
        g(root, "commit", "-q", "-m", f"chore(release): 定版 {latest}", "--", CHANGELOG)
    except ReleaseError as e:
        problems = []
        try:
            if old is None:
                p.unlink(missing_ok=True)
            else:
                ops.atomic_write(p, old, tmp_dir(root))
        except OSError as oe:
            problems.append(f"恢复 {CHANGELOG} 失败（{oe}）")
        r = run(["git", "-C", str(root), "reset", "-q", "--", CHANGELOG])
        if r is None or r.returncode != 0:
            problems.append(f"取消暂存 {CHANGELOG} 失败")
        with contextlib.suppress(ReleaseError):
            if g(root, "status", "--porcelain").strip():
                problems.append("工作区还有改动")
        extra = "；" + "；".join(problems) + "，请人工处理" if problems else "，已恢复原样"
        raise ReleaseError(f"提交 {CHANGELOG} 失败{extra}（已打的标签保留，处理后运行 release-apply --resume）：{e}",
                           2) from e
