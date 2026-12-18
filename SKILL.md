---
name: cross-cli-agent
description: Delegates work to Codex, Claude Code, or Antigravity. Use to call another CLI agent, resume its session, or check cross-CLI nesting depth.
---

# Cross-CLI Agent

Keep the current working directory when calling the external agent.

The runner requests full access from the target CLI to avoid nested sandboxes and unattended approval prompts. It relies on the host to enforce the execution boundary.

## Call an agent

```text
python3 scripts/run_agent.py {codex|claude|antigravity} [--model MODEL] [--effort EFFORT] [--resume SESSION_ID] [--max-depth N] [--bin PATH]
```

Send one prompt on stdin. New sessions cannot see the host conversation, so include the task, relevant context, and scope of allowed changes.

- Omit model and effort to use the target CLI's defaults. Use `--bin` to override the executable.
- Read the final answer from stdout. For edits, verify the actual changes.
- To follow up, pass the session ID from stderr to `--resume` with the same target.
- For diagnostics, check the `events.jsonl` path printed on stderr and the adjacent `stderr.log`.

## Nesting

```sh
python3 scripts/run_agent.py status
```

`status` returns JSON without calling a model. The default root state is `{"depth": 0, "max_depth": 2, "remaining": 2}`. Each hop adds one level.

Set an absolute limit with `--max-depth`. Use 1 for direct calls only or 0 to disable calls. A child can lower the inherited limit. Raising it or exceeding it exits with code 2.

For another hop, tell the child to use the script path in its `CROSS_CLI_AGENT_SCRIPT` environment variable.
