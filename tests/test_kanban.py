"""bmadx-kanban 扫描脚本的单元测试。

运行：uv run --with pytest --with pyyaml pytest tests/
"""

from __future__ import annotations

import importlib.util
import json
import re
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "skills/bmadx/bmadx-kanban/scripts/kanban.py"
spec = importlib.util.spec_from_file_location("kanban", SCRIPT)
kanban = importlib.util.module_from_spec(spec)
spec.loader.exec_module(kanban)

AUTO = f"{kanban.BEGIN} x -->\nnew\n{kanban.END} -->"


# ---------- merge_auto：只换 AUTO 区，手写内容原样保留 ----------

def test_merge_keeps_handwritten_text():
    old = f"# 看板\n## 我的备注\nMY NOTE\n{kanban.BEGIN} x -->\nold\n{kanban.END} -->\nTAIL\n"
    out = kanban.merge_auto(old, AUTO, "p")
    assert "MY NOTE" in out and "TAIL" in out
    assert "old" not in out
    assert out.count("new") == 1


def test_merge_new_file_has_title_and_notes_area():
    out = kanban.merge_auto(None, AUTO, "demo")
    assert out.startswith("# 看板 · demo\n")
    assert "## 我的备注" in out and AUTO in out


@pytest.mark.parametrize("old", [
    "no markers\n",
    f"{kanban.BEGIN} -->\n{kanban.BEGIN} -->\n{kanban.END} -->\n",
    f"{kanban.END} -->\n{kanban.BEGIN} -->\n",
])
def test_merge_rejects_unpaired_markers(old):
    with pytest.raises(ValueError):
        kanban.merge_auto(old, AUTO, "p")


def test_merge_tolerates_bom():
    old = f"﻿# t\n{kanban.BEGIN} -->\nold\n{kanban.END} -->\n"
    assert "old" not in kanban.merge_auto(old, AUTO, "p")


# ---------- board：tickets.py 输出归列 ----------

def row(ref, **kw):
    base = {"ref": ref, "epic": "epic-a", "id": int(ref.split(".")[1]), "title": ref, "status": "", "state": "planned"}
    base.update(kw)
    return base


def test_board_columns_and_counts():
    built = row("1.1", status="built", state="review")
    doing = row("1.2", status="in-progress", state="in-progress")
    old_done = row("1.3", status="done", state="done")
    new_done = row("1.4", status="done", state="done")
    dropped = row("1.5", status="dropped", state="dropped")
    nxt = {"in_progress": [built, doing], "blocked": [], "ready_to_start": [], "ready_to_refine": []}
    st = {"tickets": [built, doing, old_done, new_done, dropped],
          "epics": [{"slug": "epic-a", "id": 1, "refined": False, "status": ""},
                    {"slug": "epic-b", "id": 2, "refined": False, "status": "done"}]}
    plans = {("epic-a", "3"): {"path": "p3", "mtime": 1}, ("epic-a", "4"): {"path": "p4", "mtime": 2}}
    b = kanban.board(nxt, st, plans)
    cols = b["columns"]
    assert [r["ref"] for r in cols["to_accept"]] == ["1.1"]
    assert [r["ref"] for r in cols["in_progress"]] == ["1.2"]
    assert [r["ref"] for r in cols["recent_done"]] == ["1.4", "1.3"]
    assert cols["unrefined_epics"] == [{"epic": "epic-a", "id": 1}]
    assert b["counts"]["done"] == 2 and b["counts"]["dropped"] == 1 and b["counts"]["total"] == 5


def test_board_recent_done_uses_file_stem_when_no_id():
    a = {"ref": "bug-x.md", "epic": "backlog", "id": None, "file": "bug-x.md", "state": "done", "status": "done"}
    b_ = {"ref": "bug-y.md", "epic": "backlog", "id": None, "file": "bug-y.md", "state": "done", "status": "done"}
    plans = {("backlog", "bug-x"): {"path": "x", "mtime": 1}, ("backlog", "bug-y"): {"path": "y", "mtime": 5}}
    out = kanban.board({}, {"tickets": [a, b_]}, plans)
    assert [r["ref"] for r in out["columns"]["recent_done"]] == ["bug-y.md", "bug-x.md"]
    assert out["columns"]["recent_done"][0]["plan"] == "y"


def test_board_status_error_and_next_fallback():
    assert kanban.board({}, {"error": "boom"}, {}) == {"error": "boom"}
    rows = [row("1.1", status="in-progress", state="in-progress"), row("1.2", unknown="which?"),
            row("1.3", refine=True), row("1.4")]
    out = kanban.board({"error": "store is jira"}, {"tickets": rows, "store": "jira"}, {})
    cols = out["columns"]
    assert out["approximate"] == "store is jira"
    assert [r["ref"] for r in cols["in_progress"]] == ["1.1"]
    assert [r["ref"] for r in cols["blocked"]] == ["1.2"]
    assert [r["ref"] for r in cols["ready_to_refine"]] == ["1.3"]
    assert [r["ref"] for r in cols["ready_to_start"]] == ["1.4"]


