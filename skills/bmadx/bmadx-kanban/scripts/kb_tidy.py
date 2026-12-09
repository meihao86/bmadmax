"""看板的「整理建议」（只读）：不符合 bmadx-standards 目录规范的地方、可以归档的专项、可能过期的文档。
只列建议，不改任何文件：自动改会让工作区出现未提交的改动、挡住下一次 bmad-build。"""

from __future__ import annotations

import re
from pathlib import Path

from kb_board import CONTAINER_PREFIXES
from kb_common import git, read, rel

# 根目录白名单（bmadx-standards 的 directory-structure.md）：目录、文件，加上各语言的锁文件和工具配置
# apps/、packages/ 是 JS/TS 多包仓库的写法（规范的方式 B）
ROOT_DIRS = {"backend", "web", "admin", "shared", "apps", "packages", "deploy", "docs", "scripts", "tests", "_bmad",
             "_bmad-output",
             ".claude", ".agents", ".github", ".gitlab", ".vscode", ".devcontainer"}
ROOT_FILES = {"README.md", "AGENTS.md", "CLAUDE.md", "CHANGELOG.md", "STAGING-LOG.md", "kanban.md", "LICENSE",
              "LICENSE.md", "Makefile", "Dockerfile", "skills-lock.json", "CLAUDE.local.md"}
CONFIG_RE = re.compile(
    r"^(\..+|package(-lock)?\.json|pnpm-(lock|workspace)\.yaml|yarn\.lock|bun\.lockb?|pyproject\.toml|uv\.lock"
    r"|poetry\.lock|requirements[\w.-]*\.txt|setup\.(py|cfg)|Cargo\.(toml|lock)|go\.(mod|sum|work)|Gemfile(\.lock)?"
    r"|composer\.(json|lock)|tsconfig[\w.-]*\.json|[\w.-]+\.config\.(js|cjs|mjs|ts|json)|ruff\.toml|mypy\.ini"
    r"|pytest\.ini|tox\.ini|(docker-)?compose[\w.-]*\.ya?ml|Dockerfile[\w.-]*|justfile|Taskfile\.ya?ml)$")
OUTPUT_KNOWN = {"deferred-work.md", ".memlog.md", "kanban.md", "backlog", ".archive", "archive"}
SKIP_PREFIXES = (".claude/", ".agents/", "_bmad/", "_bmad-output/", ".git/", "node_modules/")
CONTEXT_RE = re.compile(r"<!--\s*bmad:context\s*-->(.*?)<!--\s*/bmad:context\s*-->", re.DOTALL)
VERIFIED_RE = re.compile(r"Verified (\d{4}-\d{2}-\d{2}) against ([0-9a-f]{7,40})")
PATH_RE = re.compile(r"`([A-Za-z0-9_.\-/]+/[A-Za-z0-9_.\-/]*|[A-Za-z0-9_\-]+\.[A-Za-z0-9]{1,5})`")
STALE_COMMITS = 30  # 项目规则区块核对之后超过这么多提交，提醒刷新
LIST_CAP = 20
DEPLOY_PATHS = ("deploy", "Dockerfile", "docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml")


def listed_files(root: Path) -> list[str]:
    """受版本管理的文件和没被忽略的新文件（相对项目根目录）。"""
    out = git(root, "ls-files", "--cached", "--others", "--exclude-standard", "-z", "--", ".") or ""
    return sorted({p for p in out.split("\0") if p})


def root_extras(files: list[str]) -> list[str]:
    tops = {p.split("/", 1)[0] + ("/" if "/" in p else "") for p in files}
    out = []
    for t in sorted(tops):
        name = t.rstrip("/")
        if t.endswith("/") and name in ROOT_DIRS:
            continue
        if not t.endswith("/") and (name in ROOT_FILES or CONFIG_RE.match(name)):
            continue
        out.append(t)
    return out


def non_english(files: list[str]) -> list[str]:
    return [p for p in files if not p.startswith(SKIP_PREFIXES) and not p.isascii()]


