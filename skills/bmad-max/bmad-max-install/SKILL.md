---
name: bmad-max-install
description: 一键为当前项目装好 BMAD：初始化 git、安装 core-tools 与 method 两组 skills 和 bmad-max-kanban 看板技能，把实现子代理固定为 sonnet 模型、中档思考程度，写入中文术语与记录约定，最后执行 bmad setup。用户输入 /bmad-max-install 或说「bmad-max-install」「一键装 bmad」时使用。
disable-model-invocation: true
---

# bmad-max-install

本技能装在全局，在项目里运行；下面装的 skills 都只装进当前项目。

在**当前工作目录**依次完成下面 7 步。每步先检查再做，已完成的跳过并如实汇报，任何一步失败立即停下报告原因，不要硬往下走。

## 1. Git 初始化

运行 `git rev-parse --is-inside-work-tree`。已在仓库内则跳过；否则运行 `git init`。不要提交、不要 push。

## 2. 安装 core-tools

```bash
npx skills add bmad-code-org/BMAD-METHOD/skills/core-tools --skill '*' --agent claude-code codex antigravity opencode --copy -y
```

## 3. 安装 method

```bash
npx skills add bmad-code-org/BMAD-METHOD/skills/method --skill '*' --agent claude-code codex antigravity opencode --copy -y
```

两条命令必须分别执行，按顺序，各自确认成功（输出含 `Installed N skills`）后再继续。

## 4. 安装 bmad-max-kanban

```bash
npx skills add meihao86/bmadmax/skills/bmad-max/bmad-max-kanban --agent claude-code codex antigravity opencode --copy -y
```

确认输出含 `Installed 1 skill` 后再继续。路径必须指到 `bmad-max-kanban` 这一层：指到 `skills/bmad-max` 会把 bmad-max-install 也装进项目。

## 5. 写入项目级自定义

用 BMAD 的项目级自定义覆盖默认值（字符串整体替换默认值）。在项目根创建（若不存在）`_bmad/custom/` 目录，写入下面 3 个文件。

### 5.1 固定实现子代理：模型 sonnet、思考程度 medium

BMAD 的 `bmad-build` 与 `bmad-build-auto` 都通过 `workflow.implementation_handoff` 派实现子代理。下面这段 `implementation_handoff`（记为 HANDOFF）两个文件都要写：

```toml
implementation_handoff = """
Launch a subagent with no prior conversation context. Call the Agent tool with `model: "sonnet"` and `effort: "medium"` (the user has explicitly asked for exactly these two settings; do not change them), with this prompt:

> Read {plan_file} fully and implement it — the plan is the sole source of truth. Load every file listed in its frontmatter `context:` before you start.
>
> When done, report what you changed, how you verified it, and anything left incomplete or risky.
"""
```

### 5.2 完成后自动刷新看板

`bmad-build` 与 `bmad-retrospective` 跑完后用 `workflow.on_complete` 刷新 `kanban.md`。这条记为 ON_COMPLETE：

```toml
on_complete = "Run the bmad-max-kanban skill to refresh kanban.md in the project root."
```

### 5.3 三个文件的内容

| 文件 | `[workflow]` 下写入 |
|---|---|
| `_bmad/custom/bmad-build.toml` | HANDOFF + ON_COMPLETE |
| `_bmad/custom/bmad-build-auto.toml` | 只写 HANDOFF |
| `_bmad/custom/bmad-retrospective.toml` | 只写 ON_COMPLETE |

每个文件以 `[workflow]` 开头，下面接对应的键。

规则：
- 目标文件已存在时先读，只增改上表列出的键，保留其它已有配置，不要整体覆盖。已有的 `on_complete` 不是空值且不是上面这条时，不要覆盖，在汇报里说明，由用户决定怎么合并。
- `bmad-build-auto` 不加 ON_COMPLETE：编排器常同时跑多个 `bmad-build-auto`，同时重写 `kanban.md` 会互相覆盖；批量跑完后手动运行 `/bmad-max-kanban`。
- 不要动 `.claude/skills/` 里的 `customize.toml`（每次更新都会被覆盖）。
- 审查子代理不在此设置：BMAD 规定它们必须与当前会话同模型档位。