# ---------- collect：文件分类与解析 ----------

def write(root: Path, rel: str, text: str) -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def test_collect_parses_each_source(tmp_path):
    files = [
        write(tmp_path, "out/i/epic-a/epic-a.md",
              "﻿---\ntype: epic\ntitle: A\n---\n# A\n\n## Notes\n\n- Open question: top\n\n"
              "### Later\n\n- Assumption (x): nested\n\n```\n# not a heading\n```\n- Unknown: after fence\n\n## Other\n- Open question: outside\n"),
        write(tmp_path, "out/i/plan-adhoc.md",
              "---\nstatus: built\ndeferred: just one string\n---\n## Code Review\n- [ ] [Review][Patch] fix me\n"
              "- [x] [Review][Defer] done\n\n## Implementation Notes\n\n- a\n- b\n"),
        write(tmp_path, "out/i/deferred-work.md", "## Deferred from: 手动记录 (2026-01-01)\n\n- first\n  continued\n"),
        write(tmp_path, "out/i/research-x/.memlog.md", "---\nt: 1\n---\n- (question) research q\n"),
        write(tmp_path, "out/party-mode/memories/installed/.memlog.md", "---\nt: 1\n---\n- (question) party q\n"),
        write(tmp_path, "out/i/.memlog.md", "---\nt: 1\n---\n- (assumption) real one\n"),
    ]
    items = kanban.collect(tmp_path, files)
    notes = {(n["kind"], n["text"]) for n in items["notes"]}
    assert notes == {("Open question", "top"), ("Assumption", "nested"), ("Unknown", "after fence")}
    assert [r["text"] for r in items["plan_reviews"]] == ["fix me"]
    assert items["plan_deferred"][0]["item"] == "just one string"
    assert items["plan_notes"][0]["entries"] == 2
    assert items["deferred_work"][0]["text"] == "first continued"
    assert [m["text"] for m in items["memlog"]] == ["real one"]


def test_collect_epic_retrospective(tmp_path):
    f = write(tmp_path, "out/i/epic-a/epic-a-retrospective.md",
              "---\nverdict: accepted-with-open-items\n---\n## Findings\n\n- cache drift — defer: later\n- ok — fix now\n\n"
              "## Action items\n\n- add tests\n\n## Open questions\n\n- who owns X?\n")
    retro = kanban.collect(tmp_path, [f])["epic_retrospectives"][0]
    assert retro["verdict"] == "accepted-with-open-items"
    assert {s["heading"] for s in retro["sections"]} == {"Action items", "Open questions"}
    assert [d["text"] for d in retro["deferred_findings"]] == ["- cache drift — defer: later"]


def test_dates_in_frontmatter_serialize(tmp_path):
    f = write(tmp_path, "out/i/epic-a/epic-a.md", "---\ntype: epic\ntitle: 2026-01-01\n---\n## Notes\n- Decision: x\n")
    json.dumps(kanban.collect(tmp_path, [f]), default=str)


# ---------- ensure_gitignored ----------

def git_repo(path: Path) -> Path:
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    return path


def test_gitignore_uses_local_exclude_and_is_idempotent(tmp_path):
    root = git_repo(tmp_path)
    (root / ".gitignore").write_text("node_modules", encoding="utf-8")
    assert kanban.ensure_gitignored(root) == "added"
    assert kanban.ensure_gitignored(root) == "present"
    assert (root / ".gitignore").read_text(encoding="utf-8") == "node_modules"  # 受版本管理的文件不动
    assert (root / ".git/info/exclude").read_text(encoding="utf-8").endswith("/kanban.md\n")
    status = subprocess.run(["git", "-C", str(root), "status", "--porcelain"], check=True, capture_output=True, text=True).stdout
    (root / "kanban.md").write_text("x", encoding="utf-8")
    status2 = subprocess.run(["git", "-C", str(root), "status", "--porcelain"], check=True, capture_output=True, text=True).stdout
    assert status == status2


def test_gitignore_respects_explicit_unignore(tmp_path):
    root = git_repo(tmp_path)
    (root / ".gitignore").write_text("*.md\n!kanban.md\n", encoding="utf-8")
    assert kanban.ensure_gitignored(root) == "unignored"


def test_gitignore_in_repo_subdirectory(tmp_path):
    sub = git_repo(tmp_path) / "app"
    sub.mkdir()
    assert kanban.ensure_gitignored(sub) == "added"
    assert "/app/kanban.md" in (tmp_path / ".git/info/exclude").read_text(encoding="utf-8")
    assert kanban.ensure_gitignored(sub) == "present"


