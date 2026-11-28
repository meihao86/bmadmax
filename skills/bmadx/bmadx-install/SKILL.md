---
name: bmadx-install
description: 一键为当前项目装好 BMad：初始化 git、安装 core-tools 与 method 两组 skills，以及 bmadx-kanban 看板和 bmadx-release 发版两个技能，把实现子代理固定为 sonnet 模型、medium 思考程度，写入中文术语与记录约定，最后执行 bmad setup。用户输入 /bmadx-install 或说「bmadx-install」「一键装 bmad」时使用。
disable-model-invocation: true
---

# bmadx-install

本技能装在全局，在项目里运行；下面装的 skills 都只装进当前项目。

在**当前工作目录**依次完成下面 7 步。每步先检查再做，已完成的跳过并如实汇报，任何一步失败立即停下报告原因，不要硬往下走。重装（再次运行）也走同样的流程。

## 前置条件

动手之前先检查，缺任何一项就如实说明并停下，此时还没有改动项目：

- `uv`（`uv --version`）：BMad 和看板的脚本都靠它运行。
- Node.js 的 `npx`（`npx --version`）：第 2、3 步用它安装 skills。

## 1. Git 初始化

运行 `git rev-parse --is-inside-work-tree`。已在仓库内则跳过；否则运行 `git init`。不要提交、不要 push。

## 2. 安装 BMad 的 core-tools 与 method

下面两条命令必须分别执行，按顺序，前一条确认成功后再执行下一条：

```bash
npx skills add bmad-code-org/BMAD-METHOD/skills/core-tools --skill '*' --agent claude-code codex antigravity opencode --copy -y
```

```bash
npx skills add bmad-code-org/BMAD-METHOD/skills/method --skill '*' --agent claude-code codex antigravity opencode --copy -y
```

成功的判断：输出含 `Installed N skills`，或输出表明这些 skills 已安装、已是最新（重装时常见）。拿不准时，看 `.claude/skills/` 下是否已有对应技能（core-tools 有 `bmad`，method 有 `bmad-agent-po`）。

这两条命令不指定版本，装的是 BMad 仓库 main 分支当时的最新版。装完检查版本：读技能目录里 `bmod-core-tools/bmod.toml` 和 `bmod-method/bmod.toml` 的 `[bmod] version`。bmadx 已验证的 BMad 版本是 **6.13**（6.13.0-next）。主版本号和次版本号都是 6.13 时算一致（`-next` 等后缀和修订号不管）；不一致或读不到时不要停，继续往下装，在汇报里提醒：「BMad 版本是 X，bmadx 只在 6.13 上验证过；看板解析、完成钩子可能不准，发现问题请反馈」。

## 3. 安装 bmadx 模块

bmadx 是一个 BMad 模块：模块记录 `bmod-bmadx`（BMad 靠它识别模块、检查更新、在帮助里推荐），加上 bmadx-kanban 和 bmadx-release 两个技能。下面三条命令分别执行：

```bash
npx skills add meihao86/bmadmax/skills/bmadx/bmod-bmadx --agent claude-code codex antigravity opencode --copy -y
```

```bash
npx skills add meihao86/bmadmax/skills/bmadx/bmadx-kanban --agent claude-code codex antigravity opencode --copy -y
```

```bash
npx skills add meihao86/bmadmax/skills/bmadx/bmadx-release --agent claude-code codex antigravity opencode --copy -y
```

成功的判断同第 2 步（每条 `Installed 1 skill`，或已安装）。路径必须指到技能这一层：指到 `skills/bmadx` 会把 bmadx-install 也装进项目。三者要装进同一个目录：bmadx-release 会调用旁边 bmadx-kanban 的脚本。

项目里还装着改名前的 `bmad-max-kanban`、`bmad-max-release` 时不要自己删：第 6 步的 bmad setup 会按模块的 `retired.toml` 认出它们，问用户后再删。

## 4. 写入项目级自定义

用 BMad 的项目级自定义覆盖默认值：字符串值整体替换默认值，不做合并。项目根目录下没有 `_bmad/custom/` 时先创建，再写入下面 3 个文件。每个文件是 TOML，以 `[workflow]` 表开头，下面接 4.3 表里列出的键。

### 4.1 固定实现子代理：模型 sonnet、思考程度 medium

BMad 的 `bmad-build` 与 `bmad-build-auto` 都通过 `workflow.implementation_handoff` 派实现子代理。下面这段（记为 HANDOFF）要写进 `bmad-build.toml` 和 `bmad-build-auto.toml`：

```toml
implementation_handoff = """
Launch a subagent with no prior conversation context. If your subagent tool lets you choose the model and reasoning effort (in Claude Code, the Agent tool's `model` and `effort` parameters), set the model to sonnet and the effort to medium (the user has explicitly asked for exactly these two settings; do not change them). If it does not, launch the subagent with its defaults and say so in your report. Give it this prompt:

> Read {plan_file} fully and implement it — the plan is the sole source of truth. Load every file listed in its frontmatter `context:` before you start.
>
> When done, report what you changed, how you verified it, and anything left incomplete or risky.
"""
```

