# Cross-CLI Agent

A lightweight skill for calling Codex, Claude Code, and Antigravity from any agent that can run a local command. Each call takes a prompt on stdin and returns the final answer on stdout. You can resume a session or delegate another step with a depth limit.

> **Full access.** The runner asks each target CLI to bypass its own approval prompts. Only use it with trusted tasks and tools. An outer OS sandbox can still restrict child processes. Approving the entire runner outside that sandbox may give the child your full account permissions. The host does not automatically receive the child's approval requests.

## Install

Clone this repository into the skills directory of your host, under the name `cross-cli-agent`. For example, for a host that reads `.agents/skills` in the current project:

```sh
git clone https://github.com/MirTITH/cross-cli-agent.git .agents/skills/cross-cli-agent
```

You can also run the script directly from a checkout. It uses the Python 3.8+ standard library on Linux, macOS, and Windows. Use a maintained Python version for new installations. Install and sign in to the CLI you want to call. No Python packages or separate API keys are needed by the runner.

## Try it

From the directory where you want the agent to work, set the path to the script. The status command runs offline.

**Linux and macOS**

```sh
S="$PWD/.agents/skills/cross-cli-agent/scripts/run_agent.py"
python3 "$S" status
printf '%s' 'Summarize this repository in three sentences.' | python3 "$S" codex
printf '%s' 'Review the last commit.' | python3 "$S" claude --max-depth 1
printf '%s' 'List the test entry points.' | python3 "$S" antigravity
```

**Windows PowerShell**

```powershell
$S = (Resolve-Path .agents/skills/cross-cli-agent/scripts/run_agent.py).Path
py -3 $S status
'Review the last commit.' | py -3 $S codex
```

Use UTF-8 for piped text. The Windows runner accepts native executables and batch launchers such as `codex.cmd`. Use a native executable via `--bin` for arguments containing shell metacharacters. Prompts always travel on stdin.

## Sessions and nesting

Use `--model` and `--effort` to override the target's defaults. Use `--resume SESSION_ID` with the original CLI for a follow-up. The runner forwards your prompt without adding instructions.

```text
Host (0) → Codex (1) → Antigravity (2) → next call refused
```

The default maximum is 2. Set `--max-depth` on the first call or set `CROSS_CLI_AGENT_MAX_DEPTH` in the environment. A nested call can tighten the limit. Siblings count independently. A resumed turn uses the current call chain.

For nested work, tell the child to invoke the script at `CROSS_CLI_AGENT_SCRIPT`. Its tools must inherit the environment, including `CROSS_CLI_AGENT_DEPTH`. The limit applies only to calls made through this runner.

## Results and troubleshooting

The runner prints the session ID, depth, exit code and log path on stderr. Each invocation has a separate directory under the system temporary directory's `cross-cli-agent` folder. Override the location with `CROSS_CLI_AGENT_SCRATCH_DIR`. Inspect `events.jsonl` for CLI events and `stderr.log` for diagnostics. Both files may contain private data.

A successful turn returns 0. Verify requested edits separately. The runner reports invalid input or depth limits with 2, launch failures with 127, and a missing final answer with 1. Other CLI failures retain the CLI exit code.

## Tests

```sh
python -m unittest discover -s tests -v
```

GitHub Actions runs the offline suite on Linux, macOS and Windows using local stand-ins for all three CLIs. Tests need no model accounts.

[MIT license](LICENSE)
