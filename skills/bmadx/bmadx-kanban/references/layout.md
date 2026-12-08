# 看板正文结构

脚本会自动加上标题、「我的备注」手写区、AUTO 标记和「生成于」那一行（生成时间，以及项目装的 bmadx 和 BMad 版本）。你只写下面这部分正文。

## 通用规则

- 每条一行：`- [ref] 标题 · 关键信息 · [来源](文件路径#L行号)`。来源链接用相对项目根目录的路径。
- 某一节或其中某个小节（如「阻塞」）没有内容，就省略它，不写「无」。全部为空时只写概览和一句「暂无待办」。
- 「专项」指 `initiatives[]` 里的每一项：program、initiative 或独立的 epic（看 `kind`）。多个专项时，第一到第四部分都按专项分小节（`### initiative-xxx`，program 和独立 epic 同样用文件夹名），顺序与概览表一致；`done` 或 `dropped` 的专项在第一、二部分不展开，但第三部分的暂缓和第四部分的复盘遗留照样列出（专项结束不等于遗留落实了）。概览里，子 initiative 缩进列在它的 program 或父 initiative 下面（按 `parent` 对应），按 `tickets.py` 给出的构建顺序排列。
- 概览里进度类各格的写法：`board.error` 或 `parent: true` 的专项（program 和父 initiative）写 `–`，`error` 的原因写进扫描提示；有 `approximate` 时数字照填，在 initiative 名后加「（近似）」。
- 第五到第八部分不计入概览表。
- 未修的 `Patch` 评审项缩进列在对应工单下面（通常在「已构建待验收」里），提醒验收前处理。
- 第二到第四部分（以及第一部分的测试环境待办）每条以来源标签开头，写法见下文「来源标签」，例如 `- 【PRD】是否需要发票功能？ · [prd-checkout.md:14](…)`。
- 「未归属」放在每部分最后，作为单独一个小节。
- 只有一个 initiative 且没有未归属内容时，不分小节。
- 标题层级：各部分用 `##`。分 initiative 小节时，initiative 用 `###`，其下的状态或类别小节（阻塞、待澄清等）用 `####`；不分 initiative 时，状态或类别小节直接用 `###`。下面的结构示例是不分 initiative 的写法。

## 结构

