---
name: bmadx-install
description: 一键为当前项目装好 BMad：初始化 git、按 bmadx 核对过的固定版本（BMad v7.2.1）安装 core-tools 与 method 两组 skills，以及 bmadx-kanban 看板、bmadx-release 定版和 bmadx-standards 规范三个技能，按客户端指定实现子代理的模型（Claude Code 用 sonnet、Codex 用 terra、Antigravity 用 hydrogen，其他客户端沿用当前会话的模型）和 medium 思考程度，让构建和评审按用户全局规则里的「测试编写」限定测试范围（没有时用缺省口径），让 Sofia 和构建把测试服务器上的操作改记进测试环境记录 STAGING-LOG.md、正式环境的事交给运营者，写 plan 时对照 bmadx-standards，Sofia 细化工单时查五类高风险需求，写入中文术语、记录约定和推送、定版、线上测试规则，最后执行 bmad setup；从 0.3.x 升级时先把旧的线上记录 OPS.md 拆成测试环境记录和正式记录导出。用户输入 /bmadx-install 或说「bmadx-install」「一键装 bmad」时使用。
disable-model-invocation: true
---

# bmadx-install

本技能装在全局，在项目里运行；下面装的 skills 都只装进当前项目。

在**当前工作目录**依次完成下面 7 步（从 0.3.x 升级时先做 1A）。每步先检查再做，已完成的跳过并如实汇报，任何一步失败立即停下报告原因，不要硬往下走。重装（再次运行）也走同样的流程。

## 前置条件

动手之前先检查，缺任何一项就如实说明并停下，此时还没有改动项目：

- `uv`（`uv --version`）：BMad 和看板的脚本都靠它运行。
- Node.js 的 `npx`（`npx --version`）：第 2、3 步用它安装 skills。

## 1. Git 初始化

运行 `git rev-parse --is-inside-work-tree`。已在仓库内则跳过；否则运行 `git init`。不要提交、不要 push。

## 1A. 从 0.3.x 升级：拆分旧的线上记录

0.4.0 起，开发目录只记测试服务器上的事（`STAGING-LOG.md`，编号 `S-`）；正式环境归运营者在正式部署目录里管，bmadx 不记、不操作。旧版的线上记录 `OPS.md` 和它的队列要先拆开：测试环境的行改成 `S-` 编号进 `STAGING-LOG.md`，正式环境的行导出给正式部署目录导入。迁移脚本是本技能自带的 `{skill-root}/scripts/migrate_staging.py`（`{skill-root}` 是本技能所在文件夹），下面写成 `MIGRATE`。

**什么时候做**：项目根目录或发布分支上有 `OPS.md`，或者 `<git 公共目录>/bmadx/ops-pending/` 下有 `O-` 开头的队列文件（`<git 公共目录>` 是 `git rev-parse --git-common-dir` 的结果）。都没有就跳过本步。`<git 公共目录>/bmadx/prod-export.md` 已经存在时，说明上次迁移在等运维侧的回执，直接跳到下面第 7 小步。

**无人值守运行时不做**：需要迁移时停下整个安装，在汇报里说明要有人在场；不要只装新版不迁移（新版不认 `OPS.md`）。

1. **先和用户确认前提**：这个项目的正式环境变动已经冻结（运营者在切换期间不再往旧 `OPS.md` 记正式环境的事），会写 `OPS.md` 的旧对话都已经结束。没确认不往下走。
2. **预览（只读）**：`uv run MIGRATE check`。把输出整理给用户：
   - `problems`：前置检查没过（不在发布分支上、安装会碰到的已跟踪路径有未提交的改动、有没做完的定版、`STAGING-LOG.md` 已经存在、上次的导出文件还在）。逐条请用户处理后重跑 `check`。
   - `prod`、`staging`：每条记录的去向（正式环境的导出，其余的进 `STAGING-LOG.md`）。
   - `unknown`：没标环境、判断不了去向的，以及「完成」「放弃」自己标的环境和它关闭的那条不一样的。逐条问用户是正式还是测试，之后的 `check` 和 `apply` 都加上 `--assign <编号>=prod` 或 `=staging`。带 `legacy_flat` 的是 0.3.0 平铺的旧队列，不知道属于同一仓库里的哪个项目：先问用户是不是这个项目的，是就按正式或测试 `--assign`；不是的用 `--assign <编号>=other` 标出来（输出的 `other_project`），它原样留在平铺队列里，到它所属的项目里再迁移。`=other` 只能用于平铺的旧队列。
   - `secrets`：这些记录里像有密钥的真实值，迁移不会把它们搬进新文件。请用户先在 `OPS.md` 或队列文件里改成「已轮换」「改成环境变量 XXX」这类说法（并考虑轮换密钥），再重跑 `check`。
   - `project_name`：导出文件里的项目名默认值（主检出里的目录名）。和运营者在正式部署目录登记的不一样时，`apply` 加 `--project-name`。
   - `clashes`（同一个编号在两处内容不同）、`unreadable`（读不出来的行或队列文件）：列出来请用户人工处理，处理完重跑。
   - `queued`：队列里还没提交的旧记录条数。大于 0 时问用户：用旧版脚本先提交进 `OPS.md`（`uv run _bmad/bmadx/scripts/ops.py flush`，要在发布分支上、工作区干净），还是由迁移一并转换。选先提交的，提交完重跑 `check`。
