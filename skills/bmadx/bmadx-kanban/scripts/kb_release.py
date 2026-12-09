"""按日期定版（version_scheme = date）：release-plan 列出还没定版的日子、每天的提交和还开着的「上正式」，
release-apply 按确认过的计划打标签、写 CHANGELOG.md 和 STAGING-LOG.md（选中的「上正式」写进「升级注意」并记「完成」，
队列里的测试环境记录一起写进去），运营者同意时连 README.md 一起，提交这几个文件，不推送。
只有「上正式」、没有代码改动时，按今天生成一天的版本。

标签打在哪：更早的日子打在当天最后一个对外改动的提交上，版本说明写进标签注释；最新的一天打在这次的
CHANGELOG 提交上，这样最新标签里的 CHANGELOG 是完整的。分天的算法见 kb_days.py，和看板的「还有几天没定版」一致。

执行（第一次）：先做完全部检查和计算，再动手：重算计划并逐项比对（日期、标签名、指向的提交），核对本地和远端标签，
算好新的 CHANGELOG（结构判断不了就拒绝），这些都通过才开始打标签。确认过的内容（每天的标签和提交、说明的摘要、
分支、远端、每个要写的文件写之前的哈希和要写成的完整内容、生成好的「完成」记录、选中的队列记录）原子写进
.git/bmadx/release-state.json，之后才写文件。
续跑：只能用同一份确认过的内容（release-apply --resume），重做前置检查，重查剩下的标签在远端有没有被占用；
每个文件判断是原样（照存的内容写）、已是预期内容（跳过）还是被别人改过（停下）；认「定版提交已经完成」时比对
提交里每个文件的实际内容。最新的标签打好后才清掉已经进了定版提交的队列记录，最后删进度文件。

semver 方案（semver-apply）：技能写好 CHANGELOG、版本号文件、lockfile（和 README）之后交给脚本，脚本把选中的「上正式」
接进这一版的「升级注意」、写 STAGING-LOG.md，用同一套进度文件提交、打标签、清队列，中断后同样用 --resume 续跑。
定版和 envlog.py 共用同一把仓库锁。"""

from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import json
import re
import subprocess
import tempfile
from pathlib import Path

import envlog
from kb_common import (
    GitTimeout,
    is_plan,
    read,
    rel,
    remote_name,
    run,
    skipped,
    split_frontmatter,
)
from kb_days import day_groups, on_first_parent
from kb_docs import KNOWN_TEMPLATES
from kb_unreleased import output_matcher, release_branch
from kb_versions import (
    classify_tags,
    date_key,
    last_version_tag,
    normalize_tag,
    semver_key,
)

ACTIVE_PLAN_STATUSES = ("in-progress", "in-review")  # 正在构建的 plan
UNRELEASED_NAMES = ("未发布", "[Unreleased]", "Unreleased")
REMOTE_TIMEOUT = 20
CHANGELOG = "CHANGELOG.md"
STAGING = envlog.LOG_FILE
README = "README.md"
UPGRADE = "升级注意"
BREAKING = "破坏性变更"
H3_RE = re.compile(r"^ {0,3}###[ \t]+(.*?)[ \t#]*$")
UPGRADE_ITEM_RE = re.compile(r"^- \[([^\]\n]+)\] \S")
SETEXT_RE = re.compile(r"^ {0,3}(=+|-+)[ \t]*$")  # setext 标题的下划线（上一行有字时）
LINK_RE = re.compile(r"\[([^\]]*)\]\((?:[^()\n]|\([^()\n]*\))*\)")  # 地址里可以有一层括号
DATE_SUFFIX_RE = re.compile(r"(?:（\d{4}-\d{2}-\d{2}）|\s+-\s+\d{4}-\d{2}-\d{2})\s*$")
# 升级注意的范围（接口约定第 1.4 节）：全部、四种共享资源，或顿号分隔、不重复的 compose 服务名
SERVICE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
SHARED_RE = re.compile(r"共享:(?:数据库|设置|网关|数据卷 [^\[\]\s]+)")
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
    if envlog.export_waiting(root):
        raise ReleaseError("迁移在等运维侧回执（prod-export.md 还在）：先跑完迁移的 finish 或 restore，再定版", 2)
    return name, ref


def next_tag(day: str, existing: list[str]) -> str:
    """这一天的下一个标签：没定过版是 vYY.MM.DD，定过就加序号（新旧写法共用序号）。"""
    y, m, d = (int(x) for x in day.split("-"))
    seqs = [k[3] for t in existing if (k := date_key(t)) and k[:3] == (y, m, d)]
    base = f"v{y % 100:02d}.{m:02d}.{d:02d}"
    return f"{base}.{max(seqs) + 1}" if seqs else base


def remote_info(root: Path) -> tuple[str, str]:
    """(远端名, 推送地址)；没有远端时返回 ("", "")。"""
    name = remote_name(root)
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


def tag_clashes(names: list[str], existing: list[str]) -> list[str]:
    """要打的标签归一化后（补 v）和已有标签相同的（接口约定 v2 第 1.2 节）：如已有 1.2.0 时不能打 v1.2.0。"""
    norm: dict[str, list[str]] = {}
    for t in existing:
        norm.setdefault(normalize_tag(t), []).append(t)
    return [f"{n}（已有 {'、'.join(sorted(norm[normalize_tag(n)]))}）" for n in names if normalize_tag(n) in norm]


