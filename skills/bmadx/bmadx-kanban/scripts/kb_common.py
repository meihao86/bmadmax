"""bmadx-kanban 的公共工具：读文件、跑子进程、找项目根目录、解析 markdown 段落。"""

from __future__ import annotations

import datetime as dt
import json
import re
import subprocess
import sys
from pathlib import Path

import yaml

SECTION_CAP = 1500  # 单个段落摘录上限（字符），防止看板素材过大
TIMEOUT = 180  # 调用 uv 的子进程超时（秒）
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*$")
FENCE_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})(.*)$")
COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "_bmad", ".claude", ".agents", "dist", "build",
             "__pycache__", "target", "coverage", ".next", ".cache"}


def fail(msg: str, code: int = 1) -> None:
    print(f"error: {msg}", file=sys.stderr)
    sys.exit(code)


def read(p: Path) -> str:
    """读文本：去掉 UTF-8 BOM，非法字节替换，不因编码问题中断扫描。"""
    return p.read_text(encoding="utf-8-sig", errors="replace")


def run(cmd: list[str]) -> subprocess.CompletedProcess | None:
    """运行子进程；超时返回 None。"""
    try:
        return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              check=False, timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        return None


def main_checkout(p: Path) -> Path | None:
    """p 是 git 链接工作树（`.git` 是文件、gitdir 下有 commondir）时返回主检出目录，否则 None。

    子模块的 `.git` 也是文件，但它的 gitdir 下没有 commondir，所以不算；裸仓库的工作树也不算。"""
    g = p / ".git"
    if not g.is_file():
        return None
    try:
        line = g.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None
    if not line.startswith("gitdir:"):
        return None
    gitdir = Path(line[len("gitdir:"):].strip())
    gitdir = gitdir if gitdir.is_absolute() else (p / gitdir)
    cd = gitdir / "commondir"
    if not cd.is_file():
        return None
    common = Path(cd.read_text(encoding="utf-8", errors="replace").strip())
    common = (common if common.is_absolute() else gitdir / common).resolve()
    if common.name != ".git":  # 裸仓库的工作树：没有主检出目录，不往裸仓库外面找
        return None
    return common.parent


def bmad_dir(root: Path) -> Path:
    """项目用的 _bmad/：工作树自己有就用自己的，没有时用主检出目录的（BMad 7.1 起支持这样共用）。"""
    own = root / "_bmad"
    if own.is_dir():
        return own
    main = main_checkout(root)
    return main / "_bmad" if main and (main / "_bmad").is_dir() else own


def find_root(given: str | None) -> Path:
    """项目根目录（产出、git、kanban.md 都以它为准）。在没有 _bmad/ 的 git 链接工作树里，
    根目录是工作树自己，_bmad/ 由 bmad_dir 到主检出目录去找；不会越过工作树边界跑到主检出目录。"""
    if given:
        root = Path(given).resolve()
        if not bmad_dir(root).is_dir():
            fail(f"{root} 下没有 _bmad/，先运行 bmad setup")
        return root
    for p in [Path.cwd(), *Path.cwd().parents]:
        if (p / "_bmad").is_dir():
            return p
        if main_checkout(p) is not None:  # 到了工作树边界：它自己没有 _bmad/ 时用主检出目录的
            if bmad_dir(p).is_dir():
                return p
            fail(f"git 工作树 {p} 和它的主检出目录都没有 _bmad/，先运行 bmad setup")
        if (p / ".git").exists():  # 到了 git 仓库（含子模块、裸仓库的工作树）的边界：不往外层的项目找
            fail(f"git 仓库 {p} 里没有 _bmad/：先在这个仓库运行 bmad setup，或用 --project-root 指定项目")
    fail("当前目录及其上级都没有 _bmad/，先运行 bmad setup")


def load_config(root: Path) -> dict:
    keys = ["core.project_name", "core.output_folder", "core.active_initiative", "modules.bmadx.version_scheme"]
    # 配置在 _bmad/ 所在的目录；{project-root} 按当前工作树展开
    bmad = bmad_dir(root)
    cmd = ["uv", "run", "-q", str(bmad / "scripts/resolve_config.py"), "--project-root", str(bmad.parent)]
    for k in keys:
        cmd += ["--key", k]
    r = run(cmd)
    if r is None:
        fail(f"读取 BMad 配置超时（{TIMEOUT} 秒）")
    if r.returncode != 0:
        fail(f"读取 BMad 配置失败：{r.stderr.strip() or r.stdout.strip()}")
    try:
        raw = json.loads(r.stdout or "{}")
    except json.JSONDecodeError:
        fail(f"BMad 配置输出无法解析：{r.stdout.strip()[:300]}")
    out = raw.get("core.output_folder") or "{project-root}/_bmad-output"
    out = Path(out.replace("{project-root}", str(root)))
    if not out.is_absolute():
        out = root / out
    return {
        "project_name": raw.get("core.project_name") or root.name,
        "output_folder": out.resolve(),
        "active_initiative": raw.get("core.active_initiative") or "",
        "version_scheme": str(raw.get("modules.bmadx.version_scheme") or "").strip().lower(),
        "bmad_dir": bmad,
    }