3. **保存恢复点**：`uv run MIGRATE snapshot`。记下输出的 `snapshot`（恢复点目录）和 `batch`（批次）。快照之后队列又进了记录时，`apply` 会拒绝，重新 `snapshot`。
4. **迁移**：`uv run MIGRATE apply --snapshot <恢复点目录> [--assign …] [--project-name <项目名>]`。项目名写运营者在正式部署目录里用的名字，默认是主检出里的项目目录名；在 git 链接工作树里运行、有正式记录要导出时必须写。它持锁做完：`git mv OPS.md STAGING-LOG.md` 并改写成新格式（原编号写进「关联」），正式环境的行写进 `<git 公共目录>/bmadx/prod-export.md`，旧队列转成新格式。不提交。
5. 迁移成功后接着做第 2 到 6 步（新版技能、定制、术语区块、bmad setup）。这些改动都**先不提交**：等运维侧回执。等回执期间告诉用户：这个项目的工作区一直有未提交的改动，不要跑 `bmad-build`、`envlog.py flush`、定版，也不要 `git stash`、`git checkout .` 或切分支（会冲掉迁移改动，旧队列却已经转换了）；要开发就在别的工作树里做。看板和 `envlog.py list` 会提示「在等回执」；`envlog.py flush`、`release-plan`、`tag-check`、`semver-apply` 在导出文件还在时直接拒绝（退出码 2），在别的工作树里也一样。
6. 输出有 `export` 时，把导出文件的路径、`export_hash`（文件哈希）和 `export_count`（条数）交给用户，请运营者在正式部署目录运行 `bmadops-setup` 导入。没有 `export` 时（没有正式环境的记录），不用等回执，汇报里请用户提交安装改动。
7. **回执**：运营者转来的回执形如「项目 X，批次 B，导出文件哈希 H，N 条全部有去向，运维仓库提交 C」。运行 `uv run MIGRATE finish --batch <B> --hash <H>`：对得上就删掉导出文件，然后请用户提交安装和迁移的改动（`STAGING-LOG.md`、`AGENTS.md`、`CLAUDE.md`、技能目录、`skills-lock.json` 等）；对不上就停下，导出文件留着，请用户和运营者核对。
8. **失败时**（运维侧写入之前）：`uv run MIGRATE restore --snapshot <恢复点目录>`。它撤掉 `git mv` 和改写、还原本项目的队列和平铺的旧队列（同一仓库别的项目的队列不动）、还原被忽略的定制文件和没被 git 跟踪的 `OPS.md`，删掉这次迁移自己写的导出文件和转换出来的队列文件。迁移之后才有的被忽略定制文件移到恢复点的 `ignored-added/` 下（输出的 `ignored_moved`）；恢复点之后才进队列的记录移到 `after-snapshot/` 下（输出的 `after_snapshot`），请用户决定怎么补记；导出文件不是这次迁移写的（比如同一仓库别的项目的），不删，输出的 `export_kept` 会写明。已经提交了安装改动的，它会拒绝：先 `git revert` 那次提交（不要 `reset --hard`），再运行 `restore`。然后按输出的 `bmadx_version` 用第 3 步的命令把 bmadx 技能装回旧版（`tree/v<旧版本>`）。`status_same` 为 false 时请用户对照恢复点里 `meta.json` 的 `status` 核对。下次重来要重新冻结、重新导出（换一个批次）。

## 2. 安装 BMad 的 core-tools 与 method（固定版本）

bmadx 只在固定的 BMad 版本上核对过，所以按提交号安装，不装上游 main 的最新版：

- 固定版本：**BMad v7.2.1**，提交 `5b9138e610fb5f9d16e302b4be3f5f031f440864`（用完整提交号，因为标签可以被移动）。
- 这种按 GitHub `tree/<提交号>` 路径安装的写法在 skills CLI 1.10.1 上验证过。

**先看项目里已经装的版本**：读技能目录里 `bmod-core-tools/bmod.toml` 和 `bmod-method/bmod.toml` 的 `[bmod] version`（`.claude/skills/` 和 `.agents/skills/` 都看）。
- 没装过，或已经是 `7.2.1`：直接装。
- 是 `7.2.0`：这一步把 BMad 小升级到 7.2.1。7.2.1 的 bmad setup 改为就地更新它自己管的脚本和配置，没设当前专项、只有一个顶层专项时自动选中它；没有要迁移的内容。先告诉用户这一点，问是否继续；用户不同意就跳过这一步，在汇报里说明。**无人值守运行时不升级**，跳过并在汇报里说明。
- 是更早的版本（比如 `6.13.0-next`）：这一步会把 BMad 升级到 7.2.1，并且第 6 步的 bmad setup 会删掉退役的技能、重建 `_bmad/scripts`。先告诉用户这一点，问是否继续；用户不同意就跳过这一步，在汇报里说明。**无人值守运行时不升级**，跳过并在汇报里说明。

下面两条命令必须分别执行，按顺序，前一条确认成功后再执行下一条：

```bash
npx skills add https://github.com/bmad-code-org/BMAD-METHOD/tree/5b9138e610fb5f9d16e302b4be3f5f031f440864/skills/core-tools --skill '*' --agent claude-code codex antigravity opencode --copy -y
```

```bash
npx skills add https://github.com/bmad-code-org/BMAD-METHOD/tree/5b9138e610fb5f9d16e302b4be3f5f031f440864/skills/method --skill '*' --agent claude-code codex antigravity opencode --copy -y
```

成功的判断：输出含 `Installed N skills`，或输出表明这些 skills 已安装、已是最新（重装时常见）。拿不准时，看 `.claude/skills/` 下是否已有对应技能（core-tools 有 `bmad`，method 有 `bmad-agent-po`）。

装完重新读两个 `bmod.toml` 的版本，都应是 `7.2.1`。不是时不要停，继续往下装，在汇报里提醒：「BMad 版本是 X，bmadx 核对过的是 7.2.1；看板解析、完成钩子可能不准，发现问题请反馈」。

## 3. 安装 bmadx 模块

bmadx 是一个 BMad 模块：模块记录 `bmod-bmadx`（BMad 靠它识别模块、检查更新、在帮助里推荐），加上 bmadx-kanban、bmadx-release 和 bmadx-standards 三个技能。下面四条命令分别执行：

```bash
npx skills add https://github.com/meihao86/bmadmax/tree/v0.4.0/skills/bmadx/bmod-bmadx --agent claude-code codex antigravity opencode --copy -y
```

