---
name: bmadx-release
description: 手动定版发版：汇总上次发版以来可发布的改动，建议版本号（语义化版本），或按日期补齐还没定版的日子（日期版本 vYY.MM.DD），把运营者选中的「上正式」写进 CHANGELOG 的升级注意，经用户确认后写入 CHANGELOG.md 和测试环境记录 STAGING-LOG.md（运营者同意时连 README.md）、本地提交并打 tag（不 push）。只在用户输入 /bmadx-release 时使用。
disable-model-invocation: true
---

# bmadx-release

把上一个版本 tag 以来可发布的改动定成新版本。待发布内容和看板「六、待发布」来自同一份扫描数据。bmadx 到定版为止：正式环境只部署打过标签、已推送的版本，由运营者在正式部署目录另行安排，它从 CHANGELOG 的「升级注意」知道上线时要额外做什么。

项目的版本方案（`bmad setup` 时回答的 `version_scheme`，扫描结果 `unreleased.version_scheme`）决定走哪条路：`semver` 走第 1 到 6 步；`date` 走下面的「日期定版」一节，不走第 2 到 6 步。

## 规则

- **只在用户亲自触发、且有人在场时运行**：无人值守时不运行，说明原因后结束。
- **前置依赖**：`uv`、git 仓库，以及装在本技能旁边（同级文件夹）的看板脚本 `{skill-root}/../bmadx-kanban/scripts/kanban.py`（`{skill-root}` 是本技能所在文件夹）。缺任何一项就如实说明并停下；缺看板脚本时请用户重跑 `/bmadx-install`。
- **确认之前不改受版本管理的文件**：第 1 到 5 步（日期定版是 D1 到 D4）只读，只会刷新被忽略的 `kanban.md`；用户明确同意后才写入、提交、打 tag。测试环境记录队列里的记录不用先提交：定版时随定版提交一起写进 `STAGING-LOG.md`。
- **不 push、不建 GitHub Release**：最后给出命令，由用户决定。
- **如实**：changelog 的每一条都要对应扫描结果里的一个 plan 或提交，或者 `## [Unreleased]` 里用户手写的内容；不编造，不漏报破坏性变更。
- **已发布的版本段落永远不改**：CHANGELOG.md 里已有的版本段落一个字都不动，尤其是「升级注意」：正式部署目录按条目的位置给不带 `S-` 编号的条目编号，插入、删除、调换都会让编号变。要补充就在下一版写一条新的。
- **CHANGELOG 的格式是 bmadx 和正式部署目录的接口**：版本标题里必须有完整的版本标签，同一个版本只出现一次；小节顺序固定为「升级注意」「破坏性变更」，然后是「新增」「变更」「修复」「移除」「安全」，空的不写；不能有二级标题。

## 升级注意怎么写

「升级注意」写上线这一版时代码以外要做的事，每条一行：`- [<范围>] <要做的事>`，来自「上正式」的条目末尾加 `（S-YYMMDD-xxx）`。

- 范围必填：compose 里的服务名（多个用顿号，如 `[web、api]`），或共享资源 `[共享:数据库]`、`[共享:设置]`、`[共享:网关]`、`[共享:数据卷 <卷名>]`，或整个项目都要做的 `[全部]`。别的写法脚本会拒绝：英文逗号（`[web, api]`）、不在这四种里的共享资源、重复的服务名、测试机写法（`[test-1/api]`）、文件名（`[.env]`，改写成用到它的服务）。
- 已发布版本的「升级注意」一条都不能改、删或调换顺序（运维侧按位置编号记执行状态），要补充就写进新的一版；CHANGELOG 里同一个版本也只能有一段。脚本定版时会对比提交前后的 CHANGELOG，违反就拒绝。
- 要做的事一句话写清；环境变量只写变量名，不写值。
- 来源：这一版的 plan 和提交里的数据库迁移、新增或改名的环境变量和设置项、要手动执行的步骤（不带编号）；运营者选进这一版的「上正式」（带 `S-` 编号）。都没有就不写这一节。
- 「上正式」从扫描结果的 `staging.promote`（或日期定版计划的 `promote_candidates`）里选：列给用户，由用户确认哪些进这一版；没选的留到下一版，汇报里列出。带 `corrected` 的条目被更正过，先请用户看过再选。
- 来自带 `Feedback:` 的工单的条目（任何小节），末尾带上同一个 `F-` 编号，如「修复直播间切线后比分不刷新（F-261208-2d9）」。