HANDOFF 的引用段照抄自 BMad 6.13 `bmad-build/customize.toml` 里 `implementation_handoff` 的默认值。写入前对照项目里装好的 `.claude/skills/bmad-build/customize.toml`：默认值的引用段已经变了时，按新版引用段更新 HANDOFF，只保留关于模型和思考程度的那几句，并在汇报里说明。

### 4.2 完成后自动刷新看板

`bmad-build` 与 `bmad-retrospective` 跑完后用 `workflow.on_complete` 刷新 `kanban.md`。这条记为 ON_COMPLETE：

```toml
on_complete = "Run the bmadx-kanban skill to refresh kanban.md in the project root. If no person is present (a headless or orchestrated run), do not ask any questions; report problems and finish."
```

### 4.3 三个文件的内容

| 文件 | `[workflow]` 下写入 |
|---|---|
| `_bmad/custom/bmad-build.toml` | HANDOFF + ON_COMPLETE |
| `_bmad/custom/bmad-build-auto.toml` | 只写 HANDOFF |
| `_bmad/custom/bmad-retrospective.toml` | 只写 ON_COMPLETE |

规则：
- 目标文件已存在时先读，只增改上表列出的键，保留其他已有配置，不要整体覆盖。
- 已有的 `implementation_handoff` 或 `on_complete` 不是空值、也不等于 HANDOFF 或 ON_COMPLETE 时，不要覆盖，在汇报里说明，由用户决定怎么合并。例外：它是本技能旧版写入的内容（`implementation_handoff` 以 `Launch a subagent with no prior conversation context. Call the Agent tool with` 开头；`on_complete` 以 `Run the bmad-max-kanban skill to refresh kanban.md` 开头，这是改名前的旧版）时直接换成新版。
- 已有文件里 `workflow` 的键写成了点号形式（`workflow.on_complete = ...`）或已有 `[workflow]` 表时，把键写进同一处，不要再新建一个 `[workflow]` 表，否则 TOML 会因重复定义而无效。写完用 `uv run python -c "import tomllib,sys; tomllib.load(open(sys.argv[1],'rb'))" <文件>` 确认能解析。
- `bmad-build-auto` 不加 ON_COMPLETE：编排器常同时跑多个 `bmad-build-auto`，同时重写 `kanban.md` 会互相覆盖；批量跑完后手动运行 `/bmadx-kanban`。
- 不要动 `.claude/skills/` 里的 `customize.toml`（每次更新都会被覆盖）。
- 审查子代理不在此设置：BMad 规定它们必须与当前会话同模型档位。

## 5. 写入术语与记录约定

在项目根目录的 `AGENTS.md` 里写入下面这个区块（含首尾两行标记），让所有 AI 工具统一理解这几个词和「记暂缓 / 记待办」的去处：