def rel(root: Path, p: Path) -> str:
    try:
        return p.resolve().relative_to(root).as_posix()
    except ValueError:
        return p.as_posix()


def skipped(root: Path, p: Path) -> bool:
    """路径（相对项目根目录）经过依赖、构建产物或 BMad 安装目录时跳过。"""
    try:
        parts = p.resolve().relative_to(root).parts
    except ValueError:
        return False
    return bool(SKIP_DIRS.intersection(parts[:-1]))


def split_frontmatter(text: str) -> tuple[dict, int]:
    """返回 (frontmatter, 正文起始行的下标)。没有或解析失败时返回 ({}, 0)。"""
    text = text.lstrip("﻿")
    if not text.startswith("---"):
        return {}, 0
    lines = text.splitlines()
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            try:
                fm = yaml.safe_load("\n".join(lines[1:i])) or {}
            except yaml.YAMLError:
                return {}, 0
            return (fm if isinstance(fm, dict) else {}), i + 1
    return {}, 0


def fenced_lines(lines: list[str]) -> set[int]:
    """代码块占的行下标（含围栏行）。结束围栏要和开头同一种字符、长度不短于开头、后面不跟文字。"""
    out, opener = set(), ""
    for i, ln in enumerate(lines):
        m = FENCE_RE.match(ln)
        if opener:
            out.add(i)
            if m and m.group(1)[0] == opener[0] and len(m.group(1)) >= len(opener) and not m.group(2).strip():
                opener = ""
        elif m and not (m.group(1)[0] == "`" and "`" in m.group(2)):
            opener = m.group(1)
            out.add(i)
    return out


def headings(lines: list[str]) -> dict[int, tuple[int, str]]:
    """行下标 -> (标题级别, 标题文字)，代码块里的 # 行不算标题。"""
    fenced = fenced_lines(lines)
    out = {}
    for i, ln in enumerate(lines):
        if i not in fenced:
            m = HEADING_RE.match(ln)
            if m:
                out[i] = (len(m.group(1)), m.group(2))
    return out


def section_span(lines: list[str], heads: dict, i: int) -> int:
    """从标题行 i 开始，返回该段结束（不含）的行下标：遇到同级或更高级标题为止。"""
    level = heads[i][0]
    for j in range(i + 1, len(lines)):
        if j in heads and heads[j][0] <= level:
            return j
    return len(lines)


def sections(lines: list[str], names: list[str], start: int = 0) -> list[dict]:
    """按标题名（不区分大小写，前缀匹配）摘出段落正文，带起始行号（1 起）。"""
    wanted = [n.lower() for n in names]
    heads = headings(lines)
    found = []
    i = start
    while i < len(lines):
        if i in heads and any(heads[i][1].lower().startswith(w) for w in wanted):
            end = section_span(lines, heads, i)
            body = COMMENT_RE.sub("", "\n".join(lines[i + 1:end])).strip()
            if body:
                found.append({"heading": heads[i][1], "line": i + 1, "start": i + 1, "end": end,
                              "text": body[:SECTION_CAP], "truncated": len(body) > SECTION_CAP})
            i = end
            continue
        i += 1
    return found


def _public(sec: dict) -> dict:
    """去掉内部用的行范围字段。"""
    return {k: v for k, v in sec.items() if k not in ("start", "end")}


def doc_title(fm: dict, lines: list[str], fallback: str) -> str:
    if fm.get("title"):
        return str(fm["title"])
    heads = headings(lines)
    for i in sorted(heads):
        if heads[i][0] == 1:
            return heads[i][1]
    return fallback


def mtime_date(p: Path) -> str:
    return dt.datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d")


def is_plan(p: Path) -> bool:
    """BMad 的 plan 文件：工单 plan 叫 `<type>-<slug>-plan.md`，不挂工单的 build plan 叫 `plan-<slug>.md`。"""
    return p.name.endswith("-plan.md") or p.name.startswith("plan-")


class GitTimeout(Exception):
    pass


def git(root: Path, *args: str) -> str | None:
    """在项目根目录运行 git；失败返回 None，超时抛 GitTimeout。"""
    r = run(["git", "-C", str(root), "-c", "core.quotePath=false", *args])
    if r is None:
        raise GitTimeout(" ".join(args[:2]))
    return r.stdout if r.returncode == 0 else None


def remote_name(root: Path) -> str:
    """远端名：有 origin 用 origin，否则用第一个远端；没有远端时返回空串。envlog.py 单独运行，自带一份同样的规则。"""
    remotes = (git(root, "remote") or "").split()
    return "origin" if "origin" in remotes else (remotes[0] if remotes else "")