## README

确认版本之前，列出这一版新增的功能、部署变化、命令变化，问用户要不要补进 README（写法见 bmadx-standards 的 README 规范）。用户同意的修改和 CHANGELOG 进同一个定版提交；不同意就不改。AGENTS.md 不在定版时改，只通过 `/bmad-project-context` 更新。

## 1. 收集改动

先确认工作区干净：`git status --porcelain` 有输出就停下，请用户先提交或处理（`kanban.md` 被写进了本地的 `.git/info/exclude`，不会出现在输出里）。工作区不干净时后面的检查和询问都没有意义。

然后扫描（不要加 `--initiative`：待发布是全项目范围）：

```bash
uv run "{skill-root}/../bmadx-kanban/scripts/kanban.py" scan
```

读输出里的 `unreleased`（字段含义见 bmadx-kanban 的 `references/sources.md` 第六部分）：

- 有 `error`：原样转述，停下。`warnings` 不为空时告诉用户。
- `version_scheme` 是 `date`：转到「日期定版」一节。
- 扫描结果里 `staging.pending` 大于 0：测试环境记录队列里还有没提交的记录，第 6 步会随定版提交一起写进 `STAGING-LOG.md`，告诉用户一声。`staging.promote` 不为空：还有没交给定版的「上正式」，第 4 步按「升级注意怎么写」请用户选。
- `on_release_branch` 为 false：待发布是按发布分支 `release_branch` 算的，当前分支 `current_branch` 不是它。请用户先切到发布分支再运行，停下。
- `count` 为 0 且 `breaking` 为空：再看 `merge_changes`、CHANGELOG.md 的 `## [Unreleased]` 段落有没有用户手写的内容，以及 `staging.promote` 有没有要交给定版的「上正式」。有任何一样就继续（这时 `suggested_version` 为空，请用户定版本号；只有「上正式」时一般是修订号加一）；都没有才告诉用户上次发版以来没有可发布的改动，停下。
- `first_release` 为 true：这是首次发版，范围是整个提交历史。条目很多时，问用户是全部列出，还是从某个提交开始算，或者只写一条「首个版本」。
- `untracked_plans` 不为空：产出目录不受版本管理，plan 没法和提交对应，条目都按提交列出。起草时可以参考这些 plan 的标题和 Intent，把提交说明改写得更清楚，但每条仍以提交为准。
- `merge_changes` 不为空：这些合并提交在合并时另外改了代码，普通提交里没有。逐个告诉用户，问要不要写进 changelog。

## 2. 发版前检查

逐项检查，把结果列给用户：

- **当前分支**：报告分支名；不是 `main` 或 `master` 时，问用户是否确实在这个分支发版。
- **待验收的工单**：各专项的 `board.columns.to_accept`，加上未归属待办池 `unassigned.backlog.columns.to_accept`。这些工单（built 但没标 done）不会写进这一版的 changelog，但代码已经在当前提交里，会随这个 tag 一起发出去。列出来，问用户是先去找 Sofia 标 done 再重新运行，还是不带它们继续（之后标 done 时，它们会作为「随上一版发出，本次补记」进入下一版）。
- **没验收的破坏性变更**：`breaking` 里带 `unaccepted` 的条目，工单还没验收，但破坏性的代码已经在发布范围里。必须告诉用户；继续发版时它们照样写进「破坏性变更」，注明工单尚未验收。
- **扫描不完整的范围**：某个专项或待办池的 `board` 带 `error`（没有列）或 `approximate`（外部看板没同步）时，列出是哪几个，说明待验收清单可能不全，问用户是否继续。
- **需要核对的条目**：带 `no_impl`（可发布但找不到实现提交）或 `plan_deleted`（实现提交的 plan 已删）的条目，列出来请用户确认要不要写进这一版。
- **复盘结论**：本版涉及的 epic 有复盘（`items.epic_retrospectives`）且 `verdict` 为 `rejected` 时，提醒用户。
- **测试**：按项目 `AGENTS.md` 里写的验证命令运行；没写时，从 `package.json` 的 `test` 脚本、`pyproject.toml`、`Makefile` 等推断，推断不出就问用户用什么命令，用户明确说不跑才跳过。测试失败就停下。

