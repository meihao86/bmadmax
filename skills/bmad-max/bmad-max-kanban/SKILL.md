---
name: bmad-max-kanban
description: 汇总 BMad 项目的进度、待澄清、注意事项、暂缓事项和复盘遗留，并附 ADR、研究文档、实现笔记、讨论组记忆的资料索引，生成或刷新项目根目录的 kanban.md 看板（只读，不改任何工单）。用户输入 /bmad-max-kanban，或说「看板」「刷新看板」「kanban」「待办都有什么」时使用；后面跟一个 initiative 名称时只看那一个。
---

# bmad-max-kanban

把散落在 BMad 产出里的待办汇总成一页 `kanban.md`，放在项目根目录。

## 规则

- **只读**：除了 `kanban.md` 和 `.gitignore` 里的一行 `/kanban.md`，不改任何文件。不调用 `tickets.py mark`，不改工单、plan、memlog。要改状态，提醒用户找 Sofia（`bmad-agent-po`）。
- **手写区原样保留**：只重写 `BEGIN AUTO` 与 `END AUTO` 之间的内容，标记外面的一律不动。写入由脚本完成，你不要直接编辑 `kanban.md`。
- **如实**：看板上每一条都来自扫描结果，附来源 `文件:行号`；扫描没给的不编造，扫不到的写进「扫描提示」。
- 需要 `uv`；缺失就如实说明并停下。

## 1. 扫描

在项目里运行（`{skill-root}` 是本技能所在文件夹）：

```bash
uv run "{skill-root}/scripts/kanban.py" scan
```

用户给了 initiative 名称时加 `--initiative <名称>`（可省略 `initiative-` 前缀），这时只扫这一个，不含「未归属」。

- 报 `没有 _bmad/`：告诉用户先运行 `bmad setup`，停下。
- 其他非零退出：原样转述错误，停下。
- 输出是一个 JSON，各字段含义见 `references/sources.md`。

## 2. 判断

脚本只做机械收集，下面这些要你判断：

- **memlog 的开闭**：`.memlog.md` 没有状态字段，后面的条目推翻前面的。对每条 `question` / `assumption`，读该 memlog 里它后面的条目（必要时读文件），已被回答、确认或推翻的不算待澄清。拿不准就保留并标「待确认」。
- **重复项**：code review 的 defer 会同时出现在 plan 和 `deferred-work.md` 里，走查日志同一发现可能有多条记录（以最后一条为准）。合并成一条，保留最权威的来源。
- **复盘行动项是否落实**：只有当后续 plan、工单或下一次复盘里有明确证据时才算落实；否则列为遗留。
- **段落摘录**（PRD、架构、会议笔记）：从 `text` 里提炼成一条一条的待办，不要整段照抄；`truncated: true` 时读原文件对应位置补全。

## 3. 排版

按 `references/layout.md` 的结构写出看板正文（不含标题、手写区和 AUTO 标记，这些由脚本加）。

## 4. 写入

把正文通过 stdin 交给脚本：

```bash
uv run "{skill-root}/scripts/kanban.py" write --block - <<'KANBAN'
（看板正文）
KANBAN
```

- 文件不存在时会新建，带标题和「我的备注」手写区。
- 退出码 2（`kanban.md` 已存在但找不到唯一一对 AUTO 标记）：什么都没改。告诉用户这个情况，问他是在文件末尾追加一对新标记，还是由他自己先整理文件；得到答复前不要再写。
- 输出 JSON 里 `gitignore` 为 `added` 时，在汇报中说明已把 `/kanban.md` 加进 `.gitignore`。

## 汇报

用简体中文，三四行以内：看板路径（新建还是更新）、概览数字（阻塞、待验收、待澄清、暂缓各几条）、最需要用户处理的一两件事、`.gitignore` 是否有改动。不要把看板内容整段复述。
