# Cross-CLI Agent

Cross-CLI Agent is a skill that lets your AI agent call Codex, Claude Code, or Antigravity as a subagent. Results come back to your current conversation.

## What you can do

Just ask your agent in plain language:

- **Choose who does the work.** "Ask Claude Code to review this change. Then have Codex write a test for the most important issue it finds."
- **Match effort to the task.** "Use Astra 6.3 high to track down why this test is flaky."
- **Resume a session.** "Continue that Claude Code session and ask it to check error handling too."
- **Let subagents delegate.** "Have Antigravity investigate this bug and call Codex as a subagent if it needs a second opinion."

Cross-CLI Agent works on Linux, macOS, and Windows with your existing CLI sign-ins.

## Why full access?

Cross-CLI Agent runs each subagent CLI with full access enabled for three reasons:

- **Unreachable approval prompts.** Interactive prompts from a child CLI don't appear in your host chat, so waiting for confirmation would stall or fail the run.
- **No nested sandboxes.** Starting a child CLI's sandbox inside an already sandboxed host environment often conflicts or breaks execution.
- **Native-like permission boundary.** Like built-in subagents, the child CLI inherits the host's environment—if your host runs in a sandbox, the subagent stays inside that sandbox; if your host has full access, so does the subagent.

Host-level sandboxes still constrain the subagent, but once you approve the runner command, individual file edits and shell commands inside it run without separate confirmation.