## 6. 写入术语与记录约定

在项目根目录的 `AGENTS.md` 里写入下面这个区块（含首尾两行标记），让所有 AI 工具统一理解这几个词和「记暂缓 / 记待办」的去处。`CLAUDE.md` 只通过 `@AGENTS.md` 引用它，不重复写：

```markdown
<!-- bmad-max:glossary -->
## BMad 术语与记录约定

由 bmad-max-install 维护，重装时整块替换；要保留的内容请写在区块外。

- 术语：initiative = 专项，retrospective = 复盘，deferred = 暂缓，backlog = 待办池。
- 「记暂缓：……」：追加到当前专项文件夹的 `deferred-work.md`，即 `{output_folder}/{active_initiative}/deferred-work.md`；没有当前专项时用 `{output_folder}/deferred-work.md`。两个值用 `uv run _bmad/scripts/resolve_config.py --project-root . --key core.output_folder --key core.active_initiative` 读取。写在当天的 `## Deferred from: 手动记录 (YYYY-MM-DD)` 标题下（没有就在文件末尾新建），一条一个 `- ` 开头的条目；只追加，不改已有内容。
- 「记待办：……」：交给 Sofia（bmad-agent-po），写成待办池 `backlog/` 里的一张工单。
- 「看待办 / 看板」：运行 bmad-max-kanban。
- 对话和文档正文用中文，但写进 BMad 文件的字段名、状态值和行前缀（如 `status: built`、`refined: false`、`Open question:`、`Decision:`）保持英文原文：BMad 和看板的脚本按英文解析。
<!-- /bmad-max:glossary -->
```

规则：
- `AGENTS.md` 不存在就新建，内容只有这个区块。
- `AGENTS.md` 已存在：有 `<!-- bmad-max:glossary -->` 与 `<!-- /bmad-max:glossary -->` 标记时只替换两个标记之间（含标记）的内容；没有标记就把区块追加到文件末尾。区块外的内容一律不动，`bmad-project-context` 维护的 `<!-- bmad:context -->` 区块也不动。
- `CLAUDE.md`：不存在就新建，内容只有一行 `@AGENTS.md`；已存在但没有单独一行 `@AGENTS.md` 时，在文件开头加上这一行，其余内容不动；已有这一行就不改。
- 不要把区块写进 `CLAUDE.md`；`CLAUDE.md` 里已经有旧的 `bmad-max:glossary` 区块时，删掉这个区块（含标记），并在汇报里说明。

## 7. 执行 bmad setup

前 6 步全部完成后，用 Skill 工具调用 `bmad`，参数为「setup」（首次安装），并严格按其 `references/setup.md` 的流程走：先 `--status` 检查，再按需 Fix（配置问题逐条询问用户、写入 `_bmad`）。

规则：
- 需要 `uv`；缺失就如实说明并停下，不要用其它方式写 `_bmad`。
- setup 只会补充 `_bmad/scripts` 与配置，不会改动第 5 步写的 `_bmad/custom/*.toml`；完成后确认这三个文件仍在且内容未变。
- setup 里的删除、迁移类操作仍须先问用户。

## 汇报

用简体中文，简短列出：git（新建/已存在）、两组 skills 各装了几个、bmad-max-kanban 是否装上、三个覆盖文件（新建/更新）、AGENTS.md 术语区块（新建/追加/替换）、CLAUDE.md 是否新增 @AGENTS.md 引用、bmad setup 结果（是否 current）。提醒：`bmad-build` 的 `route=oneshot` 小改动不派实现子代理，因此不受该设置影响；`bmad-build` 和 `bmad-retrospective` 跑完会自动刷新看板，Sofia 标 done、code review 之后需要时手动运行 `/bmad-max-kanban`；未做 `git commit`。
