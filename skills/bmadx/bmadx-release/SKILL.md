---
name: bmadx-release
description: 手动定版发版：汇总上次发版以来可发布的改动，建议版本号（语义化版本），或按日期补齐还没定版的日子（日期版本 vYY.MM.DD），经用户确认后写入 CHANGELOG.md、本地提交并打 tag（不 push）。只在用户输入 /bmadx-release 时使用。
disable-model-invocation: true
---

# bmadx-release

把上一个版本 tag 以来可发布的改动定成新版本。待发布内容和看板「六、待发布」来自同一份扫描数据。

项目的版本方案（`bmad setup` 时回答的 `version_scheme`，扫描结果 `unreleased.version_scheme`）决定走哪条路：`semver` 走第 1 到 6 步；`date` 走下面的「日期定版」一节，不走第 2 到 6 步。

## 规则

- **只在用户亲自触发、且有人在场时运行**：无人值守时不运行，说明原因后结束。
- **前置依赖**：`uv`、git 仓库，以及装在本技能旁边（同级文件夹）的看板脚本 `{skill-root}/../bmadx-kanban/scripts/kanban.py`（`{skill-root}` 是本技能所在文件夹）。缺任何一项就如实说明并停下；缺看板脚本时请用户重跑 `/bmadx-install`。
- **确认之前不改受版本管理的文件**：第 1 到 5 步（日期定版是 D1 到 D4）只读，只会刷新被忽略的 `kanban.md`；用户明确同意后才写入、提交、打 tag。唯一的例外是线上记录：用户单独同意时，可以先用 `ops.py flush` 提交队列里的线上记录（只提交 OPS.md），然后重新开始。
- **不 push、不建 GitHub Release**：最后给出命令，由用户决定。
- **如实**：changelog 的每一条都要对应扫描结果里的一个 plan 或提交，或者 `## [Unreleased]` 里用户手写的内容；不编造，不漏报破坏性变更。
- **已发布的版本段落永远不改**：CHANGELOG.md 里已有的版本段落一个字都不动。

## 1. 收集改动

先确认工作区干净：`git status --porcelain` 有输出就停下，请用户先提交或处理（`kanban.md` 被写进了本地的 `.git/info/exclude`，不会出现在输出里）。工作区不干净时后面的检查和询问都没有意义。

然后扫描（不要加 `--initiative`：待发布是全项目范围）：

```bash
uv run "{skill-root}/../bmadx-kanban/scripts/kanban.py" scan
```

读输出里的 `unreleased`（字段含义见 bmadx-kanban 的 `references/sources.md` 第六部分）：

- 有 `error`：原样转述，停下。`warnings` 不为空时告诉用户。
- `version_scheme` 是 `date`：转到「日期定版」一节。
- 扫描结果里 `ops.pending` 大于 0：线上记录队列里还有没提交的记录。先请用户确认现在没有会话在构建，再问要不要先提交：同意就运行 `uv run _bmad/bmadx/scripts/ops.py flush`，然后从第 1 步重新开始；不同意就照常往下走，在汇报里提醒。
- `on_release_branch` 为 false：待发布是按发布分支 `release_branch` 算的，当前分支 `current_branch` 不是它。请用户先切到发布分支再运行，停下。
- `count` 为 0 且 `breaking` 为空：再看 `merge_changes` 和 CHANGELOG.md 的 `## [Unreleased]` 段落有没有用户手写的内容。有任何一样就继续（这时 `suggested_version` 为空，请用户定版本号）；都没有才告诉用户上次发版以来没有可发布的改动，停下。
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
- 请用户确认版本号或给出别的版本号。版本号必须是 `主.次.修订`，可以带预发布后缀（如 `1.2.0-rc.1`），不能带构建元数据（`+...`），否则下次扫描认不出这个 tag，会把这一版的改动再算一遍。新版本号必须按语义化版本大于上一个 tag，也不能小于版本号文件里的版本；`git rev-parse -q --verify refs/tags/<tag>` 必须找不到（tag 已存在就请用户换一个）。

## 4. 起草 changelog

先看已有的 CHANGELOG.md：

- 不存在：按 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 新建。
- 已存在且是 Keep a Changelog 格式（版本标题形如 `## [1.2.0] - 2026-01-01`）：沿用。
- 已存在但格式不同（比如 `## v1.2.0`）：沿用它的标题写法和分类方式，并告诉用户。
- 文件末尾有版本对比链接（形如 `[1.2.0]: https://…/compare/v1.1.0...v1.2.0`）时，按同样格式补上新版本的链接。

这一版的段落（Keep a Changelog 格式时）：

```markdown
## [1.3.0] - 2026-11-28

### 破坏性变更
- ……

### 新增
- 折扣码校验：输入无效或过期的折扣码时提示原因（工单 1.2）

### 修复
- 修复登录超时
```

