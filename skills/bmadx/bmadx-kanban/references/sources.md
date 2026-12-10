# 扫描来源与字段

`kanban.py scan` 输出的 JSON 结构，以及每个字段在 BMad 里对应什么。路径都相对项目根目录；`output_folder` 默认是 `_bmad-output`。每条素材都带 `file`（多数还带 `line`），看板上用它们做来源链接。

## 顶层

| 字段 | 含义 |
|---|---|
| `project_name` / `active_initiative` | 来自 BMad 配置；`active_initiative` 是个人设置，可能为空。为空时和 BMad 7.2.1 的 `tickets.py` 一样：产出目录顶层只有一个带同名 `.md` 的容器，就把它当当前专项，这时多一个字段 `active_initiative_source: "only-container"` |
| `filter` | 带 `--initiative` 时选中的专项，写成相对产出目录的路径（如 `program-x/tickets/initiative-a`）；名字对应多个专项时脚本报错，要改写成这种路径。不带时为 null |
| `initiatives[]` | 工单容器，每个一项，active 的排第一，其余按路径排（子容器紧跟在上级后面）。顶层是 `output_folder` 下的 `program-*`（BMad 7 新增）、`initiative-*` 和独立的 `epic-*`（BMad 7 起可以不挂在 initiative 下）；program 和父 initiative 的子 initiative 在它们的 `tickets/initiative-*` 里，也各占一项。每项带 `folder`、`path`、`kind`（program / initiative / epic）、`title`、`status`、`parent`（frontmatter 的 parent，没有时是上级容器的文件夹名）、`active`、`board`、`items`；上级容器的 `items` 不含子容器里的文件 |
| `unassigned` | 不属于任何容器的内容：`backlog/` 工单，以及 `output_folder` 根目录的文件（没设 initiative 时写进去的，比如 BMad 7.2 没有当前专项时的头脑风暴、调研、brief） |
| `pitfalls` | 项目根目录 `AGENTS.md`（或 `CLAUDE.md`）里标题含 pitfall 的段落，`bmad-project-context` 维护。放进第二部分「注意事项」，只给条数和链接，不展开 |
| `index` | 第五部分资料索引里全项目范围的条目，见下文 |
| `unreleased` | 第六部分待发布，见下文 |
| `staging` | 服务器部分，见下文「七、服务器」；带 `--initiative` 时为 `{"skipped": …}` |
| `tidy` | 整理建议，见下文「八、整理建议」；带 `--initiative` 时为 `{"skipped": …}` |
| `snapshot` | 扫描输入的指纹（HEAD、tag、发布分支 main / master、产出目录里的 md 和 toml、AGENTS.md、服务器记录 SERVER-LOG.md 和它的待提交队列、Claude Code 记忆）。写入时用 `--snapshot` 传回，脚本核对扫描之后没有变化；带 `--initiative` 时为 null，单专项的结果不写入 |
| `warnings` | 产出目录不存在、active initiative 文件夹不存在、产出目录就是项目根目录等 |

## 一、进度（`board`）

来自 `_bmad/method/scripts/tickets.py` 的 `next` 和 `status`（git 链接工作树里没有 `_bmad/` 时用主检出目录的）。单张工单的状态以 plan 文件的 `status` 为准：`draft` → `ready-for-dev` → `in-progress` → `in-review` → `built` → `done`，另有 `blocked`、`dropped`。构建最多推进到 `built`，`done` 只能由用户标。plan 文件有两种命名：挂在工单上的叫 `<type>-<slug>-plan.md`，不挂工单的 build 叫 `plan-<slug>.md`。