```markdown
## 概览

| initiative | 阻塞 | 待验收 | 进行中 | 待开工 | 待细化 | 待澄清 | 暂缓 | 复盘遗留 |
|---|---|---|---|---|---|---|---|---|
| ★ initiative-checkout | 1 | 1 | 0 | 1 | 2 | 4 | 5 | 1 |
| initiative-search（未切分） | – | – | – | – | – | 0 | 0 | 0 |
| 未归属 | 0 | 0 | 0 | 0 | 1 | 0 | 0 | 1 |

★ 为当前 active initiative（没设、但产出目录顶层只有一个专项时就是它）。

测试环境：待办 2（过期 1）· 暂缓 1 · 待交给定版的上正式 1 · 待提交记录 0 · 还有 2 天的改动没定版

## 一、进度

### 阻塞
- [1.3] Tax rules · 待回答：税率按省还是按城市？

### 已构建待验收
- [1.1] Pricing scaffold · 已定版 · 看过后对 Sofia 说 "mark story 1.1 done" · [plan](…)
- [1.2] Discount codes · 未定版 · 看过后对 Sofia 说 "mark story 1.2 done" · [plan](…)

### 进行中
### 待开工
### 待细化
- [1.4] Rounding bug（bug）
- epic-cart 尚未细化 · 找 Sofia 说 "refine the cart epic"

### 独立构建（不挂工单）
- Fix login redirect · in-progress · [plan](…/plan-fix-login.md)

### 最近完成
- [1.5] Old done one

### 测试环境待办
- 【测试环境】S-261204-a02 续费测试机证书 · 到期 2026-12-20 · [STAGING-LOG.md:12](STAGING-LOG.md#L12)
- 【测试环境】S-261201-a01 观察 static_watch_s=30 一周 · **已过期**（2026-12-05）· [STAGING-LOG.md:8](STAGING-LOG.md#L8)

## 二、待澄清与注意

### 待澄清
- 【工单】Open question：是否需要发票功能？财务在等 · [initiative-checkout.md:14](…)
- 【评审】价格精度用 Decimal 还是分？ · [plan:19](…)

### 最近决策
- 【工单】2026-11-20 先做网页端，App 延后 · [initiative-checkout.md:15](…)

### 流程外改动
- a1b2c3d fix(core): 修复计算 · src/core.py · 没有 plan
- 另有 3 个，均为文档和格式改动

### 注意事项
- 【pitfall】Known pitfalls 2 条 → [AGENTS.md](AGENTS.md#L3)

### 测试环境记录（最近）
- 【测试环境】12-06 14:20 设置 test-1/api static_watch_s：90 → 30 · 原因：静态画面检测太慢 · 成功 · [STAGING-LOG.md:10](STAGING-LOG.md#L10)

### 频繁改动的设置
- 【测试环境】test-1/api static_watch_s 30 天内改了 3 次：90 → 60（慢）、60 → 30（还慢）、30 → 45（误切）· 考虑固化进代码

### 疑似测试服务器上的事
- [1.3] 把直播检测阈值改成 30 · 标题只说调设置 · 考虑转成测试环境记录（对 AI 说「把工单 1.3 转成测试环境记录」）

## 三、暂缓

- 【暂缓记录】支持多币种 · build 拆分 · [deferred-work.md:1](…)
- 【架构】缓存方案：等流量数据再定 · [architecture-checkout.md:7](…)

### 测试环境暂缓
- 【测试环境】S-261204-a03 换 CDN · 原因：流量小 · 重新考虑：流量过 1T · [STAGING-LOG.md:13](STAGING-LOG.md#L13)

## 四、复盘遗留

- 【复盘】补充价格模块单测（owner: 我） · epic-pricing 复盘结论：Accepted-with-open-items · [retrospective:7](…)
- 【站会】测试环境挂了，等运维 · 11-27 · [standup-1127.md:7](…)

## 五、资料索引

### 架构决策（ADR）
- [选用 Postgres 作为主库](docs/decisions/adr-database.md) · accepted · 2026-11-21

### 决策记录
- [选用 Postgres](…/decision-db.md) · final · 2026-11-21

### 架构文档
- [结账架构](…/architecture-checkout/architecture-checkout.md) · draft · 2026-11-20

### UX 文档
- [商城体验](…/ux-shop/ux-shop.md) · [DESIGN.md](…/ux-shop/DESIGN.md) · [EXPERIENCE.md](…/ux-shop/EXPERIENCE.md) · 2026-11-22

### 研究文档
- [支付渠道调研](…/research-payments/research-payments.md) · 2026-11-18

### 实现笔记（按专项）
- [1.1] Pricing scaffold · built · 6 条 · [查看](…/story-pricing-scaffold-plan.md#L40)
  - 决定：价格缓存放内存，不引入 Redis

### 讨论组记忆
- installed（默认讨论组）· 23 条 · 2026-11-26 · [查看](_bmad-output/party-mode/memories/installed/.memlog.md)

### AI 代做的决定
- 价格精度用 Decimal（考虑过：整数分；理由：要支持三位小数）· [.memlog.md:9](_bmad-output/.memlog.md#L9)

### 项目记忆
- decision：先做网页端，App 延后 · [.memlog.md:5](_bmad-output/.memlog.md#L5)
- constraint：生产库只读，迁移走工单 · [.memlog.md:6](_bmad-output/.memlog.md#L6)

### Claude Code 本机记忆
只在本机、只有 Claude Code 读取 · [文件夹](file:///home/me/.claude/projects/-home-me-app/memory/)
- restore-plan（project）· bmadplus 恢复方案在等试点项目 · 2026-11-28 · [查看](file:///home/me/.claude/projects/-home-me-app/memory/restore-plan.md)

## 六、待发布

上次发版：v1.2.0 · 建议下个版本：v2.0.0（有破坏性变更）· 发版运行 `/bmadx-release`

### 破坏性变更
- 导出接口改为分页返回（工单 2.1） · [plan](…)
### 新增
- 折扣码校验（工单 1.2） · [plan](…)
- 会员价（工单 1.5，已随 v1.2.0 发布，本次补记） · [plan](…)
### 修复
- 修复登录超时 · 提交 a1b2c3d

另有 3 条其他改动。

## 七、测试环境

### 测试服务器当前部署
- test-1/api：a1b2c3d · 2026-12-05 部署 · [STAGING-LOG.md:9](STAGING-LOG.md#L9)

### 待交给定版的上正式
- S-261205-b72 api：新增环境变量 WS_PING_INTERVAL · 原因：测试机验证有效 · 定版时选进升级注意 · [STAGING-LOG.md:11](STAGING-LOG.md#L11)

### 定版
- 还有 2 天的改动没定版（2026-12-06、2026-12-07）· 定版运行 `/bmadx-release`

## 八、整理建议

### 目录
- 根目录下不在规范白名单里：`notes.txt`、`tmp/`
- 文件名不是英文：`docs/设计.md` 等 3 个
- 产出目录根下没归属专项：`_bmad-output/plan-old.md`、`_bmad-output/research-x/`

### 可以归档的专项
- initiative-search · done · 移到 `_bmad-output/.archive/`（找 Sofia 或手动）

### 可能过期的文档
- AGENTS.md 的项目规则区块核对于 2026-10-01（a1b2c3d），之后 42 个提交；提到的 `scripts/gone.sh` 已不存在 · 运行 `/bmad-project-context` 刷新
- README 没提到顶层目录 `deploy/`；上次改 README 之后改过 `deploy/up.sh`

## 扫描提示

- 工单树问题、`tickets.py` 报错、`warnings`、没设 active initiative 等，原样列出并说明影响
```

