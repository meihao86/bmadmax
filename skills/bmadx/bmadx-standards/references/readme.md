# README 与 `docs/` 文档规范

本规范定义 `README.md` 的精简结构、`README.md` 与 `AGENTS.md` 的职责边界，以及 `docs/` 下各主题文档的命名与内容要求。

## 1. README 原则

- **只写一份 `README.md`**：私有项目不分中英文版，也不分本地版与 GitHub 版。
- **与 `AGENTS.md` 分工明确**：
  - `README.md` 写给「人」看的客观事实：项目定位、功能、目录结构、本地运行、文档索引。
  - `AGENTS.md` 只写 agent 不知道就会做错的规则、易错命令和已知坑。
  - 同一件事只写在一个地方，另一处放链接，不重复抄写。
- **保持简短**：部署步骤、环境变量清单、后台命令、排障手册等细节放进 `docs/`，README 只留一句简介和链接，不往里堆长文。

## 2. README 标准章节

按以下顺序组织，没有内容的按需章节可省略：

1. **简介**：一两句话说清项目做什么、服务对象是谁。
2. **功能**：列出核心能力；若提供给其他项目调用的对外接口，加一句「对外接口见 `docs/api/`」。
3. **目录结构**：顶层目录与关键子目录的一行说明（有接口对照时可在此或「开发流程」放 `docs/api-map.md` 链接）。
4. **本地运行**：依赖环境、环境变量准备（指向 `.env.example` 和 `docs/env-vars.md`）、启动与测试命令。
5. **开发流程**：说明采用 BMad 流程，开发约定见 `AGENTS.md`。
6. **依赖**（按需，仅当项目调用其他项目的对外接口时写）：一行一个上游，写明供方、接口版本、用到的功能、指向供方说明文档的链接（不抄写接口内容）；接口地址和 API Key 放哪指到 `docs/env-vars.md` 或设置说明。
7. **更多文档**：一行一个链接，指向本项目实际存在的文档（如 `docs/deploy.md`、`docs/admin.md`、`docs/settings-reference.md`、`docs/env-vars.md`、`docs/api-map.md`、`docs/troubleshooting.md`、`docs/decisions/`、`CHANGELOG.md`），不在 README 里展开。

示例骨架：

```markdown
# <项目名>

一句话说明项目做什么。

## 功能
- 功能一
- 功能二
- 对外接口见 `docs/api/`（无对外接口时省略此行）

## 目录结构
- `backend/`：后端服务与项目命令行
- `web/`：C 端前端
- `admin/`：后台前端
- `docs/`：项目文档（前后端接口对照见 `docs/api-map.md`）

## 本地运行
1. 复制 `.env.example` 为 `.env` 并填写必填项（变量说明见 `docs/env-vars.md`）。
2. 启动命令与测试命令。

## 开发流程
使用 BMad 流程开发，协作约定和易错点见 `AGENTS.md`。

## 依赖
- `<供方项目>` `<接口名> v1`：拉取赛程与比分，说明见供方仓库 `docs/api/pub-v1.md`；地址和 API Key 配置见 `docs/env-vars.md`（或后台设置说明）。

## 更多文档
- [部署说明](docs/deploy.md)
- [后台与项目命令行](docs/admin.md)
- [环境变量参考](docs/env-vars.md)
- [后台设置说明](docs/settings-reference.md)
- [排障手册](docs/troubleshooting.md)
- [架构决策](docs/decisions/README.md)
- [变更日志](CHANGELOG.md)
```

## 3. `docs/` 按主题组织

按需建立：**项目没有对应内容的不建空文件**。

| 路径 | 主题 | 维护方式 |
|---|---|---|
| `docs/deploy.md` | 部署做法、服务器固定信息（不写当前版本和部署历史） | 手写维护 |
| `docs/admin.md` | 后台使用、角色权限、项目命令行 | 手写维护 |
| `docs/env-vars.md` | 环境变量参考 | 自动生成优先，或手写加一致性检查 |
| `docs/settings-reference.md` | 后台可改设置说明 | 由 `config docs` 自动生成，勿手改 |
| `docs/api-map.md` | 前后端接口对照表 | 由脚本自动生成，勿手改 |
| `docs/openapi.json` | 后端全量 OpenAPI 定义（框架支持时） | 自动生成，勿手改 |
| `docs/api/<名字>-v<版本>.md` | 对外接口说明（及可选 `.openapi.json`） | 手写说明 + 自动生成 OpenAPI |
| `docs/troubleshooting.md` | 常见排障手册 | 事故复盘或重复出现时追加 |
| `docs/decisions/` | 架构决策记录（ADR） | 按编号新增文件并更新索引 |
| `docs/releases/` | 版本发布长文补充（按需） | 定版时按需创建 |
| `docs/upgrade.md` | 跨大版本手工升级长指南（极少建） | 仅跨大版本需要长篇手工步骤时建 |

