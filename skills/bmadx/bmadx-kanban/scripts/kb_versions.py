"""版本号：Conventional Commits 解析、版本标签识别与排序、建议下一个版本号、读项目版本号文件。"""

from __future__ import annotations

import contextlib
import json
import re
from pathlib import Path

from kb_common import read, rel, skipped

# 版本 tag：v 前缀可有可无，可带预发布后缀（如 v1.1.0-rc.1），不认构建元数据（+...）
SEMVER_TAG_RE = re.compile(r"^(v?)(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$")
# 产出目录就是项目根目录时，按这些名字认出 BMad 产出
CC_RE = re.compile(r"^(\w+)(?:\(([^)]*)\))?(!)?[:：]\s*(.+)$")
BREAKING_RE = re.compile(r"^BREAKING[ -]CHANGE[:：]", re.MULTILINE)
REVERTS_RE = re.compile(r"This reverts commit ([0-9a-f]{7,40})")
# 待发布条目分类：plan 的 type 与 Conventional Commits 的前缀
# 待发布条目分类：plan 的 type 与 Conventional Commits 的前缀
PLAN_CATEGORY = {"feature": "added", "bugfix": "fixed", "refactor": "changed", "chore": "other"}
COMMIT_CATEGORY = {"feat": "added", "fix": "fixed", "perf": "changed", "refactor": "changed", "revert": "removed",
                   "security": "security"}  # scope 为 security 的提交也归入 security
CATEGORIES = ("added", "changed", "fixed", "removed", "security", "other")


def parse_commit(subject: str, body: str = "") -> dict:
    """按 Conventional Commits 解析提交，返回 {type, scope, breaking, description, category, reverts}。"""
    subject = subject.strip()
    breaking_footer = bool(BREAKING_RE.search(body))
    reverts = (REVERTS_RE.search(body) or [None, ""])[1] if body else ""
    rm = re.match(r'^Revert "(.+)"$', subject)
    if rm:  # git revert 生成的默认标题
        return {"type": "revert", "scope": "", "breaking": breaking_footer, "description": rm.group(1),
                "category": "removed", "reverts": reverts}
    m = CC_RE.match(subject)
    if not m:
        return {"type": "", "scope": "", "breaking": breaking_footer, "description": subject, "category": "other",
                "reverts": reverts}
    ctype, scope = m.group(1).lower(), (m.group(2) or "")
    category = "security" if scope.lower() == "security" else COMMIT_CATEGORY.get(ctype, "other")
    return {"type": ctype, "scope": scope, "breaking": bool(m.group(3)) or breaking_footer,
            "description": m.group(4).strip(), "category": category, "reverts": reverts}


def semver_key(tag: str) -> tuple | None:
    """按语义化版本排序用的键：预发布排在同号正式版之前；不是版本 tag 时返回 None。"""
    m = SEMVER_TAG_RE.match(tag)
    if not m:
        return None
    pre = m.group(5)
    ids = tuple((0, int(x), "") if x.isdigit() else (1, 0, x) for x in pre.split(".")) if pre else ()
    return int(m.group(2)), int(m.group(3)), int(m.group(4)), 0 if pre else 1, ids


def suggest_bump(last_tag: str, entries: dict, breaking: list, base: str = "") -> tuple[str, str]:
    """返回 (建议的升级级别, 建议的版本号)。没有可发布的改动时返回 ("", "")。

    没有 tag 时，以版本号文件里的版本（base）为起点；两者都没有时建议首个版本 0.1.0。"""
    if not breaking and not any(entries[c] for c in CATEGORIES if c != "other"):
        return "", ""
    m = SEMVER_TAG_RE.match(last_tag or "") or SEMVER_TAG_RE.match(base or "")
    if m:
        prefix = m.group(1) if last_tag else "v"
        major, minor, patch = int(m.group(2)), int(m.group(3)), int(m.group(4))
        if m.group(5):  # 上一个是预发布（如 v1.1.0-rc.1）：建议定稿成同号正式版
            return "release", f"{prefix}{major}.{minor}.{patch}"
    if breaking:
        bump = "minor" if m and major == 0 else "major"  # 0.x 阶段破坏性改动只升次版本号
    elif entries["added"]:
        bump = "minor"
    else:
        bump = "patch"
    if not m:
        return (bump if bump != "major" else "minor"), "v0.1.0"
    if bump == "major":
        major, minor, patch = major + 1, 0, 0
    elif bump == "minor":
        minor, patch = minor + 1, 0
    else:
        patch += 1
    return bump, f"{prefix}{major}.{minor}.{patch}"


def project_version(root: Path) -> tuple[str, str]:
    """读项目版本号文件，返回 (版本号, 文件名)；找不到返回 ("", "")。"""
    import tomllib
    pj = root / "package.json"
    if pj.is_file():
        with contextlib.suppress(json.JSONDecodeError, OSError):
            v = json.loads(read(pj)).get("version")
            if v:
                return str(v), "package.json"
    for name, table in (("pyproject.toml", "project"), ("Cargo.toml", "package")):
        p = root / name
        if p.is_file():
            with contextlib.suppress(tomllib.TOMLDecodeError, OSError):
                data = tomllib.loads(read(p)).get(table, {})
                if data.get("version"):
                    return str(data["version"]), name
    vf = root / "VERSION"
    if vf.is_file():
        v = read(vf).strip().splitlines()
        if v and v[0].strip():
            return v[0].strip(), "VERSION"
    # BMad 模块的记录：bmod-<code>/bmod.toml 的 [bmod] version（不看点号开头的目录，那是装好的副本）
    for b in sorted(root.rglob("bmod-*/bmod.toml")):
        parts = b.relative_to(root).parts
        if any(x.startswith(".") for x in parts) or skipped(root, b):
            continue
        with contextlib.suppress(tomllib.TOMLDecodeError, OSError):
            v = tomllib.loads(read(b)).get("bmod", {}).get("version")
            if v:
                return str(v), rel(root, b)
    return "", ""
