---
title: "BMad 文档模板中文速查"
when: "中文速查 BMad 有哪些文档模板、各自写什么、找谁写、不适合什么"
tags: [中文, 速查, 文档模板, chinese, templates, template-list, cheatsheet, prd, architecture, ux, ingest]
related: [bmadx/bmad-commands-zh]
---

# BMad 文档模板中文速查

对应 bmadx 固定的 BMad 版本。模板文件在各项目的技能目录里（`.claude/skills/`、`.agents/skills/`），每次重装会被覆盖：要改模板，用 `/bmad-customize`，不要直接改文件。最权威的清单用 `uv run .claude/skills/bmad/scripts/knowledge.py --root .claude/skills --templates` 查看。

用法：找「谁来写」一栏的角色，说要写哪种文档；不确定选哪个，问 `/bmad`。

## 一、规划和业务（`bmod-method/doc-templates/`）

| 模板 | 写什么 | 谁来写 | 不适合 |
|---|---|---|---|
| 项目群 PRD `prd-program` | 一个项目群的目标、护栏、推进策略、下属专项 | John | 单个专项（用 `prd`） |
| 专项 PRD `prd` | 一个专项的问题和用户、OKR、范围、不变规则、共享名词、用户旅程、能力矩阵（功能清单）、epic 划分 | John | 只有一个能力（用 `prd-epic`）；还在想做不做（用 `opportunity`） |
| Epic PRD `prd-epic` | 一个能力的需求：旅程、编号需求（REQ）、规则和失败处理、埋点、故事切分 | John | 单张故事（找 Sofia 建工单） |
| 需求规格 `srs` | 受监管或合同项目里可追溯、可验证的需求 | John | 普通产品工作（用 `prd`） |
| 立项提案 `pitch` | 固定周期团队用的、限定范围和时长的专项或 epic 提案 | John | 开放式需求（用 `prd`） |
| 原型计划 `prototype-plan` | 快速做个东西来试想法、比方案、试观感；业余项目的首选 | John | 已经定了要做（用 `prd-epic` / `prd`） |
| 上线计划 `launch` | 协调一个专项做完后跨团队发布 | John | 决定做什么（用 `brief` / `prd`） |
| 实验 `experiment` | 测一个假设，事先定好阈值 | Mary、John | 靠做东西来学（用 `prototype-plan`） |
| 产品简报 `brief` | 1–2 页的产品简报，比 PRD 轻 | Mary | 需要正式需求（用 `prd`） |
| 机会评估 `opportunity` | 还没有方案时，这个问题值不值得立专项 | Mary | 已有方案（用 `brief`） |
| 商业论证 `business-case` | 申请经费：成本、预期回报、做不做 | Mary | 问题值不值得做（用 `opportunity`） |
| 业务需求 `brd` | 由另一方承建时，业务方要求并签字的内容 | Mary | 组织内部的产品工作（用 `prd`） |
| PRFAQ `prfaq` | 从新闻稿倒推，检验一个产品概念经不经得起推敲 | Mary | 已经确定要做的产品（用 `brief`） |
| 战略叙事 `narrative` | 给管理层决定项目群战略或年度计划的书面论证 | Mary | 单个产品想法（用 `brief`） |
| 章程 `charter` | 项目群的授权、收益、范围和治理 | Mary、John | 单个专项（用 `brief` / `prd`） |

## 二、架构和技术（`bmod-method/doc-templates/`）

| 模板 | 写什么 | 谁来写 | 不适合 |
|---|---|---|---|
| 架构文档 `arch-spine` | 一个专项的架构主干：技术栈、服务边界、不变规则、接口契约索引、最小目录骨架 | Winston | 一个 epic 的具体表结构和接口（用 `arch-epic`） |
| Epic 技术设计 `arch-epic` | 对照现有代码设计一个 epic：故事之间的接口契约、数据表和迁移、状态流转 | Winston | 套现有模式就能做的单张故事（直接 `bmad-build`） |
| 企业架构 `arch-enterprise` | 跨专项的共享平台、边界和数据主权 | Winston | 单个专项（用 `arch-spine`） |
| 方案设计 `solution-design` | 给评审会、合作团队或客户签字的技术方案（RFC） | Winston | 给编码 agent 用的架构（用 `arch-spine`） |
| 接口设计 `api-design` | 对外接口、Webhook、合作方集成的契约：资源、接口、错误、版本 | Winston | 一个 epic 内部故事之间的接口（写在 `arch-epic`） |
| 技术选型 `tech-evaluation` | 自建还是采购、选哪家、选哪套技术栈：加权打分、总成本、锁定风险 | Winston | 记录已经做出的决定（用 `decision-record`） |
| 迁移计划 `migration-plan` | 数据、平台或接口迁移：一致性证明和回退关口 | Winston | 事故分析（用 `postmortem`） |
| 上线就绪评审 `production-readiness` | 上线前评审：SLO、故障模式、容量、恢复、结论 | Winston | 已经发生的事故（用 `postmortem`） |
| 代码库就绪度 `agent-readiness` | 诊断代码库对 agent 开发的阻力：大文件、文档噪音、模式不一致 | Winston | 直接写 `AGENTS.md`（用 `bmad-project-context`） |
| 决策记录 `decision-record` | 一个决定：背景、选项、选择、后果 | Winston | 请人批准（另写提案） |
| 事故复盘 `postmortem` | 出事之后的原因和改进项，不追责 | Winston | 评价个人表现 |
| 安全审查 `security-review` | 按 OWASP Top 10、STRIDE 等标准审一个系统 | Winston | 已经发生的事故（用 `postmortem`） |