```bash
npx skills add https://github.com/meihao86/bmadmax/tree/v0.4.0/skills/bmadx/bmadx-kanban --agent claude-code codex antigravity opencode --copy -y
```

```bash
npx skills add https://github.com/meihao86/bmadmax/tree/v0.4.0/skills/bmadx/bmadx-release --agent claude-code codex antigravity opencode --copy -y
```

```bash
npx skills add https://github.com/meihao86/bmadmax/tree/v0.4.0/skills/bmadx/bmadx-standards --agent claude-code codex antigravity opencode --copy -y
```

四条都按版本标签 `v0.4.0` 安装，和本技能是同一个版本，不装会变动的 main。成功的判断同第 2 步（每条 `Installed 1 skill`，或已安装）；装完核对两处技能目录里 `bmod-bmadx/bmod.toml` 的版本都是 `0.4.0`。路径必须指到技能这一层：指到 `skills/bmadx` 会把 bmadx-install 也装进项目。它们要装进同一个目录：bmadx-release 会调用旁边 bmadx-kanban 的脚本。

项目里还装着改名前的 `bmad-max-kanban`、`bmad-max-release` 时不要自己删：第 6 步的 bmad setup 会按模块的 `retired.toml` 认出它们，问用户后再删。

## 4. 写入项目级自定义

用 BMad 的项目级自定义覆盖默认值：字符串值整体替换默认值，普通数组追加在默认值后面，带 `id` 的表数组按 `id` 整项替换。项目根目录下没有 `_bmad/custom/` 时先创建，再写入 4.8 表里的 5 个文件。每个文件是 TOML，用表里写明的表（`[workflow]`、`[agent]`）。

### 4.1 指定实现子代理的模型和思考程度

BMad 的 `bmad-build` 与 `bmad-build-auto` 都通过 `workflow.implementation_handoff` 派实现子代理。下面这段（记为 HANDOFF）要写进 `bmad-build.toml` 和 `bmad-build-auto.toml`：

```toml
implementation_handoff = """
Launch a subagent with no prior conversation context. Choose its model by the host you are running in, and set model and reasoning effort only where your subagent tool lets you:
- Claude Code: model `sonnet`, reasoning effort `medium` (the Agent tool's `model` and `effort` parameters).
- Codex: model `terra`, reasoning effort `medium`.
- Antigravity: model `hydrogen`, reasoning effort `medium`.
- Any other host: do not pick a model; the subagent keeps the same model as this session. Set reasoning effort to `medium` only if the tool lets you set it on its own.
The user chose these settings explicitly; do not substitute other models. If the tool cannot choose the model, or the named model or effort is not available, launch the subagent with the same model as this session (or the tool's defaults if it cannot choose at all) and say so in your report. Give it this prompt:

> Read {plan_file} fully and implement it — the plan is the sole source of truth. Load every file listed in its frontmatter `context:` before you start.
>
> Implement this plan yourself. Do not invoke `bmad-build`, `bmad-build-auto`, or `bmad-agent-dev`, and do not delegate the plan itself to another subagent. You may delegate only bounded subtasks with explicit deliverables; integrate their results and verify the complete implementation yourself.
>
> When done, report what you changed, how you verified it, and anything left incomplete or risky.
>
> Your final message is your report. Before sending it:
>
> - wait for any checks or tests that you started to finish
> - stop a check that has shown no sign of progress for a long while, and report it as stuck
> - terminate any server or watcher.
"""
```

模型名是用户指定的（Claude Code 的 `sonnet`、Codex 的 `terra`、Antigravity 的 `hydrogen`），不要改成别的；某个客户端里这个模型不可用时，子代理按 HANDOFF 里的回退规则沿用当前会话的模型，并在汇报里说明。

HANDOFF 的引用段（`>` 开头的各行）照抄自 BMad 7.2.1 `bmad-build/customize.toml` 里 `implementation_handoff` 的默认值。BMad 的定制是整段替换，引用段过时就会丢掉上游新加的要求，所以写入前分别读项目里装好的 `bmad-build/customize.toml` 和 `bmad-build-auto/customize.toml`：哪个的默认值和上面的引用段不一样，就用它自己的默认值替换引用段：上游默认值写的是 `… with this prompt:`，取这句之后的全部内容（`>` 开头的引用段），生成写给它的 HANDOFF，前面关于模型和思考程度的几句保持不变，并在汇报里说明。

### 4.2 完成后自动刷新看板

`bmad-build` 与 `bmad-retrospective` 跑完后用 `workflow.on_complete` 刷新 `kanban.md`。这条记为 ON_COMPLETE：

```toml
on_complete = "Run the bmadx-kanban skill to refresh kanban.md in the project root. If no person is present (a headless or orchestrated run), do not ask any questions; report problems and finish."
```

### 4.3 测试范围

BMad 构建时有一步「Matrix Test Audit」：plan 里 I/O 与边界情况表的每一行都要有测试；评审也只会提加测试。这样测试会越积越多。下面这条常驻规则（记为 TESTS）让构建按用户全局规则里的「测试编写」一节决定哪些情况进 I/O 表：只有要配测试的情况进表，其余写进 plan 的边界或验收标准。这样 BMad 原来「表里每行都有测试」的要求不变，不会互相矛盾。全局规则里没有这一节时按缺省口径。它写进 `bmad-build.toml` 和 `bmad-build-auto.toml` 的 `persistent_facts`：

