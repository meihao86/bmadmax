# 项目命令行规范

本规范定义「项目命令行」（project CLI）的命名、功能组、交互与输出格式、审计、安全及文档生成约定。

## 1. 定位与命名

- **定位**：项目命令行用于服务器或容器内的运维查询与后台设置管理，仅限能登录服务器的人员或受控会话在容器/主机内运行，不开公网接口，不新增口令。开发期脚本（如生成 `docs/api-map.md`）放 `scripts/`，不放进项目命令行。
- **命令名**：直接用项目名，不加 `cli` 后缀，格式为 `<项目名> <功能组> <动作>`（例如 `myapp config show`、`web-portal config set ...`、`video-api health check`）。
- **唯一性**：同一个项目只认一个主命令名；不同项目之间的命令名不得重复。若仓库名与命令名不一致，须在 `docs/admin.md` 写明。
- **各技术栈注册方式**：
  - **Python**：在 `pyproject.toml` 的 `[project.scripts]` 中注册同名入口命令。
  - **Django**：同样注册同名命令包装一层 `manage.py`（例如 `myapp config show`）。
  - **Node.js**：在 `package.json` 的 `bin` 中注册同名命令，并确保对应脚本打进运行镜像，容器内可直接执行 `<项目名>`。

## 2. 功能组划分

- **首个必做功能组**：`config`（后台设置查询、修改与文档生成）。
- **推荐扩展功能组**（有需要时按此命名，不强制全部实现）：
  - `health`：服务健康检查与体检
  - `maintenance`：数据清理、修复等维护任务
  - `cache`：缓存查看与清理
  - `accounts`：后台账号管理
  - `upgrade`：上线后需要执行的一次性迁移或升级任务

新增任何功能组都遵守下面第 3 节的通用规则。

## 3. 所有功能组的通用规则

1. **查询类动作**：默认输出易读的中文表格；支持 `--json` 输出结构化固定格式。
2. **写入类动作默认只预览**：不带 `--yes` 时只打印改前、改后、影响和是否需要重启，**不写入**；显式传入 `--yes` 才真正写入。
3. **统一校验与退出码**：写入必须与管理后台走同一套校验逻辑；值不合法或禁止修改时拒绝写入，返回非 0 退出码。
4. **写入记审计**：写入成功后记入后台审计日志（含操作来源 `cli`、操作人标识、改前值、改后值；密钥项不记原文）。
5. **密钥不输出**：任何命令、表格、JSON、报错或审计里都不得输出密钥原文，也不输出长度以外的额外信息。
6. **不自动重启**：改完需要重启才生效的设置，只提示 `needs_restart: true`，由操作者按部署流程决定何时重启。

## 4. `config` 功能组详细约定

### 4.1 子命令

- `<项目名> config show [关键字] [--json]`
  - 列出设置项；传入关键字时按 `key`、中文名（`label_zh`）、说明（`description`）模糊匹配。
  - 默认输出中文表格；`--json` 输出第 4.2 节的固定 JSON 格式。
  - `value` 必须是当前**实际生效的值**：存库的设置读库，环境变量读运行中进程的环境。
- `<项目名> config set <key> <值> [--yes]`
  - 不带 `--yes` 只预览；带 `--yes` 写入并记审计。
  - `writable: false` 的项（例如 `.env` 中的配置）拒绝修改，退出码非 0，并提示「这项在 `.env` 里，只能由运营者改」。
  - 输出改前、改后及 `needs_restart`。
- `<项目名> config docs`
  - 根据同一份设置登记生成 Markdown 设置说明文档，提交到 `docs/settings-reference.md`（不手写）。

### 4.2 `config show --json` 固定格式

```json
{
  "project": "myapp",
  "version": "v26.12.08",
  "migration": "0053_live_items",
  "generated_at": "2026-12-08T02:00:00Z",
  "items": [
    {
      "key": "pub_extras.stats_max_per_tick",
      "label_zh": "每分钟最多查几场技术统计",
      "description": "每轮最多为多少场进行中的比赛拉取技术统计；0 = 关闭",
      "impact": "调大会增加上游请求量；设 0 后页面技术统计不再更新",
      "type": "int",
      "allowed": {"min": 0, "max": 50},
      "default": 15,
      "value": 15,
      "source": "default",
      "secret": false,
      "is_set": true,
      "needs_restart": false,
      "writable": true,
      "admin_page": "后台「比赛快讯 → 首发」页",
      "risk": [],
      "updated_at": null,
      "updated_by": null
    }
  ]
}
```

字段说明：

- `project`：项目标识名；`version`：当前构建版本或短提交号；`migration`：当前数据库迁移版本（无迁移机制可为 `null`）；`generated_at`：UTC ISO-8601 时间戳。
- `source`：`default`（程序默认值）、`env`（来自 `.env` 或进程环境变量）、`db`（后台或命令写入数据库/数据文件）。
- `secret`：为 `true` 时（口令、密钥、Token），`value` 恒为 `null`，只通过 `is_set` 表明是否已配置。
- `writable`：仅后台原本可修改的设置为 `true`；`.env` 项一律为 `false`。
- `needs_restart`：修改后是否需要重启进程才生效。
- `risk`：风险标签数组，无风险填 `[]`。允许的标签：
  - `public_content`：会对正式频道或真实用户发布内容
  - `money`：涉及花钱或修改额度
  - `viewer_disruption`：会影响正在观看或使用的在线用户
  - `data_delete`：涉及删除数据

## 5. 设置登记与自动化测试

- 每个设置项在代码登记处必须写全：`label_zh`、`description`、`impact`、`type`、`allowed`、`default`、`admin_page`、`risk`。
- **必填字段测试**：加一条自动化测试，任意登记项缺少 `label_zh`、`description` 或 `impact` 时测试失败，防止后续新增设置漏写说明。
- **文档一致性检查**：加一条测试或检查脚本，验证 `config docs` 的实时输出与仓库已提交的 `docs/settings-reference.md` 完全一致，不一致则失败。

## 6. 操作纪律与文档登记

1. **风险项先获批**：修改带任何 `risk` 标签的设置前，**任何会话都必须先向运营者说明影响并获批**，不可擅自加 `--yes` 执行。
2. **服务器上修改后记日志**：agent 在服务器上用 `config set --yes` 修改设置后，紧接着用 `envlog.py` 在服务器记录 `SERVER-LOG.md` 里记一条「设置」，改前、改后和原因取自命令输出，「对象」写清机器和服务；密钥项只记「已改」，不取值。
3. **写进 `docs/admin.md`**：每个项目都在 `docs/admin.md` 写明自己的命令名、可用功能组和在服务器/容器内的实际调用方式，agent 照文档执行，不临时拼命令。

## 7. 落地与构建流程衔接

- 现有项目补齐项目命令行不必单独立专项：缺口多时在当前专项下开 epic，缺口少时开若干故事逐项补齐。
- 在 `bmad-build` 中新增或修改后台设置时，在 plan 的 `Boundaries & Constraints` 中列出「补全设置登记说明并重跑 `config docs` 更新 `docs/settings-reference.md`」；不按规范做的在 `Design Notes` 写明理由。