def check_tags_free(root: Path, names: list[str], url: str) -> list[str]:
    """标签名归一化后在本地和远端都还没被占用；返回远端核对的警告（连不上时）。"""
    local = tag_clashes(names, g(root, "tag", "-l").split())
    if local:
        raise ReleaseError(f"本地已经有同名（或只差 v 前缀）的标签：{'、'.join(local)}", 2)
    remote, why = remote_tags(root, url)
    clash = tag_clashes(names, list(remote))
    if clash:
        raise ReleaseError(f"远端已经有同名（或只差 v 前缀）的标签：{'、'.join(clash)}。先 git fetch --tags 同步再定版", 2)
    return [why] if why else []


def tag_check(root: Path, tag: str) -> dict:
    """semver 定版用：这个标签名归一化后在本地和远端有没有被占用；顺带给出此刻的队列快照，
    运营者确认后原样交给 semver-apply（之后才进队列的留到下一次）。"""
    _, url = remote_info(root)
    warnings = check_tags_free(root, [tag], url)
    if envlog.export_waiting(root):
        raise ReleaseError("迁移在等运维侧回执（prod-export.md 还在）：先跑完迁移的 finish 或 restore，再定版", 2)
    return {"ok": True, "tag": tag, "remote_checked": bool(url) and not warnings, "warnings": warnings,
            "staging_queue": queue_snapshot(root)}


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


def compute(root: Path, out_dir: Path, scheme: str, since: str, ref: str, promote_day: str = "") -> dict:
    """按当前仓库算出计划（不做前置检查）。plan 和 apply 都用它，保证两边一致。
    promote_day：没有可定版的日子、只为「上正式」定版时，生成这一天（release-plan 给今天，apply 用计划里的那天，
    跨过午夜也对得上）；标签打在这次的定版提交上。"""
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
    existing = list(tags) + g(root, "tag", "-l").split()  # 序号避开所有本地标签，不只发布分支上的
    planned = []
    for d in grouped["days"]:
        t = next_tag(d["date"], existing)
        existing.append(t)
        planned.append({**d, "tag": t})
    if not planned and promote_day:
        planned.append({"date": promote_day, "sha": ref, "commits": [], "promote_only": True,
                        "tag": next_tag(promote_day, existing)})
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


def promote_candidates(root: Path) -> tuple[list[dict], int, list[str]]:
    """还开着的「上正式」（发布分支上已提交的和队列里的），队列里的记录条数，警告。"""
    try:
        recs, pending, warns = envlog.load_all(root)
    except envlog.OpsError as e:
        return [], 0, [str(e)]
    committed = envlog.load_committed(root)
    try:  # 已经提交、只是还没清的队列记录不再算一遍
        _, todo = envlog.check_pending(root, pending)
    except envlog.OpsError as e:
        todo = pending
        warns.append(f"测试环境记录有问题，定版时会被拒绝：{e}")
    corrected = envlog.corrected_ids(committed + todo)
    queued = {r["id"] for r in todo}
    out = [{k: r.get(k) for k in ("id", "time", "object", "content", "reason")}
           | {"queued": r["id"] in queued, "corrected": r["id"] in corrected}
           for r in envlog.open_items(committed + todo) if r["type"] == "上正式"]
    if len(committed) < len(recs):
        warns.append(f"工作区的 {STAGING} 里有发布分支上没提交的记录：定版只认发布分支上的")
    return out, len(pending), warns


def release_plan(root: Path, out_dir: Path, scheme: str, since: str = "") -> dict:
    state = pending_state(root)
    if state:
        raise ReleaseError(f"还有一次没做完的定版（{'、'.join(t[1] for t in state['days'])}）：先运行 "
                           "release-apply --resume 接着做完，再生成新计划", 2)
    name, ref = preflight(root, scheme)
    candidates, pending, swarns = promote_candidates(root)
    queue = queue_snapshot(root)
    c = compute(root, out_dir, scheme, since, ref)
    promote_only = not c["days"] and bool(candidates)
    if promote_only:
        c = compute(root, out_dir, scheme, since, ref, promote_day=dt.date.today().isoformat())
    remote, url = remote_info(root)
    warnings = list(c["cls"]["warnings"]) + check_tags_free(root, [d["tag"] for d in c["days"]], url) + swarns
    readme = root / README
    return {"ok": True, "release_branch": name, "release_commit": ref, "last_tag": c["last"], "since": since,
            "days": c["days"], "promote_only": promote_only, "promote_candidates": candidates,
            "unreleased_notes": unreleased_notes(root),
            "changelog_exists": (root / CHANGELOG).is_file(), "active_plans": active_plans(root, out_dir),
            "staging_pending": pending, "staging_queue": queue, "readme_sha256": sha256_of(readme) if readme.is_file() else None,
            "remote": remote, "remote_checked": bool(url) and not any(
                w.startswith(("连不上远端", "读不到远端")) for w in warnings),
            "token": fingerprint(ref, name, c["tags"], c["days"]), "warnings": warnings}


def queue_snapshot(root: Path) -> dict[str, str]:
    """确认时队列里有哪些记录：{编号: 内容哈希}。定版只写这些，之后才进队列的留到下一次。"""
    return {r["id"]: envlog.record_digest(r) for r in envlog.read_queue(envlog.queue_dir(root), [])}


def sha256_of(p: Path) -> str | None:
    """文件内容的哈希；文件不存在时为 None。"""
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None


