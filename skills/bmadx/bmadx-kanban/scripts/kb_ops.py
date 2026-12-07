"""看板的线上部分：读 OPS.md 和待提交队列，算出各环境当前版本、未完成的线上待办和暂缓、最近的线上改动，
以及频繁改动的设置、已定版没上线的版本、疑似线上事务的工单。"""

from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

import ops
from kb_common import read
from kb_versions import date_key, semver_key

RECENT_EVENTS = 10  # 最近的线上改动最多列几条
FREQUENT_DAYS = 30  # 「频繁改动」看最近几天
FREQUENT_COUNT = 3  # 同一个设置在这段时间里改了几次算频繁
# 工单标题只说调参数、开关，没提代码：可能是线上的事
SETTING_RE = re.compile(r"(改成|改为|调到|调成|调整为|设为|设置为|打开|关闭|开启|开关|阈值|参数|配置项|\bset\b|\btoggle\b"
                        r"|\benable\b|\bdisable\b)", re.IGNORECASE)
CODE_RE = re.compile(r"(代码|默认值|接口|页面|组件|函数|测试|重构|实现|\bcode\b|\bdefault\b|\bapi\b|\brefactor\b)",
                     re.IGNORECASE)
DEPLOY_RE = re.compile(r"(上线|部署|发布到|deploy)", re.IGNORECASE)
ROLLBACK_RE = re.compile(r"(回退|回滚|rollback|roll back)", re.IGNORECASE)
OPEN_COLUMNS = ("blocked", "in_progress", "ready_to_start", "ready_to_refine", "to_accept")
# bmadx-install 写进 AGENTS.md 的规则区块：里面本来就有「上线」「回退」这些字，检查命令时要跳过
MANAGED_BLOCK_RE = re.compile(r"<!--\s*(bmadx|bmad-max):glossary\s*-->.*?<!--\s*/\1:glossary\s*-->", re.DOTALL)


def parse_time(s: str) -> dt.datetime | None:
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(s.strip(), fmt)
        except ValueError:
            continue
    return None


def version_key(v: str, scheme: str = "") -> tuple | None:
    """把版本号换成可比较的键：日期版本和语义化版本各成一类，不跨类比较。两种都说得通的按项目的版本方案。"""
    dk, sk = date_key(v), semver_key(v)
    if dk and sk:
        return ("semver", sk) if scheme == "semver" else ("date", dk)
    if dk:
        return ("date", dk)
    return ("semver", sk) if sk else None