```toml
persistent_facts = [
  "[bmadx] Test scope. If the global instructions you have loaded contain a section on writing tests (titled 测试编写), follow it; it replaces the defaults in this entry. Defaults: (1) Write tests only for behavior whose failure causes real damage: security and permissions, data writes and deletes, money and quotas, content sent outward (channel messages, alerts, external APIs), and database migrations. Layout, wording, display formatting and the behavior of third-party libraries get no tests of their own. (2) The plan's I/O & Edge-Case Matrix lists only cases inside that scope; write every other case into Boundaries & Constraints or Acceptance Criteria instead, not into the matrix. Every matrix row still needs a covering test that ran and passed, exactly as the Matrix Test Audit requires; several rows that exercise one function may share one test. This applies when writing a new plan; never drop rows from the matrix of a plan that was already approved. Put an out-of-scope case under Boundaries & Constraints when it is a rule, under Acceptance Criteria only when it is a system-level behavior, and otherwise as a manual check under Verification. (3) Test each behavior once, at the lowest layer that can see it: unit tests for pure logic, database tests only when the database is the point, browser checks only for pages loading and the main flow working. (4) A fix gets one test that catches it, merged into an existing test when it fits. (5) When a change removes or replaces a feature, delete or update the tests that covered it in the same change. (6) Keep the full test suite under 10 minutes; when it is slower, look at the 20 slowest tests first.",
]
```

规则：
- `persistent_facts` 是数组，BMad 把它追加在默认值后面，不会替换项目自己写的条目。写入时先读出已有的数组，去掉所有以 `[bmadx]` 开头的条目（包括旧版写的 OPS 那条），再在末尾加上本技能这次要写的那几条（见 4.8 的表），其他条目原样保留、顺序不变。写完逐个文件核对：以 `[bmadx]` 开头的条目正好是 4.8 表里列的那几条、各出现一次；不以它开头的条目数量和写入前一样；数组里的注释还在。对不上就停下，把写入前后的条目列给用户看。
- 两个技能的 `customize.toml` 的 `[workflow]` 下没有 `persistent_facts` 时，不写这条，在汇报里说明。

### 4.4 评审也提合并和删除

评审审查只会提「缺测试」。下面这段（记为 REVIEW_TESTS）追加到两个审查的提示末尾，让它们也能提出合并和删除：
- `quick_lenses` 里 `id = "quick"` 的审查：构建默认走 quick 评审。
- `thorough_lenses` 里 `id = "verification-gap"` 的审查：只在 thorough 评审时运行。

```text
Test scope (bmadx): if the global instructions you have loaded contain a section on writing tests (titled 测试编写), judge tests against it (when you cannot see it, read that section from the first of ~/.claude/CLAUDE.md, ~/.codex/AGENTS.md or ~/.gemini/GEMINI.md that exists); otherwise use these defaults: tests belong only on behavior whose failure causes real damage (security and permissions, data writes and deletes, money and quotas, content sent outward, database migrations); each behavior is tested once, at the lowest layer that can see it; and tests of removed or replaced code are deleted in the same change. Besides missing tests, also report tests this change should merge or delete: tests that duplicate another test of the same behavior, tests at a higher layer than needed, tests outside that scope that this change added, and tests that still exercise code this change deleted or replaced. Only report tests this change added or touched, or tests of code this change deleted or replaced. Use the same output format and evidence rules as your other findings (for a verification-gap review, the stale-verification or broken-verification shape when it fits). For each one, name the test and say whether to merge it (and into which test) or delete it.
```

BMad 按 `id` 合并审查时会**整项替换**，所以要写完整的一项：
1. 分别读项目里装好的 `bmad-build/customize.toml` 和 `bmad-build-auto/customize.toml`，找到这两个 `id` 的那一项，照抄它的全部字段（`id`、`name`、`instruction`，以及别的字段）。
2. `instruction` 写成「原文 + 空一行 + REVIEW_TESTS」。
3. 写成 `[[workflow.quick_lenses]]` 或 `[[workflow.thorough_lenses]]` 表，放在文件里 `[workflow]` 表的键之后。

某个技能没有这个 `id` 的审查时，不写这一项，在汇报里说明。

### 4.5 服务器上的事不建工单

只改服务器上运行时的值（后台设置、服务器上的环境变量、数据库里的配置行、功能开关），或者是服务器操作，不用改仓库里的任何文件：这不是开发任务，不该建工单、写 plan。测试服务器上的事记进测试环境记录 `STAGING-LOG.md`；正式环境的事 bmadx 不做也不记，交给运营者另行安排。下面这条常驻规则（记为 STAGING）让 Sofia 和构建在源头拦住它：

```text
[bmadx] Server operations are not development work. A request that only changes runtime state on a server (an admin setting, an environment variable on a server, a configuration row in a database, a feature flag) or is a server operation (deploy, restart, scaling, renewal, certificate), and needs no change to any version-controlled product or project file, is not a ticket: do not create a ticket or a plan for it, and do not edit CHANGELOG, memlog or documents for it. If it concerns the test server, record it with `uv run _bmad/bmadx/scripts/envlog.py add --type <部署|回退|设置|服务器|观察|待办|暂缓|上正式> ...` (an operation not yet carried out is a 待办; a non-code change that production must also receive is a 上正式), tell the user, and stop. If it concerns production, do not carry it out and do not record it: tell the user that production is handled by the operator separately. Bookkeeping files such as STAGING-LOG.md, CHANGELOG.md and kanban.md do not count as product files. When a request needs both, split it: record the test-server part (a production part is not recorded; tell the user it goes to the operator) and create a ticket only for the repository change, citing the record id in it. Only judge this for new requests; it does not change how existing tickets are refined, accepted or synced. Never write the real value of a secret, password or token into any record.
```

它写进 `bmad-build.toml`、`bmad-build-auto.toml` 的 `[workflow]` 和 `bmad-agent-po.toml` 的 **`[agent]`**（Sofia 是 agent 技能，她的 `persistent_facts` 在 `[agent]` 表下）的 `persistent_facts`。规则同 4.3：先去掉以 `[bmadx]` 开头的条目，再加上这次要写的，其他条目保留；技能没有 `persistent_facts` 时不写，在汇报里说明。

### 4.6 写 plan 时对照规范

bmadx-standards 是目录结构、README 和 `docs/`、项目命令行、前后端接口对照、对外接口的规范。下面两条常驻规则让构建和架构师在动手前读它、在 plan 里列出要同步的文档。

STANDARDS（写进 `bmad-build.toml`、`bmad-build-auto.toml` 的 `[workflow]` 的 `persistent_facts`）：