def valid_scope(scope: str) -> bool:
    if scope == "全部" or SHARED_RE.fullmatch(scope):
        return True
    names = scope.split("、")
    return len(set(names)) == len(names) and all(SERVICE_RE.fullmatch(n) for n in names)


SCOPE_HELP = ("范围只能写：全部、共享:数据库、共享:设置、共享:网关、共享:数据卷 <卷名>，"
              "或 compose 里的服务名（多个用顿号「、」分隔，不重复）")


def changelog_versions(text: str) -> dict[str, list[str]]:
    """CHANGELOG 里每个版本段落「升级注意」的条目（按归一化版本）。同一版本出现两次时报错。"""
    lines = text.splitlines()
    fenced, _ = scan_fences(lines)
    out: dict[str, list[str]] = {}
    cur, h3 = None, ""
    for i, ln in enumerate(lines):
        if i in fenced:
            continue
        name = h2_name(ln)
        if name is not None:
            cur = None if name in UNRELEASED_NAMES else heading_version(name)
            if cur and not (date_key(cur) or semver_key(cur)):
                cur = None  # 不是版本的二级标题
            if cur in out:
                raise ReleaseError(f"{CHANGELOG} 里 {cur} 的版本段落出现了不止一次（接口约定第 1.2 节）：先合并成一段", 2)
            if cur:
                out[cur] = []
            h3 = ""
        elif cur and (m := H3_RE.match(ln)):
            h3 = m.group(1).strip()
        elif cur and h3 == UPGRADE and ln.strip() and not LINK_DEF_RE.match(ln):
            out[cur].append(ln.strip())
    return out


def check_history(old: bytes | None, new: bytes, new_tags: list[str]) -> None:
    """定版后的 CHANGELOG：版本段不重复；已发布版本的「升级注意」一条不改、顺序不变（接口约定第 1.4 节）。"""
    after = changelog_versions(new.decode("utf-8-sig", errors="replace"))
    if old is None:
        return
    before = changelog_versions(old.decode("utf-8-sig", errors="replace"))
    mine = {normalize_tag(t) for t in new_tags}
    changed = [v for v, items in before.items() if v not in mine and after.get(v) != items]
    if changed:
        raise ReleaseError(f"已发布版本的「升级注意」不能改动（会让运维侧的执行编号对不上）：{'、'.join(changed)}。"
                           "要补充就写进这一版的升级注意", 2)


def check_notes(text: object, tag: str, allow_empty: bool = False) -> str:
    if allow_empty and isinstance(text, str) and not text.strip():
        return ""
    if not isinstance(text, str) or not text.strip():
        raise ReleaseError(f"{tag} 的版本说明是空的或不是文字")
    text = text.strip("\n")
    lines = text.splitlines()
    fenced, unclosed = scan_fences(lines)
    if unclosed:
        raise ReleaseError(f"{tag} 的版本说明里有没闭合的代码块")
    if any(i not in fenced and (h2_name(ln) is not None or ln.lstrip().startswith("# ")
                                or (i > 0 and SETEXT_RE.match(ln) and lines[i - 1].strip() and i - 1 not in fenced
                                    and not lines[i - 1].lstrip().startswith(("-", "*", "|", ">"))))
           for i, ln in enumerate(lines)):
        raise ReleaseError(f"{tag} 的版本说明里不能有一级、二级标题（包括下一行是 === 或 --- 的写法）："
                           "分类用 ### 新增 这样的三级标题")
    leak = next((i for i, ln in enumerate(lines) if envlog.find_secret({"x": ln})), None)
    if leak is not None:  # 只报行号，不把疑似密钥的内容带进输出
        raise ReleaseError(f"{tag} 的版本说明第 {leak + 1} 行像是密钥、密码或令牌的真实值（环境变量只写变量名）")
    h3 = [(i, m.group(1).strip()) for i, ln in enumerate(lines) if i not in fenced and (m := H3_RE.match(ln))]
    names = [n for _, n in h3]
    if UPGRADE in names[1:] or names.count(UPGRADE) > 1:
        raise ReleaseError(f"{tag} 的版本说明里「{UPGRADE}」必须是第一个小节，并且只有一个（接口约定第 1.3 节）")
    if BREAKING in names and names.index(BREAKING) > (1 if names[:1] == [UPGRADE] else 0):
        raise ReleaseError(f"{tag} 的版本说明里「{BREAKING}」要紧跟在「{UPGRADE}」后面，或者是第一个小节")
    if names[:1] == [UPGRADE]:
        end = h3[1][0] if len(h3) > 1 else len(lines)
        bad = [ln for ln in lines[h3[0][0] + 1:end] if ln.strip() and not LINK_DEF_RE.match(ln)
               and not ((m := UPGRADE_ITEM_RE.match(ln)) and valid_scope(m.group(1)))]
        if bad:
            raise ReleaseError(f"{tag} 的「{UPGRADE}」每条要写成「- [范围] 要做的事」，{SCOPE_HELP}：{bad[0].strip()[:60]}")
    return text


