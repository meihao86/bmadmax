# 前后端接口对照与 OpenAPI 规范

本规范适用于有前端（`web/`、`admin/`）且调用本项目后端接口的项目，用来补齐「页面 → 操作 → 接口 → 后端处理函数」的端到端映射，并在后端框架支持时产出全量 OpenAPI 定义。

> 若接口是提供给**其他项目或外部系统**调用的，另须遵守 `references/external-api.md`。

## 1. 接口对照表：`docs/api-map.md`

- **文件位置**：每个项目一份，放在 `docs/api-map.md`（与 `docs/settings-reference.md`、`docs/env-vars.md` 同目录）。
- **头部声明**：文件开头固定注明自动生成与命令，禁止手改：

```markdown
<!-- 由 `<生成命令>` 自动生成，不要手改 -->
```

### 内容结构（两张表）

#### 表一：按页面（页面 → 接口）

| 端 | 页面（路由） | 操作 | 接口（方法 路径） | 权限 |
|---|---|---|---|---|
| `web` | `/matches/:id` | 自动加载详情 | `GET /api/matches/{id}` | 公开 |
| `admin` | `/settings` | 点击保存按钮 | `PUT /api/admin/settings` | `admin` |

列说明：

- **端**：`web` 或 `admin`（或其他实际前端目录名）。
- **页面（路由）**：前端路由路径。
- **操作**：触发调用的用户动作或生命周期（按钮、表单提交、自动加载、轮询等）。
- **接口**：HTTP 方法与规范化路径。
- **权限**：公开、登录用户或具体角色/权限要求。

#### 表二：按接口（接口 → 后端与调用方）

| 接口（方法 路径） | 后端处理位置 | 被哪些页面调用 | 对外 |
|---|---|---|---|
| `GET /api/matches/{id}` | `backend/routes/matches.py:get_match` | `web:/matches/:id` | 否 |
| `POST /api/admin/push` | `backend/routes/push.py:send_push` | `admin:/alerts` | 外发：推送网关 |
| `GET /source/v1/items` | `backend/routes/source.py:list_items` | 无 | 对外接口：[source-v1.md](api/source-v1.md) |

列说明：

- **后端处理位置**：`相对文件路径:函数或方法名`。改后端接口前先查此表，即可确认会影响哪些页面。
- **被哪些页面调用**：列出调用该接口的页面路由；为空的接口结合「对外」列可识别出无人使用的废弃接口候选。
- **对外**：标明两类信息，均没有时写「否」：
  1. **对外暴露**：若该接口供其他项目或外部调用，标「对外接口」并链接到 `docs/api/<名字>-v<版本>.md`。
  2. **对外发数据**：若该接口处理过程中向外部第三方服务发送数据，标明「外发：<目标服务>」，便于梳理数据出境与安全边界。

## 2. 生成方式

- **前端调用收敛**：前端所有接口调用须经过统一的接口客户端模块（一个接口对应一个命名函数），避免在页面组件中散落裸请求与拼接 URL，确保脚本可静态解析。
- **扫描脚本**：在 `scripts/` 目录下编写生成脚本，静态扫描前端接口调用与后端路由定义，生成 `docs/api-map.md`。
- **运行入口**：通过项目包管理命令执行（例如 `pnpm api-map`、`uv run scripts/api_map.py`）。这是开发期工具，**不放进项目命令行**（项目命令行只给服务器/正式环境运维使用）。

## 3. 全量 OpenAPI 定义：`docs/openapi.json`

- 后端框架支持自动导出 OpenAPI 的（如 FastAPI、NestJS），导出项目全量接口定义到 `docs/openapi.json`（供本项目前后端开发和联调使用）。
- 若同时提供对外接口，对外接口另行单独导出到 `docs/api/<名字>-v<版本>.openapi.json`（见 `references/external-api.md`），不要把内部后台接口混进给外部使用方看的定义里。
- 框架不支持自动生成 OpenAPI 的，**不要手写** `openapi.json`。

## 4. 保持最新与一致性检查

- **一致性检查**：在测试或检查脚本中加入比对：重新生成 `docs/api-map.md`（及启用时的 `docs/openapi.json`）后，与仓库已提交文件不一致即失败（与 `config docs` 相同思路）。
- **写入 `AGENTS.md`**：在项目 `AGENTS.md` 中写明一条规则：「改动后端接口或前端接口调用后，运行 `<生成命令>` 并将更新结果一起提交。」
- **入口链接与提醒**：在 `README.md` 的「目录结构」或「开发流程」放 `docs/api-map.md` 链接；改了前后端路由的工单，在完成前顺手刷新对照表；定版前也核对一遍（看板不会自动判断对照表是否过期）。

## 5. 落地与构建流程衔接

- 老项目按故事补齐接口对照生成脚本即可，不需单独立专项。
- 在 `bmad-build` 中修改后端接口或前端调用时，在 plan 的 `Boundaries & Constraints` 中列出「重新生成 `docs/api-map.md`（及 `docs/openapi.json`）」；不按规范做的在 `Design Notes` 写明理由。