def test_gitignore_skipped_outside_git(tmp_path, monkeypatch):
    env_dir = tmp_path / "plain"
    env_dir.mkdir()
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    assert kanban.ensure_gitignored(env_dir) == "skipped"


# ---------- 待发布：提交解析、版本建议、按 tag 收集 ----------

@pytest.mark.parametrize("subject,body,expect", [
    ("feat(api): 新增导出", "", ("feat", "added", False)),
    ("fix: 修复空指针", "", ("fix", "fixed", False)),
    ("feat!: 改接口", "", ("feat", "added", True)),
    ("refactor: x", "BREAKING CHANGE: 去掉旧参数", ("refactor", "changed", True)),
    ("docs: 改文档", "", ("docs", "other", False)),
    ("随手改了点东西", "", ("", "other", False)),
])
def test_parse_commit(subject, body, expect):
    c = kanban.parse_commit(subject, body)
    assert (c["type"], c["category"], c["breaking"]) == expect


def entries(**kw):
    e = {c: [] for c in kanban.CATEGORIES}
    for k, v in kw.items():
        e[k] = [{}] * v
    return e


@pytest.mark.parametrize("tag,ents,breaking,expect", [
    ("v1.2.3", entries(fixed=1), [], ("patch", "v1.2.4")),
    ("v1.2.3", entries(added=1, fixed=2), [], ("minor", "v1.3.0")),
    ("v1.2.3", entries(changed=1), [{}], ("major", "v2.0.0")),
    ("0.4.1", entries(changed=1), [{}], ("minor", "0.5.0")),
    ("", entries(added=1), [], ("minor", "v0.1.0")),
    ("v1.0.0", entries(other=3), [], ("", "")),
])
def test_suggest_bump(tag, ents, breaking, expect):
    assert kanban.suggest_bump(tag, ents, breaking) == expect


def commit_all(root: Path, msg: str, body: str = ""):
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
    args = ["-m", msg] + (["-m", body] if body else [])
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", *args],
                   check=True)


def tag(root: Path, name: str):
    subprocess.run(["git", "-C", str(root), "tag", name], check=True)


def plan(root: Path, rel: str, title: str, status: str, ptype: str = "feature", ticket: str = "1") -> Path:
    t = f"ticket: '{ticket}'\n" if ticket else ""
    return write(root, rel, f"---\ntitle: {title}\ntype: {ptype}\n{t}status: {status}\n---\n")


def set_status(p: Path, status: str):
    text = p.read_text(encoding="utf-8")
    p.write_text(re.sub(r"status: \w[\w-]*", f"status: {status}", text, count=1), encoding="utf-8")


def titles(u: dict) -> dict:
    return {c: sorted(e["title"] for e in u["entries"][c]) for c in kanban.CATEGORIES if u["entries"][c]}


P = "_bmad-output/i/epic-a/tickets/"


def test_unreleased_follows_bmad_lifecycle(tmp_path):
    root = git_repo(tmp_path)
    out = root / "_bmad-output"
    # 上一版之前：A 构建完成（代码和 plan 一起提交），已 done；B 构建完成但没验收
    a = plan(root, P + "story-a-plan.md", "A 功能", "built", ticket="1")
    write(root, "src/a.py", "a = 1\n")
    commit_all(root, "feat: A")
    set_status(a, "done")
    commit_all(root, "chore: mark A done")
    b = plan(root, P + "story-b-plan.md", "B 功能", "built", ticket="2")
    write(root, "src/b.py", "b = 1\n")
    commit_all(root, "feat: B")
    tag(root, "v1.0.0")
    # 上一版之后：B 才被标 done（代码早已随 v1.0.0 发出）
    set_status(b, "done")
    commit_all(root, "chore: mark B done")
    # 新功能 C：构建后验收
    c = plan(root, P + "story-c-plan.md", "C 功能", "built", ticket="3")
    write(root, "src/c.py", "c = 1\n")
    commit_all(root, "feat: C")
    set_status(c, "done")
    commit_all(root, "chore: mark C done")
    # 没验收的 D：不进本版，它的提交也不另算
    plan(root, P + "story-d-plan.md", "D 功能", "built", ticket="4")
    write(root, "src/d.py", "d = 1\n")
    commit_all(root, "feat: D")
    # 不挂工单的 build：停在 built 也算可发布
    plan(root, "_bmad-output/i/plan-fix-login.md", "修登录", "built", ptype="bugfix", ticket="")
    write(root, "src/login.py", "x = 1\n")
    commit_all(root, "fix: 登录")
    # 普通提交
    write(root, "src/core.py", "y = 1\n")
    commit_all(root, "fix(core): 修复计算")
    write(root, "docs/test-plan.md", "测试计划\n")  # 产出目录外、名字像 plan 的文件不影响
    commit_all(root, "docs: 测试计划")
    u = kanban.unreleased(root, out)
    assert u["last_tag"] == "v1.0.0"
    assert titles(u) == {"added": ["B 功能", "C 功能"], "fixed": ["修复计算", "修登录"], "other": ["测试计划"]}
    by_title = {e["title"]: e for c in kanban.CATEGORIES for e in u["entries"][c]}
    assert by_title["B 功能"].get("shipped_earlier") is True
    assert "shipped_earlier" not in by_title["C 功能"]
    assert u["suggested_bump"] == "minor" and u["suggested_version"] == "v1.1.0"
    # 流程外改动：只有不带 plan 的普通提交，最新的在前；标 done 等只改产出目录的提交不算
    assert [x["subject"] for x in u["off_flow"]] == ["docs: 测试计划", "fix(core): 修复计算"]
    assert u["off_flow"][1]["files"] == ["src/core.py"] and u["off_flow_total"] == 2