## 3. 定版本号

- 建议值是 `unreleased.suggested_version`，说明理由（`suggested_bump` 和依据的条目）。没有 tag 时，建议值以版本号文件里的版本（`base_version`）为起点。`suggested_bump` 为 `release` 表示上一个 tag 是预发布版（如 `v1.1.0-rc.1`），建议定稿成同号正式版。
- 找出项目里写着版本号的文件：`package.json` 的 `version`、`pyproject.toml` 的 `[project] version`、`Cargo.toml` 的 `[package] version`、根目录的 `VERSION` 文件，以及 BMad 模块记录 `bmod-<code>/bmod.toml` 的 `[bmod] version`（不看点号开头的目录，那里是装好的副本；`bmad setup` 读这个值提示更新，发版时必须一起改）。只改确实存在的。`pyproject.toml` 写的是 `dynamic = ["version"]`（版本由 git tag 等决定）时不改它。这些文件里的版本号和上一个 tag 对不上时，告诉用户。
- 找出会记录项目版本号的 lock 文件：`package-lock.json`、`uv.lock`、`Cargo.lock`。有的话，第 6 步用对应工具同步（`npm install --package-lock-only`、`uv lock`、`cargo update -p <包名>`），不要手改。
- tag 的写法沿用上一个 tag（是否带 `v` 前缀）；还没有 tag 时用 `v` 前缀。
- 请用户确认版本号或给出别的版本号。版本号必须是 `主.次.修订`，可以带预发布后缀（如 `1.2.0-rc.1`），不能带构建元数据（`+...`），否则下次扫描认不出这个 tag，会把这一版的改动再算一遍。新版本号必须按语义化版本大于上一个 tag，也不能小于版本号文件里的版本；运行 `uv run "{skill-root}/../bmadx-kanban/scripts/kanban.py" tag-check --tag <tag>`：本地或远端已经有同名、或只差 `v` 前缀的标签（如已有 `1.2.0` 时不能打 `v1.2.0`）时报错，请用户换一个；`remote_checked` 为 false 时确认单里写明「远端标签没核对」。输出里的 `staging_queue` 是此刻测试环境记录队列的快照，第 5 步写进确认单（条数），第 6 步原样交给 `--queue`：只有这些记录会写进这一版，之后才进队列的留到下一版；确认过的记录被改了或不见了，脚本会拒绝。迁移在等运维侧回执（`prod-export.md` 还在）时它会报错，先跑完迁移的 finish 或 restore。

## 4. 起草 changelog

先看已有的 CHANGELOG.md：

- 不存在：按 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 新建。
- 已存在且是 Keep a Changelog 格式（版本标题形如 `## [1.2.0] - 2026-01-01`）：沿用。
- 已存在但格式不同（比如 `## v1.2.0`）：沿用它的标题写法和分类方式，并告诉用户。
- 文件末尾有版本对比链接（形如 `[1.2.0]: https://…/compare/v1.1.0...v1.2.0`）时，按同样格式补上新版本的链接。

这一版的段落（Keep a Changelog 格式时）：