## 来源标签

第二到第四部分每条开头写一个来源标签，只用下表里的标签，不要自创：

| 标签 | 扫描字段 |
|---|---|
| 【工单】 | `notes`（initiative / epic / story / bug / spike 的 Notes 段） |
| 【memlog】 | `memlog` |
| 【项目记忆】 | `index.project_memory` 里仍开着的 `question`、`assumption` |
| 【评审】 | `plan_reviews` |
| 【plan】 | `plan_open_questions`、`plan_deferred` |
| 【评审未定】 | `plan_unsettled` |
| 【PRD】 | `prd` 里 `template` 为 prd、prd-program、prd-epic、prd-light 的 |
| 【规划】 | `prd` 里其余的规划文档（brd、srs、agent-spec、charter） |
| 【研究】 | `research` 的 `open_questions` |
| 【UX】 | `ux` 的 `open_questions` |
| 【安全评审】 | `security_reviews`（Risk decisions、Remediation plan、Open questions） |
| 【架构】 | `architecture_deferred` |
| 【建议复审】 | `plan_followups`（构建建议再审一轮的 plan） |
| 【暂缓记录】 | `deferred_work`（`deferred-work.md`） |
| 【走查】 | `walkthrough` |
| 【复盘】 | `epic_retrospectives`（含 `deferred_findings`、复盘的 Open questions） |
| 【站会】【复盘会】【迭代评审】【需求研讨】 | `meetings`，分别对应 standup、retrospective、sprint-review、discovery-workshop 笔记 |
| 【会议】 | `meetings` 里其余的导入笔记：meeting、thread、one-on-one、document、voice-memo |
| 【事故复盘】 | `postmortems` |
| 【pitfall】 | `pitfalls` |
| 【测试环境】 | `staging`（STAGING-LOG.md 和待提交队列，见「测试环境的写法」） |

- 多个来源合并成一条时，标签用保留下来的那个来源，其余来源的链接附在条目末尾。
- 原来写在括号里的细分信息（如 build 拆分、code review 推迟、手动记录、会议日期）改写成标签后面的关键信息。

## 资料索引的写法

- 这一部分给人翻阅用：每条只写标题、链接和一两个关键信息（状态、日期、工单号），不摘录内容。
- 每个小节按更新日期倒序；超过 10 条时只列最近 10 条，末尾写「另有 N 份」并链接到所在文件夹。
- 实现笔记只列有内容的 plan；已完成的工单也列，方便日后回查。
- AI 代做的决定：`index.project_memory` 里 `kind` 为 `decision`、`by` 为 `ai` 的条目，倒序全部列出，不受下面 20 条的限制；它们不再在「项目记忆」里重复。`by` 为 `ai` 的 `question` 放进第二部分「待澄清」。
- 实现笔记：每份 plan 下缩进列出 `text` 里写明的决定（「决定」「decided」「chose」之类，或明显是在几个做法里选了一个的条目），每份最多 3 条；只改了哪些文件、没有取舍的条目不列。
- 项目记忆：按 `entries` 倒序列出（最新在前），超过 20 条只列最近 20 条，末尾写「另有 N 条」。被后面条目推翻的不列；仍开着的 `question`、`assumption` 放进第二部分「待澄清」（来源标签【项目记忆】），这里不重复。
- 架构文档、UX 文档：`items.architecture`、`items.ux` 的主文档，UX 一行里附上 DESIGN.md、EXPERIENCE.md 的链接。
- Claude Code 本机记忆：`index.claude_memory` 为 null 时省略这一小节。链接用 `file://` 加绝对路径（记忆文件不在项目里）。

