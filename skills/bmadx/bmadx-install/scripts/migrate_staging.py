#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# ///
"""migrate_staging — bmadx 0.3.x 升到 0.4.0 时，把线上记录 OPS.md 拆开：
测试环境的行改成 S- 编号进 STAGING-LOG.md，正式环境的行导出到 <git 公共目录>/bmadx/prod-export.md，
交给运营者在正式部署目录里导入（导出格式见 bmadx 与 bmadops 的接口约定 v2 第 4 节）。

  check                         只读：前置检查和预览（每条记录去哪、没标环境的、同号不同内容的）
  snapshot                      保存恢复点到 <git 公共目录>/bmadx/migrate-<批次>/（开始时的 HEAD、状态、队列、
                                被 git 忽略的 _bmad/custom 文件、旧版 bmadx 的版本）
  apply --snapshot <目录> [--assign 编号=prod|staging ...] [--project-name <名字>]
                                持锁做迁移：git mv OPS.md STAGING-LOG.md 并改写、写导出文件、转换队列。不提交
  restore --snapshot <目录>      迁移失败时（运维侧写入之前）按恢复点还原；已经提交了的要先 git revert
  finish --batch <批次> --hash <导出文件哈希>
                                运维侧回执核对一致后，删掉导出文件；之后由运营者提交安装改动

本脚本随 bmadx-install 一起装（版本对应），单独运行，不导入看板的脚本；旧格式 OPS.md 的解析照抄 0.3.3 的 ops.py。
退出码：0 成功；1 参数或检查不通过（没改任何东西）；2 中途失败（按输出的说明处理）。
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

OPS_FILE = "OPS.md"
LOG_FILE = "STAGING-LOG.md"
EXPORT = "prod-export.md"
TIMEOUT = 60
# 安装和迁移会碰到的已跟踪路径：开始前不能有未提交的改动
TOUCHED = ("OPS.md", "STAGING-LOG.md", "AGENTS.md", "CLAUDE.md", "skills-lock.json", ".claude/skills", ".agents/skills",
           "_bmad")
PROD_ENVS = {"prod", "production", "正式", "线上", "生产"}
STAGING_ENVS = {"staging", "stage", "test", "testing", "测试", "预发", "预发布"}

# ---------- 旧格式（0.3.x 的 ops.py） ----------
OLD_FIELDS = ("time", "id", "type", "env", "object", "content", "reason", "approved", "rollback", "result", "due", "ref",
              "source")
OLD_ID_RE = re.compile(r"^O-\d{6}-[0-9a-f]{3}$")
OLD_TYPES = ("上线", "回退", "设置", "服务器", "观察", "待办", "暂缓", "完成", "放弃")
CLOSE_TYPES = ("完成", "放弃")

# ---------- 新格式（envlog.py，接口约定 v2） ----------
FIELDS = ("id", "time", "type", "object", "content", "reason", "due", "source", "result", "ref")
COLUMNS = ("编号", "时间", "类型", "对象", "内容", "原因", "期限", "来源", "结果", "关联")
HEADER = ("# 测试环境记录\n\n"
          "由 bmadx 的 `envlog.py` 追加，一行一条，不改旧行：测试服务器上的部署、回退、设置改动、服务器操作，"
          "看到的情况和效果，正式环境也要照做的改动（上正式），以及测试环境的待办和暂缓。"
          "测试机的固定信息见 `docs/deploy.md`。不写密钥、密码、令牌的真实值；正式环境的记录不在这里。\n\n"
          "| " + " | ".join(COLUMNS) + " |\n|" + "---|" * len(COLUMNS) + "\n")
EXPORT_COLUMNS = ("原编号", "时间", "类型", "服务", "内容", "原因", "批准", "回退", "期限", "来源", "结果", "关联")
EXPORT_FIELDS = ("id", "time", "type", "object", "content", "reason", "approved", "rollback", "due", "source", "result",
                 "ref")
STAGING_TYPE = {"上线": "部署"}  # 测试环境里旧的「上线」就是部署
# 和 envlog.py 的 SECRET_RES 一样（本脚本单独运行，不导入它）：旧记录里像密钥的值不搬进新文件
SECRET_RES = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr|github_pat)_[A-Za-z0-9_]{20,}"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{20,}"),
    re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"\b\d{6,12}:[A-Za-z0-9_-]{30,}\b"),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{20,}"),
    re.compile(r"://[^/\s:@]+:[^/\s@]{4,}@"),
    re.compile(r"\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{16,}|\bglpat-[A-Za-z0-9_-]{20,}"),
    # 赋值写法：变量名里任意位置有 password、secret、token、key 这类词（SECRET_KEY、AWS_SECRET_ACCESS_KEY、DB_PW），
    # 值至少 8 位，且带数字、大小写混合或至少 12 位；值是全大写的环境变量名（DB_PASS）、<redacted> 这类占位、
    # 「已改」「rotated」这类状态词时不算
    re.compile(r"(?i)[A-Za-z0-9_.-]*(?:password|passwd|passphrase|pwd|secret|token|credential|api[_-]?key|access[_-]?key"
               r"|private[_-]?key|(?<![a-z])pw(?![a-z])|(?<![a-z])pass(?![a-z]))[A-Za-z0-9_.-]*[\x60\"']?\s*[:=：]\s*[\"']?"
               r"(?!<)(?-i:(?![A-Z][A-Z0-9_]*\b))"
               r"(?=[\x21-\x7e]*?(?:\d|[a-z][\x21-\x7e]*?[A-Z]|[A-Z][\x21-\x7e]*?[a-z])|[\x21-\x7e]{12})"
               r"[^\s<>\"'，。；]{8,}"),
    re.compile(r"(?:密码|口令|密钥|令牌)\s*(?:是|为)?\s*[:=：]?\s*(?!<)(?![A-Z][A-Z0-9_]*\b)"
               r"(?=[A-Za-z0-9!@#$%^&*_+=./-]*\d)[A-Za-z0-9!@#$%^&*_+=./-]{6,}"),
]


class MigrateError(Exception):
    def __init__(self, msg: str, code: int = 1):
        super().__init__(msg)
        self.code = code


def git(root: Path, *args: str, check: bool = False) -> subprocess.CompletedProcess:
    try:
        r = subprocess.run(["git", "-C", str(root), "-c", "core.quotePath=false", *args], capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=TIMEOUT, check=False)
    except subprocess.TimeoutExpired:
        raise MigrateError(f"git {' '.join(args[:2])} 超时", 2) from None
    if check and r.returncode != 0:
        raise MigrateError(f"git {' '.join(args[:2])} 失败：{(r.stderr or r.stdout).strip()}", 2)
    return r


def project_root(start: Path) -> Path:
    r = git(start, "rev-parse", "--show-toplevel")
    if r.returncode != 0:
        raise MigrateError("不在 git 仓库里")
    top = Path(r.stdout.strip()).resolve()
    start = start.resolve()
    for p in [start, *start.parents]:
        if (p / "_bmad").is_dir():
            return p
        if p == top:
            break
    return top


def common_dir(root: Path) -> Path:
    c = Path(git(root, "rev-parse", "--git-common-dir", check=True).stdout.strip())
    return (c if c.is_absolute() else root / c).resolve()


def project_key(root: Path) -> str:
    prefix = git(root, "rev-parse", "--show-prefix").stdout.strip().strip("/")
    return re.sub(r"[^0-9A-Za-z._-]", "_", prefix) if prefix else "_root"


def bmadx_dir(root: Path) -> Path:
    return common_dir(root) / "bmadx"


def queue_dir(root: Path) -> Path:
    return bmadx_dir(root) / "ops-pending" / project_key(root)


def flat_queue(root: Path) -> list[Path]:
    """0.3.0 平铺在 ops-pending/ 下的旧队列：不知道属于哪个项目。"""
    return sorted((bmadx_dir(root) / "ops-pending").glob("*.json"))


def queue_manifest(root: Path) -> dict[str, str]:
    """本项目队列和平铺旧队列的文件清单 {相对 ops-pending 的路径: 内容哈希}。"""
    base = bmadx_dir(root) / "ops-pending"
    out = {}
    for f in sorted(queue_dir(root).glob("*.json")) + flat_queue(root):
        with contextlib.suppress(OSError):
            out[f.relative_to(base).as_posix()] = hashlib.sha256(f.read_bytes()).hexdigest()
    return out


def tmp_dir(root: Path) -> Path:
    return Path(git(root, "rev-parse", "--absolute-git-dir", check=True).stdout.strip()) / "bmadx-tmp"


HIDDEN = "<疑似密钥，已隐藏>"


def find_secret(rec: dict) -> str:
    for k in OLD_FIELDS:
        if any(rx.search(str(rec.get(k) or "")) for rx in SECRET_RES):
            return k
    return ""


def default_project_name(root: Path) -> str:
    """主检出目录里这个项目的目录名：在 git 链接工作树里运行时，工作树目录名不是项目名。"""
    prefix = git(root, "rev-parse", "--show-prefix").stdout.strip().strip("/")
    common = common_dir(root)
    main = common.parent if common.name == ".git" else root
    return (main / prefix).name if prefix else main.name


@contextlib.contextmanager
def locked(directory: Path):
    """和 ops.py、envlog.py、定版共用的仓库锁。持锁期间不能调用旧版 ops.py flush（它会等同一把锁）。"""
    directory.mkdir(parents=True, exist_ok=True)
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


def normalize(v: object) -> str:
    return " ".join(str(v or "").split())


def escape(v: object) -> str:
    return normalize(v).replace("\\", "\\\\").replace("|", "\\|")


def old_split_row(line: str) -> list[str]:
    """按 0.3.x 的规则切开 OPS.md 的一行：只认 \\| 转义，反斜杠本身不转义（接口约定 4.1 节：按旧规则读）。"""
    cells, cur, i = [], "", 0
    s = line.strip().removeprefix("|")
    if s.endswith("|") and not s.endswith("\\|"):
        s = s[:-1]
    while i < len(s):
        if s[i] == "\\" and i + 1 < len(s) and s[i + 1] == "|":
            cur += "|"
            i += 2
            continue
        if s[i] == "|":
            cells.append(cur)
            cur = ""
        else:
            cur += s[i]
        i += 1
    cells.append(cur)
    return [normalize(c) for c in cells]


def parse_old(text: str) -> tuple[list[dict], list[str]]:
    recs, bad = [], []
    for n, line in enumerate(text.splitlines(), 1):
        if not line.lstrip().startswith("|"):
            continue
        cells = old_split_row(line)
        if not cells or cells[0] == "时间" or set("".join(cells)) <= set("-: "):
            continue
        if len(cells) not in (13, 12) or not OLD_ID_RE.match(cells[1]) or cells[2] not in OLD_TYPES:
            shown = "（这一行像有密钥的真实值，不显示）" if any(rx.search(line) for rx in SECRET_RES) else line.strip()[:80]
            bad.append(f"{OPS_FILE}:{n}：{shown}")
            continue
        rec = dict(zip(OLD_FIELDS, [*cells, ""][:13], strict=True))
        if len(cells) == 12 and rec["type"] not in CLOSE_TYPES and rec["ref"] and not OLD_ID_RE.match(rec["ref"]):
            rec["source"], rec["ref"] = rec["ref"], ""  # 0.3.0 把来源工单写在「关联」列里
        rec["where"] = f"{OPS_FILE}:{n}"
        recs.append(rec)
    return recs, bad


def read_queue_files(files: list[Path], legacy: bool) -> tuple[list[dict], list[str]]:
    recs, bad = [], []
    for f in files:
        try:
            raw = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            bad.append(f"queue:{f.name}：读不出来")
            continue
        if not OLD_ID_RE.match(str(raw.get("id", ""))) or raw.get("type") not in OLD_TYPES:
            continue  # 已经是新格式（S-）的不归迁移管
        rec = {k: normalize(raw.get(k, "")) for k in OLD_FIELDS}
        rec["where"] = f"queue:{f.name}"  # 接口约定第 4 节：queue:<文件名>
        rec["file"] = str(f)
        rec["legacy_flat"] = legacy
        rec["seq"] = raw.get("seq", 0)
        recs.append(rec)
    return recs, bad


def same_old(a: dict, b: dict) -> bool:
    return all(normalize(a.get(k, "")) == normalize(b.get(k, "")) for k in OLD_FIELDS)


def release_branch(root: Path) -> str:
    for b in ("main", "master"):
        if git(root, "rev-parse", "-q", "--verify", f"refs/heads/{b}").returncode == 0:
            return b
    return ""


def gather(root: Path) -> dict:
    """读工作区和发布分支上的 OPS.md、新旧两处队列，合并去重。"""
    prefix = git(root, "rev-parse", "--show-prefix").stdout.strip()
    rb = release_branch(root)
    p = root / OPS_FILE
    work, bad = parse_old(p.read_text(encoding="utf-8-sig", errors="replace")) if p.is_file() else ([], [])
    branch: list[dict] = []
    if rb:
        r = git(root, "show", f"{rb}:{prefix}{OPS_FILE}")
        if r.returncode == 0:
            branch, more = parse_old(r.stdout)
            bad += [b for b in more if b not in bad]
    rows, clashes = {}, []
    for r in work + branch:  # 只在发布分支上的行也写成 OPS.md:<行号>（接口约定第 4 节）
        cur = rows.get(r["id"])
        if cur is None:
            rows[r["id"]] = r
        elif not same_old(cur, r):
            clashes.append(f"{r['id']}：{cur['where']} 和 {r['where']} 内容不同")
    q1, b1 = read_queue_files(sorted(queue_dir(root).glob("*.json")), False)
    q2, b2 = read_queue_files(flat_queue(root), True)
    bad += b1 + b2
    queued, seen = [], {}
    for r in q1 + q2:
        cur = rows.get(r["id"])
        other = seen.get(r["id"])
        if cur is not None and same_old(cur, r):
            r["dup"] = True  # 已经提交过，只是队列没清
        elif cur is not None:
            clashes.append(f"{r['id']}：{cur['where']} 和 {r['where']} 内容不同")
        elif other is not None and same_old(other, r):
            r["dup"] = True  # 新旧两处队列里同一条
        elif other is not None:
            clashes.append(f"{r['id']}：新旧两处队列里内容不同")
        seen.setdefault(r["id"], r)
        queued.append(r)
    return {"rows": list(rows.values()), "queued": queued, "bad": bad, "clashes": clashes,
            "ops_tracked": git(root, "ls-files", "--error-unmatch", "--", OPS_FILE).returncode == 0}


def classify(g: dict, assign: dict[str, str]) -> dict:
    """每条记录的去向：prod（导出）、staging（转 S-）、other（平铺旧队列里属于别的项目的，原样留着）
    或 unknown（问运营者）。完成、放弃跟着它关闭的那条走。"""
    allrecs = {r["id"]: r for r in g["rows"]} | {r["id"]: r for r in g["queued"] if not r.get("dup")}
    dest: dict[str, str] = {}
    for rid, r in allrecs.items():
        env = r["env"].lower()
        if rid in assign and (assign[rid] != "other" or r.get("legacy_flat")):  # other 只用于平铺的旧队列
            dest[rid] = assign[rid]
        elif r.get("legacy_flat"):
            continue  # 平铺的旧队列不知道属于哪个项目：由运营者用 --assign 认领
        elif env in PROD_ENVS:
            dest[rid] = "prod"
        elif env in STAGING_ENVS or env.startswith(("test-", "staging-")):
            dest[rid] = "staging"
    for rid, r in allrecs.items():
        if r["type"] not in CLOSE_TYPES or r["ref"] not in dest or rid in assign or r.get("legacy_flat"):
            continue
        if dest[r["ref"]] == "other":
            continue
        if rid not in dest:
            dest[rid] = dest[r["ref"]]
        elif dest[rid] != dest[r["ref"]]:
            del dest[rid]  # 自己标的环境和它关闭的那条不一样：问运营者
    out = {"prod": [], "staging": [], "other": [], "unknown": []}
    for rid, r in sorted(allrecs.items(), key=lambda kv: (kv[1]["time"], kv[1].get("seq", 0), kv[0])):
        out[dest.get(rid, "unknown")].append(r)
    return out


def dirty_paths(root: Path) -> list[str]:
    r = git(root, "status", "--porcelain", "--untracked-files=no", "--", *TOUCHED, check=True)
    return [ln[3:] for ln in r.stdout.splitlines() if ln.strip()]


def precheck(root: Path) -> list[str]:
    problems = []
    branch = git(root, "symbolic-ref", "-q", "--short", "HEAD").stdout.strip()
    rb = release_branch(root)
    if not rb or branch != rb:
        problems.append(f"当前在 {branch or '游离 HEAD'}，不是发布分支 {rb or '（找不到 main 或 master）'}：先切过去")
    dirty = dirty_paths(root)
    if dirty:
        problems.append("这些已跟踪的路径有未提交的改动，先由运营者提交或另存：" + "、".join(dirty[:10]))
    if (bmadx_dir(root) / "release-state.json").exists():
        problems.append("有一次没做完的定版（release-state.json）：先用定版技能接着做完")
    if (root / LOG_FILE).exists() or git(root, "ls-files", "--error-unmatch", "--", LOG_FILE).returncode == 0:
        problems.append(f"{LOG_FILE} 已经存在：这个项目可能已经迁移过")
    if (bmadx_dir(root) / EXPORT).exists():
        problems.append(f"上一次的导出文件 {bmadx_dir(root) / EXPORT} 还在：确认运维侧已经处理完或作废后再删掉它")
    return problems


def preview(root: Path, assign: dict[str, str] | None = None) -> dict:
    g = gather(root)
    c = classify(g, assign or {})
    def brief(r: dict) -> dict:  # 预览里像密钥的字段不显示原文
        out = {k: (HIDDEN if k in OLD_FIELDS and find_secret({k: r.get(k)}) else r.get(k))
               for k in ("id", "time", "type", "env", "object", "content", "where")}
        return out | ({"legacy_flat": True} if r.get("legacy_flat") else {})

    secrets = [f"{r['id']}（{r['where']}）的「{k}」" for r in c["prod"] + c["staging"] + c["unknown"]
               if (k := find_secret(r))]
    return {"ops_file": (root / OPS_FILE).is_file(), "queued": len([r for r in g["queued"] if not r.get("dup")]),
            "secrets": secrets,
            "queued_already_committed": [r["id"] for r in g["queued"] if r.get("dup")],
            "prod": [brief(r) for r in c["prod"]], "staging": [brief(r) for r in c["staging"]],
            "unknown": [brief(r) for r in c["unknown"]], "other_project": [brief(r) for r in c["other"]],
            "unreadable": g["bad"], "clashes": g["clashes"],
            "_g": g, "_c": c}


def public(p: dict) -> dict:
    return {k: v for k, v in p.items() if not k.startswith("_")}


def parse_assign(items: list[str] | None) -> dict[str, str]:
    out = {}
    for it in items or []:
        rid, _, where = it.partition("=")
        if not OLD_ID_RE.match(rid.strip()) or where.strip() not in ("prod", "staging", "other"):
            raise MigrateError(f"--assign {it!r} 的格式要写成 O-YYMMDD-xxx=prod、=staging 或 =other"
                               "（other 只用于平铺旧队列里属于别的项目的记录）")
        out[rid.strip()] = where.strip()
    return out


def root_of(args) -> Path:
    return Path(args.project_root).resolve() if args.project_root else project_root(Path.cwd())


# ---------- 命令 ----------

def cmd_check(args) -> dict:
    root = root_of(args)
    p = preview(root, parse_assign(args.assign))
    problems = precheck(root)
    waiting = (bmadx_dir(root) / EXPORT).is_file()
    return {"ok": not problems and not p["unknown"] and not p["clashes"] and not p["unreadable"] and not p["secrets"],
            "problems": problems, "waiting_receipt": waiting, "project_name": default_project_name(root), **public(p),
            "next": ("在等运维侧回执：拿到回执后运行 finish；失败要回退时运行 restore" if waiting else
                     "problems、unknown、clashes、unreadable、secrets 都为空才能迁移；unknown 由运营者定去向，"
                     "用 --assign 编号=prod|staging（平铺的旧队列 legacy_flat 不知道属于哪个项目，要运营者认领；"
                     "属于别的项目的写 =other，原样留给那个项目迁移）；"
                     "secrets 里的值先由运营者在 OPS.md 或队列里改成「已轮换」这类说法")}


def installed_version(root: Path) -> str:
    for d in (".claude/skills", ".agents/skills"):
        p = root / d / "bmod-bmadx" / "bmod.toml"
        if p.is_file():
            m = re.search(r'^version\s*=\s*"([^"]+)"', p.read_text(encoding="utf-8"), re.MULTILINE)
            if m:
                return m.group(1)
    return ""


def cmd_snapshot(args) -> dict:
    root = root_of(args)
    with locked(bmadx_dir(root)):  # 持锁：快照和队列清单要和 apply 看到的一致
        problems = precheck(root)
        if problems:
            raise MigrateError("前置检查没通过：" + "；".join(problems))
        batch = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ")
        snap = bmadx_dir(root) / f"migrate-{batch}"
        try:
            snap.mkdir(parents=True)
        except FileExistsError:
            raise MigrateError(f"恢复点 {snap} 已经存在：过一秒再试") from None
        head = git(root, "rev-parse", "HEAD", check=True).stdout.strip()
        status = git(root, "status", "--porcelain", "--untracked-files=all", check=True).stdout
        base = bmadx_dir(root) / "ops-pending"
        manifest = queue_manifest(root)
        for rel in manifest:
            dst = snap / "ops-pending" / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(base / rel, dst)
        ignored = git(root, "ls-files", "--others", "--ignored", "--exclude-standard", "--",
                      "_bmad/custom").stdout.split("\n")
        kept = []
        for rel in filter(None, ignored):
            src = root / rel
            if src.is_file():
                dst = snap / "ignored" / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
                kept.append(rel)
        ops_tracked = git(root, "ls-files", "--error-unmatch", "--", OPS_FILE).returncode == 0
        if (root / OPS_FILE).is_file() and not ops_tracked:  # 没被 git 跟踪的 OPS.md：checkout 恢复不了，存一份
            shutil.copy2(root / OPS_FILE, snap / OPS_FILE)
        meta = {"batch": batch, "head": head,
                "branch": git(root, "symbolic-ref", "-q", "--short", "HEAD").stdout.strip(),
                "status": status, "ignored": kept, "bmadx_version": installed_version(root),
                "ops_tracked": ops_tracked, "ops_untracked_saved": (snap / OPS_FILE).is_file(),
                "queue": manifest, "project_key": project_key(root)}
        (snap / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"ok": True, "snapshot": str(snap), "batch": batch, "head": head[:7], "bmadx_version": meta["bmadx_version"],
            "ignored_saved": len(kept), "queue_saved": len(manifest)}


def load_snapshot(root: Path, path: str) -> tuple[Path, dict]:
    snap = Path(path).resolve()
    try:
        meta = json.loads((snap / "meta.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        raise MigrateError(f"恢复点 {snap} 读不出来") from None
    if snap.parent != bmadx_dir(root).resolve() or meta.get("project_key") != project_key(root):
        raise MigrateError(f"恢复点 {snap} 不是这个项目的")
    return snap, meta


def to_staging(r: dict, idmap: dict[str, str]) -> dict:
    rec = {f: "" for f in FIELDS}
    rec.update({"id": idmap[r["id"]], "time": r["time"], "type": STAGING_TYPE.get(r["type"], r["type"]),
                "object": r["object"] or (r["env"] if r["type"] not in CLOSE_TYPES + ("待办", "暂缓") else ""),
                "content": r["content"], "reason": r["reason"], "due": r["due"], "source": r["source"],
                "result": r["result"]})
    extra = "；".join(f"{k}：{r[f]}" for k, f in (("批准", "approved"), ("回退", "rollback")) if r.get(f))
    if extra:
        rec["content"] = normalize(f"{rec['content']}（{extra}）")
    if r["type"] in CLOSE_TYPES or r["ref"]:
        # 指向已导出的正式记录的，标上「正式:」，免得被当成本文件里的编号；原编号写进内容末尾
        rec["ref"] = idmap.get(r["ref"], f"正式:{r['ref']}" if OLD_ID_RE.match(r["ref"]) else r["ref"])
        rec["content"] = normalize(f"{rec['content']}（原编号 {r['id']}）")
    else:
        rec["ref"] = r["id"]  # 原编号写进「关联」
    return rec


def to_row(rec: dict, fields: tuple[str, ...]) -> str:
    return "| " + " | ".join(escape(rec.get(f, "")) for f in fields) + " |"


def row_hash(r: dict) -> str:
    return hashlib.sha256("\t".join(normalize(r.get(f, "")) for f in EXPORT_FIELDS).encode("utf-8")).hexdigest()[:12]


def export_text(name: str, batch: str, head: str, rows: list[dict]) -> str:
    now = dt.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M")
    out = [(f"# 正式记录导出\n\n- 项目: {name}\n- 批次: {batch}\n- 导出时间: {now}\n- 源提交: {head[:7]}\n"
            f"- 条数: {len(rows)}\n\n"),
           "| " + " | ".join((*EXPORT_COLUMNS, "来源位置", "哈希")) + " |\n",
           "|" + "---|" * (len(EXPORT_COLUMNS) + 2) + "\n"]
    for r in rows:
        out.append(to_row(r, EXPORT_FIELDS)[:-1] + f"| {escape(r['where'])} | {row_hash(r)} |\n")
    return "".join(out)


def atomic_write(p: Path, data: bytes, tmp: Path | None = None) -> None:
    """原子替换：临时文件放在 git 目录里（进程被强杀也不会在工作区留下未跟踪的文件）；跨文件系统时退回目标目录。"""
    d = tmp if tmp is not None and tmp.exists() and os.stat(tmp).st_dev == os.stat(p.parent).st_dev else p.parent
    fd, tmp = tempfile.mkstemp(dir=d, prefix=f".{p.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp, p)
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp)


def cmd_apply(args) -> dict:
    root = root_of(args)
    snap, meta = load_snapshot(root, args.snapshot)
    assign = parse_assign(args.assign)
    with locked(bmadx_dir(root)):
        problems = precheck(root)
        if git(root, "rev-parse", "HEAD").stdout.strip() != meta["head"]:
            problems.append("HEAD 和保存恢复点时不一样了：重新 check、snapshot")
        if queue_manifest(root) != meta.get("queue", {}):
            problems.append("队列和保存恢复点时不一样了（中间又记了记录）：重新 check、snapshot")
        p = preview(root, assign)
        if p["secrets"]:
            problems.append("这些记录里像有密钥的真实值，先改成「已轮换」这类说法：" + "、".join(p["secrets"]))
        if p["unknown"]:
            problems.append("还有没定去向的记录：" + "、".join(r["id"] for r in p["unknown"]))
        if p["clashes"] or p["unreadable"]:
            problems.append("有同号不同内容或读不出来的记录：先人工处理")
        if problems:
            raise MigrateError("不能迁移：" + "；".join(problems))
        c = p["_c"]
        idmap = {r["id"]: "S-" + r["id"][2:] for r in c["staging"]}
        committed_ids = {r["id"] for r in p["_g"]["rows"]}
        file_rows = [to_staging(r, idmap) for r in c["staging"] if r["id"] in committed_ids]
        queue_rows = [(r, to_staging(r, idmap)) for r in c["staging"] if r["id"] not in committed_ids]
        q = queue_dir(root)
        taken = [rec["id"] for _, rec in queue_rows if (q / f"{rec['id']}.json").exists()]
        if taken:
            raise MigrateError("新队列里已经有同号的记录：" + "、".join(taken) + "，请人工核对")
        if args.project_name is None and git(root, "rev-parse", "--absolute-git-dir").stdout.strip() != str(
                common_dir(root)) and c["prod"]:
            raise MigrateError(f"在 git 链接工作树里运行：用 --project-name 写明运营者登记的项目名"
                               f"（主检出里的目录名是 {default_project_name(root)}）")
        tmp = tmp_dir(root)
        tmp.mkdir(parents=True, exist_ok=True)
        try:
            if meta["ops_tracked"]:
                git(root, "mv", "--", OPS_FILE, LOG_FILE, check=True)
            elif (root / OPS_FILE).exists():
                (root / OPS_FILE).rename(root / LOG_FILE)
            text = HEADER + "".join(to_row(r, FIELDS) + "\n" for r in file_rows)
            atomic_write(root / LOG_FILE, text.encode("utf-8"), tmp)
            export = bmadx_dir(root) / EXPORT
            info = {}
            if c["prod"]:
                data = export_text(args.project_name or default_project_name(root), meta["batch"], meta["head"],
                                   c["prod"])
                atomic_write(export, data.encode("utf-8"), tmp)
                info = {"export": str(export), "export_hash": hashlib.sha256(data.encode("utf-8")).hexdigest()[:12],
                        "export_count": len(c["prod"])}
            q.mkdir(parents=True, exist_ok=True)
            for old, rec in queue_rows:
                atomic_write(q / f"{rec['id']}.json",
                             json.dumps(rec | {"seq": old.get("seq", 0)}, ensure_ascii=False).encode("utf-8"), tmp)
            others = {r["id"] for r in c["other"]}
            for r in p["_g"]["queued"]:  # 旧格式的队列文件：已转成新格式、已导出或已提交过的删掉，别的项目的留着
                if r["id"] not in others:
                    Path(r["file"]).unlink(missing_ok=True)
            base = bmadx_dir(root) / "ops-pending"
            made = {(q / f"{rec['id']}.json").relative_to(base).as_posix():
                    hashlib.sha256((q / f"{rec['id']}.json").read_bytes()).hexdigest() for _, rec in queue_rows}
            (snap / "applied.json").write_text(json.dumps({"batch": meta["batch"], "queue_made": made,
                                                          "export_hash": info.get("export_hash")}), encoding="utf-8")
        except (OSError, MigrateError) as e:
            raise MigrateError(f"迁移中途失败（{e}）：用 restore --snapshot {snap} 恢复", 2) from e
    return {"ok": True, "batch": meta["batch"], "staging_rows": len(file_rows), "staging_queued": len(queue_rows),
            "prod_rows": len(c["prod"]), **info, "snapshot": str(snap),
            "next": ("把导出文件的路径和哈希交给运营者，在正式部署目录运行 bmadops-setup 导入；拿到回执后运行 finish。"
                     "等回执期间迁移改动没提交：不要跑 bmad-build、envlog flush、定版，也不要 git stash 或 checkout"
                     if c["prod"] else "没有正式环境的记录，不用导出；安装改动可以直接由运营者提交")}


def cmd_restore(args) -> dict:
    root = root_of(args)
    snap, meta = load_snapshot(root, args.snapshot)
    with locked(bmadx_dir(root)):
        if git(root, "rev-parse", "HEAD").stdout.strip() != meta["head"] and git(
                root, "diff", "--quiet", meta["head"], "HEAD", "--", *TOUCHED, LOG_FILE).returncode != 0:
            raise MigrateError("HEAD 里迁移涉及的文件和迁移开始时不一样：安装改动提交了的话，先用 git revert 撤掉那次提交，"
                               "不要 reset --hard；再运行 restore", 1)
        try:
            applied = json.loads((snap / "applied.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            applied = {}
        tracked = [t for t in TOUCHED if git(root, "ls-tree", "--name-only", "HEAD", "--", t).stdout.strip()]
        for t in [*tracked, LOG_FILE]:  # 只用 checkout 撤不掉 git mv，要先把暂存区还原
            git(root, "reset", "-q", "HEAD", "--", t, check=False)
        if tracked:
            git(root, "checkout", "HEAD", "--", *tracked, check=True)
        if git(root, "ls-files", "--error-unmatch", "--", LOG_FILE).returncode != 0:
            (root / LOG_FILE).unlink(missing_ok=True)
        # 只还原本项目的队列和平铺的旧队列，别的项目的队列不动；恢复点之后新进来的文件移到恢复点里，不删
        base = bmadx_dir(root) / "ops-pending"
        saved = meta.get("queue", {})
        later = []
        made = applied.get("queue_made", {})
        for rel, digest in queue_manifest(root).items():
            if rel in saved:
                continue
            if made.get(rel) == digest:  # 迁移自己转出来、没被改过的：直接删
                (base / rel).unlink(missing_ok=True)
            else:
                dst = snap / "after-snapshot" / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(base / rel), dst)
                later.append(rel)
        for rel in saved:
            dst = base / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(snap / "ops-pending" / rel, dst)
        if meta.get("ops_untracked_saved"):
            shutil.copy2(snap / OPS_FILE, root / OPS_FILE)
        saved_ignored = set(meta.get("ignored", []))
        added = []
        for rel in filter(None, git(root, "ls-files", "--others", "--ignored", "--exclude-standard", "--",
                                    "_bmad/custom").stdout.split("\n")):
            if rel not in saved_ignored and (root / rel).is_file():  # 迁移之后才有的忽略文件：移进恢复点
                dst = snap / "ignored-added" / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(root / rel), dst)
                added.append(rel)
        for rel in saved_ignored:
            dst = root / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(snap / "ignored" / rel, dst)
        export, export_kept = bmadx_dir(root) / EXPORT, ""
        if export.is_file():  # 只删这次迁移写的导出：同一个仓库里别的项目的导出不动
            if applied.get("export_hash") and hashlib.sha256(export.read_bytes()).hexdigest()[:12] == \
                    applied["export_hash"]:
                export.unlink()
            else:
                export_kept = str(export)
        now = git(root, "status", "--porcelain", "--untracked-files=all").stdout
    return {"ok": True, "status_same": now == meta["status"], "bmadx_version": meta.get("bmadx_version", ""),
            "after_snapshot": [str(snap / "after-snapshot" / r) for r in later],
            "ignored_moved": [str(snap / "ignored-added" / r) for r in added], "export_kept": export_kept,
            "next": "按 bmadx_version 卸回旧版技能；status_same 为 false 时，对比恢复点里 meta.json 的 status 人工核对；"
                    "after_snapshot 里是恢复点之后才进队列的记录，已移出队列，请人工决定怎么补记；"
                    "ignored_moved 是迁移之后才有的定制文件，已移进恢复点；export_kept 不为空表示导出文件不是这次迁移写的，没删"}


def cmd_finish(args) -> dict:
    root = root_of(args)
    with locked(bmadx_dir(root)):
        return finish(root, args)


def finish(root: Path, args) -> dict:
    export = bmadx_dir(root) / EXPORT
    if not export.is_file():
        raise MigrateError(f"找不到导出文件 {export}")
    data = export.read_bytes()
    m = re.search(r"^- 批次: (\S+)$", data.decode("utf-8", errors="replace"), re.MULTILINE)
    actual = hashlib.sha256(data).hexdigest()[:12]
    if not m or m.group(1) != args.batch or actual != args.hash.strip().lower():
        raise MigrateError(f"回执和本地导出文件对不上（本地批次 {m.group(1) if m else '读不到'}，哈希 {actual}）："
                           "导出文件留着，请和运营者核对")
    export.unlink()
    return {"ok": True, "deleted": str(export),
            "next": "由运营者提交安装改动（STAGING-LOG.md、AGENTS.md、技能等）；恢复点目录不再需要时可以删掉"}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project-root")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("--assign", action="append")
    sub.add_parser("snapshot")
    a = sub.add_parser("apply")
    a.add_argument("--snapshot", required=True)
    a.add_argument("--assign", action="append",
                   help="没标环境的记录的去向：O-YYMMDD-xxx=prod、=staging 或 =other（平铺旧队列里别的项目的），可多次")
    a.add_argument("--project-name", help="导出文件里的项目名，默认用项目目录名")
    r = sub.add_parser("restore")
    r.add_argument("--snapshot", required=True)
    f = sub.add_parser("finish")
    f.add_argument("--batch", required=True)
    f.add_argument("--hash", required=True)
    args = ap.parse_args()
    try:
        out = {"check": cmd_check, "snapshot": cmd_snapshot, "apply": cmd_apply, "restore": cmd_restore,
               "finish": cmd_finish}[args.cmd](args)
    except MigrateError as e:
        print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
        sys.exit(e.code)
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
