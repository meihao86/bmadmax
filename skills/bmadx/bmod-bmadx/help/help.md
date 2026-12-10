# bmadx

bmadx 给 BMad Method 加上看板、定版和工程规范。技能正文是简体中文。

| 技能 | 做什么 | 什么时候推荐 | 产出 |
|---|---|---|---|
| `bmadx-kanban` | 把散在 BMad 产出里的进度、待澄清、暂缓、复盘遗留、流程外改动、待发布改动和资料索引（ADR、研究、实现笔记、项目记忆等）汇总成一页看板。只读，不改工单 | 用户问进度、待办、还有什么没做、看板；Sofia 标完 done、跑完 code review 或一批 `bmad-build-auto` 之后 | 项目根目录的 `kanban.md`（写进本地 `.git/info/exclude`，不进版本管理），手写区每次原样保留 |
| `bmadx-release` | 手动定版：汇总发布分支（main）上个版本 tag 以来可发布的改动，建议语义化版本号；日期方案的项目按天补齐还没定版的日子（vYY.MM.DD）；把运营者选中的「升级注意」记录写进 CHANGELOG 的「升级注意」。用户确认后写 `CHANGELOG.md` 和 `SERVER-LOG.md`、本地提交并打 tag，不 push | 用户要定版、定版本号、写 changelog；看板「六、待发布」有内容，或「七、服务器」有待交给定版的升级注意时 | `CHANGELOG.md`、一个 `chore(release)` 提交和带说明的 tag；语义化版本还改版本号文件，日期方案可能一次打多个 tag、不改版本号文件 |
| `bmadx-standards` | 工程规范（只有说明）：目录结构、README 和 `docs/`、项目命令行、前后端接口对照和 OpenAPI、对外接口 | 新建项目、新增顶层目录或文件、写 README、加环境变量或后台命令、改接口时；看板「八、整理建议」有内容时 | 无（按规范改项目文件） |

看板认 BMad 6.13 和 7.2 的产出（7.2 的 program、独立 epic、架构和 UX 文档）。项目记忆「记住」用 bmadx 自带的 `_bmad/bmadx/scripts/memlog.py`。

`bmadx-install` 还给 `bmad-build`、`bmad-build-auto` 加了测试范围规则：按已加载的规则（全局规则，以及项目和上级目录的规则）里的「测试编写」一节（都没有时用缺省口径）决定哪些情况进 plan 的情况表、配测试，评审也会提合并和删除测试。

`bmad-build` 和 `bmad-retrospective` 完成后自动刷新看板，靠的是全局技能 `bmadx-install` 写的 `_bmad/custom/` 覆盖；没装过时建议用户在项目里运行 `/bmadx-install`。

服务器记录：项目根目录的 `SERVER-LOG.md` 记项目在服务器上的部署、回退、设置改动、服务器操作、待办，以及部署这个版本时也要照做的「升级注意」，由 `_bmad/bmadx/scripts/envlog.py` 维护（先进队列，定版时随定版提交写进去）。当前部署的版本、回退锚点和部署历史只记在这里，`docs/deploy.md` 只写不常变的做法和固定信息。改服务器上的设置不建工单；看板第七部分展示各服务器当前部署的提交和待交给定版的升级注意。

中文速查（按需读取，不随每次帮助加载）：
- `bmadx/bmad-commands-zh`：BMad 和 bmadx 每个命令（技能）做什么、怎么叫、产出什么。
- `bmadx/doc-templates-zh`：BMad 有哪些文档模板、各自写什么、找谁写、不适合什么。