def test_unreleased_breaking_through_plan_commit(tmp_path):
    root = git_repo(tmp_path)
    write(root, "src/x.py", "x\n")
    commit_all(root, "feat: init")
    tag(root, "v1.0.0")
    plan(root, P + "story-api-plan.md", "改接口", "done", ticket="1")
    write(root, "src/api.py", "v2\n")
    commit_all(root, "feat!: 改接口")
    u = kanban.unreleased(root, root / "_bmad-output")
    assert [e["title"] for e in u["breaking"]] == ["改接口"]
    assert u["suggested_version"] == "v2.0.0"


def test_unreleased_picks_reachable_highest_tag(tmp_path):
    root = git_repo(tmp_path)
    write(root, "a", "1\n")
    commit_all(root, "feat: a")
    tag(root, "v1.9.0")
    write(root, "a", "2\n")
    commit_all(root, "feat: b")
    tag(root, "v1.10.0")
    subprocess.run(["git", "-C", str(root), "checkout", "-q", "-b", "other"], check=True)
    write(root, "a", "3\n")
    commit_all(root, "feat: other")
    tag(root, "v9.0.0")
    subprocess.run(["git", "-C", str(root), "checkout", "-q", "-"], check=True)
    write(root, "a", "4\n")
    commit_all(root, "fix: x")
    u = kanban.unreleased(root, root / "_bmad-output")
    assert u["last_tag"] == "v1.10.0"
    assert titles(u) == {"fixed": ["x"]}
    assert u["suggested_version"] == "v1.10.1"


def test_unreleased_project_in_repo_subdirectory(tmp_path):
    repo = git_repo(tmp_path)
    root = repo / "app"
    plan(root, P + "story-a-plan.md", "旧功能", "done")
    write(root, "src/a.py", "1\n")
    write(repo, "other/z.py", "z\n")
    commit_all(repo, "feat: 旧功能")
    tag(repo, "v1.0.0")
    write(repo, "other/z.py", "zz\n")  # 项目目录外的改动不算
    commit_all(repo, "feat: 别的项目")
    u = kanban.unreleased(root, root / "_bmad-output")
    assert u["count"] == 0 and u["suggested_version"] == ""


def test_unreleased_moved_plan_and_chinese_path(tmp_path):
    root = git_repo(tmp_path)
    old = plan(root, "_bmad-output/i/epic-旧/tickets/story-中文-plan.md", "中文功能", "done")
    write(root, "src/a.py", "1\n")
    commit_all(root, "feat: 中文功能")
    tag(root, "v1.0.0")
    new_dir = root / "_bmad-output/i/epic-新/tickets"
    new_dir.mkdir(parents=True)
    subprocess.run(["git", "-C", str(root), "mv", str(old), str(new_dir / old.name)], check=True)
    commit_all(root, "chore: 移动 epic")
    c = plan(root, P + "story-新-plan.md", "新功能", "done", ticket="2")
    write(root, "src/b.py", "2\n")
    commit_all(root, "feat: 新功能")
    assert c.exists()
    u = kanban.unreleased(root, root / "_bmad-output")
    assert titles(u) == {"added": ["新功能"]}  # 移动过的旧 plan 不重列，中文路径的提交不重复计入


def test_unreleased_revert_pairs_cancel(tmp_path):
    root = git_repo(tmp_path)
    write(root, "a", "1\n")
    commit_all(root, "feat: base")
    tag(root, "v1.0.0")
    write(root, "b", "1\n")
    commit_all(root, "feat: 试验功能")
    sha = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True,
                         check=True).stdout.strip()
    (root / "b").unlink()
    commit_all(root, 'Revert "feat: 试验功能"', f"This reverts commit {sha}.")
    write(root, "c", "1\n")
    commit_all(root, "fix(security): 修复注入")
    u = kanban.unreleased(root, root / "_bmad-output")
    assert titles(u) == {"security": ["修复注入"]}


