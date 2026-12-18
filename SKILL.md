---
name: cross-cli-agent
description: Call Codex, Claude Code, or Antigravity from another agent. Use for cross-CLI delegation, independent reviews, follow-up turns, or checking the remaining nesting depth.
---

# Cross-CLI Agent

Resolve [scripts/run_agent.py](scripts/run_agent.py) relative to this file. Use the resolved path in the commands below and keep the task’s working directory. On Windows, use `py -3` in place of `python3`.

Send one self-contained prompt on stdin. Include the task, relevant context, and allowed changes. New sessions cannot see the host conversation.

The runner requests full access from the target CLI to avoid nested sandboxes and unattended approval prompts. It relies on the host to enforce the execution boundary.

## Commands

```text
python3 scripts/run_agent.py status
python3 scripts/run_agent.py {codex|claude|antigravity} [--model MODEL] [--effort EFFORT] [--resume SESSION_ID] [--max-depth N] [--bin PATH]
```

- The targets use `codex exec`, `claude -p`, and `agy`. Use `--bin` for a different executable path. Omit model and effort to use CLI defaults. Resume with the same target.
- Read the final answer from stdout. Stderr reports depth, session ID, exit code, and the path to `events.jsonl`. CLI diagnostics are in the adjacent `stderr.log`. Check actual changes when the task requires file edits.

## Nesting

`status` prints JSON without launching a model. The root defaults to `{"depth": 0, "max_depth": 2, "remaining": 2}`. Each call adds one level. Set an absolute limit with `--max-depth N`. Use 1 for direct calls only or 0 to disable calls. A child may lower the inherited limit. Exceeding or raising it exits with code 2.

The runner passes the depth and limit through `CROSS_CLI_AGENT_DEPTH` and `CROSS_CLI_AGENT_MAX_DEPTH`. For another hop, the child can use `CROSS_CLI_AGENT_SCRIPT`, which already contains the absolute path to this runner.