| 字段 | 看板列 |
|---|---|
| `columns.blocked` | 阻塞。`unknown` 是要用户回答的问题，`waiting_on` 是没满足的前置，`blocked_reason` 是阻塞原因 |
| `columns.to_accept` | 已构建待验收（`built`，且外部看板没有标成 done 或 dropped），等用户看过后对 Sofia 说 "mark story X done"。全项目扫描时每条带 `release`：`released`（实现提交已经进了上一个版本 tag，代码已定版、还没验收）、`unreleased`（还没定版）、`unknown`（找不到实现提交，比如 plan 没进版本管理、squash 或 cherry-pick 过），`counts.to_accept_by_release` 是这三类的条数 |
| `columns.in_progress` | 进行中（含 `in-review`） |
| `columns.ready_to_start` | 待开工，按构建顺序 |
| `columns.ready_to_refine` | 待细化：bug、没有 epic 的工单、标了 `refine = true` 的条目 |
| `columns.unrefined_epics` | `refined: false` 的 epic，要先找 Sofia 细化 |
| `columns.recent_done` | 最近完成（按 plan 文件修改时间，最多 5 条） |
| `counts` | 各列数量，另有 `done`、`dropped`、`total` |
| `issues` | 工单树本身的问题：`unpinned_after`、`undeclared_after`、`order_conflict`（顺序冲突）、`problems`（孤立 plan、未知状态）、`drift` |
| `store` | 工单存放方式：`repo`（仓库文件）或外部看板名（jira、linear 等） |
| `approximate` | 有这个字段时，各列是只凭 `status` 粗分的（`next` 报错），值是原因；写进扫描提示。父专项也会带 |
| `mirror` | 工单在外部看板时出现：各列按本地镜像用 `next --synced` 算出（含依赖），镜像可能不是最新；写进扫描提示 |
| `plan_refs` | plan 路径到工单全局编号（如 `1.2`）的对照，待发布和 changelog 用它 |
| `unsliced: true` | 还没有 `tickets/tickets.toml`，initiative 尚未切分 |
| `parent: true` | program 或父 initiative，下面挂子 initiative（`initiatives` 是 tickets.py 的汇总），没有自己的工单和计数；子 initiative 的工单在它们自己那一项里 |
| `error` | `tickets.py` 报错，没有列和计数；原样放进扫描提示 |

## 二、待澄清与注意（`items`）

| 字段 | 来源 | 怎么用 |
|---|---|---|
| `notes` | program / initiative / epic / story / bug / spike 文件的 `## Notes` 段（含其中的小标题） | `Open question`、`Assumption`、`Unknown`、`Parked`、`Source conflict` 是待澄清；`Decision`、`Dropped` 是历史，只取最近 5 条 `Decision` 作参考；`Waits on` 说明等待原因 |
| `memlog` | `.memlog.md`，Sofia 和 `bmad-facilitate` 等写的只追加日志；研究文档（`research-*`）和讨论组（`party-mode`）的 memlog 不扫 | `question`、`assumption` 要判断是否已被后续条目回答；`decision` 作历史参考 |
| `plan_reviews` | plan 里 `## Code Review` 段下未勾选的项（代码块和注释里的示例不算） | `Decision` 是等用户拍板的评审发现，`Patch` 是还没修的问题 |
| `plan_open_questions` | plan 的 `## Open Questions` 段 | 构建前要用户回答的问题 |
| `plan_followups` | plan frontmatter 的 `followup_review_recommended: true`（自动构建建议再审一轮） | 待澄清，提醒用户安排复审 |
| `research[].open_questions` | 研究报告的 `Open questions` 段 | 研究没能回答的问题 |
| `ux[].open_questions` | UX 文档的待定段落：`Open questions`，以及 ux-epic 的 `System impact and deferred`、ux-audit 的 `Remediation backlog`；`DESIGN.md`、`EXPERIENCE.md` 只取 `Open questions`。每段带 `heading` | `Open questions` 是 UX 还没定的事；`System impact and deferred` 进暂缓；`Remediation backlog` 是整改待办 |
| `security_reviews` | 安全评审（`security-review` 模板）的 `Risk decisions`、`Remediation plan`、`Open questions` | 开放问题进待澄清，整改计划进复盘遗留 |
| `plan_unsettled` | plan 的 `## Review Triage Log` 里判为 `maybe-false` 的行：评审没能确定问题是否存在，行里写着要查什么才能下结论 | 待澄清；同一发现在多轮评审里重复出现（带 `carried`）时合并成一条；已经作为 defer 进了 `deferred` 或 `deferred-work.md` 的放进暂缓，不在这里重复 |
| `prd` 的 `Open questions` 段 | `prd-*/`，以及 `template` 为 prd、prd-epic、prd-light、brd、srs、agent-spec 的规划文档（charter 取 `Risks and issues`，brd 另取 `Constraints and assumptions`） | 规划文档里没回答的问题 |
| `epic_retrospectives` 的 `Open questions` 段 | 复盘文档 | 复盘留下的、需要人回答的问题 |