```text
[bmadx] Project standards. Before adding a top-level directory or file, writing or restructuring README or docs/, adding an environment variable, adding or changing a project command-line command or an admin setting, or adding or changing an API, read the bmadx-standards skill. When writing a plan, list under Boundaries & Constraints the bmadx standards this change touches and the documents it must update with it, for example: a new environment variable updates docs/env-vars.md; a new or changed API or frontend call regenerates docs/api-map.md; a new admin setting is registered and docs/settings-reference.md regenerated; a change to an external API updates docs/api/; a new top-level directory follows the directory standard. Where the change does not follow a standard, say why under Design Notes.
```

STANDARDS_ARCH（写进 `bmad-agent-architect.toml` 的 **`[agent]`** 的 `persistent_facts`）：

```text
[bmadx] Project standards. When an architecture decision sets the directory layout, documentation layout, project command line, API map or an external API, read the bmadx-standards skill first and follow it; where the decision departs from it, record why.
```

规则同 4.3。`bmad-agent-architect` 的 `customize.toml` 的 `[agent]` 下没有 `persistent_facts` 时不写，在汇报里说明。

### 4.7 Sofia 查五类高风险需求

Sofia 校验工单时会跑她的检查清单；`bmad-agent-po` 的 `customize.toml` 在 **`[workflow]`** 下有 `checks.ticket`（数组，追加到她的工单检查里）。下面五条（记为 CHECKS）按全局「测试编写」规则列的会造成实际损失的五类行为来问需求有没有写清楚：

```toml
checks.ticket = [
  "[bmadx] Permissions: if the ticket involves permissions, does it say who may do it, who may not, and what happens on an unauthorized attempt? When the gap blocks starting, record it as `Unknown:`; when it can be settled during the work, as `Open question:`.",
  "[bmadx] Data writes and deletes: if the ticket writes or deletes data, does it say what happens on failure, on a repeated submission and under concurrent changes? When the gap blocks starting, record it as `Unknown:`; when it can be settled during the work, as `Open question:`.",
  "[bmadx] Money and quotas: if the ticket involves money or quotas, does it state the limits and what happens when the balance or quota is insufficient? When the gap blocks starting, record it as `Unknown:`; when it can be settled during the work, as `Open question:`.",
  "[bmadx] Outbound content: if the ticket sends content outward (channel messages, alerts, external APIs), does it say what happens when sending fails, when a message is sent twice and when it goes to the wrong recipient? When the gap blocks starting, record it as `Unknown:`; when it can be settled during the work, as `Open question:`.",
  "[bmadx] Database schema: if the ticket changes the database schema, does it say how existing data is migrated and whether the change can be rolled back? When the gap blocks starting, record it as `Unknown:`; when it can be settled during the work, as `Open question:`.",
]
```

规则：
- `checks.ticket` 是 `[workflow]` 下的数组（BMad 追加在默认值后面），和 Sofia 在 `[agent]` 下的 `persistent_facts` 是两张表，分别处理。写入时先读出已有的 `checks.ticket`，去掉以 `[bmadx]` 开头的条目，再加上这五条；用户自己的条目和注释保留。
- 先核对项目里装好的 `bmad-agent-po/customize.toml` 的 `[workflow]` 下有 `checks.ticket`；没有时不写，在汇报里说明。
- `Unknown:` 是 BMad 认的开工闸门（`tickets.py` 按它判断能不能开工），只改 `refined: false` 挡不住已经细化过的故事。

### 4.8 五个文件的内容

| 文件 | 写入 |
|---|---|
| `_bmad/custom/bmad-build.toml` | `[workflow]`：HANDOFF + ON_COMPLETE + `persistent_facts`（TESTS、STAGING、STANDARDS），以及 4.4 的两项审查 |
| `_bmad/custom/bmad-build-auto.toml` | `[workflow]`：HANDOFF + `persistent_facts`（TESTS、STAGING、STANDARDS），以及 4.4 的两项审查 |
| `_bmad/custom/bmad-retrospective.toml` | `[workflow]`：只写 ON_COMPLETE |
| `_bmad/custom/bmad-agent-po.toml` | `[agent]`：`persistent_facts`（STAGING）；`[workflow]`：`checks.ticket`（CHECKS） |
| `_bmad/custom/bmad-agent-architect.toml` | `[agent]`：`persistent_facts`（STANDARDS_ARCH） |

规则：
- 目标文件已存在时先读，只增改上表列出的键，保留其他已有配置，不要整体覆盖。
- 已有同 `id` 的审查项时：`instruction` 里含 `Test scope (bmadx):` 的是本技能写的，按 4.4 重新生成；不含的是项目自己的定制，不要覆盖，在汇报里说明，由用户决定怎么合并。
- 先核对键还在：在项目里装好的 `bmad-build`、`bmad-build-auto`、`bmad-retrospective` 的 `customize.toml` 的 `[workflow]` 下，确认上表要写的键（`implementation_handoff`、`on_complete`）都有声明。某个技能已经没有这个键时，不要给它写这个键（写了也不会生效），在汇报里说明哪个功能因此不可用。
- 已有的 `implementation_handoff` 或 `on_complete` 不是空值、也不等于 HANDOFF 或 ON_COMPLETE 时，不要覆盖，在汇报里说明，由用户决定怎么合并。例外：它是本技能写入的内容（旧版或当前版）时直接换成新版。本技能写入的内容指：`implementation_handoff` 以 `Launch a subagent with no prior conversation context. Call the Agent tool with`、`Launch a subagent with no prior conversation context. If your subagent tool lets you choose the model and reasoning effort` 或 `Launch a subagent with no prior conversation context. Choose its model by the host you are running in` 开头；`on_complete` 以 `Run the bmad-max-kanban skill to refresh kanban.md`（改名前的旧版）或 `Run the bmadx-kanban skill to refresh kanban.md` 开头。
- 已有文件里 `workflow` 的键写成了点号形式（`workflow.on_complete = ...`）或已有 `[workflow]` 表时，把键写进同一处，不要再新建一个 `[workflow]` 表，否则 TOML 会因重复定义而无效。写完用 `uv run python -c "import tomllib,sys; tomllib.load(open(sys.argv[1],'rb'))" <文件>` 确认能解析。
- `bmad-build-auto` 不加 ON_COMPLETE：编排器常同时跑多个 `bmad-build-auto`，同时重写 `kanban.md` 会互相覆盖；批量跑完后手动运行 `/bmadx-kanban`。
- 不要动 `.claude/skills/` 里的 `customize.toml`（每次更新都会被覆盖）。
- 审查子代理不在此设置：BMad 规定它们必须与当前会话同模型档位。