```markdown
## [1.3.0] - 2026-11-28

### 升级注意
- [共享:数据库] 运行迁移 0061（新增 score_cache 表）
- [api] 新增环境变量 `WS_PING_INTERVAL`（S-261208-b72）

### 破坏性变更
- ……

### 新增
- 折扣码校验：输入无效或过期的折扣码时提示原因（工单 1.2）

### 修复
- 修复登录超时
```

- 标题里的版本号不带 `v`；日期用今天。
- 分类顺序：升级注意、破坏性变更、新增、变更、修复、移除、安全；空的分类不写；`other` 不写。升级注意按上面「升级注意怎么写」。`breaking` 里的条目写进「破坏性变更」，同时不再在原分类里重复。
- 每条写成给用户看的一句话：plan 读它的 Intent（Problem / Approach）改写，附「工单 <ref>」（`ref` 是工单的全局编号，如 `1.2`；下次扫描靠这个写法认出已发布的工单，不要改成别的说法，也不要用 plan 里的局部编号 `ticket`，它在不同 epic 之间会重复）；提交用它 Conventional Commits 前缀后面的描述。同一件事的 plan 和提交合成一条。
- 带 `shipped_earlier` 的 plan：在条目末尾注明「（已随 <上一个 tag> 发布，本次补记）」。带 `rework` 的：注明是对已发布功能的修改。带 `unaccepted` 的破坏性变更：注明「工单尚未验收」。
- CHANGELOG.md 有 `## [Unreleased]` 段落、里面有用户手写的内容时，把这些内容并入新版本段落，`## [Unreleased]` 保留为空标题。

## 5. 展示发版计划，等用户确认

一次性列出：

- 版本号和 tag 名
- 当前分支和 HEAD 的提交 SHA（第 6 步开始前要核对它们没变）
- 第 4 步的 changelog 段落全文，以及插入位置
- 要改的版本号文件，每个文件改前、改后的那一行；要同步的 lock 文件和命令
- 选进这一版的「上正式」（编号和升级注意里的写法）、没选的；队列里要一起写进 `STAGING-LOG.md` 的记录条数
- README 要改的地方（用户同意补的话）
- 提交信息：`chore(release): 发布 <tag>`
- tag：带说明的 tag，说明内容就是这一版的 changelog 段落

问用户「确认按这个计划发版吗？」。用户要改哪里就改了再展示，直到用户明确同意。没有明确同意不进入第 6 步。

## 6. 执行

开始前再核对一次：当前分支和 HEAD 与第 5 步展示的一致，`git status --porcelain` 没有输出，tag 仍不存在。任何一项变了就停下，说明变化，回到第 1 步重新扫描，不要拿旧计划去发新代码。

1. 写 CHANGELOG.md：文件不存在就新建，开头是 `# Changelog` 和一句说明（格式遵循 Keep a Changelog，版本号遵循语义化版本）；新版本段落插在已有版本段落之前（有 `## [Unreleased]` 时插在它后面）。**选中的「上正式」不要写进去**，第 3 步交给脚本，它会接在这一版「升级注意」的末尾、带上编号。用户同意改 README 时一起改。
2. 改版本号文件里的那一行，别的不动；按第 3 步同步 lock 文件。
3. 把改好的文件交给脚本（`--files` 列出第 1、2 步改过的全部文件，逗号分隔，必须含 `CHANGELOG.md`，不要列 `STAGING-LOG.md`；没选「上正式」时不带 `--promote`）：