## 三、暂缓（`items`）

| 字段 | 来源 |
|---|---|
| `deferred_work` | `deferred-work.md`：`bmad-build` 拆分出去的目标、`bmad-code-review` 推迟的发现、用户手动记的暂缓（`## Deferred from: 手动记录 (日期)` 下） |
| `plan_deferred` | plan frontmatter 的 `deferred:`，`bmad-build-auto` 推迟的发现 |
| `architecture_deferred` | 架构文档的暂缓和待定段落，每段带 `heading`、`template`：6.13 的 `architecture-*/` 取 `## Deferred`；BMad 7 按模板取 arch-spine / arch-enterprise 的 `Explicitly deferred decisions`、arch-epic 的 `Spine impact and deferred`、solution-design 的 `Rollout and risks`、migration-plan 的 `Rollback and point of no return`、production-readiness 的 `Launch blockers and verdict`、agent-readiness 的 `Remediation backlog`，以及各模板的 `Open questions`。`Open questions` 放进待澄清，其余放进暂缓 |
| `prd` 的其余段 | `prd-*/` 和规划文档：`Non-goals`、`Scope and non-goals`（BMad 7）是明确不做的；`MVP scope` 里排除在首版之外的，是推迟到后续版本的；`Decisions` 里写明以后再定的，是推迟决定的；`Deferred decisions and risks`（BMad 7 的 prd、prd-program）把推迟的决定和风险写在一起，逐条判断，推迟的放暂缓、风险放注意事项；prd-epic 的 `Changes to the parent` 是要回头改上级文档的事 |
| `walkthrough` | `walkthrough-*-log.md` 里的 `Open:` 行和全部 `Result:` 行，按 `entry` 分组；`closed: true` 表示这条处理结果已经关闭（fixed、accepted as-is 等），以每条发现的最后一条为准 |
| `epic_retrospectives.deferred_findings` | 复盘文档 `Findings` 段里处理结果为 defer 的发现 |

## 四、复盘遗留（`items`）

| 字段 | 来源 |
|---|---|
| `epic_retrospectives` | `epic-*/epic-*-retrospective.md`，`bmad-retrospective` 写：`verdict`（frontmatter 里的验收结论：accepted / accepted-with-open-items / rejected）、`Action items`、`Acceptance verdict` 和 `Previous-retro follow-through`（上一轮行动项落实没落实）段 |
| `meetings` | `bmad-ingest` 生成的会议笔记：standup 的 `Blockers` / `After the standup`、retrospective 的 `Actions agreed` / `Discussed, not agreed` / `Last retro's actions`、sprint-review 的 `New requests` / `Outcome`、discovery-workshop 的 `Open questions` / `Risks and concerns` / `Decisions` / `Out of scope`；core-tools 的 meeting 的 `Decisions` / `Action items` / `Open questions`、thread 的 `Decisions` / `Commitments` / `Waiting on an answer`、one-on-one 的 `Commitments` / `Follow-ups from last time`、document 的 `Asks and obligations`、voice-memo 的 `To-dos` / `Questions` |
| `postmortems` | postmortem 文档的 `Action items` |

## 其他（`items`）

| 字段 | 来源 |
|---|---|
| `standalone_plans` | 不挂工单、还没 built 的 plan（`plan-*.md`）：不在工单树里，进度要单独列。带 `title`、`status`、`blocked_reason`、`updated` |
| `unreadable` | 读不到的文件（悬空链接、权限、编码错误）：它们的内容没扫到，写进扫描提示 |

