---
title: "BMad 命令中文速查"
when: "中文速查 BMad 和 bmadx 每个技能（/命令）做什么、怎么叫、产出什么"
tags: [中文, 速查, 命令, 技能, chinese, skills, commands, cheatsheet, usage, slash]
related: [bmadx/doc-templates-zh]
---

# BMad 命令中文速查

对应 bmadx 固定的 BMad 版本（见项目 AGENTS.md 术语区块）。在 Claude Code 里输入 `/技能名` 调用，或者直接用「怎么叫」一栏的说法；Codex 等客户端按技能名或说法调用。agent 按技能的英文描述判断什么时候调用，所以说法用英文原话时最稳，中文说清楚意思通常也能认出来。

## 总入口

| 命令 | 做什么 | 怎么叫 | 产出 |
|---|---|---|---|
| `/bmad` | BMad 顾问：回答用法、推荐下一步、装和修安装、切换当前专项 | 「bmad，下一步做什么」「bmad setup」「bmad status」「切到专项 X」 | 建议；setup 时写 `_bmad/` |
| `/bmadx-install` | 全局技能：在项目里一键装好固定版本的 BMad 和 bmadx，写入项目定制和术语区块 | 在项目目录输入 `/bmadx-install`（重装、升级也用它） | `.claude/skills`、`.agents/skills`、`_bmad/custom/`、`AGENTS.md` 术语区块 |

## 角色（agent）

| 命令 | 角色 | 找它做什么 | 怎么叫 |
|---|---|---|---|
| `/bmad-agent-analyst` | Mary，业务分析师 | 市场和竞品研究、商业分析；写简报、商业论证、机会评估、BRD、PRFAQ、战略叙事 | 「找 Mary」「做个竞品分析」「写个商业论证」 |
| `/bmad-agent-pm` | John，产品经理 | 写或审 PRD（专项级、epic 级、项目群级）、需求、立项提案、原型计划、上线计划 | 「找 John」「写 PRD」「写上线计划」 |
| `/bmad-agent-po` | Sofia，产品负责人 | 把想法、PRD、记录变成专项、epic、故事工单；切分；细化；看哪些能开工；工单树校验；需求变了怎么调整；配置工单存储 | 「找 Sofia」「切一下这个专项」「拆成故事」「建张工单」「what's ready」「这里变了，怎么办」 |
| `/bmad-agent-ux-designer` | Sally，UX 设计师 | 用户心理触发图、品牌、`DESIGN.md` / `EXPERIENCE.md`、视觉方向、官网和落地页、对接 Stitch / Figma、审现有界面 | 「找 Sally」「做 UX 设计」「审一下这个界面」 |
| `/bmad-agent-architect` | Winston，架构师 | 架构文档（专项、epic、企业级）、方案设计、技术选型、接口设计、迁移计划、上线就绪评审、决策记录、事故复盘、安全审查、代码库对 agent 的就绪度 | 「找 Winston」「做架构」「写决策记录」「做安全审查」 |
| `/bmad-agent-dev` | Amelia，开发 | 怎么建、要多深的评审、构建为什么卡住、重试、无人值守跑整个 epic | 「找 Amelia」「这个怎么建」「把能开工的票都跑了」 |

## 开发和交付