def ops_summary(root: Path, tags: list[str], boards: list, unreleased: dict, today: dt.date | None = None,
                scheme: str = "") -> dict:
    """线上部分的扫描结果。tags 是发布分支上的全部 tag。"""
    today = today or dt.date.today()
    try:
        recs, pending, warns = ops.load_all(root)
    except ops.OpsError as e:
        return {"error": str(e)}
    allrecs = recs + [{**r, "queued": True} for r in pending]
    events = [r for r in allrecs if r["type"] in ops.EVENT_TYPES]
    events.sort(key=lambda r: (parse_time(r["time"]) or dt.datetime.min, r.get("seq", 0)))

    envs: dict[str, dict] = {}
    for r in events:  # 按时间顺序，后面的成功上线或回退覆盖前面的
        if r["type"] in ("上线", "回退") and r["result"].strip().lower() in ops.RESULTS_OK:
            envs[r["env"]] = {"version": r["content"], "since": r["time"], "type": r["type"], "id": r["id"],
                              "line": r.get("line"), "queued": bool(r.get("queued"))}

    not_deployed = {}
    for env, cur in envs.items():
        ck = version_key(cur["version"], scheme)
        if ck:
            newer = [t for t in tags if (k := version_key(t, scheme)) and k[0] == ck[0] and k[1] > ck[1]]
            if newer:
                not_deployed[env] = sorted(newer, key=lambda t: version_key(t, scheme)[1])

    opens = ops.open_items(allrecs)
    todos = []
    for r in opens:
        item = {k: r.get(k) for k in ("id", "type", "content", "reason", "due", "time", "line", "source")}
        due = parse_time(r["due"])
        item["overdue"] = bool(r["type"] == "待办" and due and due.date() < today)
        item["queued"] = bool(r.get("queued"))
        todos.append(item)
    todos.sort(key=lambda x: (not x["overdue"], parse_time(x["due"]) or dt.datetime.max, x["time"]))

    since = dt.datetime.combine(today, dt.time()) - dt.timedelta(days=FREQUENT_DAYS)
    until = dt.datetime.combine(today, dt.time.max)
    groups: dict[tuple, list] = {}
    for r in events:  # 只算成功的改动；失败的尝试不算「改了一次」
        t = parse_time(r["time"])
        if r["type"] == "设置" and t and since <= t <= until and r["result"].strip().lower() in ops.RESULTS_OK:
            groups.setdefault((r["env"], r["object"]), []).append(r)
    frequent = [{"env": e, "object": o, "count": len(rs),
                 "changes": [{"time": r["time"], "content": r["content"], "reason": r["reason"], "id": r["id"],
                              "line": r.get("line"), "queued": bool(r.get("queued"))} for r in rs]}
                for (e, o), rs in groups.items() if len(rs) >= FREQUENT_COUNT]

    agents = root / "AGENTS.md"
    text = MANAGED_BLOCK_RE.sub("", read(agents)) if agents.is_file() else ""
    commands = {"deploy": bool(DEPLOY_RE.search(text)), "rollback": bool(ROLLBACK_RE.search(text))}

    return {
        # 工作区里没有 OPS.md、但发布分支上已经有记录（停在旧的功能分支上）时也算有
        "file": ops.OPS_FILE if (root / ops.OPS_FILE).is_file() or recs else None,
        "count": len(recs),
        "pending": len(pending),
        "envs": envs,
        "not_deployed": not_deployed,
        "open": [t for t in todos if t["type"] == "待办"],
        "deferred": [t for t in todos if t["type"] == "暂缓"],
        "recent": [{k: r.get(k) for k in ("id", "time", "type", "env", "object", "content", "reason", "approved",
                                          "result", "line")}
                   | {"queued": bool(r.get("queued"))} for r in reversed(events[-RECENT_EVENTS:])],
        "frequent_settings": frequent,
        "commands_in_agents": commands,
        "undated_days": unreleased.get("undated_days", []) if isinstance(unreleased, dict) else [],
        "suspect_tickets": suspect_tickets(boards, unreleased),
        "warnings": warns,
    }


def suspect_tickets(boards: list, unreleased: dict) -> list[dict]:
    """疑似线上事务的工单：只做提示，不改分类。"""
    out, seen = [], set()
    for b in boards:
        cols = b.get("columns", {}) if isinstance(b, dict) else {}
        for col in OPEN_COLUMNS:
            for r in cols.get(col, []):
                title = str(r.get("title", ""))
                key = (b.get("container"), r.get("epic"), r.get("ref"))  # 同一个局部编号在不同专项里会重复
                if SETTING_RE.search(title) and not CODE_RE.search(title) and key not in seen:
                    seen.add(key)
                    out.append({"ref": r.get("ref"), "title": title, "column": col, "plan": r.get("plan"),
                                "container": b.get("container"),
                                "why": "标题只说调设置或开关"})
    entries = unreleased.get("entries", {}) if isinstance(unreleased, dict) else {}
    for items in entries.values():
        for e in items:
            if e.get("no_impl") and e.get("ref") and (e.get("file"), e.get("ref")) not in seen:  # 不挂工单的 build 不算
                seen.add((e.get("file"), e.get("ref")))
                out.append({"ref": e.get("ref"), "title": e.get("title"), "plan": e.get("file"),
                            "why": "已验收，但找不到改过产品文件的实现提交"})
    return out