文件名含 `template` 的文件（如 `adr-template.md`、`decision.template.md`）是模板，不扫。

## 五、资料索引

历史和知识类文档，不算待办，只列标题和链接方便查看。

| 字段 | 来源 |
|---|---|
| `index.adrs` | 全仓库的 `adr-*.md` 架构决策记录：`bmad-retrospective` 或 `bmad-deep-recon` 提议、用户批准后写在相关代码旁边，全局性的在 `docs/decisions/`。带 `title`、`status`、`updated` |
| `index.party_memories` | `bmad-party-mode` 每个讨论组一份的记忆，默认在 `{output_folder}/party-mode/memories/<讨论组>/memory.md`（BMad 7；6.13 是 `.memlog.md`，两个都在时以 `memory.md` 为准）。带讨论组名 `party`、条目数 `entries`、`updated`；不参与待办扫描 |
| `index.project_memory` | 项目记忆 `{output_folder}/.memlog.md`：用户说「记住：……」时用 bmadx 自带的 `_bmad/bmadx/scripts/memlog.py` 写入（bmadx-install 的术语约定），各 agent 共用。带 `count`、`updated` 和全部条目 `entries`（`kind`、`by`、`text`、`line`；`by` 是标签里 `by` 后面的作者，`ai` 表示 AI 替用户做的选择或记下的跳过问题）；没有这个文件时为 null。它不进 `items.memlog`，其中的 `question`、`assumption` 由你判断是否仍开着，开着的放进第二部分「待澄清」 |
| `index.claude_memory` | Claude Code 的本机自动记忆 `~/.claude/projects/<编码路径>/memory/`（设了 `CLAUDE_CONFIG_DIR` 时用它代替 `~/.claude`），按 git 仓库根、主工作树、项目根依次找，同一仓库的子目录和 worktree 共用一份。带 `dir` 和 `items`（`name`、`description`、`type`、`updated`、绝对路径 `file`）。找不到时为 null：没用过 Claude Code，或 Claude Code 改了路径编码规则（它不是公开接口）。Codex、OpenCode、Antigravity 的私有记忆不扫：Codex 的记忆所有项目混在一起且由它自动生成，OpenCode 没有内置记忆，Antigravity 的存放路径没有文档、各版本不一致 |
| `items.research` | `bmad-deep-recon` 的研究文档：`research-*`，或带 `brief.md` 的工作区里与文件夹同名的主文件（研究输出路径改过时）。带 `title`、`updated`、`open_questions` |
| `items.architecture` | 架构文档：6.13 的 `architecture-<slug>/architecture-<slug>.md` 或 frontmatter `type: architecture-spine` 的文档；BMad 7 由 Winston 按模板写的文档（frontmatter `template` 为 arch-spine、arch-epic、arch-enterprise、solution-design、migration-plan、api-design、production-readiness、agent-readiness，路径不限）。带 `title`、`template`、`status`、`updated` |
| `items.ux` | UX 文档：6.13 `bmad-ux` 的 `ux-<slug>/ux-<slug>.md`；BMad 7 由 Sally 按模板写的文档（`template` 为 ux-system、ux-epic、ux-quick、ux-audit、design-direction、brand-identity、website-design、trigger-map）。带 `template`，附同目录的 `design`（DESIGN.md）、`experience`（EXPERIENCE.md）路径和 `open_questions` |
| `items.plan_notes` | 每份 plan 的 `## Implementation Notes`：实现时做的决定、改过的文件、遇到的意外。带 `ticket`、`status`、条目数 `entries`、段落正文 `text`（过长时 `truncated: true`）、段落起始 `line`、`updated` |
| `items.decision_records` | `bmad-facilitate` 用 `decision-record` 模板写的决策文档：单个决策值得单独成文时用。带 `title`、`status` 和链接 |

## 六、待发布（`unreleased`）

发布分支上上一个版本 tag 以来、还没发布的改动，是下个版本 changelog 的草稿。`bmadx-release` 定版时读的是同一份数据。

