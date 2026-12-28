#!/usr/bin/env python3
"""Run a full-access CLI agent on a stdin prompt, or report the nesting budget."""

from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import datetime
from pathlib import Path
from typing import BinaryIO

if os.name == "nt":
    import windows_job

TARGETS = {"codex": "codex", "claude": "claude", "antigravity": "agy"}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    actions = parser.add_subparsers(dest="agent", required=True)
    actions.add_parser("status", allow_abbrev=False, help="show the current nesting budget")
    for name, binary in TARGETS.items():
        target = actions.add_parser(name, allow_abbrev=False)
        target.add_argument("--model", help="override the CLI's configured model")
        target.add_argument("--effort", help="override the CLI's reasoning effort")
        target.add_argument("--resume", metavar="SESSION_ID")
        target.add_argument("--max-depth", type=int, metavar="N", help="set or tighten the nesting limit")
        target.add_argument("--bin", default=binary, metavar="PATH")
    args = parser.parse_args()

    try:
        args.depth = int(os.environ.get("CROSS_CLI_AGENT_DEPTH") or 0)
        args.ceiling = int(os.environ.get("CROSS_CLI_AGENT_MAX_DEPTH") or 2)
    except ValueError:
        parser.error("depth and max depth must be integers")
    if args.agent != "status" and args.max_depth is not None:
        if args.depth and args.max_depth > args.ceiling:
            parser.error("--max-depth cannot increase the inherited depth limit")
        args.ceiling = args.max_depth
    if args.depth < 0 or args.ceiling < 0:
        parser.error("depth and max depth must be non-negative")
    return args


def command(args: argparse.Namespace) -> list[str]:
    options = ["--model", args.model] if args.model else []
    if args.agent == "codex":
        cmd = [args.bin, "exec"]
        if args.resume:
            cmd += ["resume", args.resume]
        cmd += ["--json", "--skip-git-repo-check", "--dangerously-bypass-approvals-and-sandbox"]
        if args.effort:
            options += ["-c", f"model_reasoning_effort={args.effort}"]
        return cmd + options + ["-"]

    if args.agent == "claude":
        cmd = [args.bin, "-p", "--permission-mode", "bypassPermissions"]
        cmd += ["--output-format", "stream-json", "--verbose"]
        resume_flag = "--resume"
    else:
        cmd = [args.bin, "--dangerously-skip-permissions"]
        cmd += ["--settings", '{"allowNonWorkspaceAccess":true}']
        cmd += ["--output-format", "stream-json", "--input-format", "stream-json"]
        resume_flag = "--conversation"
    if args.effort:
        options += ["--effort", args.effort]
    if args.resume:
        options += [resume_flag, args.resume]
    return cmd + options


def parse_event(agent: str, event: dict) -> tuple[str | None, str | None]:
    result = event.get("result")
    if agent == "claude":
        return event.get("session_id"), result if event.get("type") == "result" else None
    if agent == "antigravity":
        if event.get("event") == "result" and isinstance(result, dict):
            return result.get("conversation_id"), result.get("response")
        return event.get("conversation_id"), None
    item = event.get("item")
    done = event.get("type") == "item.completed" and isinstance(item, dict)
    message = done and item.get("type") == "agent_message" and item.get("phase") != "commentary"
    answer = item.get("text") if message else None
    return event.get("thread_id"), answer


def read_events(agent: str, stream: BinaryIO, log: BinaryIO) -> tuple[str | None, str]:
    session, answer = None, ""
    for line in stream:
        log.write(line)
        try:
            event = json.loads(line)
        except (json.JSONDecodeError, UnicodeDecodeError):
            continue
        if isinstance(event, dict):
            event_id, text = parse_event(agent, event)
            session = event_id or session
            if isinstance(text, str):
                answer = text
    return session, answer.strip()


def create_scratch(agent: str) -> Path:
    override = os.environ.get("CROSS_CLI_AGENT_SCRATCH_DIR")
    root = Path(override).expanduser() if override else Path(tempfile.gettempdir()) / "cross-cli-agent"
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return Path(tempfile.mkdtemp(prefix=f"{stamp}-{agent}-", dir=root))