### 3.1 `docs/env-vars.md`（环境变量参考）

`docs/settings-reference.md` 只覆盖后台可改设置；进程级 `.env` 环境变量统一记录在 `docs/env-vars.md`。每个变量一行，至少包含以下列：

| 变量名 | 作用 | 必填 | 默认值 | 是否密钥 | 修改后需重启 |
|---|---|---|---|---|---|
| `DATABASE_URL` | 数据库连接串 | 是 | 无 | 密钥，见 `.env` | 是 |
| `LOG_LEVEL` | 日志级别（`INFO`/`DEBUG`） | 否 | `INFO` | 否 | 是 |

要求：

- 密钥类变量绝不写实际值，只写「密钥，见 `.env`」。
- 加一条自动化检查：`.env.example` 与 `docs/env-vars.md` 列出的变量集合必须一致，缺漏或多余时检查失败。
- 若代码中有集中配置定义（如 Pydantic Settings、Zod Schema），优先从代码自动生成 `docs/env-vars.md` 或校验一致性。

### 3.2 `docs/deploy.md`（部署说明）

只写不常变的做法和固定信息：构建方式、运行方式、服务器固定信息（哪几台服务器、部署目录、compose 项目名、域名、端口）、部署和回退步骤、`.env` 的变量名（不写口令和密钥的值）。部署前要不要先定版、推送也写在这里：服务器从 GitHub 拉代码的，必须先推送。

**不写**当前部署的版本、回退锚点和部署历史：这些只记在服务器记录 `SERVER-LOG.md` 里（用 `envlog.py` 追加）。`docs/deploy.md` 和 `SERVER-LOG.md` 都进 Git。

`docs/deploy.md` 里一律写齐以下四节：

- **依赖**：依赖的数据库、第三方服务、其他项目，以及挂掉后的影响。
- **日志和告警**：查看日志的命令、告警发送到哪里以及由什么触发。
- **备份和恢复**：备份内容、位置、周期、保留时长、可照着执行的恢复步骤，以及最近一次恢复演练日期（未演练写「未演练」）。
- **恢复目标**：一句话说明最多允许丢失多久的数据（RPO）以及多久内恢复服务（RTO）。

### 3.3 `docs/admin.md`（后台与项目命令行）

至少包含三部分：

- **后台入口与常用操作**：管理后台怎么访问、核心管理页说明。
- **角色与权限**：谁能登录后台、有哪些角色、各自能做什么和不能做什么。
- **项目命令行**：本项目的命令名（仓库名与命令名不一致时在此注明）、可用功能组、谁能使用，以及在服务器或容器内的实际调用命令（供 agent 照文档执行，不凭记忆拼命令）。

### 3.4 `docs/decisions/`（架构决策记录 ADR）

- **文件命名**：`docs/decisions/adr-NNN-<slug>.md`，三位数字从 `001` 起递增，英文小写连字符（例如 `docs/decisions/adr-001-session-store.md`）。
- **目录索引**：同目录下维护 `docs/decisions/README.md`，用表格列出：编号、标题（带链接）、状态（Proposed / Accepted / Superseded 等）、日期。
- **正文模板**：使用 BMad 的 `decision-record` 模板编写。

### 3.5 `docs/troubleshooting.md`（排障手册）

每次写完事故复盘，或同一类服务器上的问题第二次出现时，补一条记录，固定采用三段式：

```markdown
## <问题现象标题>
- **现象**：能直接观察到的报错、指标异常或用户症状。
- **原因**：定位后的根因。
- **处理办法**：可执行的排查与恢复步骤。
```

复盘产出的代码改进项照旧走工单和看板追踪，不堆在排障手册里。

### 3.6 版本升级说明（`CHANGELOG.md` 与 `docs/upgrade.md`）

- 日常版本的升级事项（数据库迁移、新增或改名的环境变量和设置项、需手工执行的步骤）统一写在 `CHANGELOG.md` 对应版本的「升级注意」一节，**不要复制到 `docs/upgrade.md`**。
- 只有跨大版本、需要长篇手工迁移步骤时才建 `docs/upgrade.md`。

## 4. 与构建流程的衔接

在 `bmad-build` 写 plan 时，若本次改动新增或修改了环境变量、后台设置、接口或顶层目录，在 `Boundaries & Constraints` 中列出需要同步更新的文档（如 `docs/env-vars.md`、`docs/admin.md` 等），并在同一次实现中更新；有意不按本规范执行的，在 `Design Notes` 中说明理由。