## 测试环境的写法

测试环境内容来自扫描结果的 `staging`（STAGING-LOG.md 和待提交队列）。不按专项分小节，统一放在各部分最后的「测试环境」小节，来源标签用【测试环境】，链接到 `STAGING-LOG.md` 的行号（条目的 `line`）。`queued` 为 true 的还在队列里，写「待提交」；`line` 为 null 而不在队列里的，是别的工作树已经提交到发布分支、当前工作区还没有的记录，写「已提交到发布分支」。被更正过的（`corrected`）注明「已更正」。正式环境不归 bmadx，看板不写正式环境的任何内容。

- 概览表下面一行写：测试环境待办条数（其中过期几条）、暂缓条数、待交给定版的上正式条数（`promote`）、待提交记录条数（`pending`）、还有几天没定版（`undated_days` 的天数，日期方案才写）。都是 0 时省略这一行。
- 第一部分「测试环境待办」：`staging.open`，过期的（`overdue`）排前面并标出来，写到期时间。
- 第二部分：
  - 「测试环境记录（最近）」：`staging.recent` 最多 5 条（脚本给 10 条，排版只取 5 条），写时间、类型、对象、改前改后或内容、原因和结果；结果是失败的写出来；「观察」是看到的情况、「结果」是改动之后的效果，都不是改动。
  - 「频繁改动的设置」：`staging.frequent_settings`（只算结果为成功的改动），列出每次的改动和原因，提示考虑固化进代码。
  - 「疑似测试服务器上的事」：`staging.suspect_tickets`，只做提示，附上转换的说法。
- 第三部分「测试环境暂缓」：`staging.deferred`，写原因和重新考虑的条件。
- 第七部分「测试环境」：
  - 「测试服务器当前部署」：`staging.services`，每个对象一行。
  - 「待交给定版的上正式」：`staging.promote`，提示定版时选进升级注意。
  - 「定版」：`staging.undated_days` 不为空时写天数和日期，提示运行 `/bmadx-release`。
  - 待提交记录（`pending` 大于 0）：提醒定版时会一起写进去，或在发布分支、工作区干净时运行 `envlog.py flush`。
- `staging.count` 为 0 且 `staging.pending` 为 0（没有已提交的记录，也没有待提交的）：省略测试环境的各个小节，第七部分写一句「还没有测试环境记录（STAGING-LOG.md）」；「定版」「疑似测试服务器上的事」有内容时照常写。
- `staging` 带 `skipped`（单专项扫描）：测试环境内容都不写。`staging.error`、`staging.warnings` 写进扫描提示（还没迁移的旧 `OPS.md` 要提醒重跑 `/bmadx-install`）。
- 测试环境内容不计入概览表的数字，不算待发布。

## 整理建议的写法

来自扫描结果的 `tidy`，写在第八部分，只是建议，不要替用户改文件。

- 「目录」：`root_extras`、`non_english`（超过 3 个时写前 3 个加「等 N 个」，`non_english_total` 是总数）、`output_loose`。规范见 bmadx-standards 的目录规范；老项目不强制搬家，提示「下次整理时处理」。
- 「可以归档的专项」：`archivable`；`active` 为 true 的注明是当前专项，归档前先换当前专项。
- 「可能过期的文档」：`agents_context` 的 `stale` 为 true 或 `missing_paths` 不为空时写，提示运行 `/bmad-project-context` 刷新；`readme` 的 `missing`、`unmentioned_dirs`、`deploy_changed_since` 有内容时写，提示定版时（`/bmadx-release` 会问）或找 AI 补 README。
- 三个小节都没有内容时省略第八部分。`tidy` 带 `skipped` 时不写。

## 待发布的写法

