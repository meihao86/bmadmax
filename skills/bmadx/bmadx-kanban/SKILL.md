---
name: bmadx-kanban
description: 汇总 BMad 项目的进度、待澄清、注意事项、暂缓事项和复盘遗留，并附：测试环境记录（STAGING-LOG.md 里测试服务器上部署的提交、还没交给定版的「上正式」、测试环境的待办和改动）、上次发版以来的待发布改动（changelog 草稿）、整理建议（不符合目录规范、可以归档、可能过期的地方），以及 ADR、研究文档、实现笔记、讨论组记忆、项目记忆和 Claude Code 本机记忆的资料索引，生成或刷新项目根目录的 kanban.md 看板（只读，不改任何工单）。用户输入 /bmadx-kanban，或说「看板」「刷新看板」「kanban」「待办都有什么」时使用；后面跟一个 initiative 名称时只看那一个。
---

# bmadx-kanban

把散落在 BMad 产出里的待办汇总成一页 `kanban.md`，放在项目根目录。

## 规则

- **开发和测试环境分开**：BMad 产出（工单、plan、memlog 等）是开发的事；`STAGING-LOG.md` 和它的队列是测试服务器上的事，单独成节，不算开发进度和待发布。正式环境不归 bmadx，看板不显示。
- **只读**：除了 `kanban.md`，以及本地 `.git/info/exclude` 里的一行 `kanban.md`（不受版本管理，不会让工作区出现未提交的改动），不改任何文件；不提交测试环境记录的队列，也不按整理建议去改文件。不调用 `tickets.py mark`，不改工单、plan、memlog。要改状态，提醒用户找 Sofia（`bmad-agent-po`）。
- **手写区原样保留**：只重写 `BEGIN AUTO` 与 `END AUTO` 之间的内容，标记外面的一律不动。写入由脚本完成，你不要直接编辑 `kanban.md`。
- **如实**：看板上每一条都来自扫描结果，附来源 `文件:行号`。扫描结果里没有的内容不要编造；脚本报的错误、`warnings`、`error`、`approximate` 写进「扫描提示」。
- **有没有人在场**：在 `bmad-build`、`bmad-retrospective` 的完成钩子里被调用，且当前是无人值守运行（headless、编排器调度）时，遇到需要问用户的情况一律不问，在汇报里说明后结束。
- 需要 `uv`；缺失就如实说明并停下。

## 1. 扫描

先加载 `references/sources.md`，它说明扫描输出的每个字段。然后在项目里运行（`{skill-root}` 是本技能所在文件夹）：

```bash
uv run "{skill-root}/scripts/kanban.py" scan
```

用户给了专项名称时加 `--initiative <名称>`：initiative、program（BMad 7）或独立 epic 的文件夹名，可省略 `initiative-`、`program-`、`epic-` 前缀；同名的有多个时，写相对产出目录的路径，如 `program-x/tickets/initiative-a`。这时只扫这一个（连同它下面的子 initiative），不含「未归属」，也不计算待发布和流程外改动。**单专项的结果只在对话里显示，不写 `kanban.md`**（`kanban.md` 永远是全项目的看板）：按第 2、3 步整理后直接回复给用户，跳过第 4 步。

记下输出里的 `snapshot`，第 4 步写入时要用。

- 输出报错 `没有 _bmad/` 时：告诉用户先运行 `bmad setup`，停下。
- 其他非零退出：原样转述错误，停下。

## 2. 判断

脚本只做机械收集，下面这些要你判断：

- **memlog 的开闭**：`.memlog.md` 没有状态字段，后面的条目推翻前面的。对每条 `question` / `assumption`，读该 memlog 里它后面的条目（必要时读文件），已被回答、确认或推翻的不算待澄清。拿不准就保留并标「待确认」。
- **重复项**：code review 的 defer 会同时出现在 plan 和 `deferred-work.md` 里；走查日志里同一发现可能有多条记录，以最后一条为准。合并成一条，保留最权威的来源。
- **复盘行动项是否落实**：只有当后续 plan、工单或下一次复盘里有明确证据时才算落实；否则列为遗留。
- **走查发现的开闭**：`walkthrough` 按 `entry` 分组，最后一条 `closed` 为 true 的发现已经处理完，不列。
- **段落摘录**（PRD、架构、会议笔记、复盘）：从 `text` 里提炼成一条一条的待办，不要整段照抄；`truncated: true` 时读原文件对应位置补全。

## 3. 排版

加载 `references/layout.md`，按它的结构写出看板正文（不含标题、手写区、AUTO 标记和「生成于」那一行，这些由脚本加）。

## 4. 写入

把正文通过 stdin 交给脚本，`--snapshot` 填第 1 步扫描输出的 `snapshot`：

```bash
uv run "{skill-root}/scripts/kanban.py" write --snapshot <snapshot> --block - <<'KANBAN'
（看板正文）
KANBAN
```

- 文件不存在时会新建，带标题和「我的备注」手写区。
- 退出码 1：什么都没改。正文为空或含 AUTO 标记时，修正正文后重试一次；其他错误原样转述，停下。不要改为直接编辑 `kanban.md`。
- 退出码 4（扫描之后项目有了变化）：什么都没改。从第 1 步重新扫描、整理后再写一次；再失败就停下说明。不要拿旧正文去写。
- 退出码 5（git 不忽略 `kanban.md`：项目的 `.gitignore` 明确写了不忽略它，或上级目录的 `.gitignore` 取消了忽略）：看板没写。写入会让工作区出现未提交的改动，挡住下一次 `bmad-build`。告诉用户检查忽略规则；无人值守时只在汇报里说明。
- 退出码 3（`kanban.md` 已被 git 跟踪）：什么都没改。写入会让工作区出现未提交的改动，挡住下一次 `bmad-build`。告诉用户运行 `git rm --cached kanban.md` 并提交后再刷新；不要替用户执行，无人值守时只在汇报里说明。
- 退出码 2（`kanban.md` 已存在，但在代码块外找不到唯一一对 AUTO 标记）：什么都没改。有人在场时，问用户是在文件末尾追加一对新标记，还是由用户自己先整理文件，得到答复前不要再写；无人值守时只在汇报里说明。
- 输出 JSON 的 `gitignore`：`added` 表示已把 `kanban.md` 加进本地的 `.git/info/exclude`，在汇报中说明；`present` 表示原本就被忽略。

## 汇报

用简体中文，三四行以内：看板路径（新建还是更新）、概览数字（阻塞、待验收、待澄清、暂缓各几条）、最需要用户处理的一两件事、是否新加了本地忽略规则。不要把看板内容整段复述。