发布分支是 `main`，没有时 `master`，再没有时远端默认分支：停在别的分支时也按发布分支算，标签、提交范围和 plan 都按它读，当前分支上还没合并的改动不算。

| 字段 | 含义 |
|---|---|
| `skipped` | 带 `--initiative` 扫描时出现，这时不计算待发布和流程外改动（待发布是全项目范围）；整部分只写这一句 |
| `version_scheme` | 生效的版本方案：`semver` 或 `date`。来自项目设置 `modules.bmadx.version_scheme`（`bmad setup` 时回答）；没设置时按已有标签推断；已经出现语义化版本标签时一律是 `semver`（日期定版应停用，`warnings` 会提示改设置） |
| `last_tag` | 发布分支上可达的最新版本 tag，为空表示还没定过版。语义化版本：`v1.2.3`、`1.2.3`、`v1.2.3-rc.1` 都认，各段不带前导零，带不带 `v` 混用也按数值比较，带构建元数据 `+...` 的不认。日期版本：`v26.12.05`、同一天再定一版 `v26.12.05.1`，以及旧写法 `v2026.12.05`、`v2026.12.05.2`；月、日两位，必须是真实存在的日子；新旧写法按日期和序号一起排序。`v20.10.12` 这种两种都说得通的按 `version_scheme` 归类 |
| `ignored_tags` | 形似日期、但日子不存在的 tag（如 `v26.13.01`、`v24.02.30`）：当成写错的日期忽略，不当成语义化版本 |
| `release_branch` / `release_commit` / `current_branch` / `on_release_branch` | 发布分支名和它的提交、当前分支，以及当前是不是就在发布分支上（按分支名判断，功能分支和 main 指向同一个提交时也不算）；不在时 `warnings` 会说明。注意：这时待发布的标签、提交和 plan 按发布分支读，但验收状态（`done_plans`）和工单编号来自当前分支的工单树 |
| `first_release` | 还没定过版时为 true，范围是整个提交历史 |
| `base_version` / `base_version_file` | 没有 tag 时，从版本号文件读到的当前版本和文件名，作为建议版本号的起点（`package.json`、`pyproject.toml`、`Cargo.toml`、`VERSION`，以及 BMad 模块记录 `bmod-<code>/bmod.toml`） |
| `entries.<类别>` | 类别为 `added`（新增）、`changed`（变更）、`fixed`（修复）、`removed`（移除）、`security`（安全）、`other`（其他，默认不列） |
| `entries` 里 `source: plan` 的条目 | 带 `ref`（工单全局编号，changelog 写「工单 <ref>」）。可发布的 plan：已验收（done，含外部看板同步来的），或不挂工单的 build 已到 built（BMad 不会把它们标成 done）。只算受 git 管理的 plan。归属本版的条件是范围内有它的实现提交（plan 和产出目录外的代码在同一个提交里）。按 plan 的 `type` 分类：feature → 新增，bugfix → 修复，refactor → 变更，chore → 其他；没有或不认识的 `type` 归为变更，并带 `type_unknown` |
| plan 条目的 `shipped_earlier` | 范围内没有实现提交、打上一个 tag 时还没验收，且上一个 tag 之前找得到它的实现提交：代码已经随上一版发出，这次补记 |
| plan 条目的 `no_impl` | 可发布，但范围内和上一个 tag 之前都找不到它的实现提交（比如只提交了 plan，代码是另外手动提交的）：要人核对 |
| plan 条目的 `rework` | 上一版已经包含、这次又有实现提交：对已发布功能的修改 |
| 「上一版已经包含」怎么判断 | 上一个 tag 时 plan 已经可发布，或那时的 CHANGELOG.md 写过「工单 <ref>」（只认全局编号，epic 内的局部编号会重复）（外部看板的验收状态不进 git，靠这一条避免重复补记） |
| `untracked_plans` | 可发布、但不受 git 管理的 plan（产出目录被 git 忽略，或还没提交）：没法和提交对应，不进 `entries`，它们的代码按提交列出。带 `title`、`type`、`ticket`、`status`、`file`，只作参考 |
| `entries` 里 `source: commit` 的条目 | 只改了项目目录里、产出目录外文件的提交，按 Conventional Commits 前缀分类（半角或全角冒号都认）：feat → 新增，fix → 修复，perf / refactor → 变更，revert 或 `Revert "…"` → 移除，scope 为 security → 安全，其余 → 其他。`chore(release)` 不算。撤销按撤销链结算：撤销一次去掉原提交，撤销的撤销又把原提交加回来，范围内的撤销提交本身不列；撤销的是范围外（已发布）的提交时，撤销提交按「移除」列出。实现提交的 plan 已被删除时也按提交列出，带 `plan_deleted`（原 plan 路径） |
| 条目的 `breaking` | 破坏性变更：提交前缀带 `!`（如 `feat!:`）或正文有 `BREAKING CHANGE:` 脚注；plan 条目看它的实现提交 |
| `breaking` | 所有破坏性变更条目的列表；这些条目同时也在 `entries` 的原类别里，排版时只列在破坏性变更下。例外是带 `unaccepted` 的条目：工单还没验收（只出现在这里，不进 `entries`），但破坏性的实现提交已经在发布范围里，带 `plan`、`plan_status` |
| `merge_changes` | 合并提交在合并时另外改动的产出目录外文件（`git show --remerge-diff`，需要 git 2.36 以上），普通提交里没有这些改动。带 `sha`、`subject`、`files`、`file_count`；最多检查 50 个合并提交 |
| `suggested_bump` / `suggested_version` | 建议的升级级别和版本号：有破坏性变更升主版本号（major；0.x 阶段升次版本号），有新增升次版本号（minor），否则升修订号（patch）；上一个 tag 是预发布版时为 `release`，建议定稿成同号正式版；日期方案时为 `date`，版本号是今天的日期（今天已经定过版就加序号，如 `v26.12.07.1`）；没有可发布的改动时为空 |
| `count` | 除「其他」外的条目数（破坏性变更条目按原类别计入） |
| `off_flow` / `off_flow_total` | 流程外改动：范围内改了产出目录外的文件、却没有 plan 一起提交的提交（没走 `bmad-build`；只改了服务器记录 `SERVER-LOG.md` 或旧版记录文件的不算），最新的在前，最多 20 条；`off_flow_total` 是总数。每条带 `sha`、`subject`、`files`（最多 5 个）、`file_count`。和 `entries` 里 `source: commit` 的条目基本是同一批提交（不含 `plan_deleted` 的），用途不同：这里提醒哪些改动没留下 plan、决定和暂缓记录 |
| `undated_days` | 日期方案时，上一个日期标签以来有对外改动、还没定版的日子（`YYYY-MM-DD`）。和 `/bmadx-release` 的定版计划用同一套算法（`kb_days.py`）：只看发布分支的第一父链，合并进来的改动按合并那天算，按提交时间的本地日期分天；只改 BMad 产出、只改 `SERVER-LOG.md`（或旧版记录文件）、定版提交都不算。还没有日期标签，或上一个日期标签不在主线上时为空，原因写在 `warnings` 里；不是日期方案时为空 |
| `warnings` | 读取 git 超时等，写进扫描提示 |
| `error` | 无法计算待发布内容的原因（如不是 git 仓库、找不到发布分支），写进扫描提示 |