```bash
uv run "{skill-root}/../bmadx-kanban/scripts/kanban.py" semver-apply --tag <tag> --files CHANGELOG.md,package.json --queue '<tag-check 输出的 staging_queue>' --promote - <<'PROMOTE'
[{"id": "S-261208-b72", "scope": "api", "text": "新增环境变量 `WS_PING_INTERVAL`"}]
PROMOTE
```

   脚本先核对：在发布分支上、工作区里只有 `--files` 列出的改动、标签（归一化后）没被占用、CHANGELOG 里这个版本的段落正好一个、别的版本段不重复、已发布版本的升级注意没被改动、说明的格式（升级注意在最前、条目写成 `- [范围] 要做的事` 且范围合规、没有二级标题）和密钥；确认过的队列记录还在且没变。文件末尾的链接定义（`[1.2.0]: https://…`）留在文件末尾，升级注意写进版本段落里。都通过后，把要写的全部内容存进进度文件，再写 `STAGING-LOG.md`（队列里的记录和每个选中条目的「完成」，结果写「已交给 <tag>」），只提交这几个文件（`chore(release): 发布 <tag>`），打带说明的标签（说明是这一版的 CHANGELOG 段落），确认队列记录进了提交后清队列。不推送。
4. 成功时输出 `tags`、`files`、`promoted`、`staging_recorded`、`staging_cleared`（`staging_kept` 不为空时：这些队列文件和写进去的内容不一致，没清，请用户核对）和推送命令 `push`。运行 `git show --stat <tag>` 确认 tag 指向定版提交、提交里只有列出的文件。
5. 运行看板刷新（bmadx-kanban 技能，或 `kanban.py scan` 后 `write`），让「六、待发布」清空。

失败时：
- 核对没通过（退出码 1，或 2 且没提到进度文件）：什么都没写，按错误处理后从第 3 步重来。
- 中途失败：脚本写过的 `STAGING-LOG.md` 已恢复，你改好的文件留在工作区，进度存在 `.git/bmadx/release-state.json`。问题解决后运行 `uv run "{skill-root}/../bmadx-kanban/scripts/kanban.py" release-apply --resume` 接着做（不要再改那些文件；被改过的文件会让续跑停下）。
- 不要手动删标签、删进度文件或 `reset --hard`。

## 日期定版（`version_scheme` 为 `date`）

一次补齐所有还没定版的日子：有改动的每一天一个版本，版本号就是那天的日期 `vYY.MM.DD`，同一天再定一版是 `vYY.MM.DD.1`、`.2`……（旧写法 `vYYYY.MM.DD(.N)` 共用序号）。标签打在哪由脚本决定：更早的日子打在当天最后一个对外改动的提交上，版本说明写进标签注释；最新的一天打在这次的 CHANGELOG 提交上。怎么分天：只看发布分支的第一父链（合并进来的改动按合并那天算），按提交时间的本地日期；只改 BMad 产出、只改测试环境记录（`STAGING-LOG.md`，以及 0.3.x 的 `OPS.md`）、定版提交都不算对外改动，不会让某一天成为一个版本。看板「还有几天没定版」用的是同一套算法。没有可定版的日子、但还有没交给定版的「上正式」时，按今天生成一天的版本（`promote_only` 为 true），标签打在这次的定版提交上。

### D1. 先刷新看板

运行 bmadx-kanban 技能刷新 `kanban.md`，让用户看到这次要定版的内容。看板写入失败不影响定版，在汇报里说明。

### D2. 生成计划（只读）

```bash
uv run "{skill-root}/../bmadx-kanban/scripts/kanban.py" release-plan
```

