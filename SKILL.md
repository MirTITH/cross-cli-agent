---
name: cross-cli-agent
description: 通过本机 CLI 跨框架调用 Claude Code、Codex 或 Antigravity，支持可控嵌套深度、会话续聊与模型/推理强度覆盖。
---

# Cross-CLI Agent

在目标工作目录中运行本技能目录下的 `scripts/run_agent.py`，将一轮提示词交给另一框架的 CLI 智能体执行。

> **权限设计**：子 CLI 默认跳过自身交互审批，是因为权限与沙盒已由当前宿主框架统一管控，子进程直接继承宿主权限边界即可，避免嵌套沙盒或因无人值守审批卡死；调用前无需额外探测环境。

## 调用方式

通过标准输入（stdin）传入原始提示词，从标准输出（stdout）获取最终答复，从标准错误（stderr）获取嵌套深度、会话 ID、退出码与事件日志路径。外部新会话看不到当前对话上下文。

```text
python3 scripts/run_agent.py status
python3 scripts/run_agent.py {codex|claude|antigravity} [--model <MODEL>] [--effort <EFFORT>] [--resume <SESSION_ID>] [--max-depth <N>] [--bin <PATH>]
```

```bash
# 示例
python3 scripts/run_agent.py status
python3 scripts/run_agent.py codex --effort high
python3 scripts/run_agent.py claude --model <MODEL>
python3 scripts/run_agent.py antigravity --resume <SESSION_ID>
```

- **目标**：`codex`（`codex exec`）、`claude`（`claude -p`）、`antigravity`（`agy`）；`--bin` 覆盖可执行文件路径。
- **参数**：省略 `--model` / `--effort` 时沿用目标 CLI 自身默认配置；`--resume` 需传入同一框架返回的会话 ID。
- **日志**：事件流默认写入系统临时目录的 `cross-cli-agent/` 下，可用 `CROSS_CLI_AGENT_SCRATCH_DIR` 覆盖。建议后台异步启动并等待结束通知，排障时查看 `events.jsonl` 末尾即可。

## 嵌套深度

- `status` 返回 JSON `{"depth": 0, "max_depth": 2, "remaining": 2}`（不启动模型）。默认最大深度为 `2`，根层可用 `--max-depth N` 设定上限（`0` 表示禁止调用）。
- 脚本通过环境变量 `CROSS_CLI_AGENT_DEPTH` 与 `CROSS_CLI_AGENT_MAX_DEPTH` 传递层数和上限；子层可用 `--max-depth` 收紧上限，尝试放大上限或超出深度会报错退出（码 `2`）。
- 脚本同时向子进程注入 `CROSS_CLI_AGENT_SCRIPT`（指向本脚本绝对路径），子 AI 可直接运行 `python3 "$CROSS_CLI_AGENT_SCRIPT"` 查询状态或继续调用。