## 七、服务器（`staging`）

服务器记录 `SERVER-LOG.md` 在项目根目录（`_bmad/` 所在的目录），由 bmadx 自带的 `_bmad/bmadx/scripts/envlog.py` 维护：项目在服务器上的部署、回退、设置改动、服务器操作，看到的情况（观察）和效果（结果），部署这个版本时也要照做的、代码以外的改动（升级注意），以及服务器上的待办和暂缓。记录先进待提交队列（`<git 公共目录>/bmadx/ops-pending/<项目>/`，不在工作区），由 `envlog.py flush` 或定版提交进 `SERVER-LOG.md`。已提交的记录合并读当前工作区和发布分支上的记录文件；还没改名的项目读旧文件，`warnings` 会提醒重跑 `/bmadx-install`。被「更正」指向的记录不参与当前状态的计算。服务器记录不算待发布，也不算开发进度。

| 字段 | 含义 |
|---|---|
| `file` | 记录文件名：工作区里的 `SERVER-LOG.md`（还没改名的项目是旧文件名），或发布分支上已经有记录时的 `SERVER-LOG.md`；都没有时为 null |
| `count` / `pending` | 已提交的记录条数（工作区和发布分支上的合并去重）；本项目队列里还没提交的条数 |
| `services` | 服务器上各「对象」（机器/服务，如 `srv-1/api`）当前部署的：按时间最后一条结果为成功、没被更正的「部署」或「回退」。带 `content`（提交号或版本）、`time`、`type`、`id`、`line`、`queued` |
| `promote` | 还没交给定版的「升级注意」记录（没被「完成」「放弃」关闭）：带 `object`、`content`、`reason`；`corrected` 为 true 表示被更正过。定版时由运营者选进 CHANGELOG 的升级注意 |
| `open` | 还开着的服务器待办：`overdue` 为 true 表示到期时间已过；`queued` 表示还在队列里；带 `line` 和 `source`（由哪张工单转来） |
| `deferred` | 还开着的服务器暂缓，`due` 是重新考虑的条件 |
| `recent` | 最近 10 条事件（部署、回退、设置、服务器、观察、结果），最新的在前；每条带 `line`（行号，只在发布分支上或还在队列里时为 null）、`queued`，被更正过的带 `corrected` |
| `frequent_settings` | 30 天内同一对象成功改了 3 次以上的设置（失败的尝试不算），带每次的改动和原因：提示考虑固化进代码 |
| `undated_days` | 同 `unreleased.undated_days` |
| `suspect_tickets` | 疑似服务器上的事的工单：还没完成、标题只说调设置或开关的；或已验收、却找不到改过产品文件的实现提交的。只做提示 |
| `warnings` / `error` | 认不出的行、队列文件读不出来、还没迁移的旧记录文件或旧队列、不在 git 仓库等，写进扫描提示 |