输出是一个 JSON：
- 错误说「还有一次没做完的定版」：告诉用户，按 D5 的说明运行 `release-apply --resume` 接着做完，再从 D1 重新来。
- `ok` 为 false：原样转述 `error`，停下。退出码 1 是参数或设置不对（比如版本方案不是 date、起点不存在）；退出码 2 是现在不安全：不在发布分支、工作区不干净、git 被占用、迁移在等运维侧回执、提交日期前后交错、起点不在主线上、本地或远端已有同名标签。
- 错误说要指定起点（项目还没有任何日期标签，或上一个日期标签不在主线上）：问用户从哪里开始算，然后加 `--since` 重跑。`--since YYYY-MM-DD` 从这一天算起（含这一天）；`--since <提交号>` 从这个提交之后算起（不含它），提交必须在发布分支的主线上。
- `days` 为空：上次定版以来没有可定版的改动，也没有要交给定版的「上正式」，告诉用户，停下。`promote_only` 为 true：这次只为「上正式」定版（今天一天），D3 至少要选一条，不选就停下；这一天没有代码改动，`notes` 可以给空字符串，脚本只写接进来的升级注意。
- 先问构建：`active_plans` 不为空时列给用户（这些 plan 正在构建：`in-progress`、`in-review`）；为空也问一句「现在有没有别的会话或工作树在构建」，因为脚本看不到别的工作树里还没写 plan 的会话。没确认没有构建就不往下走。
- `staging_pending`：测试环境记录队列里的条数，定版时随定版提交写进 `STAGING-LOG.md`，告诉用户一声。`staging_queue` 是这些记录的快照：只有它们会写进这次定版，之后才进队列的留到下一次。`promote_candidates`：还开着的「上正式」，D3 请用户选。
- `remote_checked` 为 false（没有远端，或连不上、没能核对远端的标签）：确认单里写明「远端标签没核对」。
- `warnings` 不为空时告诉用户（比如连不上远端，没能核对远端的标签：这时确认单要写明「远端标签没核对」）。

### D3. 起草每天的版本说明

每个 `days` 条目写一段说明，只写正文，不写 `## 版本号` 标题（脚本会加）：
- 按「新增、变更、修复、移除、安全」分小节，用 `### 新增` 这样的三级标题；空的分类不写，不能出现二级标题。
- 每条写成给人看的一句话，依据是那天的 `commits`（提交说明、`plans`）。提交带了 plan 时，读 plan 的标题和 Intent 写得更清楚，有工单编号就附「工单 <ref>」（编号见 D1 刷新看板时扫描结果里各专项 `board.plan_refs`）。破坏性变更（`breaking`）放在最前面的「### 破坏性变更」。
- `unreleased_notes` 是 CHANGELOG「## 未发布」里手写的内容：把每一条放进它所属的那一天，每条只用一次；判断不了属于哪天的放进最新一天。定版后「未发布」会被清空。
- 「升级注意」按上面「升级注意怎么写」：从那天的 plan 和提交里找出的迁移、环境变量、手动步骤写进这一天的 notes（`### 升级注意` 放在最前面）。**「上正式」不要写进 notes**，在计划里另外交（D5 的 `promote`），脚本会把它们接在这一天「升级注意」的末尾，带上编号。
- 「上正式」归哪一天：列出 `promote_candidates`，请用户选哪些进这次定版、每条归哪一天，默认归这批里最早的一天（较早的版本如果已经含有依赖这项配置的代码，按较早的版本上线也不会漏）。每条再定范围（`scope`）和一句「要做的事」（`text`，默认用条目的内容，环境变量只写变量名）。
- 来自带 `Feedback:` 工单的条目，末尾带上 `F-` 编号。
- README：按上面「README」一节问用户；同意时写好 README 的全文。
- 只写确实发生的改动，不编造。

### D4. 展示计划，等用户确认

一次性列出：每一天的标签名、指向的完整提交号（`sha`；最新一天写「这次的 CHANGELOG 提交」）、那天的说明全文（选中的「上正式」接在升级注意末尾的样子）、没选进这次的「上正式」、队列里要一起写进 `STAGING-LOG.md` 的条数、README 的改动、提交信息 `chore(release): 定版 <最新的标签>`，以及还没验收的风险（看板里「已构建待验收」的工单：它们的代码会随这些标签一起定版）。日期定版不跑测试；用户要求时按项目 AGENTS.md 的验证命令先跑。问用户「确认按这个计划定版吗？」。要改就改了再展示，直到用户明确同意。

### D5. 执行

把 D2 的计划 JSON 原样加上每天的 `notes`（D3 写的正文）、选中的「上正式」`promote`（每项 `{"id": "S-…", "tag": "<归到的那天的标签>", "scope": "api", "text": "新增环境变量 `WS_PING`"}`，没选就不加），用户同意改 README 时再加 `readme`（`{"text": "<README 全文>", "base_sha256": "<D2 的 readme_sha256>"}`），交给脚本：