def test_unreleased_tracker_done_and_base_version(tmp_path):
    root = git_repo(tmp_path)
    write(root, "package.json", '{"version": "2.3.0"}')
    p = plan(root, P + "story-a-plan.md", "看板里已完成", "built", ticket="1")
    write(root, "src/a.py", "1\n")
    commit_all(root, "feat: a")
    u = kanban.unreleased(root, root / "_bmad-output", done_plans={kanban.rel(root, p)})
    assert titles(u) == {"added": ["看板里已完成"]}
    assert u["first_release"] and u["base_version"] == "2.3.0" and u["suggested_version"] == "v2.4.0"


@pytest.mark.parametrize("subject,body,expect", [
    ("feat：全角冒号", "", ("feat", "added", False)),
    ('Revert "feat: x"', "This reverts commit abcdef1.", ("revert", "removed", False)),
    ("fix: 提到 BREAKING CHANGE 一词", "正文里随口提到 BREAKING CHANGE", ("fix", "fixed", False)),
    ("fix: x", "BREAKING CHANGE: 真的破坏", ("fix", "fixed", True)),
])
def test_parse_commit_edge_cases(subject, body, expect):
    c = kanban.parse_commit(subject, body)
    assert (c["type"], c["category"], c["breaking"]) == expect


def test_unreleased_outside_git(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    d = tmp_path / "plain"
    d.mkdir()
    assert "error" in kanban.unreleased(d, d / "_bmad-output")


# ---------- 项目记忆与 Claude Code 本机记忆 ----------

def test_project_memory_lists_entries(tmp_path):
    out = tmp_path / "_bmad-output"
    out.mkdir()
    assert kanban.project_memory(tmp_path, out) is None
    (out / ".memlog.md").write_text(
        "---\ntopic: 项目记忆\n---\n\n- (decision by user) 先做网页端\n- (question) 要不要发票？\n- 无标签条目\n",
        encoding="utf-8")
    pm = kanban.project_memory(tmp_path, out)
    assert pm["file"] == "_bmad-output/.memlog.md" and pm["count"] == 3
    assert [(e["kind"], e["text"], e["line"]) for e in pm["entries"]] == [
        ("decision", "先做网页端", 5), ("question", "要不要发票？", 6), ("", "无标签条目", 7)]


def test_claude_memory_found_by_encoded_path(tmp_path, monkeypatch):
    cfg = tmp_path / "cfg"
    proj = tmp_path / "my.proj"
    proj.mkdir()
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(cfg))
    assert kanban.claude_memory(proj) is None
    d = cfg / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(proj)) / "memory"
    d.mkdir(parents=True)
    (d / "MEMORY.md").write_text("- [a](a.md)\n", encoding="utf-8")
    (d / "a.md").write_text("---\nname: restore-plan\ndescription: 恢复方案\nmetadata:\n  type: project\n---\nbody\n",
                            encoding="utf-8")
    cm = kanban.claude_memory(proj)
    assert cm["dir"] == str(d)
    assert [(i["name"], i["description"], i["type"]) for i in cm["items"]] == [("restore-plan", "恢复方案", "project")]


def test_claude_memory_shared_by_repo_subdirectory(tmp_path, monkeypatch):
    cfg = tmp_path / "cfg"
    repo = git_repo(tmp_path / "repo")
    sub = repo / "app"
    sub.mkdir()
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(cfg))
    d = cfg / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(repo.resolve())) / "memory"
    d.mkdir(parents=True)
    assert kanban.claude_memory(sub)["dir"] == str(d)


def test_project_memory_keeps_author(tmp_path):
    out = tmp_path / "_bmad-output"
    out.mkdir()
    (out / ".memlog.md").write_text(
        "---\ntopic: t\n---\n\n- (decision by ai) 用 Decimal；考虑过：整数分\n- (by user) 只有作者\n- (fact) 无作者\n",
        encoding="utf-8")
    es = kanban.project_memory(tmp_path, out)["entries"]
    assert [(e["kind"], e["by"]) for e in es] == [("decision", "ai"), ("", "user"), ("fact", "")]


def test_collect_plan_unsettled_and_notes_text(tmp_path):
    plan = tmp_path / "story-x-plan.md"
    plan.write_text(
        "---\nstatus: built\nticket: '1.2'\n---\n\n## Implementation Notes\n\n- 决定：缓存放内存\n\n"
        "## Review Triage Log\n\n<!-- verdict counts (high/medium/low/false/maybe-false) -->\n"
        "### Pass 1 — high: 0, medium: 1, low: 0, false: 2, maybe-false: 1\n"
        "- maybe-false: 并发写可能丢数据；要查锁是否覆盖 save() · route: defer\n"
        "- false: 空指针；调用方已判空\n"
        "| 2 | maybe-false | 时区换算 | 要查服务器 TZ |\n",
        encoding="utf-8")
    out = kanban.collect(tmp_path, [plan])
    assert [u["line"] for u in out["plan_unsettled"]] == [14, 16]
    assert out["plan_unsettled"][0]["ticket"] == "1.2"
    assert "缓存放内存" in out["plan_notes"][0]["text"]


