# bmadx 更新记录

各版本的改动，以及从旧版升级时要做的事。安装和用法见仓库根目录的 README。

## 0.5.0 - 2026-12-10

### 升级注意

- 先把全局的 bmadx-install 更新到这一版，再到每个项目里重跑 `/bmadx-install`：

  ```bash
  npx skills add https://github.com/meihao86/bmadmax/tree/v0.5.0/skills/bmadx/bmadx-install -g --agent claude-code codex antigravity opencode --copy -y
  ```

- 记录文件改名：项目在服务器上做的事改叫「服务器记录」，文件从 `STAGING-LOG.md` 改成 `SERVER-LOG.md`，编号照旧是 `S-`，表格不加列（「对象」写清是哪台机器上的哪个服务）。重跑 `/bmadx-install` 时第 1A 步自动处理：
  - 从 0.4.x 升级：`git mv STAGING-LOG.md SERVER-LOG.md`，旧编号、旧行一个字都不动，只换文件开头的标题和说明。旧行里的记录类型「上正式」照样认。
  - 从 0.3.x 升级：`OPS.md` 和它的队列转成 `SERVER-LOG.md`，转换规则和 0.4.x 时一样，只是直接写到新文件名。
  - 改名要有人在场，在发布分支上，`STAGING-LOG.md`、`AGENTS.md`、技能目录这些路径没有未提交的改动；改完不提交，装完由你提交改名和安装的改动。
  - 改名之前，新版照样读旧的 `STAGING-LOG.md`，但 `envlog.py flush` 和定版不往里写（记录留在队列里），看板会提醒重跑 `/bmadx-install`。
- Docker 项目：`.dockerignore` 里的 `STAGING-LOG.md` 换成 `SERVER-LOG.md`。项目自己的说明、脚本或忽略规则里写到 `STAGING-LOG.md` 的，也一起改。
- 记录类型「上正式」改名「升级注意」：新记录用 `envlog.py add --type 升级注意`（英文写 `upgrade`）。旧写法 `上正式`、`promote` 还认。
- 有 `docs/deploy.md` 的项目，按 bmadx-standards 的新要求核对一遍：依赖、日志和告警、备份和恢复、恢复目标四节一律写齐；当前部署的版本、回退锚点和部署历史不写在 `docs/deploy.md`，只记在服务器记录里。

### 变更

- 服务器上的部署不管是自己测试还是给别人用，都不再一律叫「测试」：术语区块、看板、定版、规范和说明文档改用「服务器」「部署」的说法。看板第七部分改名「七、服务器」，来源标签改成【服务器】。
- 术语区块：在服务器上部署、回退、改设置之前先问用户；部署前要不要定版、推送，按项目的 `docs/deploy.md` 做；服务器从 GitHub 拉代码的，必须先推送，推送先问用户。
- bmadx-standards 的 `docs/deploy.md` 一节：「测试服务器固定信息」改成「服务器固定信息」；依赖、日志和告警、备份和恢复、恢复目标四节不再有前提条件，一律写。
- 测试范围规则（构建的情况表、评审提合并和删除测试）改认已加载的规则里的「测试编写」一节，包括项目和上级目录的规则，不只认全局规则。
- semver 定版前的测试按改动范围跑，不再默认跑全量；大改动或项目规则要求时，先说明再跑全量。
- 「发版」的说法统一改成「定版」。

### 修复

- bmadx-install 装完核对的模块版本写死成 0.4.0，改成和安装技能同一版本。
- bmadx-install 第 5 步：`CLAUDE.md` 是指向 `AGENTS.md` 的软链接时算已满足，不再往里写（以前会写进 `AGENTS.md` 本身）。当前目录不是项目根目录时不运行。