def with_upgrades(notes: str, items: list[str]) -> str:
    """把「上正式」条目放进「升级注意」：已有这一节就接在它末尾，没有就新建在第一个小节前面（没有小节时放在最后）。"""
    if not items:
        return notes
    lines = notes.splitlines()
    fenced, _ = scan_fences(lines)
    h3 = [i for i, ln in enumerate(lines) if i not in fenced and H3_RE.match(ln)]
    if h3 and H3_RE.match(lines[h3[0]]).group(1).strip() == UPGRADE:
        nxt = h3[1] if len(h3) > 1 else len(lines)
        end = nxt
        while end > h3[0] + 1 and not lines[end - 1].strip():
            end -= 1
        rest = [""] + lines[nxt:] if nxt < len(lines) else []
        return "\n".join(lines[:end] + items + rest).strip("\n")
    block = [f"### {UPGRADE}", "", *items]
    if h3:
        return "\n".join(lines[:h3[0]] + block + [""] + lines[h3[0]:]).strip("\n")
    return "\n".join(lines + ([""] if lines else []) + block).strip("\n")


def validate_plan(plan: object) -> list[dict]:
    if not isinstance(plan, dict):
        raise ReleaseError("计划格式不对：应该是 release-plan 输出的 JSON 对象")
    days = plan.get("days")
    if not isinstance(days, list) or not days:
        raise ReleaseError("计划里没有要定版的日子")
    promote_only = bool(plan.get("promote_only"))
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
        d["notes"] = check_notes(d.get("notes"), d["tag"], allow_empty=promote_only)  # 只有「上正式」时可以不写
    if not isinstance(plan.get("token"), str) or not isinstance(plan.get("since", ""), str):
        raise ReleaseError("计划格式不对：缺 token")
    tags = {d["tag"] for d in days}
    promote = plan.get("promote") or []
    if not isinstance(promote, list):
        raise ReleaseError("计划格式不对：promote 应该是列表")
    seen = set()
    for it in promote:
        if not isinstance(it, dict) or not all(isinstance(it.get(k), str) for k in ("id", "tag", "scope", "text")):
            raise ReleaseError("计划格式不对：promote 的每一项都要有 id、tag、scope、text")
        if not envlog.ID_RE.match(it["id"]) or it["id"] in seen:
            raise ReleaseError(f"promote 里的编号 {it['id']!r} 不对或重复")
        seen.add(it["id"])
        if it["tag"] not in tags:
            raise ReleaseError(f"{it['id']} 要归到的 {it['tag']} 不在这次定版的标签里")
        it["scope"], it["text"] = envlog.normalize(it["scope"]), envlog.normalize(it["text"])
        if not valid_scope(it["scope"]) or not it["text"]:
            raise ReleaseError(f"{it['id']} 的范围或要做的事不对：要做的事不能空，{SCOPE_HELP}")
        if envlog.find_secret({"text": it["text"], "scope": it["scope"]}):
            raise ReleaseError(f"{it['id']} 要做的事或范围里像是密钥、密码或令牌的真实值：环境变量只写变量名")
        if any(it["id"] in d["notes"] for d in days):
            raise ReleaseError(f"{it['id']} 已经写在版本说明里了：「上正式」只在 promote 里交，脚本会接进升级注意")
    if plan.get("promote_only") and not promote:
        raise ReleaseError("这次只为「上正式」定版，但计划里没有选中任何「上正式」")
    queue = plan.get("staging_queue")
    if not isinstance(queue, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in queue.items()):
        raise ReleaseError("计划格式不对：缺 staging_queue（release-plan 给的队列快照）")
    readme = plan.get("readme")
    if readme is not None and not (isinstance(readme, dict) and isinstance(readme.get("text"), str)
                                   and (readme.get("base_sha256") is None or isinstance(readme["base_sha256"], str))):
        raise ReleaseError("计划格式不对：readme 要有 text 和 base_sha256（release-plan 给的 readme_sha256）")
    return days


def safe_target(root: Path, name: str = CHANGELOG) -> Path:
    """要写的文件必须是仓库里的普通文件（或还不存在），不跟随符号链接读写。"""
    p = root / name
    if p.is_symlink() or (p.exists() and not p.is_file()):
        raise ReleaseError(f"{name} 是符号链接或不是普通文件：请改成普通文件后再定版", 2)
    return p


def staging_content(root: Path, closes: list[tuple[str, str]], now: dt.datetime,
                    confirmed: dict[str, str]) -> tuple[bytes | None, bytes | None, list[dict], list[dict]]:
    """要写的 STAGING-LOG.md：确认时就在队列里的记录（confirmed：编号 → 内容哈希），加上每个 (编号, 标签) 的
    「完成」。之后才进队列的留着；确认过的记录不见了或内容变了就停下。调用方持有仓库锁。
    返回 (写之前的内容, 要写成的内容, 写进去的队列记录, 生成的「完成」)；什么都不用写时后两个内容是 None。"""
    try:
        warns: list[str] = []
        pending = envlog.read_queue(envlog.queue_dir(root), warns)
        _, todo = envlog.check_pending(root, pending)
        committed = envlog.load_committed(root)
    except envlog.OpsError as e:
        raise ReleaseError(f"测试环境记录有问题：{e}", 2) from None
    now_q = {r["id"]: envlog.record_digest(r) for r in pending}
    gone = [i for i, h in confirmed.items() if now_q.get(i) != h and i not in {r["id"] for r in committed}]
    if gone:
        raise ReleaseError(f"确认之后，队列里的 {'、'.join(sorted(gone))} 不见了或内容变了：重新生成计划再确认", 2)
    todo = [r for r in todo if r["id"] in confirmed]
    opens = {r["id"] for r in envlog.open_items(committed + todo) if r["type"] == "上正式"}
    missing = [i for i, _ in closes if i not in opens]
    if missing:
        raise ReleaseError(f"{'、'.join(missing)} 不是还开着的「上正式」（只认发布分支上已提交的和队列里的）")
    taken = {r["id"] for r in committed + pending}
    made = []
    for rid, tag in closes:
        rec = envlog.make_record("完成", {"ref": rid, "result": f"已交给 {tag}"}, now, taken)
        taken.add(rec["id"])
        made.append(rec)
    p = safe_target(root, STAGING)
    old = p.read_bytes() if p.exists() else None
    if not todo and not made:
        return old, None, [], []
    return old, envlog.appended(old, todo + made), todo, made


