# bmadmax

给 [BMad Method](https://github.com/bmad-code-org/BMAD-METHOD) 用的增强技能包。

| 技能 | 作用 |
|---|---|
| `bmad-max-install` | 装在全局。在项目里运行 `/bmad-max-install`，一键完成：初始化 git、安装 BMad 的 core-tools 与 method、装上 `bmad-max-kanban`、把实现子代理固定为 sonnet + medium、执行 `bmad setup` |
| `bmad-max-kanban` | 由 `bmad-max-install` 装进项目。运行 `/bmad-max-kanban`，把进度、待澄清、暂缓事项和复盘遗留汇总到项目根目录的 `kanban.md`（只读，不改工单；手写区每次保留） |

## 安装

```bash
npx skills add meihao86/bmadmax/skills/bmad-max/bmad-max-install -g --agent claude-code codex antigravity opencode --copy -y
```

然后在项目目录里运行 `/bmad-max-install`。需要 Node.js（`npx`）和 [uv](https://docs.astral.sh/uv/)。
