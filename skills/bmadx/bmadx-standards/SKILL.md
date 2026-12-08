---
name: bmadx-standards
description: Project engineering standards for directory structure, README and docs organization, project CLI commands, frontend-backend API maps with OpenAPI, and external integration APIs. Read this before adding top-level directories or files, writing or updating README or docs, adding environment variables, adding or changing project CLI commands, modifying APIs or frontend API calls, or designing and changing external APIs.
---

# bmadx-standards

本技能提供项目级工程规范，**只有说明文档，没有脚本**。动手前按场景先读 `references/` 下对应的规范，不要凭记忆假设目录、文档或接口约定。

## 什么情况读哪份规范

| 场景 | 先读 |
|---|---|
| 新建项目、新增顶层目录或文件、划分文档位置、配置 `.dockerignore` | [references/directory-structure.md](references/directory-structure.md) |
| 编写或更新 `README.md`、组织 `docs/` 主题文档、新增环境变量（`docs/env-vars.md`）、记录 ADR、沉淀排障或运维说明 | [references/readme.md](references/readme.md) |
| 新增或修改项目命令行（`config`、`health` 等功能组）、新增后台可改设置、生成 `docs/settings-reference.md` | [references/project-cli.md](references/project-cli.md) |
| 新增或修改后端接口、调整前端接口调用、生成 `docs/api-map.md` 或全量 `docs/openapi.json` | [references/api-map.md](references/api-map.md) |
| 设计、实现、变更供其他项目或外部调用的对外接口（`docs/api/`、API Key、`whoami`、Webhook 推送），或在消费方接入上游接口 | [references/external-api.md](references/external-api.md) |

## 适用原则与流程衔接

- **新老项目区别对待**：新项目从初始化起照规范执行；老项目不强制一次性搬目录或重写，在改动涉及处逐步整理，或由 Sofia 按缺口大小拆成故事或 epic 推进。
- **与 BMad 流程的衔接**：`bmadx-install` 会往 BMad 定制里写入常驻规则（高风险领域的需求质量检查、以及 `bmad-build` 写 plan 时对照本规范）。写 plan 时，在 `Boundaries & Constraints` 中列出本次改动涉及的规范与需要同步更新的文档（如 `docs/env-vars.md`、`docs/api-map.md`、`docs/settings-reference.md`、`docs/api/`）；若有合理原因不按规范执行，在 `Design Notes` 中写明理由。
