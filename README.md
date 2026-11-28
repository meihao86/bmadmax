# bmadmax

给 [BMad Method](https://github.com/bmad-code-org/BMAD-METHOD) 用的增强技能包。

| 技能 | 作用 |
|---|---|
| `bmad-max-install` | 装在全局。在项目里运行 `/bmad-max-install`，一键完成：初始化 git、安装 BMad 的 core-tools 与 method、装上 `bmad-max-kanban`、把实现子代理固定为 sonnet + medium、让 `bmad-build` 与 `bmad-retrospective` 完成后自动刷新看板、在 `AGENTS.md` 写入中文术语与记录约定（`CLAUDE.md` 通过 `@AGENTS.md` 引用）、执行 `bmad setup` |
| `bmad-max-kanban` | 由 `bmad-max-install` 装进项目。运行 `/bmad-max-kanban`，把进度、待澄清、暂缓事项和复盘遗留汇总到项目根目录的 `kanban.md`（只读，不改工单；手写区每次保留） |

## 中文术语与记录约定

装好后，项目里可以直接这样说：

| 你说 | AI 做什么 |
|---|---|
| 专项 / 复盘 / 暂缓 / 待办池 | 对应 BMad 的 initiative / retrospective / deferred / backlog |
| 记暂缓：…… | 追加到当前专项的 `deferred-work.md` |
| 记待办：…… | 交给 Sofia（bmad-agent-po）写成 `backlog/` 里的一张工单 |
| 看待办 / 看板 | 运行 `bmad-max-kanban`，暂缓和待办都会出现在 `kanban.md` 里 |

## 安装

```bash
npx skills add meihao86/bmadmax/skills/bmad-max/bmad-max-install -g --agent claude-code codex antigravity opencode --copy -y
```

然后在项目目录里运行 `/bmad-max-install`。需要 Node.js（`npx`）和 [uv](https://docs.astral.sh/uv/)。

这条命令不会询问任何问题，直接装好：

| 参数 | 作用 |
|---|---|
| `-g` | 装到全局（用户级目录），不会问装在全局还是项目；去掉它就装进当前项目 |
| `--agent claude-code codex antigravity opencode` | 只给这 4 个 agent 安装，不会弹出 agent 选择列表；空格分隔，写 `--agent '*'` 则给所有支持的 agent 安装 |
| `-y` | 跳过所有确认提示 |
| `--copy` | 把文件复制到各 agent 的全局技能目录（Claude Code 是 `~/.claude/skills/`），而不是建符号链接 |

只想看会装哪些技能、不真正安装：

```bash
npx skills add meihao86/bmadmax/skills/bmad-max/bmad-max-install --list
```