# ---------- 按 codex 审查补的回归测试 ----------

def head(root: Path) -> str:
    return subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True,
                          check=True).stdout.strip()


def flags_of(u: dict) -> dict:
    return {e["title"]: {k for k in ("shipped_earlier", "no_impl", "rework", "plan_deleted") if e.get(k)}
            for c in kanban.CATEGORIES for e in u["entries"][c]}


def base_repo(tmp_path: Path, tag_name: str = "v1.0.0") -> Path:
    root = git_repo(tmp_path)
    write(root, "a", "1\n")
    commit_all(root, "feat: base")
    tag(root, tag_name)
    return root


def test_unreleased_breaking_from_unaccepted_plan(tmp_path):
    root = base_repo(tmp_path)
    plan(root, P + "story-x-plan.md", "X", "built")
    write(root, "src/x.py", "1\n")
    commit_all(root, "feat!: 改接口")
    write(root, "src/y.py", "1\n")
    commit_all(root, "fix: 其他")
    u = kanban.unreleased(root, root / "_bmad-output")
    assert titles(u) == {"fixed": ["其他"]}  # 未验收的工单不进普通条目
    assert [(b["title"], b.get("unaccepted")) for b in u["breaking"]] == [("改接口", True)]  # 但破坏性变更不漏
    assert u["suggested_bump"] == "major"


def test_unreleased_ignored_output_dir_lists_commits_once(tmp_path):
    root = git_repo(tmp_path)
    write(root, ".gitignore", "_bmad-output/\n")
    write(root, "a", "1\n")
    commit_all(root, "feat: base")
    tag(root, "v1.0.0")
    plan(root, P + "story-y-plan.md", "Y", "done")
    write(root, "src/y.py", "1\n")
    commit_all(root, "feat: Y 功能")
    u = kanban.unreleased(root, root / "_bmad-output")
    assert titles(u) == {"added": ["Y 功能"]} and flags_of(u) == {"Y 功能": set()}
    assert [p["title"] for p in u["untracked_plans"]] == ["Y"] and u["warnings"]


def test_unreleased_plan_without_impl_is_not_shipped_earlier(tmp_path):
    root = base_repo(tmp_path)
    plan(root, "_bmad-output/i/plan-z.md", "Z", "built", ticket="")
    commit_all(root, "docs: 只有 plan")
    assert flags_of(kanban.unreleased(root, root / "_bmad-output")) == {"Z": {"no_impl"}}


def test_unreleased_deleted_plan_keeps_commit(tmp_path):
    root = base_repo(tmp_path)
    p = plan(root, P + "story-d-plan.md", "D", "done")
    write(root, "src/d.py", "1\n")
    commit_all(root, "feat!: D 改协议")
    p.unlink()
    commit_all(root, "chore: 清理 plan")
    u = kanban.unreleased(root, root / "_bmad-output")
    assert titles(u) == {"added": ["D 改协议"]} and [b["title"] for b in u["breaking"]] == ["D 改协议"]
    assert flags_of(u)["D 改协议"] == {"plan_deleted"}
    assert u["off_flow"] == []  # 走过流程的提交不算流程外


def test_unreleased_revert_of_revert_restores(tmp_path):
    root = base_repo(tmp_path)
    write(root, "b", "1\n")
    commit_all(root, "feat: 功能B")
    s1 = head(root)
    (root / "b").unlink()
    commit_all(root, 'Revert "feat: 功能B"', f"This reverts commit {s1}.")
    s2 = head(root)
    write(root, "b", "1\n")
    commit_all(root, 'Revert "Revert "feat: 功能B""', f"This reverts commit {s2}.")
    assert titles(kanban.unreleased(root, root / "_bmad-output")) == {"added": ["功能B"]}


def test_unreleased_picks_highest_tag_across_prefixes(tmp_path):
    root = base_repo(tmp_path)
    write(root, "b", "1\n")
    commit_all(root, "feat: b")
    tag(root, "2.0.0")
    write(root, "c", "1\n")
    commit_all(root, "fix: c")
    u = kanban.unreleased(root, root / "_bmad-output")
    assert u["last_tag"] == "2.0.0" and u["suggested_version"] == "2.0.1"


def test_unreleased_prerelease_tag(tmp_path):
    root = base_repo(tmp_path)
    write(root, "b", "1\n")
    commit_all(root, "feat: b")
    tag(root, "v1.1.0-rc.1")
    write(root, "c", "1\n")
    commit_all(root, "fix: c")
    u = kanban.unreleased(root, root / "_bmad-output")
    assert u["last_tag"] == "v1.1.0-rc.1" and titles(u) == {"fixed": ["c"]}
    assert (u["suggested_bump"], u["suggested_version"]) == ("release", "v1.1.0")