- 标题里的版本号不带 `v`；日期用今天。
- 分类顺序：破坏性变更、新增、变更、修复、移除、安全；空的分类不写；`other` 不写。`breaking` 里的条目写进「破坏性变更」，同时不再在原分类里重复。
- 每条写成给用户看的一句话：plan 读它的 Intent（Problem / Approach）改写，附「工单 <ref>」（`ref` 是工单的全局编号，如 `1.2`；下次扫描靠这个写法认出已发布的工单，不要改成别的说法，也不要用 plan 里的局部编号 `ticket`，它在不同 epic 之间会重复）；提交用它 Conventional Commits 前缀后面的描述。同一件事的 plan 和提交合成一条。
- 带 `shipped_earlier` 的 plan：在条目末尾注明「（已随 <上一个 tag> 发布，本次补记）」。带 `rework` 的：注明是对已发布功能的修改。带 `unaccepted` 的破坏性变更：注明「工单尚未验收」。
- CHANGELOG.md 有 `## [Unreleased]` 段落、里面有用户手写的内容时，把这些内容并入新版本段落，`## [Unreleased]` 保留为空标题。

## 5. 展示发版计划，等用户确认

一次性列出：

- 版本号和 tag 名
- 当前分支和 HEAD 的提交 SHA（第 6 步开始前要核对它们没变）
- 第 4 步的 changelog 段落全文，以及插入位置
- 要改的版本号文件，每个文件改前、改后的那一行；要同步的 lock 文件和命令
- 提交信息：`chore(release): 发布 <tag>`
- tag：带说明的 tag，说明内容就是这一版的 changelog 段落

问用户「确认按这个计划发版吗？」。用户要改哪里就改了再展示，直到用户明确同意。没有明确同意不进入第 6 步。

## 6. 执行

开始前再核对一次：当前分支和 HEAD 与第 5 步展示的一致，`git status --porcelain` 没有输出，tag 仍不存在。任何一项变了就停下，说明变化，回到第 1 步重新扫描，不要拿旧计划去发新代码。

1. 写 CHANGELOG.md：文件不存在就新建，开头是 `# Changelog` 和一句说明（格式遵循 Keep a Changelog，版本号遵循语义化版本）；新版本段落插在已有版本段落之前（有 `## [Unreleased]` 时插在它后面）。
2. 改版本号文件里的那一行，别的不动；按第 3 步同步 lock 文件。
3. 只提交第 5 步列出的文件：`git add -- <文件...>`，再 `git commit -m "chore(release): 发布 <tag>" -- <文件...>`。命令末尾带上文件列表，这样暂存区里别的内容不会被带进发版提交。
4. 把 changelog 段落写进一个临时文件，运行 `git tag -a <tag> --cleanup=verbatim -F <临时文件>`。必须带 `--cleanup=verbatim`：默认会删掉以 `#` 开头的行，版本标题和分类标题就没了。
5. 运行 `git show --stat <tag>` 确认 tag 指向刚才的提交、说明完整，提交里只有列出的文件。
6. 运行看板刷新（bmadx-kanban 技能，或 `kanban.py scan` 后 `write`），让「六、待发布」清空。

任何一步失败就停下，说明已经做了哪几步、当前状态；不要用 `reset --hard` 之类的破坏性操作回滚，由用户决定怎么处理。

## 日期定版（`version_scheme` 为 `date`）

一次补齐所有还没定版的日子：有改动的每一天一个版本，版本号就是那天的日期 `vYY.MM.DD`，同一天再定一版是 `vYY.MM.DD.1`、`.2`……（旧写法 `vYYYY.MM.DD(.N)` 共用序号）。标签打在哪由脚本决定：更早的日子打在当天最后一个对外改动的提交上，版本说明写进标签注释；最新的一天打在这次的 CHANGELOG 提交上。怎么分天：只看发布分支的第一父链（合并进来的改动按合并那天算），按提交时间的本地日期；只改 BMad 产出、只改 OPS.md、定版提交都不算对外改动，不会让某一天成为一个版本。看板「还有几天没定版」用的是同一套算法。

### D1. 先刷新看板

运行 bmadx-kanban 技能刷新 `kanban.md`，让用户看到这次要定版的内容。看板写入失败不影响定版，在汇报里说明。

### D2. 生成计划（只读）

```bash
uv run "{skill-root}/../bmadx-kanban/scripts/kanban.py" release-plan
```

