<!-- bmad:context -->
<!-- Verified 2026-11-28 against 36f80c1. Managed by bmad-project-context; edits inside this block are replaced on refresh. Keep anything you want preserved outside the markers. -->

## bmadmax

BMad Method 的增强技能包，发布在 GitHub `meihao86/bmadmax`，用户用 `npx skills add` 安装。技能由 Markdown 指令和用 uv 运行的 Python 脚本组成（Python ≥3.11）。安装和用法见 `README.md`。

## Policy

- 不要修改 `.claude/skills/`、`.agents/skills/`、`_bmad/`：它们是本地安装的 BMad 副本（已被 git 忽略），只当对照参考。要改变 BMad 的行为，写进技能，由技能在目标项目里生成 `_bmad/custom/*.toml`。

## Running and verifying

- 改了 `kanban.py` 后跑 `uv run --with pytest --with pyyaml pytest tests/` 和 `uvx ruff check skills/ tests/`。`test_cli_*` 会复制本地的 `_bmad/` 搭样例项目，真实调用 `tickets.py`；没有本地 `_bmad/`（它被 git 忽略）时这几项会跳过，要先在本仓库运行 `bmad setup`。
- 新增、移动或改名技能后，跑 `npx skills add . --list`，确认能列出 `bmadx-install`、`bmadx-kanban`、`bmadx-release` 和模块记录 `bmod-bmadx`。

## Conventions that differ from defaults

通用：

- 技能放在 `skills/bmadx/<技能名>/`，不要放在仓库根目录：放在根目录时 `npx skills` 漏识别了其中的技能。
- 技能名用 `bmadx-` 前缀，不用 `bmad-`：`bmad-` 是 bmad-code-org 官方技能的前缀。
- 技能正文写简体中文；写给 BMad 的配置字符串（如 `on_complete` 的指令）、BMad 文件的字段名、状态值和行前缀保持英文。
- kanban 和 release 不能在 bmad-build 提交之后弄脏工作区：`bmad-build` 开始时要求工作区干净（`.claude/skills/bmad-build/step-01-clarify-and-route.md`），完成钩子在提交之后才跑。看板只能写被忽略的 `kanban.md` 和本地 `.git/info/exclude`。

新增、移动或改名技能时：

- kanban 和 release 是 BMad 模块 `bmadx` 的成员，模块记录在 `skills/bmadx/bmod-bmadx/`；install 不是成员（它在 BMad 装好之前运行，没有 `bmod.toml` 是有意的）。同步改 `bmod.toml` 的 `skills` 和 `help/help.md`；改名还要在 `retired.toml` 记下旧名，旧名不能再用。
- 同步修改 `skills/bmadx/bmadx-install/SKILL.md` 第 3 步和 `README.md` 里的 `meihao86/bmadmax/skills/bmadx/...` 安装路径。
- 跑 `npx skills add . --list`（见上一节）。

改看板或发版时：

- bmadx-release 按相对自身目录的 `../bmadx-kanban/scripts/kanban.py` 调用看板脚本：改 kanban 的目录名或 `unreleased` 的字段时，同步改 release 的 SKILL.md、kanban 的 `references/sources.md` 和 `references/layout.md`。
- 跑 pytest 和 ruff（见上一节）。

发布 bmadmax 时：

- 提高 `skills/bmadx/bmod-bmadx/bmod.toml` 的 `version`：`bmad setup` 读 GitHub `main` 上的这个值来提示更新。

BMad 升级后：

- 重新核对两处依赖：kanban 按英文格式解析 BMad 文件，对照 `.claude/skills/bmad-agent-po/assets/ticket-template.md` 和 `.claude/skills/bmad-build/plan-template.md`；bmadx-install 依赖 `implementation_handoff` 和 `on_complete` 这两个键，对照 `bmad-build`、`bmad-build-auto`、`bmad-retrospective` 的 `customize.toml`。
- 核对通过后，同步改 bmadx-install 第 2 步写的已验证 BMad 版本（现在是 6.13）。

## Known pitfalls

- 不要往 `CLAUDE.md` 写规则：它只放一行 `@AGENTS.md`，规则一律写进 `AGENTS.md`。bmadx-install 往目标项目写内容时也是这样。
- initiative（专项）指目标项目自己的工作，不是 bmadx 本身：示例、看板标题里不要把 bmadx 当成 initiative。

<!-- /bmad:context -->