def test_semver_key_order():
    tags = ["v1.0.0", "1.1.0-rc.2", "v1.1.0-rc.10", "1.1.0", "v1.1.0-beta", "x1.2.0", "v1.2.0+build"]
    valid = sorted((t for t in tags if kanban.semver_key(t)), key=kanban.semver_key)
    assert valid == ["v1.0.0", "v1.1.0-beta", "1.1.0-rc.2", "v1.1.0-rc.10", "1.1.0"]  # SemVer：beta < rc，rc.2 < rc.10


def test_unreleased_output_folder_is_root(tmp_path):
    root = base_repo(tmp_path)
    plan(root, "plan-w.md", "W", "built", ticket="")
    write(root, "src/w.py", "1\n")
    commit_all(root, "feat: W")
    u = kanban.unreleased(root, root)
    assert titles(u) == {"added": ["W"]} and u["entries"]["added"][0]["source"] == "plan"


def test_unreleased_tracker_done_not_repeated_after_release(tmp_path):
    root = git_repo(tmp_path)
    p = plan(root, P + "story-a-plan.md", "A", "built", ticket="1")
    write(root, "src/a.py", "1\n")
    commit_all(root, "feat: a")
    write(root, "CHANGELOG.md", "## [1.0.0]\n### 新增\n- A（工单 1）\n")
    commit_all(root, "chore(release): 发布 v1.0.0")
    tag(root, "v1.0.0")
    done = {kanban.rel(root, p)}  # 外部看板标了 done，本地 plan 仍是 built
    assert titles(kanban.unreleased(root, root / "_bmad-output", done_plans=done)) == {}


def test_unreleased_reports_evil_merge(tmp_path):
    root = base_repo(tmp_path)
    g = ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*g, "checkout", "-qb", "side"], check=True)
    write(root, "s", "1\n")
    commit_all(root, "feat: side")
    subprocess.run([*g, "checkout", "-q", "-"], check=True)
    subprocess.run([*g, "merge", "-q", "--no-ff", "--no-commit", "side"], check=True)
    write(root, "fixup.py", "1\n")  # 合并时另外加的改动
    subprocess.run([*g, "add", "-A"], check=True)
    subprocess.run([*g, "commit", "-qm", "Merge branch side"], check=True)
    u = kanban.unreleased(root, root / "_bmad-output")
    assert titles(u) == {"added": ["side"]}
    assert [(m["subject"], m["files"]) for m in u["merge_changes"]] == [("Merge branch side", ["fixup.py"])]


def test_project_version_reads_bmod_record(tmp_path):
    write(tmp_path, "skills/x/bmod-x/bmod.toml", '[bmod]\ncode = "x"\nversion = "0.3.0"\n')
    write(tmp_path, ".claude/skills/bmod-method/bmod.toml", '[bmod]\nversion = "6.13.0"\n')
    assert kanban.project_version(tmp_path) == ("0.3.0", "skills/x/bmod-x/bmod.toml")


def test_board_to_accept_excludes_tracker_done():
    b = kanban.board({"ready": []}, {"tickets": [row("1.1", status="built", state="done"),
                                                 row("1.2", status="built", state="review")]}, {})
    assert [r["ref"] for r in b["columns"]["to_accept"]] == ["1.2"] and b["counts"]["done"] == 1


def test_plan_index_normalizes_ticket_ids(tmp_path):
    write(tmp_path, "epic-a/tickets/story-x-plan.md", "---\nticket: '001'\nstatus: built\n---\n")
    idx = kanban.plan_index(tmp_path, tmp_path)
    assert kanban.plan_key(row("1.1")) in idx


def test_headings_respect_fence_length():
    lines = ["## A", "````md", "```", "## 示例", "```", "````", "正文", "## B"]
    assert kanban.headings(lines) == {0: (2, "A"), 7: (2, "B")}


def test_plan_reviews_only_inside_code_review(tmp_path):
    p = write(tmp_path, "story-x-plan.md",
              "---\nstatus: built\n---\n## Implementation Notes\n- [ ] [Review][Patch] 笔记里的不算\n"
              "## Code Review\n```\n- [ ] [Review][Patch] 示例\n```\n<!-- - [ ] [Review][Patch] 注释 -->\n"
              "- [ ] [Review][Decision] 真的\n")
    assert [r["text"] for r in kanban.collect(tmp_path, [p])["plan_reviews"]] == ["真的"]


def test_merge_preserves_bom_and_crlf():
    old = "﻿# 看板\r\n## 我的备注\r\nNOTE\r\n<!-- BEGIN AUTO x -->\r\nold\r\n<!-- END AUTO -->\r\nTAIL\r\n"
    out = kanban.merge_auto(old, AUTO, "p")
    assert out.startswith("﻿# 看板\r\n## 我的备注\r\nNOTE\r\n") and out.endswith("-->\r\nTAIL\r\n")
    assert "old" not in out and "\n" not in out.replace("\r\n", "")


