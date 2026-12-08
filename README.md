# bmadmax

给 [BMad Method](https://github.com/bmad-code-org/BMAD-METHOD) 用的增强技能包。看板、定版和规范三个技能组成 BMad 模块 `bmadx`：`bmad status` 能看到它的版本和更新，`/bmad` 给建议时会推荐它。

| 技能 | 作用 |
|---|---|
| `bmadx-install` | 装在全局。在项目里运行 `/bmadx-install`，一键装好 BMad 和下面的增强配置 |
| `bmadx-kanban` | 由 `bmadx-install` 装进项目。运行 `/bmadx-kanban`，把进度、待澄清、暂缓事项、复盘遗留、测试环境记录、待发布改动和整理建议汇总到项目根目录的 `kanban.md` |
| `bmadx-release` | 由 `bmadx-install` 装进项目。运行 `/bmadx-release` 手动定版：建议版本号，把你选中的「上正式」写进 CHANGELOG 的「升级注意」，经你确认后写入 `CHANGELOG.md`、更新版本号、本地提交并打 tag，不 push |
| `bmadx-standards` | 由 `bmadx-install` 装进项目。目录结构、README 和 `docs/`、项目命令行、前后端接口对照、对外接口的规范；构建写 plan、架构师做决定时会先读它 |

## 安装

需要 Node.js（`npx`）和 [uv](https://docs.astral.sh/uv/)。

```bash
npx skills add meihao86/bmadmax/skills/bmadx/bmadx-install -g --agent claude-code codex antigravity opencode --copy -y
```

然后在项目目录里运行 `/bmadx-install`。

上面这条 `npx` 命令不会询问任何问题，直接装好，各参数作用如下：

| 参数 | 作用 |
|---|---|
| `-g` | 装到全局（用户级目录），不会问装在全局还是项目；去掉它就装进当前项目 |
| `--agent claude-code codex antigravity opencode` | 只给这 4 个 agent 安装，不会弹出 agent 选择列表；空格分隔，写 `--agent '*'` 则给所有支持的 agent 安装 |
| `-y` | 跳过所有确认提示 |
| `--copy` | 把文件复制到各 agent 的全局技能目录（Claude Code 是 `~/.claude/skills/`），而不是建符号链接 |

只想看会装哪些技能、不真正安装：

```bash
npx skills add meihao86/bmadmax/skills/bmadx/bmadx-install --list
```

## 安装后会发生什么

`/bmadx-install` 会依次：

- 初始化 git（已是仓库就跳过）
- 按 bmadx 核对过的固定版本安装 BMad 的 core-tools 与 method（现在是 BMad v7.2.1，按提交号安装）；项目里已经装了别的版本时，先问你要不要升级
- 从 bmadx 0.3.x 升级时，先把旧的线上记录 `OPS.md` 拆开：测试环境的行进 `STAGING-LOG.md`，正式环境的行导出给正式部署目录导入，核对回执后再提交
- 把 bmadx 模块（模块记录 `bmod-bmadx`、`bmadx-kanban`、`bmadx-release`、`bmadx-standards`）装进项目
- 按客户端指定实现子代理的模型和 medium 思考程度：Claude Code 用 sonnet，Codex 用 terra，Antigravity 用 hydrogen，其他客户端沿用当前会话的模型；指定的模型不可用时也沿用当前会话的模型
- 让 `bmad-build` 与 `bmad-retrospective` 完成后自动刷新看板
- 开发目录只操作测试服务器，不操作正式服务器：测试服务器上的事（部署、回退、设置、服务器操作、待办）记在项目根目录的 `STAGING-LOG.md`，用 bmadx 自带的 `envlog.py` 追加，改服务器上的设置不建工单；正式环境也要照做的改动记成「上正式」，定版时写进 CHANGELOG 的「升级注意」。正式环境的事交给运营者另行安排；推送和定版都要你确认
- 写 plan 时对照 bmadx-standards，列出要同步的文档；Sofia 细化工单时查权限、数据写删、钱和额度、对外发送、数据库结构五类需求有没有写清楚
- 限定测试范围：构建时 plan 里的情况表只放「出错会造成实际损失」、要配测试的情况，其余写进边界或验收标准，评审除了提加测试也提合并和删除；你的全局规则里有「测试编写」一节时按它（`~/.claude/CLAUDE.md`、`~/.codex/AGENTS.md` 等），没有时用 bmadx 的缺省口径
- 在 `AGENTS.md` 写入中文术语与记录约定（`CLAUDE.md` 通过 `@AGENTS.md` 引用）
- 执行 `bmad setup`：它会问项目的版本方案（语义化版本 `semver`，或按日期 `date`，如 v26.12.05）；项目里还有改名前的 `bmad-max-kanban`、`bmad-max-release` 时，它会问你要不要删
- 已有代码的项目，问你要不要运行 `bmad-project-context` 建立项目规则（空项目跳过）

`bmadx-kanban` 只读，不改任何工单。`kanban.md` 永远是全项目的看板；说「看某个专项的看板」时，结果只在对话里显示，不写进文件。看板「资料索引」会列出项目记忆；用 Claude Code 时，也列出它在本机的自动记忆（`~/.claude/projects/…/memory/`）。其他 agent 的私有记忆没法按项目读取，所以不列，项目相关的事请说「记住：……」写进项目记忆。项目记忆在产出目录里：项目的 `.gitignore` 忽略了产出目录时，它也不进 git，只在本机共用。`kanban.md` 里「我的备注」下面是你的手写区，每次刷新都原样保留。`kanban.md` 会被写进本地的 `.git/info/exclude`（不改受版本管理的 `.gitignore`），所以手写内容不受 git 版本管理，重要的内容请另外保存。

发版分两部分：看板「六、待发布」列出发布分支（main）上次发版（上一个版本 tag，语义化版本和日期版本都认）以来可发布的改动，停在别的分支时也按 main 算，这份清单就是下个版本 changelog 的草稿；要发版时运行 `/bmadx-release`，确认后才写入：语义化版本的项目写 `CHANGELOG.md`、改版本号文件、提交并打一个 tag；按日期定版的项目按天补齐还没定版的日子（`v26.12.05`，同一天第二版 `v26.12.05.1`），可能一次打多个 tag，只提交 `CHANGELOG.md`（和 `STAGING-LOG.md`、你同意改的 README），不改版本号文件。平时不改 `CHANGELOG.md`，这样工作区不会留下未提交的改动，也就不会挡住下一次 `bmad-build`（它要求工作区干净才开始）。

## 中文术语与记录约定

装好后，项目里可以直接这样说：

| 你说 | AI 做什么 |
|---|---|
| 专项 / 复盘 / 暂缓 / 待办池 | 对应 BMad 的 initiative / retrospective / deferred / backlog |
| 记暂缓：…… | 开发的事追加到当前专项的 `deferred-work.md`；测试服务器上的事记进测试环境记录 |
| 记待办：…… | 开发的事交给 Sofia（bmad-agent-po）写成 `backlog/` 里的一张工单；测试服务器上的事记进测试环境记录 |
| 改代码 | 走 `bmad-build`，由它写 plan、记决定和暂缓；小修小补可以直接改。没走流程的提交会被看板列为「流程外改动」 |
| 跳过 / 你来定 | AI 替你做的选择（含无人值守时），连同考虑过的选项和理由，记进项目记忆；看板「资料索引」单列「AI 代做的决定」 |
| 记住：…… | 追加到项目记忆 `_bmad-output/.memlog.md`（BMad 的只追加日志格式），Claude Code、Codex、OpenCode、Antigravity 都能读写；测试服务器上的事实改记测试环境记录 |
| 看待办 / 看板 | 运行 `bmadx-kanban`，暂缓、待办和项目记忆都会出现在 `kanban.md` 里 |
| 在测试服务器上部署、改设置等 | 做完用 `envlog.py` 追加一条测试环境记录（部署、回退、设置、服务器、观察、结果、上正式、待办、暂缓），原因必填；先进队列，定版时随定版提交写进 `STAGING-LOG.md` |
| 把工单 X 转成测试环境记录 | 确认后把这张「其实是服务器上的事」的工单改记成测试环境记录，再请 Sofia 标为 dropped |
| 正式环境的反馈 F-…… | 运营者把正式部署目录记的反馈贴给 Sofia，她建工单并在 Notes 写 `Feedback: F-…`；定版时 CHANGELOG 条目带上同一个编号 |
| 定版 | 提醒你输入 `/bmadx-release` |