```bash
uv run "{skill-root}/../bmadx-kanban/scripts/kanban.py" release-apply --plan - <<'PLAN'
（D2 的 JSON，days 里每项加上 "notes"）
PLAN
```

- 脚本会先重新算一遍计划，和你交的逐项比对（日期、标签名、指向的提交），并重新核对本地和远端的标签（只差 `v` 前缀的也算同名）。不要改计划里的 `days`、`token`、`since`、`promote_only`、`staging_queue`，只加 `notes`、`promote`、`readme`。
- 脚本先把要写的内容（每个文件的完整新内容、生成好的「完成」记录、要写进去的队列记录）存进进度文件，再写 `CHANGELOG.md`、`STAGING-LOG.md`（和 `README.md`），只提交这几个文件；最新的标签打好、确认队列记录进了定版提交后才清队列。说明里「升级注意」不是第一个小节、条目没写成 `- [范围] 要做的事`、有二级标题（包括下一行是 `===` 或 `---` 的写法）、哪一行像有密钥，或者「上正式」编号不是还开着的、已经手写在说明里、范围不合上面的写法时，脚本拒绝，什么都不写；CHANGELOG 里已经有这几天的同名版本段、已发布版本的升级注意被改过、确认过的队列记录变了或不见了，也会拒绝。还有没做完的定版时，换了「上正式」的选择或 README 再交计划也会被拒绝，只能 `--resume`。
- 成功：输出 `tags`（标签 → 提交）、`changelog_commit`、提交了的文件 `files`、交给这次定版的 `promoted`、写进 `STAGING-LOG.md` 的 `staging_recorded`、清掉的队列 `staging_cleared`（`staging_kept` 不为空时：这些队列文件和写进去的内容不一致，没清，请用户核对）、远端名 `remote`、推送命令 `push`（用完整的分支和标签引用，`--atomic` 一次推完；没有远端时为空）和 `warnings`（比如这次没能核对远端的标签）。
- 错误说计划之后发布分支、标签或计划内容变了：从 D2 重新来，不要拿旧计划去定。
- 中途失败（比如提交钩子拒绝、磁盘错误）：已打的标签保留，写过的文件已恢复原样（恢复不了时错误里会写明，要人工处理），队列没动，确认过的内容和进度存在 `.git/bmadx/release-state.json`。告诉用户原因；问题解决后，在同一个分支上运行：

```bash
uv run "{skill-root}/../bmadx-kanban/scripts/kanban.py" release-apply --resume
```

  脚本用进度文件里确认过的内容接着做：重做前置检查，重查剩下的标签在远端有没有被占用，只补没做完的步骤；每个文件看它是原样（照存的内容写）、已是预期内容（跳过）还是被别人改过（停下）；认「定版提交已经完成」时会比对提交里每个文件的实际内容。还有没做完的定版时，生成新计划和换一份计划执行都会被拒绝。不要手动删标签、删进度文件或 `reset --hard`。

### D6. 再刷新一次看板

运行 bmadx-kanban 技能刷新看板。定版之后才验收的工单、新的提交仍会出现在「待发布」里，这是正常的。

## 汇报

用简体中文，简短列出：版本号、提交 SHA、tag、CHANGELOG.md 新增的段落标题、改了哪些版本号文件和 lock 文件、是否改了 README、交给这一版的「上正式」和留到下一版的、写进 `STAGING-LOG.md` 的记录条数、跳过的待验收工单、看板是否已刷新。日期定版时列出每个标签和它指向的提交，推送命令用 `release-apply` 输出的 `push`。最后给出推送命令（脚本输出的 `push`，用 `--atomic` 一次推完分支和全部标签），说明需要用户授权才推送：

```bash
git push --atomic <远端> refs/heads/<分支>:refs/heads/<分支> refs/tags/<tag>:refs/tags/<tag>
```