def test_merge_ignores_markers_in_code_block():
    old = (f"# t\n```\n{kanban.BEGIN} 示例 -->\n```\n{kanban.BEGIN} x -->\nold\n{kanban.END} -->\n")
    out = kanban.merge_auto(old, AUTO, "p")
    assert "示例" in out and "old" not in out


def test_gitignore_escapes_glob_chars(tmp_path):
    root = git_repo(tmp_path)
    sub = root / "app[old]"
    sub.mkdir()
    write(sub, "kanban.md", "x")
    assert kanban.ensure_gitignored(sub) == "added"
    st = subprocess.run(["git", "-C", str(root), "status", "--porcelain", "--untracked-files=all"],
                        capture_output=True, text=True, check=True).stdout
    assert "kanban.md" not in st


# ---------- CLI：write 的退出码与实际文件状态一致；scan 走真实的 tickets.py ----------

BMAD = Path(__file__).resolve().parents[1] / "_bmad"
needs_bmad = pytest.mark.skipif(not (BMAD / "method/scripts/tickets.py").is_file(),
                                reason="仓库里没有本地安装的 _bmad/（被 git 忽略），跳过集成测试")


def bmad_project(tmp_path: Path) -> Path:
    import shutil
    root = git_repo(tmp_path / "proj")
    shutil.copytree(BMAD, root / "_bmad")
    return root


def cli(root: Path, *args: str, stdin: str = "") -> subprocess.CompletedProcess:
    return subprocess.run(["uv", "run", "-q", str(SCRIPT), *args], check=False, cwd=root, input=stdin,
                          capture_output=True, text=True, timeout=300)


@needs_bmad
def test_cli_write_refuses_tracked_kanban(tmp_path):
    root = bmad_project(tmp_path)
    write(root, "kanban.md", "mine\n")
    subprocess.run(["git", "-C", str(root), "add", "kanban.md"], check=True)
    r = cli(root, "write", "--block", "-", stdin="正文\n")
    assert r.returncode == 3 and (root / "kanban.md").read_text(encoding="utf-8") == "mine\n"


@needs_bmad
def test_cli_write_exclude_failure_changes_nothing(tmp_path):
    root = bmad_project(tmp_path)
    ex = root / ".git/info/exclude"
    ex.unlink(missing_ok=True)
    ex.mkdir()  # 让写忽略规则失败
    r = cli(root, "write", "--block", "-", stdin="正文\n")
    assert r.returncode == 1 and not (root / "kanban.md").exists()


@needs_bmad
def test_cli_scan_with_real_ticket_tree(tmp_path):
    root = bmad_project(tmp_path)
    i = "_bmad-output/initiative-x/"
    write(root, i + "initiative-x.md", "---\ntype: initiative\ntitle: X\n---\n# X\n")
    write(root, i + "tickets/tickets.toml", '[[epic]]\nid = 1\nslug = "epic-a"\ntitle = "A"\n')
    write(root, i + "tickets/epic-a/epic-a.md", "---\ntype: epic\nid: 1\ntitle: A\n---\n# A\n")
    write(root, i + "tickets/epic-a/tickets/tickets.toml",
          '[[entry]]\nid = 1\ntype = "story"\ntitle = "One"\n\n[[entry]]\nid = 2\ntype = "story"\ntitle = "Two"\n')
    write(root, i + "tickets/epic-a/tickets/story-one-plan.md",
          '---\ntitle: One\ntype: feature\nticket: "001"\nstatus: built\n---\n## Code Review\n\n'
          "- [ ] [Review][Patch] 修空指针\n")
    write(root, i + "deferred-work.md", "## Deferred from: 手动记录 (2026-11-28)\n\n- 多币种\n")
    r = cli(root, "scan")
    assert r.returncode == 0, r.stderr
    init = json.loads(r.stdout)["initiatives"][0]
    cols = init["board"]["columns"]
    assert [(x["ref"], x["plan"].endswith("story-one-plan.md")) for x in cols["to_accept"]] == [("1.1", True)]
    assert [x["ref"] for x in cols["ready_to_start"]] == ["1.2"]
    assert [x["text"] for x in init["items"]["plan_reviews"]] == ["修空指针"]
    assert [x["text"] for x in init["items"]["deferred_work"]] == ["多币种"]


def test_unreleased_revert_with_abbreviated_sha(tmp_path):
    root = base_repo(tmp_path)
    write(root, "b", "1\n")
    commit_all(root, "feat: 试验")
    s1 = head(root)
    (root / "b").unlink()
    commit_all(root, 'Revert "feat: 试验"', f"This reverts commit {s1[:10]}.")
    assert titles(kanban.unreleased(root, root / "_bmad-output")) == {}
