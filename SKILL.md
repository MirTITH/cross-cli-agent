---
name: cross-cli-agent
description: Call Codex, Claude Code, or Antigravity from another agent. Use for cross-CLI delegation, independent reviews, follow-up turns, or checking the remaining nesting depth.
---

# Cross-CLI Agent

Run [scripts/run_agent.py](scripts/run_agent.py) from the task's working directory. Use its absolute path. Send one self-contained prompt on stdin. Include the task, relevant context, and allowed changes. New sessions cannot see the host conversation.

The runner requests full access from the target CLI to avoid nested sandboxes and unattended approval prompts. It relies on the host to enforce the execution boundary.

## Commands

```text
run_agent.py status
run_agent.py {codex|claude|antigravity} [--model MODEL] [--effort EFFORT] [--resume SESSION_ID] [--max-depth N] [--bin PATH]
```

Pass stdin directly if supported. For example, in a POSIX shell with `S` set to the script path:

```sh
python3 "$S" status
python3 "$S" codex --effort high <<'PROMPT'
Review the current diff. Report regressions with file and line references. Do not edit files.
PROMPT
printf '%s' 'Which regression would you fix first?' | python3 "$S" codex --resume "$SESSION_ID"
```

- The targets use `codex exec`, `claude -p`, and `agy`. Use `--bin` for a different executable path. Omit model and effort to use CLI defaults. Resume with the same target.
- Read the final answer from stdout. Stderr reports depth, session ID, exit code, and the path to `events.jsonl`. CLI diagnostics are in the adjacent `stderr.log`. Check actual changes when the task requires file edits.

## Nesting

`status` prints JSON without launching a model. The root defaults to `{"depth": 0, "max_depth": 2, "remaining": 2}`. Each call adds one level. Set an absolute limit with `--max-depth N`. Use 1 for direct calls only or 0 to disable calls. A child may lower the inherited limit. Exceeding or raising it exits with code 2.

The runner passes `CROSS_CLI_AGENT_DEPTH`, `CROSS_CLI_AGENT_MAX_DEPTH`, and `CROSS_CLI_AGENT_SCRIPT` through the environment. If another hop is needed, tell the child to use the same runner, for example `python3 "$CROSS_CLI_AGENT_SCRIPT" status` or `py -3 "$env:CROSS_CLI_AGENT_SCRIPT" status` in PowerShell.
