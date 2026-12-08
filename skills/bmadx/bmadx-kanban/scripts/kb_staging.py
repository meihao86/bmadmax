"""看板的测试环境部分：读 STAGING-LOG.md 和待提交队列，算出测试服务器上各服务当前部署的提交、还没交给定版的「上正式」、
测试环境的待办和暂缓、最近的改动，以及频繁改动的设置、还没定版的日子、疑似测试环境事务的工单。正式环境不归 bmadx，这里不显示。"""

from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

import envlog

RECENT_EVENTS = 10  # 最近的改动最多列几条
FREQUENT_DAYS = 30  # 「频繁改动」看最近几天
FREQUENT_COUNT = 3  # 同一个设置在这段时间里改了几次算频繁
# 工单标题只说调参数、开关，没提代码：可能是测试服务器上的操作，或者该记成「上正式」
SETTING_RE = re.compile(r"(改成|改为|调到|调成|调整为|设为|设置为|打开|关闭|开启|开关|阈值|参数|配置项|\bset\b|\btoggle\b"
                        r"|\benable\b|\bdisable\b)", re.IGNORECASE)
CODE_RE = re.compile(r"(代码|默认值|接口|页面|组件|函数|测试|重构|实现|\bcode\b|\bdefault\b|\bapi\b|\brefactor\b)",
                     re.IGNORECASE)
OPEN_COLUMNS = ("blocked", "in_progress", "ready_to_start", "ready_to_refine", "to_accept")


def parse_time(s: str) -> dt.datetime | None:
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(s.strip(), fmt)
        except ValueError:
            continue
    return None


def ok(r: dict) -> bool:
    return r["result"].strip().lower() in envlog.RESULTS_OK


def brief(r: dict, *keys: str) -> dict:
    return {k: r.get(k) for k in ("id", "time", "type", *keys, "line")} | {"queued": bool(r.get("queued"))}


def staging_summary(root: Path, boards: list, unreleased: dict, today: dt.date | None = None) -> dict:
    """测试环境部分的扫描结果。"""
    today = today or dt.date.today()
    try:
        recs, pending, warns = envlog.load_all(root)
    except envlog.OpsError as e:
        return {"error": str(e)}
    allrecs = recs + [{**r, "queued": True} for r in pending]
    corrected = envlog.corrected_ids(allrecs)
    events = [r for r in allrecs if r["type"] in envlog.EVENT_TYPES]
    events.sort(key=lambda r: (parse_time(r["time"]) or dt.datetime.min, r.get("seq", 0)))

    services: dict[str, dict] = {}
    for r in events:  # 按时间顺序，后面成功的部署或回退覆盖前面的；被更正的不算
        if r["type"] in ("部署", "回退") and ok(r) and r["id"] not in corrected:
            services[r["object"]] = brief(r, "content")

    todos, promote = [], []
    for r in envlog.open_items(allrecs):
        if r["type"] == "上正式":
            promote.append(brief(r, "object", "content", "reason") | {"corrected": r["id"] in corrected})
            continue
        item = brief(r, "content", "reason", "due", "source")
        due = parse_time(r["due"])
        item["overdue"] = bool(r["type"] == "待办" and due and due.date() < today)
        todos.append(item)
    todos.sort(key=lambda x: (not x["overdue"], parse_time(x["due"]) or dt.datetime.max, x["time"]))
    promote.sort(key=lambda x: x["time"])

    since = dt.datetime.combine(today, dt.time()) - dt.timedelta(days=FREQUENT_DAYS)
    until = dt.datetime.combine(today, dt.time.max)
    groups: dict[str, list] = {}
    for r in events:  # 只算成功的改动；失败的尝试不算「改了一次」
        t = parse_time(r["time"])
        if r["type"] == "设置" and t and since <= t <= until and ok(r) and r["id"] not in corrected:
            groups.setdefault(r["object"], []).append(r)
    frequent = [{"object": o, "count": len(rs), "changes": [brief(r, "content", "reason") for r in rs]}
                for o, rs in groups.items() if len(rs) >= FREQUENT_COUNT]

    return {
        # 工作区里没有 STAGING-LOG.md、但发布分支上已经有记录（停在旧的功能分支上）时也算有
        "file": envlog.LOG_FILE if (root / envlog.LOG_FILE).is_file() or recs else None,
        "count": len(recs),
        "pending": len(pending),
        "services": services,
        "promote": promote,
        "open": [t for t in todos if t["type"] == "待办"],
        "deferred": [t for t in todos if t["type"] == "暂缓"],
        "recent": [brief(r, "object", "content", "reason", "result", "ref") | {"corrected": r["id"] in corrected}
                   for r in reversed(events[-RECENT_EVENTS:])],
        "frequent_settings": frequent,
        "undated_days": unreleased.get("undated_days", []) if isinstance(unreleased, dict) else [],
        "suspect_tickets": suspect_tickets(boards, unreleased),
        "warnings": warns,
    }


def suspect_tickets(boards: list, unreleased: dict) -> list[dict]:
    """疑似测试环境事务的工单：只做提示，不改分类。"""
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