```markdown
<!-- bmadx:glossary -->
## BMad 术语与记录约定

由 bmadx-install 维护，重装时整块替换；要保留的内容请写在区块外。

- 术语：initiative = 专项，retrospective = 复盘，deferred = 暂缓，backlog = 待办池。
- 要改代码时走 `bmad-build`（无人值守时走 `bmad-build-auto`），由它写 plan、记决定和暂缓；只有错别字、格式、忽略文件、配置清理这类小修小补可以直接改。用户说「直接改」时照做，并提醒这次改动不会有 plan，看板会把它列为流程外改动。
- 「记暂缓：……」：追加到当前专项文件夹的 `deferred-work.md`，即 `{output_folder}/{active_initiative}/deferred-work.md`。两个值用 `uv run _bmad/scripts/resolve_config.py --project-root . --key core.output_folder --key core.active_initiative` 读取；输出里的 `{project-root}` 要换成项目根目录的实际路径；输出里没有 `core.active_initiative`，或它指的文件夹不存在时，改用 `{output_folder}/deferred-work.md` 并告诉用户。写在当天的 `## Deferred from: 手动记录 (YYYY-MM-DD)` 标题下（没有就在文件末尾新建），一条一个 `- ` 开头的条目；只追加，不改已有内容。
- 「记待办：……」：交给 Sofia（bmad-agent-po），写成待办池 `backlog/` 里的一张工单。
- 「记住：……」：写进项目记忆 `{output_folder}/.memlog.md`（`output_folder` 按「记暂缓」的方法读取），不要只写进你自己的私有记忆：这个文件各 agent 共用。文件不存在时先运行 `uv run _bmad/scripts/memlog.py init --path <文件> --field topic=项目记忆`，然后运行 `uv run _bmad/scripts/memlog.py append --path <文件> --type <类型> --by user --text "……"`，类型用 `decision`、`constraint`、`preference`、`fact`、`question`、`assumption` 之一。只追加：推翻旧条目时追加一条新的并写明推翻哪条，不改旧条目。必须遵守的规则不记在这里，请用户用 `bmad-project-context` 写进 `AGENTS.md`。
- AI 替用户做的选择也记进项目记忆：用户说「跳过」「你来定」，或无人值守运行时你替用户选了会影响结果的方案，用 `--type decision --by ai`，正文写选了什么、还考虑过哪些选项、为什么这样选。用户明确跳过、你也没有替他定的问题，用 `--type question --by ai` 记下问题和可选项。只记用户会在结果里注意到的选择，纯实现细节照常写在 plan 的 `## Implementation Notes`。
- 用户问「之前记过什么」，或需要了解项目背景时，先读项目记忆。
- 「看待办 / 看板」：运行 bmadx-kanban。
- 对话和文档正文用中文，但写进 BMad 文件的字段名、状态值和行前缀（如 `status: built`、`refined: false`、`Open question:`、`Decision:`）保持英文原文：BMad 和看板的脚本按英文解析。
<!-- /bmadx:glossary -->
```

规则：
- `AGENTS.md` 不存在就新建，内容只有这个区块。
- `AGENTS.md` 已存在、两个标记各出现一次且开始标记在前：替换从开始标记到结束标记的整段内容（含这两行标记）。两个标记都没有：把区块追加到文件末尾。标记只有一个、重复出现或顺序颠倒：不改动 `AGENTS.md`，在汇报里说明，请用户先整理。改名前的旧区块（`<!-- bmad-max:glossary -->` 到 `<!-- /bmad-max:glossary -->`）按同样的规则处理：成对时整段换成新区块，并在汇报里说明；新旧区块都在时，删掉旧区块。区块外的内容一律不动，`bmad-project-context` 维护的 `<!-- bmad:context -->` 区块也不动。
- `CLAUDE.md`：不存在就新建，内容只有一行 `@AGENTS.md`；已存在但没有单独一行 `@AGENTS.md` 时，在文件开头加上这一行，其余内容不动；已有这一行就不改。
- 不要把区块写进 `CLAUDE.md`；`CLAUDE.md` 里已经有 `bmadx:glossary` 或改名前的 `bmad-max:glossary` 区块时，删掉这个区块（含标记），并在汇报里说明。

## 6. 执行 bmad setup

前 5 步全部完成后，用 Skill 工具调用 `bmad`，参数为「setup」（首次安装和重装都用这个参数），并严格按其 `references/setup.md` 的流程走：先 `--status` 检查，再按需 Fix（配置问题逐条询问用户、写入 `_bmad`）。

规则：
- 不要用 bmad setup 以外的方式写 `_bmad`。
- setup 只会补充 `_bmad/scripts` 与配置，不会改动第 4 步写的 `_bmad/custom/*.toml`；完成后确认这三个文件仍在且内容未变。
- setup 里的删除、迁移类操作仍须先问用户。

## 7. 建立项目规则（可选）

bmad setup 完成后，按项目情况决定是否运行 `bmad-project-context`。它是对话式的，每次写入都要用户批准，所以不要自动运行。

先判断项目里有没有已有内容：运行 `git ls-files --cached --others --exclude-standard`，去掉 `.claude/`、`.agents/`、`_bmad/`、`_bmad-output/` 下的文件，以及 `AGENTS.md`、`CLAUDE.md`、`kanban.md`、`.gitignore`、`skills-lock.json`，看还剩不剩文件。

- **有剩余文件（已有代码或文档的项目）**：问用户「要现在运行 bmad-project-context 建立项目规则吗？」。用户同意时，用 Skill 工具调用 `bmad-project-context`，并在调用时说明：`AGENTS.md` 里的 `<!-- bmadx:glossary -->` 区块由 bmadx-install 维护，保持原样，不要并入、改写、移动或列进改动清单。用户拒绝时跳过，在汇报里提醒以后可以运行 `/bmad-project-context`。
- **没有剩余文件（空项目）**：不运行。在汇报里提醒：写好专项（initiative）后再运行 `/bmad-project-context`，它会以专项文件为依据建立规则。
- **无人值守运行**：不运行，只在汇报里提醒。

## 汇报

用简体中文，简短列出下面各项。

汇报字段：
- git：新建还是已存在
- 两组 BMad skills 各装了几个（或已是最新），以及 core-tools、method 的版本号；和已验证的 6.13 不一致时附上第 2 步的提醒
- bmadx-kanban、bmadx-release 是否装上
- 三个覆盖文件：各自新建、更新还是因冲突未改
- `AGENTS.md` 术语区块：新建、追加、替换，还是因标记不成对未改
- `CLAUDE.md`：是否新增了 `@AGENTS.md` 引用、是否删除了旧区块
- bmad setup 结果：是否 current
- bmad-project-context：已运行、用户拒绝、空项目未运行，还是无人值守未运行

提醒用户：
- `bmad-build` 的 oneshot 路线（小改动）不派实现子代理，不受 4.1 的模型设置影响。
- `bmad-build` 和 `bmad-retrospective` 跑完会自动刷新看板；Sofia 把工单标为 done 后，或跑完 code review、批量跑完 `bmad-build-auto` 后，如需更新看板，手动运行 `/bmadx-kanban`。
- 看板「六、待发布」是下个版本 changelog 的草稿；要发版时运行 `/bmadx-release`。
- 没有做 `git commit`。