def stop_group(process: subprocess.Popen) -> None:
    """Allow the whole group to stop, even if its leader has already exited."""
    # SIGINT makes some CLI parents kill a nested runner before it can clean up.
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(process.pid, sig)
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline:
                process.poll()
                try:
                    os.killpg(process.pid, 0)
                except PermissionError:
                    # The group may be exiting before its leader can be reaped.
                    if process.poll() is not None:
                        process.wait()
                        return
                time.sleep(0.05)
        except ProcessLookupError:
            break
        except PermissionError:
            # macOS may return EPERM while the last group members are exiting.
            if process.poll() is None:
                raise
            break
    process.wait()


def start_group(stack, cmd, **options):
    if os.name == "nt":
        return windows_job.start_group(stack, cmd, **options)
    process = subprocess.Popen(cmd, start_new_session=True, **options)
    stack.callback(stop_group, process)
    return process


def run(args: argparse.Namespace, prompt: bytes, depth: int) -> int:
    level = f"depth={depth}/{args.ceiling}"
    env = dict(
        os.environ,
        CROSS_CLI_AGENT_DEPTH=str(depth),
        CROSS_CLI_AGENT_MAX_DEPTH=str(args.ceiling),
        CROSS_CLI_AGENT_SCRIPT=str(Path(__file__).resolve()),
    )
    session, answer = args.resume, ""
    with ExitStack() as stack:
        try:
            scratch = create_scratch(args.agent)
            log_path = scratch / "events.jsonl"
            stderr_path = scratch / "stderr.log"
            log = stack.enter_context(log_path.open("ab", buffering=0))
            stderr_log = stack.enter_context(stderr_path.open("ab", buffering=0))
        except OSError as error:
            print(f"error: cannot create scratch directory or log: {error}", file=sys.stderr)
            return 1

        print(f"[run_agent] agent={args.agent} {level} log={log_path}", file=sys.stderr, flush=True)
        pool = stack.enter_context(ThreadPoolExecutor(max_workers=1))
        # Close the group before waiting for EOF: tools may inherit stdout.
        with ExitStack() as group:
            try:
                process = start_group(group, command(args), stdin=subprocess.PIPE,
                                      stdout=subprocess.PIPE, stderr=stderr_log, env=env)
            except OSError as error:
                print(f"error: cannot start {args.bin}: {error}", file=sys.stderr)
                code = 127
                events = None
            else:
                events = pool.submit(read_events, args.agent, process.stdout, log)
                try:
                    with process.stdin as pipe:
                        pipe.write(prompt)
                except BrokenPipeError:
                    pass  # An early CLI exit is reported by wait().
                try:
                    code = windows_job.wait(process) if os.name == "nt" else process.wait()
                except KeyboardInterrupt:
                    code = 130
        if events is not None:
            with process.stdout:
                event_id, answer = events.result()
                session = event_id or session

    if answer:
        print(answer, flush=True)
    elif code == 0:
        print("error: the agent returned no final answer, see the log", file=sys.stderr)
        code = 1
    print(f"[run_agent] {level} session={session} exit={code} log={log_path}", file=sys.stderr)
    return code


def main() -> int:
    args = parse_args()
    if args.agent == "status":
        print(json.dumps({"depth": args.depth, "max_depth": args.ceiling,
                          "remaining": max(0, args.ceiling - args.depth)}))
        return 0
    depth = args.depth + 1
    if depth > args.ceiling:
        print(f"error: nesting depth {depth} exceeds max depth {args.ceiling}", file=sys.stderr)
        return 2
    # Read bytes to preserve line endings, including a missing final newline.
    prompt = sys.stdin.buffer.read()
    content = prompt.decode("utf-8", errors="replace")
    if not content.strip():
        print("error: no prompt on stdin", file=sys.stderr)
        return 2
    if args.agent == "antigravity":
        event = {"event": "user", "message": {"content": content}}
        prompt = (json.dumps(event) + "\n").encode()
    return run(args, prompt, depth)


def terminate(signum, frame):
    # Unwind through run() so the process group is cleaned up.
    raise SystemExit(128 + signum)


if __name__ == "__main__":
    if os.name == "posix":
        signal.signal(signal.SIGINT, signal.default_int_handler)
        signal.signal(signal.SIGTERM, terminate)
    else:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
