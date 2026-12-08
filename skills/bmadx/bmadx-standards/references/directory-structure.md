# 目录结构规范

本规范定义项目仓库的顶层目录骨架、文件命名、文档分区与容器构建排除清单。新项目从初始化起照做；老项目不强制整体搬目录，改到哪里整理到哪里。

## 1. 标准目录骨架

以下两种布局均可采用，**同一个项目内只用一种**，不要混用。

### 方式 A：按端直放根目录（通用）

```text
<项目>/
├── backend/          后端（服务、任务、项目命令行）
├── web/              C 端前端
├── admin/            后台前端
├── shared/           前后端共用的类型或契约（需要时才建）
├── deploy/           docker compose、部署脚本
├── docs/             给人看的长期文档（按主题分，见 readme.md）
├── scripts/          开发期脚本（如生成 api-map.md）
├── tests/            跨端的端到端测试（各端自己的测试放各自目录）
├── README.md  AGENTS.md  CLAUDE.md  CHANGELOG.md  STAGING-LOG.md
└── _bmad/  _bmad-output/  .claude/  .agents/
```

### 方式 B：JS/TS 多包仓库（Monorepo）

使用 pnpm workspace 等多包工具的 JS/TS 项目，可将各应用放在 `apps/` 下，共享包放在 `packages/`（或 `shared/`）：

```text
<项目>/
├── apps/
│   ├── api/          后端服务（也可用 backend/）
│   ├── web/          C 端前端
│   └── admin/        后台前端
├── packages/         多包共用的类型、组件或契约（需要时才建）
├── deploy/
├── docs/
├── scripts/
├── tests/
├── README.md  AGENTS.md  CLAUDE.md  CHANGELOG.md  STAGING-LOG.md
└── _bmad/  _bmad-output/  .claude/  .agents/
```

### 分层要求

- **前后端分离**：后端与前端分目录；C 端（`web/`）和后台（`admin/`）分两个目录。没有某一端就不建空目录。
- **测试就近放置**：各端自己的单元测试和集成测试放各自目录下（例如 `backend/tests/`、`web/tests/`）；根目录 `tests/` 只放跨端的端到端测试。
- **开发脚本与运维命令分开**：`scripts/` 放开发期工具脚本（如接口对照生成、静态检查脚本）；供服务器或容器内执行的运维与管理命令走「项目命令行」（见 `references/project-cli.md`）。

## 2. 根目录白名单

仓库根目录只允许出现：

1. 上述骨架中的目录与约定文件（`README.md`、`AGENTS.md`、`CLAUDE.md`、`CHANGELOG.md`、`STAGING-LOG.md`、`LICENSE` 等）；
2. 语言、包管理与工具必需的配置文件及锁文件（如 `package.json`、`pnpm-lock.yaml`、`pyproject.toml`、`uv.lock`、`Makefile`、`.gitignore`、`.dockerignore`、`.env.example`）；
3. BMad 及客户端工具目录（`_bmad/`、`_bmad-output/`、`.claude/`、`.agents/`）。

禁止把日志文件、临时提示词、调研草稿、备份压缩包、一次性导出数据放进根目录。

## 3. 文件与目录命名

- **一律使用英文名**：方便人机协作与 agent 按路径定位。
  - 普通目录和文件：小写字母加连字符，例如 `settings-reference.md`、`api-map.md`、`adr-001-session-store.md`。
  - 根目录约定文件：全大写，例如 `README.md`、`AGENTS.md`、`CLAUDE.md`、`CHANGELOG.md`、`STAGING-LOG.md`。
- **正文语言**：文档正文和说明写简体中文。
- 已有的中文文件名可在后续整理时逐步改为英文，同时修正文档和配置中的引用。

## 4. 文档分区（三类不混放）

| 文档类别 | 存放位置 | 要求 |
|---|---|---|
| 给人看的长期文档 | `docs/` | 按主题分文件（见 `references/readme.md`）。不建 `docs/dev/` |
| 开发过程文档 | `_bmad-output/` | 需求、工单、plan、评审、架构、研究等一律归 BMad 管理；已完成且无未关闭工单的专项可归档到 `_bmad-output/.archive/` |
| 仅留本机的临时/私人文件 | `docs/local/` 或 `CLAUDE.local.md` | 必须被 git 忽略；不进版本库 |

规则文件与密钥：

- 项目共用规则统一写在 `AGENTS.md`，`CLAUDE.md` 只保留一行 `@AGENTS.md`。
- 密钥、口令、Token 只放被 git 忽略的 `.env` 中，绝不写入文档或提交进版本库。

## 5. Docker `.dockerignore` 必排清单

使用 Docker 的项目，`.dockerignore` 至少排除以下路径，防止开发文档、规则文件、版本库元数据和密钥被打进镜像：

```gitignore
.git/
.claude/
.agents/
_bmad/
_bmad-output/
docs/local/
CLAUDE.local.md
AGENTS.md
CLAUDE.md
STAGING-LOG.md
kanban.md
.env
.env.*
```

说明：

- `.env.*` 同时覆盖 `.env` 的备份文件（如 `.env.bak-*`）；若镜像构建需要 `.env.example`，可显式加一条 `!.env.example`。
- 每次调整 Dockerfile 构建上下文（尤其是包含 `COPY . .` 的步骤）时，核对上述路径是否已被实际排除。

## 6. 与构建流程的衔接

新增顶层目录或文件时，在 `bmad-build` 的 plan 的 `Boundaries & Constraints` 中列出对本规范的遵循情况；如因项目现状需要偏离，在 `Design Notes` 中写明理由。
