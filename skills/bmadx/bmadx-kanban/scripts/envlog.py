#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# ///
"""envlog — 项目的服务器记录 SERVER-LOG.md：项目在服务器上的部署、回退、改设置、服务器操作，看到的情况和效果，
部署这个版本时也要照做的、代码以外的改动（升级注意），以及待办和暂缓。当前部署的版本、回退锚点和部署历史只记在这里。

  add    --type <类型> ... 先把一条记录放进待提交队列（<git 公共目录>/bmadx/ops-pending/），不改工作区
  flush  [--message <提交说明>]   把队列里的记录按时间追加进 SERVER-LOG.md，只提交这一个文件，不推送
  list   [--open]                  读出 SERVER-LOG.md 和队列里的全部记录（JSON）

为什么先进队列：记录要马上留下（不在发布分支、工作区有改动、正在构建时也一样），但往发布分支提交要挑安全的时候：
在发布分支上、工作区干净、git 没被占用。flush 失败时 SERVER-LOG.md 恢复原样，记录留在队列里，不会丢；
已经提交过的同一条（同编号同内容）重跑时不会再写一遍。定版时，队列里的记录随定版提交一起写进去。

SERVER-LOG.md 放在项目根目录（_bmad/ 所在的目录），是一张 Markdown 表，一条记录一行，只追加。
编号 S-<YYMMDD>-<3 位十六进制>：同一台机器在锁内去重；两台机器各自编号撞上时，flush 发现同号不同内容会报错，
不会悄悄覆盖。
兼容旧版：0.4.x 的文件名 STAGING-LOG.md 和类型「上正式」照样读（类型读成「升级注意」）；还没改名的项目不往里写，
flush 和定版会拒绝，记录留在队列里，重跑 /bmadx-install 改名后再写。
本脚本会被单独复制到 _bmad/bmadx/scripts/ 运行，所以不导入同目录的其他模块。
退出码：0 成功；1 参数或校验错误（不改任何东西）；2 现在不能提交或中途失败（记录留在队列里）。
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import time
from pathlib import Path

LOG_FILE = "SERVER-LOG.md"
OLD_LOG_FILE = "STAGING-LOG.md"  # 0.4.x 的文件名：照样读，不往里写
OPS_FILE = "OPS.md"  # 0.3.x 的线上记录：只提示迁移
TIMEOUT = 60
TIME_FORMAT = "%Y-%m-%d %H:%M"
COLUMNS = ("编号", "时间", "类型", "对象", "内容", "原因", "期限", "来源", "结果", "关联")
FIELDS = ("id", "time", "type", "object", "content", "reason", "due", "source", "result", "ref")
# 类型 -> 必填字段（编号、时间、类型自动填）
REQUIRED = {
    "部署": ("object", "content", "reason", "result"),
    "回退": ("object", "content", "reason", "result"),
    "设置": ("object", "content", "reason", "result"),
    "服务器": ("object", "content", "reason", "result"),
    "观察": ("content", "reason"),  # 只记看到的情况，不是改动
    "结果": ("content", "ref"),  # 改动之后的效果，「关联」写是哪次改动
    "升级注意": ("object", "content", "reason"),  # 部署这个版本时也要照做的、代码以外的改动；定版时写进 CHANGELOG
    "待办": ("content", "reason", "due"),
    "暂缓": ("content", "reason", "due"),
    "完成": ("ref", "result"),
    "放弃": ("ref", "reason"),
    "更正": ("ref", "content", "reason"),
}
LEGACY_TYPES = {"上正式": "升级注意"}  # 0.4.x 的类型名：旧行和旧队列里的照样认
ALIASES = {"deploy": "部署", "rollback": "回退", "setting": "设置", "server": "服务器", "observe": "观察",
           "outcome": "结果", "upgrade": "升级注意", "promote": "升级注意", "todo": "待办", "defer": "暂缓",
           "done": "完成", "drop": "放弃", "correct": "更正"} | LEGACY_TYPES
REF_TYPES = ("结果", "更正")  # 「关联」必须指向已有记录的类型（完成、放弃另外要求指向还开着的条目）
EVENT_TYPES = ("部署", "回退", "设置", "服务器", "观察", "结果")
OPEN_TYPES = ("待办", "暂缓", "升级注意")  # 被「完成」「放弃」关闭之前一直开着
CLOSE_TYPES = ("完成", "放弃")
ID_RE = re.compile(r"^S-\d{6}-[0-9a-f]{3}$")
RESULTS_OK = ("成功", "success", "ok")
# 明显像密钥的内容：常见令牌前缀、私钥头、Bearer 令牌、带密码的连接串、password=xxx 这类赋值。
# 只能拦住明显的写法，拦不住所有真实密钥：规则仍是不写真实值。
SECRET_RES = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr|github_pat)_[A-Za-z0-9_]{20,}"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{20,}"),
    re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"\b\d{6,12}:[A-Za-z0-9_-]{30,}\b"),  # Telegram 机器人令牌
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{20,}"),
    re.compile(r"://[^/\s:@]+:[^/\s@]{4,}@"),  # postgres://user:pass@host
    # 赋值写法：值里至少有一个数字，且不是全大写的环境变量名（DB_PASS）、不是 <redacted> 这类占位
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
PREAMBLE = ("# 服务器记录\n\n"
            "由 bmadx 的 `envlog.py` 追加，一行一条，不改旧行：项目在服务器上的部署、回退、设置改动、服务器操作，"
            "看到的情况和效果，部署这个版本时也要照做的、代码以外的改动（升级注意），以及待办和暂缓。"
            "「对象」写清是哪台机器上的哪个服务。当前部署的版本、回退锚点和部署历史以这里为准；"
            "服务器的固定信息和部署做法见 `docs/deploy.md`。不写密钥、密码、令牌的真实值。\n\n")
HEADER = PREAMBLE + "| " + " | ".join(COLUMNS) + " |\n|" + "---|" * len(COLUMNS) + "\n"


class OpsError(Exception):
    def __init__(self, msg: str, code: int = 1):
        super().__init__(msg)
        self.code = code


def git(root: Path, *args: str, check: bool = False) -> subprocess.CompletedProcess:
    try:
        r = subprocess.run(["git", "-C", str(root), "-c", "core.quotePath=false", *args], capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=TIMEOUT, check=False)
    except subprocess.TimeoutExpired:
        raise OpsError(f"git {' '.join(args[:2])} 超时（{TIMEOUT} 秒）", 2) from None
    if check and r.returncode != 0:
        raise OpsError(f"git {' '.join(args[:2])} 失败：{(r.stderr or r.stdout).strip()}", 2)
    return r


def project_root(start: Path) -> Path:
    """SERVER-LOG.md 所在的项目根目录：从 start 往上、到 git 仓库根为止，第一个有 _bmad/ 的目录；都没有就用仓库根。"""
    r = git(start, "rev-parse", "--show-toplevel")
    if r.returncode != 0:
        raise OpsError(f"不在 git 仓库里：{LOG_FILE} 要受版本管理")
    top = Path(r.stdout.strip()).resolve()
    start = start.resolve()
    for p in [start, *start.parents]:
        if (p / "_bmad").is_dir():
            return p
        if p == top:
            break
    return top


def common_dir(root: Path) -> Path:
    r = git(root, "rev-parse", "--git-common-dir", check=True)
    common = Path(r.stdout.strip())
    return (common if common.is_absolute() else (root / common)).resolve()


def project_key(root: Path) -> str:
    """项目在仓库里的相对路径（仓库根是「_root」）：同一个仓库里有几个 BMad 项目时，各用各的队列。"""
    prefix = git(root, "rev-parse", "--show-prefix").stdout.strip().strip("/")
    return re.sub(r"[^0-9A-Za-z._-]", "_", prefix) if prefix else "_root"


def record_digest(rec: dict) -> str:
    """一条记录各字段内容的哈希：定版计划用它认出确认之后又被改过的队列记录。"""
    return hashlib.sha256(json.dumps({k: field_value(rec, k) for k in FIELDS}, ensure_ascii=False,
                                     sort_keys=True).encode("utf-8")).hexdigest()[:16]


def queue_dir(root: Path) -> Path:
    """队列放在 git 的公共目录里：不在工作区，同一个项目的各个工作树共用，不同项目分开。"""
    return common_dir(root) / "bmadx" / "ops-pending" / project_key(root)


def legacy_queue(root: Path) -> list[Path]:
    """0.3.0 的队列不分项目，直接放在 ops-pending/ 下：只报出来，不自动归到任何项目。"""
    old = common_dir(root) / "bmadx" / "ops-pending"
    return sorted(old.glob("*.json")) if old.is_dir() else []


@contextlib.contextmanager
def locked(directory: Path):
    """同一个仓库同一时间只允许一个写入者（envlog.py 和定版共用这把锁；不支持 fcntl 的平台不加锁）。"""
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


# ---------- 字段的规范化和转义 ----------

def normalize(v: object) -> str:
    """把所有空白折叠成一个半角空格，去掉首尾空白。"""
    return " ".join(str(v or "").split())


def field_value(rec: dict, f: str) -> str:
    """比较用的字段值：规范化空白，旧类型名换成新的（队列文件里 0.4.x 的「上正式」和读出来的「升级注意」算同一条）。"""
    v = normalize(rec.get(f, ""))
    return LEGACY_TYPES.get(v, v) if f == "type" else v


def escape(v: object) -> str:
    """写进 Markdown 表格：先规范化，再把 \\ 换成 \\\\、| 换成 \\|。"""
    return normalize(v).replace("\\", "\\\\").replace("|", "\\|")


def unescape(v: str) -> str:
    """从左到右扫描：\\\\ 还原成 \\，\\| 还原成 |，其他字符原样保留。"""
    out, i = [], 0
    while i < len(v):
        if v[i] == "\\" and i + 1 < len(v) and v[i + 1] in "\\|":
            out.append(v[i + 1])
            i += 2
        else:
            out.append(v[i])
            i += 1
    return "".join(out)


def split_row(line: str) -> list[str]:
    """切开一行表格：\\| 和 \\\\ 不算分隔符；返回还原后的规范值。"""
    s = line.strip()
    s = s.removeprefix("|")
    cells, cur, i, closed = [], [], 0, False
    while i < len(s):
        c = s[i]
        if c == "\\" and i + 1 < len(s) and s[i + 1] in "\\|":
            cur.append(s[i:i + 2])
            i += 2
            closed = False
            continue
        if c == "|":
            cells.append("".join(cur))
            cur, closed = [], True
        else:
            cur.append(c)
            if not c.isspace():
                closed = False
        i += 1
    if not closed or "".join(cur).strip():
        cells.append("".join(cur))
    return [unescape(c.strip()) for c in cells]


def to_row(rec: dict) -> str:
    return "| " + " | ".join(escape(rec.get(f, "")) for f in FIELDS) + " |"


def parse_log(text: str, file: str = LOG_FILE) -> tuple[list[dict], list[str]]:
    """读 SERVER-LOG.md（或旧名 STAGING-LOG.md）的表格行：返回 (记录, 警告)。认不出的行写进警告，不中断。
    旧类型名（上正式）读成新的（升级注意），文件里的原文不动。"""
    recs, warns = [], []
    for n, line in enumerate(text.splitlines(), 1):
        if not line.lstrip().startswith("|"):
            continue
        cells = split_row(line)
        if not cells or cells[0] == COLUMNS[0] or set("".join(cells)) <= set("-: "):
            continue
        if len(cells) == len(FIELDS):
            cells[2] = LEGACY_TYPES.get(cells[2], cells[2])
        if len(cells) != len(FIELDS) or not ID_RE.match(cells[0]) or cells[2] not in REQUIRED:
            warns.append(f"{file}:{n} 认不出这一行（列数、编号或类型不对），已跳过")
            continue
        rec = dict(zip(FIELDS, cells, strict=True))
        rec["line"] = n
        recs.append(rec)
    return recs, warns


def remote_name(root: Path) -> str:
    """远端名：有 origin 用 origin，否则用第一个远端（和 kb_common.remote_name 一致）。"""
    remotes = git(root, "remote").stdout.split()
    return "origin" if "origin" in remotes else (remotes[0] if remotes else "")


def release_branch(root: Path) -> str:
    """发布分支：main，没有时 master，再没有时远端默认分支（和 kb_unreleased.release_branch 一致）。
    远端默认分支返回「远端名/分支名」，这时本地没有可提交的发布分支。"""
    for b in ("main", "master"):
        if git(root, "rev-parse", "-q", "--verify", f"refs/heads/{b}").returncode == 0:
            return b
    remote = remote_name(root)
    if remote:
        head = git(root, "symbolic-ref", "-q", f"refs/remotes/{remote}/HEAD").stdout.strip()
        if head:
            return head.removeprefix("refs/remotes/")
    return ""


def committed_text(root: Path) -> str:
    """发布分支上已提交的 SERVER-LOG.md（别的工作树可能已经提交过，当前工作区里的文件不一定最新）；
    发布分支上还没改名时读旧名 STAGING-LOG.md。"""
    rb = release_branch(root)
    if not rb:
        return ""
    prefix = git(root, "rev-parse", "--show-prefix").stdout.strip()
    for name in (LOG_FILE, OLD_LOG_FILE):
        r = git(root, "show", f"{rb}:{prefix}{name}")
        if r.returncode == 0:
            return r.stdout
    return ""


def legacy_file(root: Path) -> str:
    """工作区里还在的旧记录文件（0.4.x 的 STAGING-LOG.md、0.3.x 的 OPS.md）；没有时为空。"""
    return next((n for n in (OLD_LOG_FILE, OPS_FILE) if (root / n).exists()), "")


def check_renamed(root: Path) -> None:
    """往 SERVER-LOG.md 写之前：旧文件还在时拒绝，免得记录分在新旧两个文件里。"""
    old = legacy_file(root)
    if old:
        raise OpsError(f"项目里还有旧的 {old}：先重跑 /bmadx-install 把它转成 {LOG_FILE}，再写记录"
                       "（记录留在队列里）", 2)


def current_file(root: Path) -> str | None:
    """工作区里正在用的记录文件名：SERVER-LOG.md，还没改名时是 STAGING-LOG.md；都没有时为 None。"""
    return next((n for n in (LOG_FILE, OLD_LOG_FILE) if (root / n).is_file()), None)


def load_committed(root: Path) -> list[dict]:
    """发布分支上真正提交了的记录：判断「已经提交过」「还开着」只认这里，不认工作区里没提交的改动。"""
    return parse_log(committed_text(root))[0]


def read_queue(q: Path, warns: list[str]) -> list[dict]:
    pending = []
    if q.is_dir():
        for f in sorted(q.glob("*.json")):
            try:
                rec = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                warns.append(f"队列里的 {f.name} 读不出来，已跳过")
                continue
            if not ID_RE.match(str(rec.get("id", ""))):  # 0.3.x 的 O- 记录：要先用 bmadx-install 迁移
                warns.append(f"队列里的 {f.name} 是旧版线上记录，还没迁移：重跑 /bmadx-install 处理")
                continue
            rec["type"] = LEGACY_TYPES.get(rec.get("type"), rec.get("type"))
            pending.append(rec)
    return pending


def load_all(root: Path) -> tuple[list[dict], list[dict], list[str]]:
    """(已提交的记录, 队列里的记录, 警告)。已提交的记录合并工作区和发布分支上的文件，按编号去重。"""
    recs, warns, seen = [], [], set()
    for name in (LOG_FILE, OLD_LOG_FILE):  # 还没改名的项目读旧名
        p = root / name
        if p.is_file():
            more, w = parse_log(p.read_text(encoding="utf-8-sig", errors="replace"), name)
            warns += w
            for r in more:
                if r["id"] not in seen:
                    recs.append(r)
                    seen.add(r["id"])
    branch_recs, _ = parse_log(committed_text(root))
    for r in branch_recs:
        if r["id"] not in seen:
            r["line"] = None  # 只在发布分支上，当前工作区里没有这一行
            recs.append(r)
            seen.add(r["id"])
    pending = read_queue(queue_dir(root), warns)
    old = legacy_queue(root)
    if old:
        warns.append(f"旧版队列（{old[0].parent}）里还有 {len(old)} 条没提交的记录，不确定属于哪个项目："
                     "请人工核对后用 envlog.py add 重新记，再删掉这些文件")
    old = legacy_file(root)
    if old:
        warns.append(f"项目里还有旧的 {old}：重跑 /bmadx-install 把它转成 {LOG_FILE}；转之前新记录留在队列里，"
                     "flush 和定版不会写")
    return recs, pending, warns


def corrected_ids(records: list[dict]) -> set[str]:
    """被「更正」指向的记录：算当前状态（比如服务器上部署的是哪个提交）时不再用它们。"""
    return {r["ref"] for r in records if r["type"] == "更正"}


def open_items(records: list[dict]) -> list[dict]:
    """还开着的待办、暂缓和升级注意：没有被「完成」「放弃」关闭的。"""
    closed = {r["ref"] for r in records if r["type"] in CLOSE_TYPES}
    return [r for r in records if r["type"] in OPEN_TYPES and r["id"] not in closed]


def find_secret(values: dict) -> str:
    for k, v in values.items():
        for rx in SECRET_RES:
            if rx.search(str(v or "")):
                return k
    return ""


def new_id(now: dt.datetime, taken: set[str]) -> str:
    for _ in range(64):
        rid = f"S-{now:%y%m%d}-{secrets.token_hex(2)[:3]}"
        if rid not in taken:
            return rid
    raise OpsError("生成编号失败：同一天的编号太多")


def same_record(a: dict, b: dict) -> bool:
    return all(field_value(a, f) == field_value(b, f) for f in FIELDS)


def make_record(rtype: str, fields: dict, now: dt.datetime, taken: set[str]) -> dict:
    """校验并生成一条记录（不写任何东西）。定版给「升级注意」记「完成」时也用它。"""
    rec = {f: normalize(fields.get(f, "")) for f in FIELDS}
    rec["type"] = rtype
    rec["time"] = rec["time"] or now.strftime(TIME_FORMAT)
    missing = [f for f in REQUIRED[rtype] if not rec[f]]
    if missing:
        names = dict(zip(FIELDS, COLUMNS, strict=True))
        raise OpsError(f"{rtype}记录缺少：{'、'.join(names[f] for f in missing)}")
    field = find_secret(rec)
    if field:
        raise OpsError(f"「{dict(zip(FIELDS, COLUMNS, strict=True))[field]}」里像是密钥、密码或令牌的真实值；"
                       "只写「已轮换」「改成环境变量 XXX」这类说法")
    rec["id"] = new_id(now, taken)
    rec["seq"] = time.time_ns()  # 同一分钟里的几条按记下的先后排
    return rec


def write_queue_item(q: Path, rec: dict) -> None:
    q.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=q, prefix=".", suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(rec, fh, ensure_ascii=False)
    os.replace(tmp, q / f"{rec['id']}.json")


def cmd_add(args) -> dict:
    root = Path(args.project_root).resolve() if args.project_root else project_root(Path.cwd())
    rtype = ALIASES.get(args.type, args.type)
    if rtype not in REQUIRED:
        raise OpsError(f"类型 {args.type!r} 不认识，只能是：{'、'.join(REQUIRED)}")
    now = dt.datetime.now().astimezone()
    fields = {f: getattr(args, f, None) or "" for f in FIELDS}
    if args.time:
        try:  # 统一存成标准写法（2026-02-03 09:05），排序和比较才可靠
            fields["time"] = dt.datetime.strptime(args.time.strip(), TIME_FORMAT).strftime(TIME_FORMAT)
        except ValueError:
            raise OpsError(f"时间 {args.time!r} 的格式不对，要写成 YYYY-MM-DD HH:MM（本机时区）") from None
    src = normalize(fields["source"])
    if src and re.fullmatch(r"[0-9]+(?:\.[0-9]+)*", src):
        raise OpsError(f"来源 {src!r} 只有编号：不同专项里同号的工单会混，写成「专项文件夹/编号」，"
                       "如 initiative-checkout/1.2")
    q = queue_dir(root)
    with locked(common_dir(root) / "bmadx"):
        recs, pending, _ = load_all(root)
        everything = recs + pending
        ref = normalize(fields["ref"])
        # 关闭只认发布分支上已提交的、或队列里的待办；只在别的分支工作区里看得到的不算
        if rtype in CLOSE_TYPES and ref not in {r["id"] for r in open_items(load_committed(root) + pending)}:
            raise OpsError(f"{ref} 不是还开着的待办、暂缓或升级注意（只认发布分支上已提交的和队列里的）")
        if rtype in REF_TYPES and ref not in {r["id"] for r in everything}:
            raise OpsError(f"「关联」里的 {ref} 不存在")
        if src and rtype not in CLOSE_TYPES:  # 由工单转来：同一张工单同一类记录已经记过就沿用，不重复追加
            same = next((r for r in everything if r.get("source") == src and r["type"] == rtype), None)
            if same:
                return {"ok": True, "id": same["id"], "existing": True, "queued": same in pending}
        rec = make_record(rtype, fields, now, {r["id"] for r in everything})
        write_queue_item(q, rec)
    return {"ok": True, "id": rec["id"], "queued": True,
            "next": f"在发布分支上、工作区干净、并且确认没有会话在构建时，运行 envlog.py flush 提交进 {LOG_FILE}；"
                    "也可以等定版时随定版提交一起写进去"}


def atomic_write(p: Path, data: bytes, tmp_dir: Path | None = None) -> None:
    """原子替换：临时文件放在 tmp_dir（git 目录里，进程被强杀也不会在工作区留下未跟踪的文件）；
    跨文件系统替换不了时才退回到目标所在的目录。"""
    for d in ([tmp_dir] if tmp_dir else []) + [p.parent]:
        d.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=d, prefix=f".{p.name}.", suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            os.replace(tmp, p)
            return
        except OSError as e:
            if e.errno != 18 or d == p.parent:  # 18 = EXDEV：跨文件系统
                raise
        finally:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(tmp)


def sort_key(r: dict) -> tuple:
    return (r["time"], r.get("seq", 0), r["id"])


def appended(old: bytes | None, recs: list[dict]) -> bytes:
    """在 SERVER-LOG.md 末尾按时间追加记录（文件不存在就从表头开始），保留 BOM 和换行风格。"""
    bom = old is not None and old.startswith(b"\xef\xbb\xbf")
    text = (old[3:] if bom else old).decode("utf-8") if old is not None else HEADER
    nl = "\r\n" if "\r\n" in text else "\n"
    if text and not text.endswith(("\n", "\r\n")):
        text += nl
    text += "".join(to_row(r) + nl for r in sorted(recs, key=sort_key))
    return (b"\xef\xbb\xbf" if bom else b"") + text.encode("utf-8")


def check_pending(root: Path, pending: list[dict]) -> tuple[list[dict], list[dict]]:
    """队列里的记录和发布分支上已提交的比对：返回 (已经提交过的, 还要写的)。同号不同内容、关闭不存在的待办时报错。"""
    committed = {r["id"]: r for r in load_committed(root)}
    done = [r for r in pending if r["id"] in committed and same_record(r, committed[r["id"]])]
    clash = [r["id"] for r in pending if r["id"] in committed and r not in done]
    if clash:
        raise OpsError(f"编号 {'、'.join(clash)} 已经在发布分支的 {LOG_FILE} 里，但内容不同（可能是两台机器撞号）："
                       "队列和文件都没动，请人工核对", 1)
    todo = [r for r in pending if r not in done]
    opens = {r["id"] for r in open_items(list(committed.values()) + [r for r in todo if r["type"] not in CLOSE_TYPES])}
    orphan = [r["id"] for r in todo if r["type"] in CLOSE_TYPES and r["ref"] not in opens]
    known = set(committed) | {r["id"] for r in todo}
    orphan += [r["id"] for r in todo if r["type"] in REF_TYPES and r["ref"] not in known]
    if orphan:
        raise OpsError(f"{'、'.join(orphan)} 的「关联」指向的条目不在发布分支上、也不在队列里（或已经关闭）："
                       "队列没动，请人工核对", 1)
    closing = [r["ref"] for r in todo if r["type"] in CLOSE_TYPES]
    twice = sorted({x for x in closing if closing.count(x) > 1})
    if twice:
        raise OpsError(f"队列里有不止一条记录要关闭 {'、'.join(twice)}：队列没动，请人工核对", 1)
    return done, todo


def cmd_flush(args) -> dict:
    root = Path(args.project_root).resolve() if args.project_root else project_root(Path.cwd())
    q = queue_dir(root)
    with locked(common_dir(root) / "bmadx"):
        warns: list[str] = []
        pending = read_queue(q, warns)
        if not pending:
            return {"ok": True, "flushed": 0, "warnings": warns}
        # 先做全部检查，再碰队列：不在发布分支、工作区不干净时，队列一条都不动
        branch = git(root, "symbolic-ref", "-q", "--short", "HEAD").stdout.strip()
        rb = release_branch(root)
        if not rb or "/" in rb or branch != rb:
            raise OpsError(f"当前在 {branch or '游离 HEAD'}，不是本地的发布分支 {rb or '（找不到）'}："
                           f"{len(pending)} 条记录留在队列里，切到发布分支后再 flush", 2)
        gd = Path(git(root, "rev-parse", "--absolute-git-dir", check=True).stdout.strip())
        if (gd / "index.lock").exists():
            raise OpsError("git 正在被别的操作占用（index.lock）：记录留在队列里，稍后再 flush", 2)
        if git(root, "status", "--porcelain", check=True).stdout.strip():
            raise OpsError("工作区有未提交的改动（可能有构建正在进行）：记录留在队列里，工作区干净后再 flush", 2)
        if (common_dir(root) / "bmadx" / "release-state.json").exists():
            raise OpsError("有一次没做完的定版：先用定版技能 release-apply --resume 做完，记录留在队列里", 2)
        check_renamed(root)
        p = root / LOG_FILE
        if p.is_symlink() or (p.exists() and not p.is_file()):
            raise OpsError(f"{LOG_FILE} 是符号链接或不是普通文件，不写入：记录留在队列里", 2)
        done, todo = check_pending(root, pending)
        for r in done:  # 上次已经提交、只是没来得及清队列
            (q / f"{r['id']}.json").unlink(missing_ok=True)
        if not todo:
            return {"ok": True, "flushed": 0, "already_recorded": [r["id"] for r in done], "warnings": warns}
        ids = [r["id"] for r in sorted(todo, key=sort_key)]
        msg = args.message or f"chore(server-log): 服务器记录 {'、'.join(ids[:3])}{' 等' if len(ids) > 3 else ''}"
        if find_secret({"message": msg}):
            raise OpsError("提交说明里像是密钥、密码或令牌的真实值", 1)
        old = p.read_bytes() if p.exists() else None
        try:
            new = appended(old, todo)
        except UnicodeDecodeError:
            raise OpsError(f"{LOG_FILE} 不是 UTF-8 编码：没有改动，记录留在队列里", 2) from None
        try:
            atomic_write(p, new, gd / "bmadx-tmp")
            git(root, "add", "--", LOG_FILE, check=True)
            git(root, "commit", "-q", "-m", msg, "--", LOG_FILE, check=True)
        except (OpsError, OSError) as e:
            problems = []
            try:
                if old is None:
                    p.unlink(missing_ok=True)
                else:
                    atomic_write(p, old, gd / "bmadx-tmp")
            except OSError as oe:
                problems.append(f"恢复 {LOG_FILE} 失败（{oe}）")
            try:
                if git(root, "reset", "-q", "--", LOG_FILE).returncode != 0:
                    problems.append(f"取消暂存 {LOG_FILE} 失败")
            except OpsError as re_err:
                problems.append(f"取消暂存 {LOG_FILE} 失败（{re_err}）")
            how = "；" + "；".join(problems) + "，请人工处理" if problems else "，已恢复原样"
            raise OpsError(f"提交 {LOG_FILE} 失败{how}，记录留在队列里：{e}", 2) from e
        landed = {r["id"] for r in load_committed(root)}
        missing = [i for i in ids if i not in landed]
        if missing:  # 提交里找不到的不清队列
            raise OpsError(f"提交后在发布分支的 {LOG_FILE} 里找不到 {'、'.join(missing)}：队列保留，请人工核对", 2)
        for rid in ids:
            (q / f"{rid}.json").unlink(missing_ok=True)
        sha = git(root, "rev-parse", "--short", "HEAD").stdout.strip()
    return {"ok": True, "flushed": len(ids), "ids": ids, "commit": sha,
            "already_recorded": [r["id"] for r in done], "warnings": warns}


def cmd_list(args) -> dict:
    root = Path(args.project_root).resolve() if args.project_root else project_root(Path.cwd())
    recs, pending, warns = load_all(root)
    out = {"file": current_file(root), "records": recs, "pending": pending, "warnings": warns}
    if args.open:
        out["open"] = open_items(recs + pending)
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project-root", help=f"项目根目录（{LOG_FILE} 所在）；默认从当前目录往上找有 _bmad/ 的目录")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add", help="把一条记录放进待提交队列")
    a.add_argument("--type", required=True, help="、".join(REQUIRED) + "（或英文 deploy、upgrade 等）")
    for f, help_ in (("object", "对象：机器/服务（如 srv-1/api）、设置项或服务器"),
                     ("content", "内容：提交号、改前 → 改后、做了什么、看到了什么、待办内容"), ("reason", "原因"),
                     ("result", "结果：成功、失败，或者效果"), ("due", "待办的到期时间，或暂缓的重新考虑条件"),
                     ("ref", "关联：完成、放弃、更正时写对应编号；结果写是哪次改动"),
                     ("time", "发生时间，默认现在（YYYY-MM-DD HH:MM，本机时区）")):
        a.add_argument(f"--{f}", help=help_)
    a.add_argument("--source", help="由工单转来时写「专项文件夹/编号」；同一张工单已经记过时沿用那一条")
    f = sub.add_parser("flush", help=f"把队列提交进 {LOG_FILE}")
    f.add_argument("--message")
    s = sub.add_parser("list", help="列出全部记录")
    s.add_argument("--open", action="store_true", help="另外列出还开着的待办、暂缓和升级注意")
    args = ap.parse_args()
    try:
        out = {"add": cmd_add, "flush": cmd_flush, "list": cmd_list}[args.cmd](args)
    except OpsError as e:
        print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
        sys.exit(e.code)
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
