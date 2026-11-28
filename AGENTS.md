<!-- bmad:context -->
<!-- Verified 2026-11-28 against 36f80c1. Managed by bmad-project-context; edits inside this block are replaced on refresh. Keep anything you want preserved outside the markers. -->

## bmadmax

BMad Method 的增强技能包，发布在 GitHub `meihao86/bmadmax`，用户用 `npx skills add` 安装。技能由 Markdown 指令和用 uv 运行的 Python 脚本组成（Python ≥3.11）。安装和用法见 `README.md`。

## Policy

- 不要修改 `.claude/skills/`、`.agents/skills/`、`_bmad/`：它们是本地安装的 BMad 副本（已被 git 忽略），只当对照参考。要改变 BMad 的行为，写进技能，由技能在目标项目里生成 `_bmad/custom/*.toml`。

## Running and verifying

- 改了 `kanban.py` 后跑 `uv run --with pytest --with pyyaml pytest tests/` 和 `uvx ruff check skills/ tests/`；单元测试不覆盖调用 `tickets.py` 的部分，涉及它时再在临时目录搭样例项目（复制 `_bmad/`，造 `_bmad-output/initiative-*/` 下的工单、plan 和 `deferred-work.md`），用 `uv run <路径>/kanban.py scan` 和 `write --block -` 验证。
- 新增、移动或改名技能后，跑 `npx skills add . --list`，确认能列出 `bmadx-install`、`bmadx-kanban`、`bmadx-release` 和模块记录 `bmod-bmadx`。

## Conventions that differ from defaults

- 技能放在 `skills/bmadx/<技能名>/`，不要放在仓库根目录：放在根目录时 `npx skills` 漏识别了其中的技能。
- kanban 和 release 是 BMad 模块 `bmadx` 的成员，模块记录在 `skills/bmadx/bmod-bmadx/`；install 不是成员（它在 BMad 装好之前运行）。新增或改名成员技能时，同步改 `bmod.toml` 的 `skills` 和 `help/help.md`，改名还要在 `retired.toml` 记下旧名，旧名不能再用。每次发布都要提高 `bmod.toml` 的 `version`：`bmad setup` 读 GitHub `main` 上的这个值来提示更新。
- 技能名用 `bmadx-` 前缀，不用 `bmad-`：`bmad-` 是 bmad-code-org 官方技能的前缀。
- 技能正文写简体中文；写给 BMad 的配置字符串（如 `on_complete` 的指令）、BMad 文件的字段名、状态值和行前缀保持英文。
- 移动或改名技能目录时，同步修改 `skills/bmadx/bmadx-install/SKILL.md` 第 3 步和 `README.md` 里的 `meihao86/bmadmax/skills/bmadx/...` 安装路径。
- bmadx-release 按相对自身目录的 `../bmadx-kanban/scripts/kanban.py` 调用看板脚本：改 kanban 的目录名或 `unreleased` 的字段时，同步改 release 的 SKILL.md 和 kanban 的 `references/sources.md`。
- kanban 和 release 不能在 bmad-build 提交之后弄脏工作区：`bmad-build` 开始时要求工作区干净（`.claude/skills/bmad-build/step-01-clarify-and-route.md`），完成钩子在提交之后才跑。看板只能写被忽略的 `kanban.md` 和本地 `.git/info/exclude`。
- bmadx-install 第 2 步写着已验证的 BMad 版本（现在是 6.13）：按下一条核对过新版 BMad 后，同步改这个版本号。
- BMad 升级后要重新核对两处依赖：kanban 按英文格式解析 BMad 文件，对照 `.claude/skills/bmad-agent-po/assets/ticket-template.md` 和 `.claude/skills/bmad-build/plan-template.md`；bmadx-install 依赖 `implementation_handoff` 和 `on_complete` 这两个键，对照 `.claude/skills/bmad-build/customize.toml` 和 `.claude/skills/bmad-retrospective/customize.toml`。

## Known pitfalls

- 不要往 `CLAUDE.md` 写规则：它只放一行 `@AGENTS.md`，规则一律写进 `AGENTS.md`。bmadx-install 往目标项目写内容时也是这样。
- initiative（专项）指目标项目自己的工作，不是 bmadx 本身：示例、看板标题里不要把 bmadx 当成 initiative。

<!-- /bmad:context -->