## 5. 写入术语与记录约定

在项目根目录的 `AGENTS.md` 里写入下面这个区块（含首尾两行标记），让所有 AI 工具统一理解这几个词和「记暂缓 / 记待办」的去处：

写入规则（先看规则，再写下面的区块）：
- `AGENTS.md` 不存在就新建，内容只有这个区块。
- `AGENTS.md` 已存在、两个标记各出现一次且开始标记在前：替换从开始标记到结束标记的整段内容（含这两行标记）。两个标记都没有：把区块追加到文件末尾。标记只有一个、重复出现或顺序颠倒：不改动 `AGENTS.md`，在汇报里说明，请用户先整理。改名前的旧区块（`<!-- bmad-max:glossary -->` 到 `<!-- /bmad-max:glossary -->`）按同样的规则处理：成对时整段换成新区块，并在汇报里说明；新旧区块都在时，删掉旧区块。区块外的内容一律不动，`bmad-project-context` 维护的 `<!-- bmad:context -->` 区块也不动。
- `CLAUDE.md`：不存在就新建，内容只有一行 `@AGENTS.md`；已存在但没有单独一行 `@AGENTS.md` 时，在文件开头加上这一行，其余内容不动；已有这一行就不改。
- 不要把区块写进 `CLAUDE.md`；`CLAUDE.md` 里已经有 `bmadx:glossary` 或改名前的 `bmad-max:glossary` 区块时，删掉这个区块（含标记），并在汇报里说明。删除前按 `AGENTS.md` 的规则校验标记：两个标记各出现一次且开始标记在前才删；只有一个、重复或顺序颠倒时不改 `CLAUDE.md`，在汇报里说明，请用户先整理。

术语区块里 BMad 版本那一条按第 2 步之后实际读到的版本写：两处技能目录（`.claude/skills`、`.agents/skills`）里 core-tools、method 的版本全是 7.2.1，就写下面区块里那一条「本项目的 BMad 固定为 v7.2.1……」；有任何一处不是（比如用户这次不升级，或两处版本不一致），改写成「本项目的 BMad 是 <各处实际版本>，不是 bmadx 核对过的 7.2.1；看板和完成钩子可能不准，升级前重跑 `/bmadx-install`」，并在汇报里说明。

区块内容：