输出是一个 JSON：
- 错误说「还有一次没做完的定版」：告诉用户，按 D5 的说明运行 `release-apply --resume` 接着做完，再从 D1 重新来。
- `ok` 为 false：原样转述 `error`，停下。退出码 1 是参数或设置不对（比如版本方案不是 date、起点不存在）；退出码 2 是现在不安全：不在发布分支、工作区不干净、git 被占用、提交日期前后交错、起点不在主线上、本地或远端已有同名标签。
- 错误说要指定起点（项目还没有任何日期标签，或上一个日期标签不在主线上）：问用户从哪里开始算，然后加 `--since` 重跑。`--since YYYY-MM-DD` 从这一天算起（含这一天）；`--since <提交号>` 从这个提交之后算起（不含它），提交必须在发布分支的主线上。
- `days` 为空：上次定版以来没有可定版的改动，告诉用户，停下。
- 先问构建：`active_plans` 不为空时列给用户（这些 plan 正在构建：`in-progress`、`in-review`）；为空也问一句「现在有没有别的会话或工作树在构建」，因为脚本看不到别的工作树里还没写 plan 的会话。没确认没有构建就不往下走。
- 再问线上记录：`ops_pending` 大于 0 时，线上记录队列里还有没提交的记录。问用户要不要先提交：同意就运行 `uv run _bmad/bmadx/scripts/ops.py flush`（它只提交 OPS.md），然后从 D2 重新生成计划；不同意就照常往下走，在汇报里提醒。
- `remote_checked` 为 false（没有远端，或连不上、没能核对远端的标签）：确认单里写明「远端标签没核对」。
- `warnings` 不为空时告诉用户（比如连不上远端，没能核对远端的标签：这时确认单要写明「远端标签没核对」）。

### D3. 起草每天的版本说明

每个 `days` 条目写一段说明，只写正文，不写 `## 版本号` 标题（脚本会加）：
- 按「新增、变更、修复、移除、安全」分小节，用 `### 新增` 这样的三级标题；空的分类不写，不能出现二级标题。
- 每条写成给人看的一句话，依据是那天的 `commits`（提交说明、`plans`）。提交带了 plan 时，读 plan 的标题和 Intent 写得更清楚，有工单编号就附「工单 <ref>」（编号见 D1 刷新看板时扫描结果里各专项 `board.plan_refs`）。破坏性变更（`breaking`）放在最前面的「### 破坏性变更」。
- `unreleased_notes` 是 CHANGELOG「## 未发布」里手写的内容：把每一条放进它所属的那一天，每条只用一次；判断不了属于哪天的放进最新一天。定版后「未发布」会被清空。
- 只写确实发生的改动，不编造。

### D4. 展示计划，等用户确认

一次性列出：每一天的标签名、指向的完整提交号（`sha`；最新一天写「这次的 CHANGELOG 提交」）、那天的说明全文、提交信息 `chore(release): 定版 <最新的标签>`，以及还没验收的风险（看板里「已构建待验收」的工单：它们的代码会随这些标签一起定版）。日期定版不跑测试；用户要求时按项目 AGENTS.md 的验证命令先跑。问用户「确认按这个计划定版吗？」。要改就改了再展示，直到用户明确同意。

### D5. 执行

把 D2 的计划 JSON 原样加上每天的 `notes`（D3 写的正文），交给脚本：

```bash
uv run "{skill-root}/../bmadx-kanban/scripts/kanban.py" release-apply --plan - <<'PLAN'
（D2 的 JSON，days 里每项加上 "notes"）
PLAN
```

- 脚本会先重新算一遍计划，和你交的逐项比对（日期、标签名、指向的提交），并重新核对本地和远端的标签。不要改计划里的 `days`、`token`、`since`，只加 `notes`。
- 成功：输出 `tags`（标签 → 提交）、`changelog_commit`、远端名 `remote`、推送命令 `push`（用完整的分支和标签引用，`--atomic` 一次推完；没有远端时为空）和 `warnings`（比如这次没能核对远端的标签）。
- 错误说计划之后发布分支、标签或计划内容变了：从 D2 重新来，不要拿旧计划去定。
- 中途失败（比如提交钩子拒绝、磁盘错误）：已打的标签保留，`CHANGELOG.md` 已恢复原样（恢复不了时错误里会写明，要人工处理），确认过的内容和进度存在 `.git/bmadx/release-state.json`。告诉用户原因；问题解决后，在同一个分支上运行：

```bash
uv run "{skill-root}/../bmadx-kanban/scripts/kanban.py" release-apply --resume
```

  脚本用进度文件里确认过的内容接着做：重做前置检查，重查剩下的标签在远端有没有被占用，只补没做完的步骤；认「定版提交已经完成」时会比对提交里 CHANGELOG 的实际内容。还有没做完的定版时，生成新计划和换一份计划执行都会被拒绝。不要手动删标签、删进度文件或 `reset --hard`。

### D6. 再刷新一次看板

运行 bmadx-kanban 技能刷新看板。定版之后才验收的工单、新的提交仍会出现在「待发布」里，这是正常的。

## 汇报

用简体中文，简短列出：版本号、提交 SHA、tag、CHANGELOG.md 新增的段落标题、改了哪些版本号文件和 lock 文件、跳过的待验收工单、看板是否已刷新。日期定版时列出每个标签和它指向的提交，推送命令用 `release-apply` 输出的 `push`。最后给出推送命令，说明需要用户授权才推送：

```bash
git push && git push origin <tag>
```
