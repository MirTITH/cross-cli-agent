---
name: cross-cli-agent
description: Use to call Codex, Claude Code, or Antigravity as a subagent, resume a subagent session, or check and limit nesting depth.
---

# Cross-CLI Agent

If your host harness natively supports the requested model, use its built-in subagent instead of this skill unless the user explicitly asks to call that agent via `cross-cli-agent`.

Keep the current working directory when calling a subagent.

The runner requests full access from the target CLI to avoid nested sandboxes and approval prompts that the user can't answer from the host chat. The child CLI inherits the host's sandbox (matching native subagent behavior), but runs edits and commands without per-action confirmation.

## Call a subagent

```text
python3 scripts/run_agent.py {codex|claude|antigravity} [--model MODEL] [--effort EFFORT] [--resume SESSION_ID] [--max-depth N] [--bin PATH]
```

Send one prompt on stdin. New sessions cannot see the host conversation, so include the task, relevant context, and scope of allowed changes.

- Omit model and effort to use the target CLI's defaults. Use `--bin` to override the executable.
- Read the subagent's final answer from stdout.
- To resume a session, pass the session ID from stderr to `--resume` with the same target.
- For diagnostics, check the `events.jsonl` path printed on stderr and the adjacent `stderr.log`.

## Nesting

```sh
python3 scripts/run_agent.py status
```

`status` returns JSON without calling a model. The default root state is `{"depth": 0, "max_depth": 2, "remaining": 2}`. Each hop adds one level.

Set an absolute limit with `--max-depth`. Use 1 for direct calls only or 0 to disable calls. A subagent can lower the inherited limit. Raising it or exceeding it exits with code 2.

For nested calls, tell the subagent to use the script path in its `CROSS_CLI_AGENT_SCRIPT` environment variable.