## 八、整理建议（`tidy`）

对照 bmadx-standards 的目录规范和文档规范，列出可以整理的地方。只是建议：看板不改任何文件，整理由用户决定、走正常的流程。

| 字段 | 含义 |
|---|---|
| `root_extras` | 项目根目录下不在白名单里的文件和目录（目录带 `/`）。白名单：规范里的目录（`backend/`、`web/`、`admin/`、`shared/`、`deploy/`、`docs/`、`scripts/`、`tests/` 等）、约定文件（`README.md`、`AGENTS.md`、`CHANGELOG.md`、`SERVER-LOG.md` 等）、点开头的文件和各语言的锁文件、工具配置 |
| `non_english` / `non_english_total` | 文件名或目录名里有非英文字符的路径（最多 20 条）和总数，不含 `.claude/`、`.agents/`、`_bmad/`、`_bmad-output/` |
| `output_loose` | 产出目录根下没归属任何专项的文件和目录（`backlog/`、`deferred-work.md`、`.memlog.md` 等约定的除外）：可以归进专项或归档 |
| `archivable` | 可以归档的顶层专项：状态是 `done`，或工单全部关闭。BMad 的帮助建议移到 `_bmad-output/.archive/`；`active` 为 true 的是当前专项 |
| `agents_context` | `AGENTS.md` 里 bmad-project-context 区块：`verified`、`commit` 是区块记录的核对日期和提交，`commits_since` 是之后的提交数，`stale` 为 true（超过 30 个）时提醒运行 `/bmad-project-context` 刷新；`missing_paths` 是区块里提到、现在已经不存在的路径（按项目根目录和仓库根目录找；只写了文件名的，仓库里有同名文件就算在）。没有这个区块时为 null |
| `readme` | `missing` 为 true 表示没有 README；`unmentioned_dirs` 是 README 没提到的顶层目录；`deploy_changed_since` 是上次改 README 之后又改过的部署文件（`deploy/`、Dockerfile、compose 文件） |