- 第一行写上次发版的 tag（没有就写「尚未发版」）、建议版本号和升级原因，以及「发版运行 `/bmadx-release`」。`version_scheme` 为 `date` 时，建议版本号就是今天的日期版本，不写升级原因；按日期定版也运行 `/bmadx-release`，它会补齐「七、测试环境」里列出的还没定版的日子。
- `on_release_branch` 为 false 时，在第一行后面注明「按 <release_branch> 计算，当前在 <current_branch>」。`ignored_tags` 不为空时写进扫描提示：这些标签像写错的日期，被忽略了。
- 按新增、变更、修复、移除、安全分小节；`breaking` 里的条目单列在最前面的「破坏性变更」小节，不在原类别重复；「其他」不列，只在末尾写「另有 N 条其他改动」。
- 每条写成给人看的一句话：plan 条目用标题，必要时读 plan 的 Intent 改写得更清楚，附「工单 <编号>」和 plan 链接；提交条目附「提交 <短 SHA>」。
- 带 `shipped_earlier` 的注明「已随 <上一个 tag> 发布，本次补记」，带 `rework` 的注明「对已发布功能的修改」，带 `no_impl` 的注明「没找到实现提交，请核对」，带 `plan_deleted` 的注明「plan 已删除」。
- `breaking` 里带 `unaccepted` 的条目写进「破坏性变更」，注明「工单 <编号> 尚未验收」：代码已经在发布范围里。
- 有 `untracked_plans` 时，提交条目可以参考对应 plan 的标题写得更清楚；在扫描提示里说明产出目录不受版本管理。
- 有 `merge_changes` 时，在本部分末尾列出「合并时另外改动」的提交和文件，提醒发版前核对。
- 有 `skipped` 时整部分只写这一句。
- `count` 为 0、`breaking` 为空、也没有 `merge_changes` 时，整部分只写一句「上次发版以来没有可发布的改动」。只有 `merge_changes` 时不要这样写，列出它们并提醒核对。
- 有 `error` 时整部分只写一句原因，并写进扫描提示。

## 其他写法

- 独立构建：`items.standalone_plans`（不挂工单、还没 built 的 plan）放在第一部分「独立构建（不挂工单）」小节，写标题、状态和 plan 链接；`blocked` 的写上 `blocked_reason`。不计入概览的工单数字。
- 走查：`walkthrough` 按 `entry`（每条发现）分组，以最后一条为准；最后一条 `closed` 为 true（fixed、accepted as-is 等）的发现不列。
- 外部看板：`board.mirror` 写进扫描提示；有 `approximate` 时同样写进扫描提示，父专项也一样。
- 读不到的文件：`items.unreadable` 写进扫描提示，说明这些文件里的待办没扫到，看板不完整。

## 流程外改动的写法

- 放在第二部分「待澄清与注意」，不按 initiative 分小节，不计入概览数字；来源是 git 提交，不加来源标签，每条写短 SHA、提交说明和主要文件。
- 先判断：只改了文档、格式、忽略文件、配置，或是安装 BMad 之前的历史提交，归为小修小补，合成一句「另有 N 个小修小补」；其余逐条列出，提醒这些改动没有 plan，决定和暂缓可能没记下来。
- `off_flow_total` 大于列出的条数时，末尾写「共 N 个，只列最近 20 个」。没有 `off_flow` 时省略这一小节。

## 计数口径

- 阻塞、待验收、进行中、待开工：对应 `counts` 里的 `blocked`、`to_accept`、`in_progress`、`ready_to_start`。
- 待验收的每条按 `release` 注明「已定版」（`released`：代码已随上一个版本 tag 发出，等验收）、「未定版」（`unreleased`）或「定版状态未知」（`unknown`）；有 `counts.to_accept_by_release` 时，概览的待验收格写成「总数（已定版 N）」。
- 待细化：`ready_to_refine` + `unrefined_epics`。
- 待澄清：经你判断后仍然开着的 Open question、Assumption、Unknown、Parked、Source conflict、memlog 和项目记忆的 question / assumption、plan 的 `Decision` 评审项、Open Questions 和评审未定项、PRD 和复盘的 Open questions。
- 暂缓：去重后的 deferred-work、plan deferred、架构文档的暂缓段（`architecture_deferred` 里除 `Open questions` 以外的，含 BMad 7 的 Explicitly deferred decisions、Spine impact and deferred）、UX 文档的 System impact and deferred、PRD 推迟项、走查遗留、复盘里 defer 的发现。
- 未修的 `Patch` 评审项不单独计数。
- 复盘遗留：没落实的复盘行动项（含上一轮复盘 `Previous-retro follow-through` 里记为没落实的）、会议笔记里的阻塞、行动项和承诺、postmortem 行动项、安全评审的整改计划。
- 待澄清另外包括：研究、UX、安全评审、规划文档里仍开着的 Open questions，以及【建议复审】的 plan。
