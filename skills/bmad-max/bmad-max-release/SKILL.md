---
name: bmad-max-release
description: 手动定版发版：汇总上次发版以来已验收的改动，建议版本号，经用户确认后写入 CHANGELOG.md、更新版本号、本地提交并打 tag（不 push）。只在用户输入 /bmad-max-release 时使用。
disable-model-invocation: true
---

# bmad-max-release

把上一个版本 tag 以来已验收（done）的改动定成一个新版本。待发布内容和看板「六、待发布」来自同一份扫描数据。

## 规则

- **只在用户亲自触发、且有人在场时运行**：无人值守时不运行，说明原因后结束。
- **确认之前不写任何文件**：第 1 到 4 步只读；第 5 步得到用户明确同意后才写入、提交、打 tag。
- **不 push、不建 GitHub Release**：最后给出命令，由用户决定。
- **如实**：changelog 的每一条都要对应扫描结果里的一个 plan 或提交，不编造，不漏报破坏性改动。
- **已发布的版本段落永远不改**：CHANGELOG.md 里已有的 `## [x.y.z]` 段落一个字都不动。
- 需要 `uv` 和 git 仓库；缺失就如实说明并停下。

## 1. 发版前检查

逐项检查，把结果列给用户：

- **工作区干净**：`git status --porcelain` 有输出就停下，请用户先提交或处理（`kanban.md` 已被忽略，不影响）。
- **当前分支**：报告分支名；不是 `main` 或 `master` 时，问用户是否确实在这个分支发版。
- **测试**：按项目 `AGENTS.md` 里写的验证命令运行；没写时，从 `package.json` 的 `test` 脚本、`pyproject.toml`、`Makefile` 等推断，推断不出就问用户用什么命令，用户明确说不跑才跳过。测试失败就停下。

## 2. 收集改动

找到看板脚本：它装在本技能旁边，路径是 `{skill-root}/../bmad-max-kanban/scripts/kanban.py`（`{skill-root}` 是本技能所在文件夹）。找不到就告诉用户先安装 bmad-max-kanban（重跑 `/bmad-max-install`），停下。

```bash
uv run "{skill-root}/../bmad-max-kanban/scripts/kanban.py" scan
```

读输出里的 `unreleased`（字段含义见 bmad-max-kanban 的 `references/sources.md` 第六部分）。

- 有 `error`：原样转述，停下。
- `count` 为 0 且没有 `breaking`：告诉用户上次发版以来没有可发布的改动，停下。
- **待验收的工单**：各专项 `board.columns.to_accept` 里的工单（built 但没标 done）不会进这一版。列出来，问用户是先去找 Sofia 标 done 再重新运行，还是不带它们继续。
- **复盘结论**：本版涉及的 epic 有复盘（`items.epic_retrospectives`）且 `verdict` 为 `rejected` 时，提醒用户。

## 3. 定版本号

- 建议值是 `unreleased.suggested_version`，说明理由（`suggested_bump` 和依据的条目）。
- 找出项目里写着版本号的文件：`package.json` 的 `version`、`pyproject.toml` 的 `[project] version`、`Cargo.toml` 的 `[package] version`、根目录的 `VERSION` 文件。只改确实存在的；它们和上一个 tag 对不上时，告诉用户。
- tag 的写法沿用上一个 tag（有没有 `v` 前缀）；还没有 tag 时用 `v` 前缀。
- 请用户确认版本号或给出别的版本号。新版本号必须大于上一个 tag。

## 4. 起草 changelog

按 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 的格式写这一版的段落：

```markdown
## [1.3.0] - 2026-11-28

### 破坏性变更
- ……

### 新增
- 折扣码校验：输入无效或过期的折扣码时提示原因（1.2）

### 修复
- 修复登录超时
```

- 标题里的版本号不带 `v`；日期用今天。
- 分类顺序：破坏性变更、新增、变更、修复、移除、安全；空的分类不写；`other` 不写。
- 每条写成给用户看的一句话：plan 读它的 Intent（Problem / Approach）改写，附工单号；提交用它的描述。同一件事的 plan 和提交合成一条。
- CHANGELOG.md 已存在且有 `## [Unreleased]` 段落、里面有用户手写的内容时，把这些内容并入新版本段落，`## [Unreleased]` 保留为空标题。

## 5. 展示发版计划，等用户确认

一次性列出：

- 版本号和 tag 名
- 第 4 步的 changelog 段落全文
- 要改的版本号文件，每个文件改前、改后的那一行
- 提交信息：`chore(release): 发布 <tag>`
- tag：带说明的 tag（`git tag -a`），说明内容就是这一版的 changelog 段落

问用户「确认按这个计划发版吗？」。用户要改哪里就改了再展示，直到用户明确同意。没有明确同意不进入第 6 步。

## 6. 执行

1. 写 CHANGELOG.md：文件不存在就新建，开头是 `# Changelog` 和一句说明（格式遵循 Keep a Changelog，版本号遵循语义化版本）；新版本段落插在已有版本段落之前（有 `## [Unreleased]` 时插在它后面）。
2. 改版本号文件里的那一行，别的不动。
3. `git add` 这些文件，提交（提交信息见第 5 步）。
4. `git tag -a <tag> -F <写有 changelog 段落的临时文件>`。
5. 运行 `git show --stat <tag>` 确认 tag 指向刚才的提交。

任何一步失败就停下，说明已经做了哪几步、当前状态；不要用 `reset --hard` 之类的破坏性操作回滚，由用户决定怎么处理。

## 汇报

用简体中文，简短列出：版本号、提交 SHA、tag、CHANGELOG.md 新增的段落标题、改了哪些版本号文件、跳过的待验收工单。最后给出推送命令，说明需要用户授权才推送：

```bash
git push && git push origin <tag>
```