def release_apply(root: Path, out_dir: Path, scheme: str, plan: object | None) -> dict:
    """plan 为 None 表示 --resume：用进度文件里确认过的内容接着做。"""
    days = None if plan is None else validate_plan(plan)
    with envlog.locked(bmadx_dir(root)):
        return _apply(root, out_dir, scheme, plan, days)


def _apply(root: Path, out_dir: Path, scheme: str, plan: dict | None, days: list[dict] | None) -> dict:
    state = pending_state(root)
    if state:
        if plan is not None and (state.get("scheme", "date") != "date" or plan.get("token") != state.get("token")
                                 or triplets(days) != state["days"] or notes_digest(days) != state.get("notes_digest")
                                 or plan_digest(plan) != state.get("plan_digest")):
            raise ReleaseError("还有一次没做完的定版，而这份计划和那次确认的不一样：用 release-apply --resume 接着做完", 2)
        preflight_resume(root, scheme, state)
    else:
        if plan is None:
            raise ReleaseError("没有要接着做的定版（找不到进度文件）")
        name, ref = preflight(root, scheme)
        c = compute(root, out_dir, scheme, plan.get("since", ""), ref,
                    promote_day=days[0]["date"] if plan.get("promote_only") else "")
        if ref != plan.get("release_commit") or name != plan.get("release_branch") \
                or fingerprint(ref, name, c["tags"], c["days"]) != plan.get("token") \
                or triplets(days) != triplets(c["days"]):
            raise ReleaseError("生成计划之后发布分支、标签或计划内容变了：重新运行 release-plan", 2)
        remote, url = remote_info(root)
        warnings = check_tags_free(root, [d["tag"] for d in days], url)
        promote = plan.get("promote") or []
        notes = {d["tag"]: with_upgrades(d["notes"], [f"- [{it['scope']}] {it['text']}（{it['id']}）"
                                                      for it in promote if it["tag"] == d["tag"]]) for d in days}
        for tag, text in notes.items():
            check_notes(text, tag)
        p = safe_target(root)
        old_cl = p.read_bytes() if p.exists() else None
        have = set(changelog_versions(old_cl.decode("utf-8-sig", errors="replace"))) if old_cl else set()
        dup = [d["tag"] for d in days if normalize_tag(d["tag"]) in have]
        if dup:
            raise ReleaseError(f"{CHANGELOG} 里已经有 {'、'.join(dup)} 的段落：删掉或并进「未发布」后重新生成计划", 2)
        new = new_changelog(old_cl, [(d["tag"], notes[d["tag"]]) for d in days])
        check_history(old_cl, new, [d["tag"] for d in days])
        files = {CHANGELOG: file_entry(old_cl, new)}
        old_st, new_st, queued, made = staging_content(root, [(it["id"], it["tag"]) for it in promote],
                                                       dt.datetime.now().astimezone(), plan["staging_queue"])
        if new_st is not None:
            files[STAGING] = file_entry(old_st, new_st)
        readme = plan.get("readme")
        if readme is not None:
            rp = safe_target(root, README)
            old_rd = rp.read_bytes() if rp.exists() else None
            if (hashlib.sha256(old_rd).hexdigest() if old_rd is not None else None) != readme.get("base_sha256"):
                raise ReleaseError(f"{README} 在生成计划之后变了：重新运行 release-plan，按新内容重新起草", 2)
            new_rd = readme["text"].encode("utf-8")
            if new_rd != old_rd:  # 内容没变就不放进提交（不然认提交时文件列表对不上）
                files[README] = file_entry(old_rd, new_rd)
        state = {"token": plan["token"], "branch": name, "release_commit": ref, "days": triplets(days),
                 "notes": notes, "notes_digest": notes_digest(days), "plan_digest": plan_digest(plan),
                 "remote": remote, "remote_url": url, "files": files, "promoted": [it["id"] for it in promote],
                 "queued": queued, "closes": made, "tags": {}, "changelog_commit": "", "warnings": warnings}

    return _run(root, state)


