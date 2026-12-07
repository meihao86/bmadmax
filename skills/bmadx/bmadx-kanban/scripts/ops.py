#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# ///
"""ops — 项目的线上记录 OPS.md：哪一版何时上线、线上设置改动、服务器操作、看到的线上情况，以及线上待办和暂缓。

  add    --type <类型> ... 先把一条记录放进待提交队列（.git/bmadx/ops-pending/），不改工作区
  flush  [--message <提交说明>]   把队列里的记录按时间追加进 OPS.md，只提交这一个文件，不推送
  list   [--open]                  读出 OPS.md 和队列里的全部记录（JSON）

为什么先进队列：记录要马上留下（不在 main、工作区有改动、正在构建时也一样），但往 main 提交要挑安全的时候：
在发布分支上、工作区干净、git 没被占用。flush 失败时 OPS.md 恢复原样，记录留在队列里，不会丢；
已经提交过的同一条（同编号同内容）重跑时不会再写一遍。

OPS.md 放在项目根目录（_bmad/ 所在的目录），是一张 Markdown 表，一条记录一行，只追加。
编号 O-<YYMMDD>-<3 位十六进制>：同一台机器在锁内去重；两台机器各自编号撞上的概率很低，flush 时发现
同号不同内容会报错，不会悄悄覆盖。
退出码：0 成功；1 参数或校验错误（不改任何东西）；2 现在不能提交或中途失败（记录留在队列里）。
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import time
from pathlib import Path

OPS_FILE = "OPS.md"
TIMEOUT = 60
TIME_FORMAT = "%Y-%m-%d %H:%M"
COLUMNS = ("时间", "编号", "类型", "环境", "对象", "内容", "原因", "批准", "回退", "结果", "期限", "关联", "来源")
FIELDS = ("time", "id", "type", "env", "object", "content", "reason", "approved", "rollback", "result", "due", "ref",
          "source")
OLD_FIELDS = FIELDS[:-1]  # 0.3.0 写的表没有「来源」列
# 类型 -> 必填字段（时间、编号、类型自动填）
REQUIRED = {
    "上线": ("env", "content", "reason", "approved", "rollback", "result"),
    "回退": ("env", "content", "reason", "approved", "result"),
    "设置": ("env", "object", "content", "reason", "approved", "rollback", "result"),
    "服务器": ("env", "object", "content", "reason", "approved", "result"),
    "观察": ("env", "content", "reason"),  # 只记看到的线上情况，不是改动：不用批准人和结果
    "待办": ("content", "reason", "due"),
    "暂缓": ("content", "reason", "due"),
    "完成": ("ref", "result"),
    "放弃": ("ref", "reason"),
}
ALIASES = {"deploy": "上线", "rollback": "回退", "setting": "设置", "server": "服务器", "observe": "观察",
           "todo": "待办", "defer": "暂缓", "done": "完成", "drop": "放弃"}
EVENT_TYPES = ("上线", "回退", "设置", "服务器", "观察")
OPEN_TYPES = ("待办", "暂缓")
CLOSE_TYPES = ("完成", "放弃")
ID_RE = re.compile(r"^O-\d{6}-[0-9a-f]{3}$")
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
    re.compile(r"(?i)\b(?:password|passwd|pwd|secret|token|api[_-]?key)\s*[:=：]\s*(?!<)(?-i:(?![A-Z][A-Z0-9_]*\b))"
               r"(?=[^\s<>]*\d)[^\s<>]{6,}"),
    re.compile(r"(?:密码|口令|密钥|令牌)\s*(?:是|为)?\s*[:=：]?\s*(?!<)(?![A-Z][A-Z0-9_]*\b)"
               r"(?=[A-Za-z0-9!@#$%^&*_+=./-]*\d)[A-Za-z0-9!@#$%^&*_+=./-]{6,}"),
]
HEADER = ("# 线上记录\n\n"
          "由 bmadx 的 `ops.py` 追加，一行一条，不改旧行：哪一版何时上线、线上设置改动、服务器操作、看到的线上情况，"
          "以及线上待办和暂缓。改动写清原因、谁批准、怎么回退；不写密钥、密码、令牌的真实值。\n\n"
          "| " + " | ".join(COLUMNS) + " |\n|" + "---|" * len(COLUMNS) + "\n")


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
    """OPS.md 所在的项目根目录：从 start 往上、到 git 仓库根为止，第一个有 _bmad/ 的目录；都没有就用仓库根。"""
    r = git(start, "rev-parse", "--show-toplevel")
    if r.returncode != 0:
        raise OpsError("不在 git 仓库里：OPS.md 要受版本管理")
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


def queue_dir(root: Path) -> Path:
    """队列放在 git 的公共目录里：不在工作区，同一个项目的各个工作树共用，不同项目分开。"""
    return common_dir(root) / "bmadx" / "ops-pending" / project_key(root)


def legacy_queue(root: Path) -> list[Path]:
    """0.3.0 的队列不分项目，直接放在 ops-pending/ 下：只报出来，不自动归到任何项目。"""
    old = common_dir(root) / "bmadx" / "ops-pending"
    return sorted(old.glob("*.json")) if old.is_dir() else []


@contextlib.contextmanager
def locked(directory: Path):
    """同一个仓库同一时间只允许一个写入者（ops.py 和定版共用这把锁；不支持 fcntl 的平台不加锁）。"""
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


def escape(v: str) -> str:
    return " ".join(str(v).split()).replace("|", "\\|")


def unescape(v: str) -> str:
    return v.replace("\\|", "|").strip()


def split_row(line: str) -> list[str]:
    cells, cur, i = [], "", 0
    s = line.strip().removeprefix("|")
    if s.endswith("|") and not s.endswith("\\|"):
        s = s[:-1]
    while i < len(s):
        if s[i] == "\\" and i + 1 < len(s) and s[i + 1] == "|":
            cur += "\\|"
            i += 2
            continue
        if s[i] == "|":
            cells.append(cur)
            cur = ""
        else:
            cur += s[i]
        i += 1
    cells.append(cur)
    return [unescape(c) for c in cells]


def to_row(rec: dict) -> str:
    return "| " + " | ".join(escape(rec.get(f, "")) for f in FIELDS) + " |"


def parse_ops(text: str, file: str = OPS_FILE) -> tuple[list[dict], list[str]]:
    """读 OPS.md 的表格行：返回 (记录, 警告)。认不出的行写进警告，不中断。"""
    recs, warns = [], []
    for n, line in enumerate(text.splitlines(), 1):
        if not line.lstrip().startswith("|"):
            continue
        cells = split_row(line)
        if not cells or cells[0] in ("时间",) or set("".join(cells)) <= set("-: "):
            continue
        if len(cells) not in (len(FIELDS), len(OLD_FIELDS)) or not ID_RE.match(cells[1]) or cells[2] not in REQUIRED:
            warns.append(f"{file}:{n} 认不出这一行（列数、编号或类型不对），已跳过")
            continue
        rec = dict(zip(FIELDS, [*cells, ""][:len(FIELDS)], strict=True))
        if len(cells) == len(OLD_FIELDS) and rec["type"] not in CLOSE_TYPES and rec["ref"] \
                and not ID_RE.match(rec["ref"]):
            rec["source"] = rec["ref"]  # 0.3.0 把来源工单写在「关联」列里
        rec["line"] = n
        recs.append(rec)
    return recs, warns


def release_branch(root: Path) -> str:
    for b in ("main", "master"):
        if git(root, "rev-parse", "-q", "--verify", f"refs/heads/{b}").returncode == 0:
            return b
    return ""


def committed_text(root: Path) -> str:
    """发布分支上已提交的 OPS.md（别的工作树可能已经提交过，当前工作区里的文件不一定最新）。"""
    rb = release_branch(root)
    prefix = git(root, "rev-parse", "--show-prefix").stdout.strip()
    r = git(root, "show", f"{rb}:{prefix}{OPS_FILE}") if rb else None
    return r.stdout if r is not None and r.returncode == 0 else ""


def load_committed(root: Path) -> list[dict]:
    """发布分支上真正提交了的记录：判断「已经提交过」「还开着」只认这里，不认工作区里没提交的改动。"""
    return parse_ops(committed_text(root))[0]


def load_all(root: Path) -> tuple[list[dict], list[dict], list[str]]:
    """(已提交的记录, 队列里的记录, 警告)。已提交的记录合并工作区和发布分支上的 OPS.md，按编号去重。"""
    p = root / OPS_FILE
    recs, warns = parse_ops(p.read_text(encoding="utf-8-sig", errors="replace")) if p.is_file() else ([], [])
    seen = {r["id"] for r in recs}
    branch_recs, _ = parse_ops(committed_text(root))
    for r in branch_recs:
        if r["id"] not in seen:
            r["line"] = None  # 只在发布分支上，当前工作区里没有这一行
            recs.append(r)
            seen.add(r["id"])
    pending = read_queue(queue_dir(root), warns)
    old = legacy_queue(root)
    if old:
        warns.append(f"旧版队列（{old[0].parent}）里还有 {len(old)} 条没提交的记录，不确定属于哪个项目："
                     "请人工核对后用 ops.py add 重新记，再删掉这些文件")
    return recs, pending, warns


def read_queue(q: Path, warns: list[str]) -> list[dict]:
    pending = []
    if q.is_dir():
        for f in sorted(q.glob("*.json")):
            try:
                pending.append(json.loads(f.read_text(encoding="utf-8")))
            except (OSError, json.JSONDecodeError):
                warns.append(f"队列里的 {f.name} 读不出来，已跳过")
    return pending


def open_items(records: list[dict]) -> list[dict]:
    """还开着的待办和暂缓：没有被「完成」「放弃」关闭的。"""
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
        rid = f"O-{now:%y%m%d}-{secrets.token_hex(2)[:3]}"
        if rid not in taken:
            return rid
    raise OpsError("生成编号失败：同一天的编号太多")


def same_record(a: dict, b: dict) -> bool:
    return all(escape(a.get(f, "")) == escape(b.get(f, "")) for f in FIELDS)


def cmd_add(args) -> dict:
    root = Path(args.project_root).resolve() if args.project_root else project_root(Path.cwd())
    rtype = ALIASES.get(args.type, args.type)
    if rtype not in REQUIRED:
        raise OpsError(f"类型 {args.type!r} 不认识，只能是：{'、'.join(REQUIRED)}")
    now = dt.datetime.now().astimezone()
    rec = {f: (getattr(args, f, None) or "").strip() for f in FIELDS}
    rec["type"] = rtype
    if args.time:
        try:  # 统一存成标准写法（2026-02-03 09:05），排序和比较才可靠
            rec["time"] = dt.datetime.strptime(args.time.strip(), TIME_FORMAT).strftime(TIME_FORMAT)
        except ValueError:
            raise OpsError(f"时间 {args.time!r} 的格式不对，要写成 YYYY-MM-DD HH:MM（本机时区）") from None
    else:
        rec["time"] = now.strftime(TIME_FORMAT)
    if rec["source"] and re.fullmatch(r"[0-9]+(?:\.[0-9]+)*", rec["source"]):
        raise OpsError(f"来源 {rec['source']!r} 只有编号：不同专项里同号的工单会混，写成「专项文件夹/编号」，"
                       "如 initiative-checkout/1.2")
    missing = [f for f in REQUIRED[rtype] if not rec[f]]
    if missing:
        names = dict(zip(FIELDS, COLUMNS, strict=True))
        raise OpsError(f"{rtype}记录缺少：{'、'.join(names[f] for f in missing)}")
    field = find_secret(rec)
    if field:
        raise OpsError(f"「{dict(zip(FIELDS, COLUMNS, strict=True))[field]}」里像是密钥、密码或令牌的真实值；"
                       "只写「已轮换」「改成环境变量 XXX」这类说法")
    q = queue_dir(root)
    with locked(common_dir(root) / "bmadx"):
        recs, pending, _ = load_all(root)
        everything = recs + pending
        # 关闭只认发布分支上已提交的、或队列里的待办；只在别的分支工作区里看得到的不算
        if rtype in CLOSE_TYPES and rec["ref"] not in {r["id"] for r in open_items(load_committed(root) + pending)}:
            raise OpsError(f"{rec['ref']} 不是还开着的线上待办或暂缓（只认发布分支上已提交的和队列里的）")
        if rec["source"]:  # 由工单转来：同一张工单已经记过就沿用，不重复追加
            same = next((r for r in everything if r.get("source") == rec["source"]), None)
            if same:
                return {"ok": True, "id": same["id"], "existing": True, "queued": same in pending}
        rec["id"] = new_id(now, {r["id"] for r in everything})
        rec["seq"] = time.time_ns()  # 同一分钟里的几条按记下的先后排
        q.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=q, prefix=".", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(rec, fh, ensure_ascii=False)
        os.replace(tmp, q / f"{rec['id']}.json")
    return {"ok": True, "id": rec["id"], "queued": True,
            "next": "在发布分支上、工作区干净、并且确认没有会话在构建时，运行 ops.py flush 提交进 OPS.md"}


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


OLD_HEADER = "| " + " | ".join(COLUMNS[:-1]) + " |"
NEW_HEADER = "| " + " | ".join(COLUMNS) + " |"


def upgrade_header(text: str, nl: str) -> str:
    """0.3.0 的 12 列表头换成 13 列（加「来源」），只改表头和分隔线这两行，历史记录行一字不改。"""
    lines = text.split(nl)
    for i, ln in enumerate(lines[:-1]):
        if ln.strip() == OLD_HEADER and set(lines[i + 1].strip()) <= set("|-: "):
            lines[i], lines[i + 1] = NEW_HEADER, "|" + "---|" * len(COLUMNS)
            break
    return nl.join(lines)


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
        if not rb or branch != rb:
            raise OpsError(f"当前在 {branch or '游离 HEAD'}，不是发布分支 {rb or '（main / master 都没有）'}："
                           f"{len(pending)} 条记录留在队列里，切到发布分支后再 flush", 2)
        gd = Path(git(root, "rev-parse", "--absolute-git-dir", check=True).stdout.strip())
        if (gd / "index.lock").exists():
            raise OpsError("git 正在被别的操作占用（index.lock）：记录留在队列里，稍后再 flush", 2)
        if git(root, "status", "--porcelain", check=True).stdout.strip():
            raise OpsError("工作区有未提交的改动（可能有构建正在进行）：记录留在队列里，工作区干净后再 flush", 2)
        p = root / OPS_FILE
        if p.is_symlink() or (p.exists() and not p.is_file()):
            raise OpsError(f"{OPS_FILE} 是符号链接或不是普通文件，不写入：记录留在队列里", 2)
        committed = {r["id"]: r for r in load_committed(root)}
        done = [r for r in pending if r["id"] in committed and same_record(r, committed[r["id"]])]
        clash = [r["id"] for r in pending if r["id"] in committed and r not in done]
        if clash:
            raise OpsError(f"编号 {'、'.join(clash)} 已经在发布分支的 OPS.md 里，但内容不同（可能是两台机器撞号）："
                           "队列和文件都没动，请人工核对", 1)
        todo = [r for r in pending if r not in done]
        opens = {r["id"] for r in open_items(list(committed.values()) + [r for r in todo if r["type"] not in CLOSE_TYPES])}
        orphan = [r["id"] for r in todo if r["type"] in CLOSE_TYPES and r["ref"] not in opens]
        if orphan:
            raise OpsError(f"{'、'.join(orphan)} 要关闭的待办不在发布分支上、也不在队列里：队列没动，请人工核对", 1)
        for r in done:  # 上次已经提交、只是没来得及清队列
            (q / f"{r['id']}.json").unlink(missing_ok=True)
        if not todo:
            return {"ok": True, "flushed": 0, "already_recorded": [r["id"] for r in done], "warnings": warns}
        ids = [r["id"] for r in sorted(todo, key=lambda r: (r["time"], r.get("seq", 0), r["id"]))]
        msg = args.message or f"chore(ops): 记录线上 {'、'.join(ids[:3])}{' 等' if len(ids) > 3 else ''}"
        if find_secret({"message": msg}):
            raise OpsError("提交说明里像是密钥、密码或令牌的真实值", 1)
        old = p.read_bytes() if p.exists() else None
        bom = old is not None and old.startswith(b"\xef\xbb\xbf")
        text = (old[3:] if bom else old).decode("utf-8") if old is not None else HEADER
        nl = "\r\n" if "\r\n" in text else "\n"
        text = upgrade_header(text, nl)
        if text and not text.endswith(("\n", "\r\n")):
            text += nl
        by_id = {r["id"]: r for r in todo}
        text += "".join(to_row(by_id[i]) + nl for i in ids)
        try:
            atomic_write(p, (b"\xef\xbb\xbf" if bom else b"") + text.encode("utf-8"), gd / "bmadx-tmp")
            git(root, "add", "--", OPS_FILE, check=True)
            git(root, "commit", "-q", "-m", msg, "--", OPS_FILE, check=True)
        except (OpsError, OSError) as e:
            problems = []
            try:
                if old is None:
                    p.unlink(missing_ok=True)
                else:
                    atomic_write(p, old, gd / "bmadx-tmp")
            except OSError as oe:
                problems.append(f"恢复 {OPS_FILE} 失败（{oe}）")
            try:
                if git(root, "reset", "-q", "--", OPS_FILE).returncode != 0:
                    problems.append(f"取消暂存 {OPS_FILE} 失败")
            except OpsError as re_err:
                problems.append(f"取消暂存 {OPS_FILE} 失败（{re_err}）")
            how = "；" + "；".join(problems) + "，请人工处理" if problems else "，已恢复原样"
            raise OpsError(f"提交 OPS.md 失败{how}，记录留在队列里：{e}", 2) from e
        landed = {r["id"] for r in load_committed(root)}
        missing = [i for i in ids if i not in landed]
        if missing:  # 提交里找不到的不清队列
            raise OpsError(f"提交后在发布分支的 OPS.md 里找不到 {'、'.join(missing)}：队列保留，请人工核对", 2)
        for rid in ids:
            (q / f"{rid}.json").unlink(missing_ok=True)
        sha = git(root, "rev-parse", "--short", "HEAD").stdout.strip()
    return {"ok": True, "flushed": len(ids), "ids": ids, "commit": sha,
            "already_recorded": [r["id"] for r in done], "warnings": warns}


def cmd_list(args) -> dict:
    root = Path(args.project_root).resolve() if args.project_root else project_root(Path.cwd())
    recs, pending, warns = load_all(root)
    out = {"file": OPS_FILE if (root / OPS_FILE).is_file() else None, "records": recs, "pending": pending,
           "warnings": warns}
    if args.open:
        out["open"] = open_items(recs + pending)
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project-root", help="项目根目录（OPS.md 所在）；默认从当前目录往上找有 _bmad/ 的目录")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add", help="把一条记录放进待提交队列")
    a.add_argument("--type", required=True, help="上线、回退、设置、服务器、观察、待办、暂缓、完成、放弃（或英文 deploy 等）")
    for f, help_ in (("env", "环境，如 prod"), ("object", "改的是什么，如 sportlive static_watch_s"),
                     ("content", "内容：版本号、改前 → 改后、做了什么、看到了什么、待办内容"), ("reason", "原因（必填）"),
                     ("approved", "谁批准"), ("rollback", "怎么回退"), ("result", "结果：成功、失败……"),
                     ("due", "待办的到期时间，或暂缓的重新考虑条件"), ("ref", "关联：完成或放弃时写被关闭的编号"),
                     ("time", "发生时间，默认现在（YYYY-MM-DD HH:MM，本机时区）")):
        a.add_argument(f"--{f}", help=help_)
    a.add_argument("--source", help="由工单转来时写工单编号；同一张工单已经记过时沿用那一条")
    f = sub.add_parser("flush", help="把队列提交进 OPS.md")
    f.add_argument("--message")
    s = sub.add_parser("list", help="列出全部记录")
    s.add_argument("--open", action="store_true", help="另外列出还开着的待办和暂缓")
    args = ap.parse_args()
    try:
        out = {"add": cmd_add, "flush": cmd_flush, "list": cmd_list}[args.cmd](args)
    except OpsError as e:
        print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
        sys.exit(e.code)
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