def output_loose(root: Path, out_dir: Path) -> list[str]:
    """产出目录根下没归属任何专项的文件和目录。"""
    if out_dir == root or not out_dir.is_dir():
        return []
    return [rel(root, p) + ("/" if p.is_dir() else "") for p in sorted(out_dir.iterdir())
            if not p.name.startswith(CONTAINER_PREFIXES) and p.name not in OUTPUT_KNOWN]


def archivable(initiatives: list[dict]) -> list[dict]:
    """顶层的、已完成或工单全部关闭的专项。"""
    out = []
    open_cols = ("blocked", "to_accept", "in_progress", "ready_to_start", "ready_to_refine")
    for i in initiatives:
        if i.get("parent"):
            continue
        c = (i.get("board") or {}).get("counts") or {}
        closed = c.get("total", 0) > 0 and not any(c.get(k) for k in open_cols)
        if i.get("status") == "done" or closed:
            out.append({"path": i["path"], "status": i.get("status", ""), "active": i.get("active", False),
                        "tickets": c.get("total", 0)})
    return out


def path_exists(root: Path, x: str, names: set[str]) -> bool:
    """区块里提到的路径还在不在：相对项目根目录或仓库根目录；只写了文件名的，仓库里任何位置有同名文件就算在。"""
    x = x.rstrip("/")
    if "/" not in x:
        return x in names or (root / x).exists()
    top = (git(root, "rev-parse", "--show-toplevel") or "").strip()
    return (root / x).exists() or bool(top) and (Path(top) / x).exists()


def context_staleness(root: Path, files: list[str]) -> dict | None:
    """AGENTS.md 里 bmad-project-context 区块：核对之后的提交数、提到但已经不存在的路径。"""
    p = root / "AGENTS.md"
    m = CONTEXT_RE.search(read(p)) if p.is_file() else None
    if not m:
        return None
    v = VERIFIED_RE.search(m.group(1))
    since = None
    if v and git(root, "cat-file", "-e", f"{v.group(2)}^{{commit}}") is not None:
        n = git(root, "rev-list", "--count", f"{v.group(2)}..HEAD")
        since = int(n.strip()) if n and n.strip().isdigit() else None
    names = {f.rsplit("/", 1)[-1] for f in files}
    missing = sorted({x for x in PATH_RE.findall(m.group(1)) if not x.startswith(("http", "~", "/"))
                      and "*" not in x and not path_exists(root, x, names)})
    return {"verified": v.group(1) if v else "", "commit": v.group(2) if v else "", "commits_since": since,
            "stale": since is not None and since > STALE_COMMITS, "missing_paths": missing[:LIST_CAP]}


def readme_staleness(root: Path, files: list[str]) -> dict | None:
    p = root / "README.md"
    if not p.is_file():
        return {"missing": True}
    text = read(p)
    dirs = sorted({f.split("/", 1)[0] for f in files if "/" in f} - {"_bmad", "_bmad-output", ".claude", ".agents"})
    unmentioned = [d for d in dirs if not d.startswith(".") and f"{d}/" not in text and f"`{d}`" not in text]
    last = (git(root, "log", "-1", "--format=%H", "--", "README.md") or "").strip()
    changed: list[str] = []
    if last:
        out = git(root, "log", "--name-only", "--format=", f"{last}..HEAD", "--", *DEPLOY_PATHS) or ""
        changed = sorted({x for x in out.splitlines() if x.strip()})
    return {"missing": False, "unmentioned_dirs": unmentioned, "deploy_changed_since": changed[:LIST_CAP]}


def tidy(root: Path, out_dir: Path, initiatives: list[dict]) -> dict:
    files = listed_files(root)
    ne = non_english(files)
    return {"root_extras": root_extras(files), "non_english": ne[:LIST_CAP], "non_english_total": len(ne),
            "output_loose": output_loose(root, out_dir), "archivable": archivable(initiatives),
            "agents_context": context_staleness(root, files), "readme": readme_staleness(root, files)}