def _run(root: Path, state: dict) -> dict:
    """按进度文件打较早的标签、写文件并提交、打最新的标签、清队列。日期和 semver 两条路径共用。"""
    sf = state_file(root)

    def save() -> None:
        envlog.atomic_write(sf, json.dumps(state, ensure_ascii=False).encode("utf-8"), tmp_dir(root))

    try:
        save()
        *earlier, latest = state["days"]
        for date, tag, sha in earlier:
            cur = tag_target(root, tag)
            if cur and cur != sha:
                raise ReleaseError(f"标签 {tag} 已经存在，但指向 {cur[:7]}，不是计划里的 {sha[:7]}", 2)
            if not cur:
                no_alias(root, tag)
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
            no_alias(root, tag)
            make_tag(root, tag, state["changelog_commit"], state["notes"][tag])
        state["tags"][tag] = state["changelog_commit"]
        save()
        state["staging_cleared"], state["staging_kept"] = clear_queue(root, state.get("queued", []))
        sf.unlink(missing_ok=True)
    except OSError as e:
        raise ReleaseError(f"定版中途出错（{e}）：已完成的步骤记在 {sf}，问题解决后运行 release-apply --resume", 2) from e
    remote, branch = state["remote"], state["branch"]
    refspecs = [f"refs/heads/{branch}:refs/heads/{branch}"] + [f"refs/tags/{t}:refs/tags/{t}" for t in state["tags"]]
    return {"ok": True, "tags": state["tags"], "changelog_commit": state["changelog_commit"][:7], "remote": remote,
            "files": sorted(state["files"]), "promoted": state.get("promoted", []),
            "staging_recorded": [r["id"] for r in state.get("queued", []) + state.get("closes", [])],
            "staging_cleared": state.get("staging_cleared", []), "staging_kept": state.get("staging_kept", []),
            "push": f"git push --atomic {remote} " + " ".join(refspecs) if remote else "",
            "warnings": state.get("warnings", [])}