```markdown
<!-- bmadx:glossary -->
## BMad 术语与记录约定

由 bmadx-install 维护，重装时整块替换；要保留的内容请写在区块外。

- 术语：initiative = 专项，retrospective = 复盘，deferred = 暂缓，backlog = 待办池。
- 要改代码时走 `bmad-build`（无人值守时走 `bmad-build-auto`），由它写 plan、记决定和暂缓；只有错别字、格式、忽略文件、配置清理这类小修小补可以直接改。用户说「直接改」时照做，并提醒这次改动不会有 plan，看板会把它列为流程外改动。
- 「记暂缓：……」：先看是开发的事还是测试服务器上的事。测试服务器上的事（不用改仓库里任何文件）按下面「测试环境记录」用 `--type 暂缓` 记；开发的事追加到当前专项文件夹的 `deferred-work.md`，即 `{output_folder}/{active_initiative}/deferred-work.md`。两个值用 `uv run _bmad/scripts/resolve_config.py --project-root . --key core.output_folder --key core.active_initiative` 读取；输出里的 `{project-root}` 要换成项目根目录的实际路径；输出里没有 `core.active_initiative` 时，和 BMad 的 `tickets.py` 一样看 `{output_folder}` 顶层：名字以 `program-`、`initiative-`、`epic-` 开头、里面有同名 `.md` 的文件夹只有一个时，就写进那个文件夹的 `deferred-work.md`；没有或不止一个，或 `core.active_initiative` 指的文件夹不存在时，改用 `{output_folder}/deferred-work.md` 并告诉用户。写在当天的 `## Deferred from: 手动记录 (YYYY-MM-DD)` 标题下（没有就在文件末尾新建），一条一个 `- ` 开头的条目；只追加，不改已有内容。
- 「记待办：……」：先看是开发的事还是测试服务器上的事。测试服务器上的事按下面「测试环境记录」用 `--type 待办` 记；开发的事交给 Sofia（bmad-agent-po），写成待办池 `backlog/` 里的一张工单。
- 「记住：……」：测试服务器上的事实（部署的是哪个提交、设置的值、服务器情况）不进项目记忆，按下面「测试环境记录」记（只是看到的情况用 `--type 观察`，不要写成改动）；正式环境的事实不归这里记；其余写进项目记忆 `{output_folder}/.memlog.md`（`output_folder` 按「记暂缓」的方法读取），不要只写进你自己的私有记忆：这个文件各 agent 共用。文件不存在时先运行 `uv run _bmad/bmadx/scripts/memlog.py init --path <文件> --field topic=项目记忆`，然后运行 `uv run _bmad/bmadx/scripts/memlog.py append --path <文件> --type <类型> --by user --text "……"`（脚本由 bmadx 自带；BMad 7 起不再有 `_bmad/scripts/memlog.py`），类型用 `decision`、`constraint`、`preference`、`fact`、`question`、`assumption` 之一。只追加：推翻旧条目时追加一条新的并写明推翻哪条，不改旧条目。必须遵守的规则不记在这里，请用户用 `bmad-project-context` 写进 `AGENTS.md`。
- AI 替用户做的选择也记进项目记忆：用户说「跳过」「你来定」，或无人值守运行时你替用户选了会影响结果的方案，用 `--type decision --by ai`，正文写选了什么、还考虑过哪些选项、为什么这样选。用户明确跳过、你也没有替他定的问题，用 `--type question --by ai` 记下问题和可选项。只记用户会在结果里注意到的选择，纯实现细节照常写在 plan 的 `## Implementation Notes`。
- 用户问「之前记过什么」，或需要了解项目背景时，先读项目记忆。
- 「看待办 / 看板」：运行 bmadx-kanban。
- 测试环境记录：测试服务器上的事记在项目根目录的 `STAGING-LOG.md`，用 `uv run _bmad/bmadx/scripts/envlog.py`，不要手改这个文件。只在本机运行（`localhost`、本机 docker）不算，不用记。测试机的固定信息写在 `docs/deploy.md`。
  - 你在测试服务器上做完或看到了一次部署、回退、设置改动、服务器操作：运行 `envlog.py add --type <类型> ...`。各类型的必填参数：
    - 部署、回退：`--object <机器/服务，如 test-1/api> --content <提交号或版本> --reason --result <成功|失败>`
    - 设置：`--object <机器/服务 设置项> --content <改前 → 改后> --reason --result`
    - 服务器：`--object <机器> --content <做了什么> --reason --result`
    - 缺的字段问用户，不要编；事情发生在过去时加 `--time "YYYY-MM-DD HH:MM"`。对象写成 prod、production、正式、生产、线上这类正式机名字的，脚本会拒收：那是正式环境的事。
  - 只是看到的情况（比如「测试机延迟升高」），没有改动：`--type 观察 --content … --reason <在哪看到的>`；改动之后的效果：`--type 结果 --content … --ref <是哪次改动>`。
  - 测试下来正式环境也要照做的、代码以外的改动（环境变量、设置、服务器参数）：`--type 上正式 --object <服务> --content <要做的事，环境变量只写变量名> --reason`。定版时运营者选进 CHANGELOG 的「升级注意」，正式环境上线时照做。
  - 还没做的事用 `--type 待办 --content … --reason … --due <到期时间，定不了写「未定」>`，决定先不做的用 `--type 暂缓 --due <什么情况下重新考虑>`；做完或放弃时用 `--type 完成 --ref <编号> --result …` 或 `--type 放弃 --ref <编号> --reason …` 关掉。记错了用 `--type 更正 --ref <编号> --content <正确的说法> --reason`，不改旧行。
  - `add` 只把记录放进队列（`<git 公共目录>/bmadx/ops-pending/`），不改工作区。在发布分支上、工作区干净、并且用户确认没有会话在构建时，可以运行 `envlog.py flush` 把队列提交进 `STAGING-LOG.md`（只提交这一个文件，不推送）；不提交也行，定版时队列里的记录随定版提交一起写进去。
  - 记录写进被操作的那个项目：在一个会话里操作了别的项目 B 的测试服务器，用 B 自己的脚本记到 B 的 `STAGING-LOG.md`：`uv run <B 的根目录>/_bmad/bmadx/scripts/envlog.py --project-root <B 的根目录> add ...`（`--project-root` 写在 `add` 前面）。B 没装 bmadx 0.4.0 时告诉用户，不要记到当前项目。
  - 改测试服务器上的设置不是开发任务：不建工单、不写 plan，也不改 CHANGELOG、memlog 和文档。同一件事里需要改仓库文件的部分（比如默认值、部署脚本、仓库里的配置文件），另外建一张工单，工单里写明记录的编号。
  - 不写密钥、密码、令牌的真实值，只写「已轮换」「改成环境变量 XXX」这类说法。
- 「把工单 X 转成测试环境记录」：先向用户确认转换，以及工单之后标为 dropped。改动还没执行的记成 `待办`（到期时间问用户，定不了写「未定」）；已经执行的，请用户给出改前改后和结果，记成对应类型的事件，没有证据不要记成事件。都带上 `--source <专项文件夹>/<工单编号>`（如 `initiative-checkout/1.2`，只写编号会被拒：不同专项里同号的工单会混；同一张工单同一类记录记过就沿用那一条，不会重复）。确认记录已经进了队列，再请 Sofia 把工单标为 dropped，Notes 写 `Dropped: 转为测试环境记录 <编号>`。
- 正式环境的反馈：运营者把正式部署目录里记的反馈条目（带 `F-` 编号）贴给 Sofia 时，她先按 `F-` 编号查重（包括已 `dropped` 的工单）：已经有工单的不再新建，把新情况补进那张工单的 Notes；没有的当普通输入建工单，Notes 写 `Feedback: F-YYMMDD-xxx`（不写仓库外的路径）；决定不做的建好后直接标 `dropped`。定版时（日期和 semver 都一样），来自这类工单的 CHANGELOG 条目末尾带上同一个 `F-` 编号。
- 推送、定版、线上测试：
  - **本目录的对话只操作测试服务器，不操作正式服务器；正式环境的事交给运营者另行安排。**
  - 推送和对外发版（如 GitHub Release）：先列出要推的提交和标签，用户确认后再执行；推送后核对远端的标签指向预期的提交。
  - 线上测试（在测试服务器上部署、回退、改设置、做服务器操作）不用定版，也不用先推送；做完按上面「测试环境记录」记一条。测试机还没指定、没核实之前，只在本机测试。
