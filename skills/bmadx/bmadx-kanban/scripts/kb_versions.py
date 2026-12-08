"""版本号：Conventional Commits 解析、版本标签识别与排序、建议下一个版本号、读项目版本号文件。"""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import re
from pathlib import Path

from kb_common import read, rel, skipped

# 语义化版本 tag：v 前缀可有可无，各段不带前导零（SemVer 2.0），可带预发布后缀（如 v1.1.0-rc.1），不认构建元数据（+...）
SEMVER_TAG_RE = re.compile(r"^(v?)(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
                           r"(?:-((?:0|[1-9]\d*|\d*[A-Za-z-][0-9A-Za-z-]*)(?:\.(?:0|[1-9]\d*|\d*[A-Za-z-][0-9A-Za-z-]*))*))?$")
# 日期 tag：v26.12.05 / v26.12.05.1（两位年份，2000–2099 年），旧格式 v2026.12.05 / v2026.12.05.2；
# 月、日固定两位，序号从 1 起、不带前导零
DATE_TAG_RE = re.compile(r"^v?(\d{2}|20\d{2})\.(\d{2})\.(\d{2})(?:\.([1-9]\d*))?$")
SCHEMES = ("date", "semver")
CC_RE = re.compile(r"^(\w+)(?:\(([^)]*)\))?(!)?[:：]\s*(.+)$")
BREAKING_RE = re.compile(r"^BREAKING[ -]CHANGE[:：]", re.MULTILINE)
REVERTS_RE = re.compile(r"This reverts commit ([0-9a-f]{7,40})")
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


def date_key(tag: str) -> tuple[int, int, int, int, int] | None | bool:
    """日期 tag 的排序键 (年, 月, 日, 序号, 格式位)：格式位旧写法 vYYYY 是 0、新写法 vYY 是 1，同一天同序号时旧写法在前
    （接口约定 v2 第 2.2 节，和 bmadops 一致）。新旧两种写法共用序号：比较序号时只看前四位。
    形似日期但日子不存在（v26.13.01、v24.02.30）时返回 False；不像日期时返回 None。"""
    m = DATE_TAG_RE.match(tag)
    if not m:
        return None
    year = int(m.group(1)) + (2000 if len(m.group(1)) == 2 else 0)
    try:
        dt.date(year, int(m.group(2)), int(m.group(3)))
    except ValueError:
        return False
    return year, int(m.group(2)), int(m.group(3)), int(m.group(4) or 0), 0 if len(m.group(1)) == 4 else 1


def classify_tags(tags: list[str], scheme: str = "") -> dict:
    """把 tag 分成日期版本和语义化版本，返回 {scheme, date, semver, bad_dates, warnings}。

    两种都说得通的（如 v20.10.12）按项目设置 version_scheme 归类；没有设置时，有日期标签而没有
    语义化标签就算日期。出现语义化标签后日期定版应停用：生效的方案是 semver，并给出提示。"""
    raw = scheme
    scheme = scheme if scheme in SCHEMES else ""  # 不认识的设置当作没设置，按标签推断
    date_only, semver_only, both, bad = [], [], [], []
    for t in tags:
        dk, sk = date_key(t), semver_key(t)
        if dk is False and scheme != "semver":
            bad.append(t)  # 写错的日期：不当成语义化版本，以免误停日期定版
        elif dk and sk:
            both.append(t)
        elif dk:
            date_only.append(t)
        elif sk:
            semver_only.append(t)
    as_date = scheme == "date" or (not scheme and bool(date_only) and not semver_only)
    dates = date_only + (both if as_date else [])
    semvers = semver_only + ([] if as_date else both)
    effective = "semver" if semvers else ("date" if dates or scheme == "date" else "semver")
    warnings = []
    if bad:
        warnings.append(f"疑似写错的日期标签（日子不存在），已忽略：{', '.join(sorted(bad))}")
    if scheme == "date" and semvers:
        warnings.append(f"已有语义化版本标签（{max(semvers, key=semver_key)}），日期定版应停用："
                        "把 _bmad/config.toml 里 modules.bmadx.version_scheme 改成 semver")
    if raw and raw not in SCHEMES:
        warnings.append(f"modules.bmadx.version_scheme = {raw!r} 不认识，只能是 date 或 semver；已按标签推断")
    if dates and semvers and scheme != "date":
        warnings.append("日期标签和语义化标签混用：待发布从最新的语义化标签算起")
    return {"scheme": effective, "date": dates, "semver": semvers, "bad_dates": bad, "warnings": warnings}


def last_version_tag(cls: dict) -> str:
    """生效方案下最新的版本 tag；没有时返回空串。"""
    if cls["scheme"] == "date":
        return max(cls["date"], key=date_key, default="")
    return max(cls["semver"], key=semver_key, default="")


def next_date_version(last_tag: str, today: dt.date | None = None) -> str:
    """日期方案的下一个版本号：今天还没定过版用 vYY.MM.DD，定过就加序号 .N（新旧写法共用序号）。"""
    today = today or dt.date.today()
    base = f"v{today:%y.%m.%d}"
    dk = date_key(last_tag) if last_tag else None
    if dk and dk[:3] == (today.year, today.month, today.day):
        return f"{base}.{dk[3] + 1}"
    return base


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


def installed_modules(root: Path) -> str:
    """项目里装的 bmadx 和 BMad 版本，如「bmadx 0.3.2 · BMad 7.2.0」；都找不到返回空串。

    读 .claude/skills、.agents/skills 等客户端目录下的 bmod-<code>/bmod.toml。
    各客户端装的版本不一致时，在后面注明其余目录的版本。
    """
    import tomllib
    found: dict[str, dict[str, str]] = {}  # code -> {客户端目录: version}
    for b in sorted(root.glob(".*/skills/bmod-*/bmod.toml")):
        with contextlib.suppress(tomllib.TOMLDecodeError, OSError):
            meta = tomllib.loads(read(b)).get("bmod", {})
            if meta.get("code") and meta.get("version"):
                found.setdefault(str(meta["code"]), {})[b.parts[-4]] = str(meta["version"])
    parts = []
    for code, label in (("bmadx", "bmadx"), ("method", "BMad")):
        by_dir = found.get(code)
        if not by_dir:
            continue
        main = by_dir.get(".claude") or next(iter(by_dir.values()))
        others = [f"{d} 里是 {v}" for d, v in by_dir.items() if v != main]
        parts.append(f"{label} {main}" + (f"（{'，'.join(others)}）" if others else ""))
    return " · ".join(parts)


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


def normalize_tag(tag: str) -> str:
    """接口约定 v2 第 1.2 节第 4 步：没有 v 前缀的补上，其余原样（年份位数保留）。"""
    return tag if tag.startswith("v") else f"v{tag}"