## 三、UX 和设计（`bmod-method/doc-templates/`）

| 模板 | 写什么 | 谁来写 | 不适合 |
|---|---|---|---|
| 系统 UX `ux-system` | 一个专项的 `DESIGN.md`（视觉规范）和 `EXPERIENCE.md`（信息架构、组件、无障碍） | Sally | 一个 epic 的页面（用 `ux-epic`） |
| Epic UX `ux-epic` | 继承系统规范，设计一个 epic 的页面、流程、状态、文案、原型图 | Sally | 全局规范（用 `ux-system`） |
| 快速 UX `ux-quick` | 单个流程的轻量 UX 说明和原型或线框 | Sally | 多 epic 共用的设计系统（用 `ux-system`） |
| 视觉方向 `design-direction` | 拆解参考图、定风格、探索主题，或对接 Stitch / Claude Design / Figma | Sally | 完整的产品信息架构（用 `ux-system`） |
| 品牌 `brand-identity` | 公司品牌包：标志、设计变量、品牌规则、品牌手册 | Sally | 单个产品的页面（用 `ux-system` / `ux-epic`） |
| 官网设计 `website-design` | 官网、落地页、文档站：叙事、页面、转化、响应式 | Sally | 有状态的 SaaS 应用（用 `ux-system` / `ux-epic`） |
| UX 审查 `ux-audit` | 审现有界面、原型或前端代码：层级、状态、无障碍，给修改计划 | Sally | 从零设计（用 `ux-system`） |
| 用户心理触发图 `trigger-map` | 业务目标、目标人群、正面诉求和负面顾虑 | Sally、Mary | 具体功能需求（用 `prd`） |

## 四、新建模板（`bmod-core-tools`）

| 模板 | 写什么 | 谁来写 |
|---|---|---|
| 文档模板 `document-template` | 给一种要反复写的文档做一个新模板 | `bmad-facilitate`（改现有模板用 `bmad-customize`） |

## 五、会议和资料整理（`bmad-ingest` 使用）

把原始记录交给 `/bmad-ingest`，它按类型选模板整理成带引用的笔记。

| 模板 | 整理什么 | 所在模块 |
|---|---|---|
| `meeting` | 一般会议 | core-tools |
| `one-on-one` | 一对一谈话 | core-tools |
| `thread` | 聊天串、邮件串 | core-tools |
| `voice-memo` | 语音备忘 | core-tools |
| `document` | 长文档 | core-tools |
| `standup` | 站会 | method |
| `retrospective` | 迭代复盘会（epic 复盘用 `/bmad-retrospective`，不用这个） | method |
| `sprint-review` | 迭代评审会 | method |
| `discovery-workshop` | 需求发现工作坊 | method |
| `user-interview` | 用户访谈 | method |

## 六、技能自带的模板（由技能直接使用，不用自己选）

| 模板 | 用途 | 谁用 |
|---|---|---|
| `initiative-template`、`epic-template`、`story-template`、`ticket-template` | 专项、epic、故事和通用工单 | Sofia |
| `bug-template`、`spike-template` | 缺陷、调研任务 | Sofia |
| `tickets-template.toml` | 工单树的顺序和依赖 | Sofia |
| `plan-template` | 每张工单的实现计划（状态、决定、暂缓、评审发现都写在这里） | `bmad-build`、`bmad-build-auto` |
| `research.template`、`codebase.template` | 外部研究、代码库研究的报告 | `bmad-deep-recon` |
| `log-template` | 走查日志 | `bmad-walkthrough` |
| `references/template.md` | `AGENTS.md` 里的规则区块 | `bmad-project-context` |

epic 复盘（`epic-*-retrospective.md`）由 `bmad-retrospective` 直接生成，没有单独的模板文件。

## BMad 没有的

- README 模板、目录结构规范、项目命令行规范、前后端接口对照：BMad 都没有，bmadx 计划在 0.4.0 用 `bmadx-standards` 补上。
- 「页面 → 按钮 → 接口」对照：`ux-epic` 只到页面，`arch-epic`、`api-design` 只到接口，按钮这一层哪里都没有。