- 「定版」：请用户输入 `/bmadx-release`（定版必须用户亲自触发）。定版是写 CHANGELOG、在本地提交并打版本标签；推送另经用户确认。bmadx 到定版为止。
- 以 `[bmadx]` 开头的定制条目（`_bmad/custom/*.toml` 里的 `persistent_facts`）由 bmadx-install 维护，重装时会被替换：项目自己的条目不要用这个前缀。
- 本项目的 BMad 固定为 v7.2.1（提交 `5b9138e`），由 bmadx 核对过。`bmad setup` 或 `bmad` 提示有新版本时不要升级：等 bmadx 发布核对过新版本的版本后，重跑 `/bmadx-install` 升级。
- 对话和文档正文用中文，但写进 BMad 文件的字段名、状态值和行前缀（如 `status: built`、`refined: false`、`Open question:`、`Decision:`）保持英文原文：BMad 和看板的脚本按英文解析。
<!-- /bmadx:glossary -->
```

## 6. 执行 bmad setup

前 5 步全部完成后，用 Skill 工具调用 `bmad`，参数为「setup」（首次安装和重装都用这个参数），并严格按其 `references/setup.md` 的流程走：先 `--status` 检查，再按需 Fix（配置问题逐条询问用户、写入 `_bmad`）。

规则：
- `_bmad/` 下除了第 4 步的五个覆盖文件（由本技能负责），其他内容都只由 bmad setup 写，不要用别的方式写。
- setup 只会补充 `_bmad/scripts` 与配置，不会改动第 4 步写的 `_bmad/custom/*.toml`；完成后确认这五个文件仍在且内容未变。
- setup 里的删除、迁移类操作仍须先问用户。
- setup 会问 bmadx 的「版本方案」（`version_scheme`）：项目按语义化版本（如 v1.2.3）定版答 `semver`，按日期（如 v26.12.05，同一天第二版 v26.12.05.1）定版答 `date`。仓库里已有版本标签时，看标签推荐对应的方案。只接受这两个值。
- setup 提示 BMad 有新版本时不要更新：BMad 固定在第 2 步的版本。setup 的修复步骤里如果有更新技能（`npx skills update`）这一项，跳过它，只做配置和脚本的修复；其余修复照常做。
- 完成后按第 2 步的方法重新读 core-tools 和 method 的版本，汇报和版本提醒以这次读到的为准；并确认 `_bmad/bmadx/scripts/memlog.py`（「记住」要用）和 `envlog.py`（测试环境记录要用）已装上；旧版的 `ops.py` 还在时告诉用户（它记的是旧格式，不要再用）。
- setup 之后再核对一次两处技能目录（`.claude/skills`、`.agents/skills`）里 core-tools、method 的版本，和第 5 步写术语区块时用的不一样时，按第 5 步的规则改写那一条，并在汇报里说明。

## 7. 建立项目规则（可选）

bmad setup 完成后，按项目情况决定是否运行 `bmad-project-context`。它是对话式的，每次写入都要用户批准，所以不要自动运行。

**无人值守运行**：不运行，只在汇报里提醒，下面的判断都跳过。

先判断项目里有没有已有内容：运行 `git ls-files --cached --others --exclude-standard`，去掉 `.claude/`、`.agents/`、`_bmad/`、`_bmad-output/` 下的文件，以及 `AGENTS.md`、`CLAUDE.md`、`kanban.md`、`.gitignore`、`skills-lock.json`，看还剩不剩文件。

- **有剩余文件（已有代码或文档的项目）**：问用户「要现在运行 bmad-project-context 建立项目规则吗？」。用户同意时，用 Skill 工具调用 `bmad-project-context`，并在调用时说明：`AGENTS.md` 里的 `<!-- bmadx:glossary -->` 区块由 bmadx-install 维护，保持原样，不要并入、改写、移动或列进改动清单。用户拒绝时跳过，在汇报里提醒以后可以运行 `/bmad-project-context`。
- **没有剩余文件（空项目）**：不运行。在汇报里提醒：写好专项（initiative）后再运行 `/bmad-project-context`，它会以专项文件为依据建立规则。

## 汇报

用简体中文，简短列出下面各项。

汇报字段：
- git：新建还是已存在
- 两组 BMad skills 各装了几个（或已是最新）
- core-tools、method 各自的版本号（第 6 步之后读到的）；任一个读不到或不是 7.2.1，都附上第 2 步的提醒；用户不同意升级或无人值守而跳过第 2 步时说明
- 第 1A 步：没做（没有旧记录）、迁移了几条（测试环境几条、导出几条），导出文件的路径和哈希、在等回执，还是已核对回执删掉了导出文件
- `version_scheme` 的值，`_bmad/bmadx/scripts/` 下的 `memlog.py`、`envlog.py` 是否装上
- bmadx 模块（`bmod-bmadx`、bmadx-kanban、bmadx-release、bmadx-standards）是否装上
- 五个覆盖文件：各自新建、更新还是因冲突未改；测试范围（TESTS）、两项审查、服务器规则（STAGING）、规范（STANDARDS）和 Sofia 的五项检查（CHECKS）是否写入
- `AGENTS.md` 术语区块：新建、追加、替换，还是因标记不成对未改
- `CLAUDE.md`：是否新增了 `@AGENTS.md` 引用、是否删除了旧区块
- bmad setup 结果：是否 current
- bmad-project-context：已运行、用户拒绝、空项目未运行，还是无人值守未运行

提醒用户：
- `bmad-build` 的 oneshot 路线（小改动）不派实现子代理，不受 4.1 的模型设置影响；它的模板在完成钩子前写着「停下等用户」，AI 可能不会自动刷新看板，oneshot 之后看板没变时手动运行 `/bmadx-kanban`。
- `bmad-build` 和 `bmad-retrospective` 跑完会自动刷新看板；Sofia 把工单标为 done 后，或跑完 code review、批量跑完 `bmad-build-auto` 后，如需更新看板，手动运行 `/bmadx-kanban`。
- 看板「六、待发布」是下个版本 changelog 的草稿；要定版时运行 `/bmadx-release`（日期方案按天补齐还没定版的日子）。看板「七、测试环境」来自 `STAGING-LOG.md`，「八、整理建议」列出不符合规范、可以归档和可能过期的地方。
- 没有做 `git commit`。做了第 1A 步、有导出文件时，等运维侧回执核对完再提交。