| 命令 | 做什么 | 怎么叫 | 产出 |
|---|---|---|---|
| `/bmad-build` | 实现一张故事、功能或缺陷，从头到尾：写 plan、写代码、评审、验证 | 把工单编号或链接交给它，或「用 BMad 做 X」 | plan 文件、代码、提交；完成后自动刷新看板（bmadx 定制） |
| `/bmad-build-auto` | 同上，但全程无人值守，通常由编排器或 Amelia 调用 | 点名调用 | 同上；不自动刷新看板，跑完手动 `/bmadx-kanban` |
| `/bmad-code-review` | 几个独立评审员并行审代码改动，再汇总分类 | 「run code review」「审一下这段代码」 | 评审发现，追加在 plan 里 |
| `/bmad-review` | 按「镜头」审任意内容（代码或文档）：挑刺、边界情况、验证缺口、结构、文字 | 必须明确说「review」或「审」 | 评审发现 |
| `/bmad-walkthrough` | 带人走查一个提交、PR、文件或目录 | 点名调用 | 走查日志，每条发现标处理结果 |
| `/bmad-qa-generate-e2e-tests` | 给已经能用的功能补端到端和接口测试，沿用项目现有的测试框架 | 「补 e2e 测试」「给 X 加接口测试」 | 测试代码 |
| `/bmad-retrospective` | epic 做完后，按留下的证据复盘：发现、行动项、验收结论 | 「复盘这个 epic」「run a retrospective」 | `epic-*/epic-*-retrospective.md`；完成后自动刷新看板（bmadx 定制） |

## 想法、研究和讨论

| 命令 | 做什么 | 怎么叫 |
|---|---|---|
| `/bmad-brainstorming` | 用多种创意方法带着头脑风暴 | 「帮我头脑风暴」 |
| `/bmad-forge-idea` | 用提问和多个角色挑刺，把半成形的想法逼到能做或能放弃 | 「锤炼一下这个想法」「stress-test my thinking」 |
| `/bmad-deep-recon` | 能拿来做决定的深度研究：市场、领域、技术、竞品、用户声音、文献、代码库 | 「研究一下 X」「deep recon」「这块代码为什么这么写」 |
| `/bmad-party-mode` | 让多个 BMad 角色或自定义角色一起讨论 | 「party mode」「开个圆桌」 |
| `/bmad-advanced-elicitation` | 用批判方法把草稿推离第一版答案，给出一版修订 | 「advanced elicitation」 |

## 文档和资料

| 命令 | 做什么 | 怎么叫 |
|---|---|---|
| `/bmad-facilitate` | 按文档模板带你写、改、校验文档（一般由角色调用，不直接叫） | 点名调用 |
| `/bmad-ingest` | 把会议记录、聊天串、语音备忘、长文档整理成带引用的笔记 | 「整理这份会议记录」「这次会议定了什么」 |
| `/bmad-shard-pro` | 把太长的文档拆成 agent 好找的结构，加目录 | 「拆一下这份文档」「这个文件太长了」 |

## 项目设置

| 命令 | 做什么 | 怎么叫 |
|---|---|---|
| `/bmad-project-context` | 建立、接管、刷新或审计项目 `AGENTS.md` 里的规则区块；记录 agent 犯过的错 | 点名调用；「记一下这个坑」 |
| `/bmad-customize` | 改技能行为、跨技能规则、配置、文档模板（写进 `_bmad/custom/`） | 「customize bmad」「改一下 PRD 模板」 |

## bmadx

| 命令 | 做什么 | 怎么叫 | 产出 |
|---|---|---|---|
| `/bmadx-kanban` | 把进度、待澄清、暂缓、复盘遗留、服务器记录、待发布、整理建议汇总成一页看板。只读 | 「看板」「看待办」「还有什么没做」 | 项目根目录的 `kanban.md`（不进版本库） |
| `/bmadx-release` | 手动定版：建议版本号，把选中的「升级注意」记录写进 CHANGELOG 的升级注意，确认后写 `CHANGELOG.md`、本地提交并打标签，不推送 | 只能由运营者亲自输入 | `CHANGELOG.md`、`SERVER-LOG.md`、定版提交和版本标签 |
| `bmadx-standards` | 目录、README、项目命令行、接口对照、对外接口的规范（只有说明） | 构建和架构师按需自己读；也可以说「按 bmadx-standards 检查目录」 | 无 |

## 不是命令的

`bmod-core-tools`、`bmod-method`、`bmod-bmadx` 是模块记录，不要调用。