def plan_digest(plan: dict) -> str:
    """计划里「上正式」的选择、README 和队列快照：续跑时换了这些也算换了计划。"""
    return hashlib.sha256(json.dumps({"promote": plan.get("promote") or [], "readme": plan.get("readme"),
                                      "staging_queue": plan.get("staging_queue")},
                                     ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def file_entry(old: bytes | None, new: bytes) -> dict:
    """进度文件里一个要写的文件：写之前的哈希（不存在为 None）、要写成的完整内容和它的哈希。"""
    return {"before": hashlib.sha256(old).hexdigest() if old is not None else None,
            "after": hashlib.sha256(new).hexdigest(), "content": new.decode("utf-8", errors="surrogateescape")}


def file_state(root: Path, name: str, entry: dict) -> str:
    """original（还没写）、done（已是预期内容）或 changed（被别人改过）。"""
    cur = sha256_of(safe_target(root, name))
    if cur == entry["after"]:
        return "done"
    return "original" if cur == entry["before"] else "changed"


def clear_queue(root: Path, queued: list[dict]) -> tuple[list[str], list[str]]:
    """定版提交里确实有、队列文件内容也一致的记录才清掉；之后才进队列的不动。调用方持有仓库锁。
    返回 (清掉的, 留着的：队列文件和写进去的内容不一致，要人工核对)。"""
    if not queued:
        return [], []
    landed = {r["id"]: r for r in envlog.load_committed(root)}
    q = envlog.queue_dir(root)
    cleared, kept = [], []
    for r in queued:
        f = q / f"{r['id']}.json"
        if r["id"] not in landed or not envlog.same_record(r, landed[r["id"]]) or not f.is_file():
            continue
        try:
            same = envlog.same_record(json.loads(f.read_text(encoding="utf-8")), r)
        except (OSError, json.JSONDecodeError):
            same = False
        if same:
            f.unlink(missing_ok=True)
            cleared.append(r["id"])
        else:
            kept.append(r["id"])
    return cleared, kept


def no_alias(root: Path, tag: str) -> None:
    """打标签前（包括续跑时）再查一次：本地不能已有只差 v 前缀的同名标签。"""
    clash = tag_clashes([tag], [t for t in g(root, "tag", "-l").split() if t != tag])
    if clash:
        raise ReleaseError(f"本地已经有同名（或只差 v 前缀）的标签：{'、'.join(clash)}。请人工核对后再处理", 2)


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
    files = g(root, "show", "--relative", "--name-only", "--format=", "HEAD").splitlines()
    subject = g(root, "log", "-1", "--format=%s").strip()
    prefix = g(root, "rev-parse", "--show-prefix").strip()
    if parent != state["release_commit"] or sorted(files) != sorted(state["files"]) \
            or subject != commit_message(state):
        return
    for name, entry in state["files"].items():
        content = git_bytes(root, "show", f"HEAD:{prefix}{name}")
        if content is None or hashlib.sha256(content).hexdigest() != entry["after"]:
            return
    state["changelog_commit"] = head


def preflight_resume(root: Path, scheme: str, state: dict) -> None:
    """接着做上一次没做完的定版：分支、锁、工作区、方案照样检查，HEAD 只能是原来的位置或本次的定版提交，
    剩下还没打的标签重查本地和远端。"""
    if scheme != state.get("scheme", "date"):
        raise ReleaseError(f"项目的版本方案已经不是 {state.get('scheme', 'date')}：上一次没做完的定版请人工核对后处理", 2)
    branch = g(root, "symbolic-ref", "-q", "--short", "HEAD", check=False).strip()
    if branch != state.get("branch"):
        raise ReleaseError(f"上一次没做完的定版在 {state.get('branch')} 分支上，当前在 {branch or '游离 HEAD'}：先切回去", 2)
    if Path(g(root, "rev-parse", "--absolute-git-dir").strip()).joinpath("index.lock").exists():
        raise ReleaseError("git 正在被别的操作占用（index.lock）：稍后再接着定版", 2)
    prefix = g(root, "rev-parse", "--show-prefix").strip()
    allowed = {prefix + n for n in state["files"]}
    dirty = {ln[3:] for ln in g(root, "status", "--porcelain", "--untracked-files=all").splitlines() if ln.strip()}
    if dirty - allowed or any(file_state(root, n, e) == "changed" for n, e in state["files"].items()
                              if prefix + n in dirty):
        raise ReleaseError("工作区有不是这次定版写的改动：先处理再接着定版（定版自己写的文件不用动）", 2)
    adopt_commit(root, state)
    head = g(root, "rev-parse", "HEAD").strip()
    if head not in (state["release_commit"], state.get("changelog_commit")):
        raise ReleaseError("上次定版没做完，但发布分支已经变了：请人工核对 .git/bmadx/release-state.json 后再处理", 2)
    remaining = [t for _, t, _ in state["days"] if t not in state["tags"] and not tag_target(root, t)]
    _, url = remote_info(root)
    if url != state.get("remote_url"):
        raise ReleaseError("远端地址和上次确认时不一样了：请人工核对后再接着定版", 2)
    remote, why = remote_tags(root, url)
    clash = tag_clashes(remaining, list(remote))
    if clash:
        raise ReleaseError(f"远端已经有同名标签：{'、'.join(clash)}。请人工核对后再处理", 2)
    if why:
        state.setdefault("warnings", []).append(why)


def commit_changelog(root: Path, state: dict) -> None:
    """按进度文件写好每个文件（原样的才写，已是预期内容的跳过，被别人改过的停下），只提交这几个文件。"""
    names = sorted(state["files"])
    olds: dict[str, bytes | None] = {}
    for name in names:
        entry = state["files"][name]
        st = file_state(root, name, entry)
        if st == "changed":
            raise ReleaseError(f"{name} 被别人改过，既不是原样也不是这次要写的内容：请人工核对", 2)
        if st == "original":
            p = safe_target(root, name)
            olds[name] = p.read_bytes() if p.exists() else None
            envlog.atomic_write(p, entry["content"].encode("utf-8", errors="surrogateescape"), tmp_dir(root))
    try:
        g(root, "add", "--", *names)
        g(root, "commit", "-q", "-m", commit_message(state), "--", *names)
    except ReleaseError as e:
        problems = []
        for name, old in olds.items():
            p = root / name
            try:
                if old is None:
                    p.unlink(missing_ok=True)
                else:
                    envlog.atomic_write(p, old, tmp_dir(root))
            except OSError as oe:
                problems.append(f"恢复 {name} 失败（{oe}）")
        r = run(["git", "-C", str(root), "reset", "-q", "--", *names])
        if r is None or r.returncode != 0:
            problems.append(f"取消暂存 {'、'.join(names)} 失败")
        with contextlib.suppress(ReleaseError):  # semver 时技能写好的文件本来就在工作区，不算
            prefix = g(root, "rev-parse", "--show-prefix").strip()
            dirty = {ln[3:] for ln in g(root, "status", "--porcelain", "--untracked-files=all").splitlines()
                     if ln.strip()}
            mine = {prefix + n for n in state["files"] if n != STAGING} if state.get("scheme") == "semver" else set()
            if dirty - mine:
                problems.append("工作区还有改动")
        extra = "；" + "；".join(problems) + "，请人工处理" if problems else "，已恢复原样"
        raise ReleaseError(f"提交 {'、'.join(names)} 失败{extra}（已打的标签保留，处理后运行 release-apply --resume）：{e}",
                           2) from e


def commit_message(state: dict) -> str:
    return state.get("message") or f"chore(release): 定版 {state['days'][-1][1]}"


# ---------- semver 定版 ----------

def heading_version(text: str) -> str:
    """二级标题按接口约定第 1.2 节归一化：去链接、去外层方括号、去日期后缀、补 v。"""
    t = LINK_RE.sub(lambda m: m.group(1), text).strip()
    t = DATE_SUFFIX_RE.sub("", t).strip()
    if t.startswith("[") and "]" in t:
        t = (t[1:t.index("]")] + t[t.index("]") + 1:]).strip()
    t = DATE_SUFFIX_RE.sub("", t).strip()
    return normalize_tag(t) if t else ""


def changelog_section(text: str, tag: str) -> tuple[int, int, list[str]]:
    """CHANGELOG 里这个版本的段落：返回 (标题行号, 段落结束行号, 全部行)。找不到或不止一个时报错。"""
    lines = text.splitlines(keepends=True)
    fenced, unclosed = scan_fences(lines)
    if unclosed:
        raise ReleaseError(f"{CHANGELOG} 里有没闭合的代码块（```），看不清段落边界", 2)
    heads = [i for i, ln in enumerate(lines) if i not in fenced and h2_name(ln) is not None]
    want = normalize_tag(tag)
    hits = [i for i in heads if heading_version(h2_name(lines[i]) or "") == want]
    if len(hits) != 1:
        raise ReleaseError(f"{CHANGELOG} 里 {tag} 的版本段落要正好一个（找到 {len(hits)} 个）：先写好再定版")
    end = next((j for j in heads if j > hits[0]), len(lines))
    return hits[0], end, lines


def semver_apply(root: Path, scheme: str, tag: str, files: list[str], promote: list[dict],
                 confirmed: dict[str, str]) -> dict:
    """semver 定版：技能已经在工作区写好 files（必须含 CHANGELOG.md）。脚本把「上正式」接进这一版的升级注意，
    写 STAGING-LOG.md，存进度文件后提交、打标签、清队列。"""
    if scheme != "semver":
        raise ReleaseError(f"项目的版本方案是 {scheme or '未设置'}，不是 semver")
    if not semver_key(tag):
        raise ReleaseError(f"{tag} 不是 主.次.修订（可带预发布后缀）的版本号")
    files = sorted({f.strip() for f in files if f.strip()})
    if CHANGELOG not in files or STAGING in files:
        raise ReleaseError(f"--files 要包含 {CHANGELOG}，不要包含 {STAGING}（它由脚本写）")
    for it in promote:
        if not isinstance(it, dict) or not all(isinstance(it.get(k), str) for k in ("id", "scope", "text")):
            raise ReleaseError("promote 的每一项都要有 id、scope、text")
        it["scope"], it["text"] = envlog.normalize(it["scope"]), envlog.normalize(it["text"])
        if not envlog.ID_RE.match(it["id"]) or not valid_scope(it["scope"]) or not it["text"]:
            raise ReleaseError(f"promote 里 {it.get('id')!r} 的编号、范围或要做的事不对：{SCOPE_HELP}")
        if envlog.find_secret({"text": it["text"], "scope": it["scope"]}):
            raise ReleaseError(f"{it['id']} 要做的事或范围里像是密钥、密码或令牌的真实值")
    if len({it["id"] for it in promote}) != len(promote):
        raise ReleaseError("promote 里有重复的编号")
    if not isinstance(confirmed, dict):
        raise ReleaseError("缺队列快照：把 tag-check 输出的 staging_queue 原样交给 --queue")
    with envlog.locked(bmadx_dir(root)):
        if envlog.export_waiting(root):
            raise ReleaseError("迁移在等运维侧回执（prod-export.md 还在）：先跑完迁移的 finish 或 restore，再定版", 2)
        if pending_state(root):
            raise ReleaseError("还有一次没做完的定版：先运行 release-apply --resume 接着做完", 2)
        rb = release_branch(root)
        if rb is None or "/" in rb[0]:
            raise ReleaseError("本地没有发布分支（main 或 master）")
        name, ref = rb
        branch = g(root, "symbolic-ref", "-q", "--short", "HEAD", check=False).strip()
        if branch != name:
            raise ReleaseError(f"当前在 {branch or '游离 HEAD'}，不是发布分支 {name}：先切过去再定版", 2)
        if Path(g(root, "rev-parse", "--absolute-git-dir").strip()).joinpath("index.lock").exists():
            raise ReleaseError("git 正在被别的操作占用（index.lock）：稍后再定版", 2)
        prefix = g(root, "rev-parse", "--show-prefix").strip()
        dirty = {ln[3:] for ln in g(root, "status", "--porcelain", "--untracked-files=all").splitlines() if ln.strip()}
        extra = sorted(dirty - {prefix + f for f in files})
        if extra:
            raise ReleaseError(f"工作区有不在 --files 里的改动：{'、'.join(extra[:5])}。先处理再定版", 2)
        remote, url = remote_info(root)
        warnings = check_tags_free(root, [tag], url)
        p = safe_target(root)
        written = p.read_text(encoding="utf-8")
        head, end, lines = changelog_section(written, tag)
        cut = end  # 文件末尾的链接定义（[1.0.0]: https://…）不属于这一段，留在段落后面
        while cut > head + 1 and (not lines[cut - 1].strip() or LINK_DEF_RE.match(lines[cut - 1])):
            cut -= 1
        trailer = [ln for ln in lines[cut:end] if ln.strip()]
        body = "".join(lines[head + 1:cut]).strip("\n")
        nl = "\r\n" if lines[head].endswith("\r\n") else "\n"
        if any(it["id"] in body for it in promote):
            raise ReleaseError("「上正式」已经写在 CHANGELOG 里了：只在 promote 里交，脚本会接进升级注意")
        new_body = check_notes(with_upgrades(body, [f"- [{it['scope']}] {it['text']}（{it['id']}）" for it in promote]),
                               tag)
        tail = ([nl] + trailer if trailer else []) + lines[end:]
        new_cl = ("".join(lines[:head + 1]) + nl + nl.join(new_body.split("\n")) + nl
                  + (nl if lines[end:] else "") + "".join(tail)).encode("utf-8")
        check_history(git_bytes(root, "show", f"HEAD:{prefix}{CHANGELOG}"), new_cl, [tag])
        entries = {}
        for f in files:
            cur = safe_target(root, f)
            data = cur.read_bytes() if cur.exists() else None
            if data is None:
                raise ReleaseError(f"{f} 不存在")
            entries[f] = file_entry(data, new_cl if f == CHANGELOG else data)
        old_st, new_st, queued, made = staging_content(root, [(it["id"], tag) for it in promote],
                                                       dt.datetime.now().astimezone(), confirmed)
        if new_st is not None:
            entries[STAGING] = file_entry(old_st, new_st)
        state = {"scheme": "semver", "token": "", "branch": name, "release_commit": ref,
                 "days": [[dt.date.today().isoformat(), tag, ""]], "notes": {tag: new_body},
                 "message": f"chore(release): 发布 {tag}", "remote": remote, "remote_url": url, "files": entries,
                 "promoted": [it["id"] for it in promote], "queued": queued, "closes": made, "tags": {},
                 "changelog_commit": "", "warnings": warnings}
        return _run(root, state)
