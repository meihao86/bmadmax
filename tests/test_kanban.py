"""bmad-max-kanban 扫描脚本的单元测试。

运行：uv run --with pytest --with pyyaml pytest tests/
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "skills/bmad-max/bmad-max-kanban/scripts/kanban.py"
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


def test_gitignore_append_is_idempotent(tmp_path):
    root = git_repo(tmp_path)
    (root / ".gitignore").write_text("node_modules", encoding="utf-8")
    assert kanban.ensure_gitignored(root) == "added"
    assert kanban.ensure_gitignored(root) == "present"
    assert (root / ".gitignore").read_text(encoding="utf-8") == "node_modules\n/kanban.md\n"


def test_gitignore_respects_explicit_unignore(tmp_path):
    root = git_repo(tmp_path)
    (root / ".gitignore").write_text("*.md\n!kanban.md\n", encoding="utf-8")
    assert kanban.ensure_gitignored(root) == "unignored"


def test_gitignore_in_repo_subdirectory(tmp_path):
    sub = git_repo(tmp_path) / "app"
    sub.mkdir()
    assert kanban.ensure_gitignored(sub) == "added"
    assert (sub / ".gitignore").read_text(encoding="utf-8") == "/kanban.md\n"


def test_gitignore_skipped_outside_git(tmp_path, monkeypatch):
    env_dir = tmp_path / "plain"
    env_dir.mkdir()
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    assert kanban.ensure_gitignored(env_dir) == "skipped"
