"""Exercise the public runner with only local fake executables on PATH."""

import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

RUNNER = Path(__file__).resolve().parents[1] / "scripts/run_agent.py"
TARGETS = {"codex": "codex", "claude": "claude", "antigravity": "agy"}
SESSIONS = {"claude": "sess-1", "antigravity": "conv-1", "codex": "thread-1"}
PROMPT = '  Check "this"\r\nand $(that) ✓\nlast line  '
INVALID = ("-1", "abc", "1.5", "  ", " 1", "2 ", "+1", "1_0", "３")

FAKE_CLI = r'''#!/usr/bin/env python3
import json, os, signal, subprocess, sys, time
from pathlib import Path

binary = Path(sys.argv[0]).name
kind = binary.removeprefix("custom-")
depth = os.environ["CROSS_CLI_AGENT_DEPTH"]
limit = os.environ["CROSS_CLI_AGENT_MAX_DEPTH"]
script = os.environ["CROSS_CLI_AGENT_SCRIPT"]
raw = sys.stdin.buffer.read().decode("utf-8", errors="surrogateescape")
Path("hop-" + depth).write_text(json.dumps({
    "binary": binary, "args": sys.argv[1:], "raw": raw,
    "depth": depth, "max": limit, "script": script,
}))
print("native diagnostics", file=sys.stderr, flush=True)
mode = os.environ.get("MODE")
if mode == "fail":
    sys.exit(7)
if mode == "bytes":
    os.write(1, b"stdout \xff\n")
    os.write(2, b"stderr \xfe\n")
if mode == "recurse" and int(depth) <= 3:
    status = subprocess.check_output(["python3", script, "status"], timeout=5)
    Path("status-" + depth).write_bytes(status)
    result = subprocess.run(
        ["python3", script, "codex"], input="next",
        text=True, capture_output=True, timeout=10,
    )
    Path("result-" + depth).write_text(json.dumps(
        [result.returncode, result.stdout, result.stderr]
    ))
if mode in ("block", "leftover"):
    child = """
import os, signal, time
from pathlib import Path
signal.signal(signal.SIGINT, signal.SIG_IGN)
if os.environ["MODE"] == "leftover":
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
Path('ready').write_text(str(os.getpid()))
time.sleep(60)
"""
    Path("parent").write_text(str(os.getpid()))
    subprocess.Popen([sys.executable, "-c", child])
    while not Path("ready").exists():
        time.sleep(0.01)
    if mode == "block":
        time.sleep(60)

def emit(data):
    print(json.dumps(data), flush=True)

print("non-JSON progress")
emit(["ignored"])
answer = "  final answer\n " if mode != "blank" else "  "
if kind == "claude":
    emit({"type": "system", "subtype": "init", "session_id": "sess-1"})
    emit({"type": "assistant", "result": "working"})
    if mode != "silent":
        emit({"type": "result", "result": answer})
elif kind == "agy":
    emit({"event": "init", "conversation_id": "initial"})
    emit({"event": "step_update", "step_update": {"step_type": "agent_response"}})
    if mode != "silent":
        emit({"event": "result", "result": {"conversation_id": "conv-1", "response": answer}})
else:
    emit({"type": "thread.started", "thread_id": "thread-1"})
    if mode not in ("silent", "commentary"):
        item = {"type": "agent_message", "text": answer}
        if mode == "late":
            item["phase"] = "final_answer"
        emit({"type": "item.completed", "item": item})
    if mode in ("late", "commentary"):
        item = {"type": "agent_message", "phase": "commentary", "text": "still working"}
        emit({"type": "item.completed", "item": item})
    emit({"type": "item.completed", "item": {"type": "command_execution", "text": "ignore"}})
    emit({"type": "turn.completed"})
'''


class RunnerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.root = base / "work"
        self.root.mkdir()
        self.scratch = base / "scratch space"
        self.env = {
            "PATH": str(self.root), "TMPDIR": str(self.root), "HOME": str(self.root),
            "LC_ALL": "C", "PYTHONUTF8": "1", "CROSS_CLI_AGENT_SCRATCH_DIR": str(self.scratch),
        }
        (self.root / "python3").symlink_to(sys.executable)
        for binary in TARGETS.values():
            cli = self.root / binary
            cli.write_text(FAKE_CLI)
            cli.chmod(0o700)

    def invoke(self, *args, prompt=PROMPT, **env):
        options = dict(encoding="utf-8", capture_output=True, timeout=15,
                       cwd=self.root, env={**self.env, **env})
        command = [sys.executable, str(RUNNER), *args]
        if prompt is not None:
            return subprocess.run(command, input=prompt, **options)
        # Leave the writer open. Reading stdin before returning would hang.
        reader, writer = os.pipe()
        with os.fdopen(reader, "rb") as stream, os.fdopen(writer, "wb"):
            return subprocess.run(command, stdin=stream, **{**options, "timeout": 4})

    def record(self, depth=1):
        return json.loads((self.root / f"hop-{depth}").read_text())

    def assert_no_launch(self):
        self.assertFalse(self.scratch.exists())
        self.assertEqual(list(self.root.glob("hop-*")), [])

    def rejected(self, *args, **env):
        result = self.invoke(*args, prompt=None, **env)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertIn("error:", result.stderr)
        self.assert_no_launch()
        return result.stderr

    def test_status_without_stdin(self):
        for depth, limit, expected in [
            (None, None, (0, 2, 2)), ("", "", (0, 2, 2)), ("1", "2", (1, 2, 1)),
            ("2", "2", (2, 2, 0)), ("4", "3", (4, 3, 0)), ("00", "05", (0, 5, 5)),
        ]:
            with self.subTest(depth=depth, limit=limit):
                env = {} if depth is None else dict(CROSS_CLI_AGENT_DEPTH=depth, CROSS_CLI_AGENT_MAX_DEPTH=limit)
                result = self.invoke("status", prompt=None, **env)
                self.assertEqual((result.returncode, result.stderr), (0, ""))
                self.assertEqual(json.loads(result.stdout), dict(zip(
                    ("depth", "max_depth", "remaining"), expected)))
                self.assert_no_launch()

    def test_status_rejects_agent_options(self):
        for option in ("--task", "--resume", "--model", "--effort", "--bin", "--max-depth"):
            with self.subTest(option=option):
                self.rejected("status", option, *([] if option == "--task" else ["1"]))

    def test_help_ignores_invalid_depth_environment(self):
        for command in (None, "status", *TARGETS):
            with self.subTest(command=command):
                args = (command, "--help") if command else ("--help",)
                result = self.invoke(*args, prompt=None,
                                     CROSS_CLI_AGENT_DEPTH="abc", CROSS_CLI_AGENT_MAX_DEPTH="-1")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("--help", result.stdout)
                self.assert_no_launch()

    def test_invalid_environment_even_with_root_override(self):
        for name in ("CROSS_CLI_AGENT_DEPTH", "CROSS_CLI_AGENT_MAX_DEPTH"):
            for value in INVALID:
                for args in [("status",), ("claude", "--max-depth", "3")]:
                    with self.subTest(name=name, value=value, args=args):
                        self.assertIn(name, self.rejected(*args, **{name: value}))

    def test_invalid_max_depth(self):
        for value in (*INVALID, ""):
            with self.subTest(value=value):
                self.assertIn("--max-depth", self.rejected("codex", "--max-depth", value))

    def check_success(self, result, agent, level="1/2"):
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "final answer\n")
        start, end = result.stderr.splitlines()
        log = Path(start.partition("log=")[2])
        self.assertEqual(start, f"[run_agent] agent={agent} depth={level} log={log}")
        self.assertEqual(end, f"[run_agent] depth={level} session={SESSIONS[agent]} exit=0 log={log}")
        self.assertEqual(log.name, "events.jsonl")
        self.assertRegex(log.parent.name, rf"^\d{{8}}-\d{{6}}-{agent}-.+$")
        self.assertTrue(log.is_file())
        return log

    def test_default_argv_and_raw_prompts(self):
        expected = {
            "codex": ["exec", "--json", "--skip-git-repo-check",
                      "--dangerously-bypass-approvals-and-sandbox", "-"],
            "claude": ["-p", "--permission-mode", "bypassPermissions",
                       "--output-format", "stream-json", "--verbose"],
            "antigravity": ["--dangerously-skip-permissions", "--settings",
                            '{"allowNonWorkspaceAccess": true}', "--output-format",
                            "stream-json", "--input-format", "stream-json"],
        }
        for agent, binary in TARGETS.items():
            for suffix in ("", "\n", "\r\n\n"):
                with self.subTest(agent=agent, suffix=suffix):
                    prompt = PROMPT + suffix
                    log = self.check_success(self.invoke(agent, prompt=prompt), agent)
                    self.assertEqual(log.parent.parent, self.scratch)
                    call = self.record()
                    self.assertEqual(call["binary"], binary)
                    self.assertEqual(call["args"], expected[agent])
                    self.assertEqual(call["script"], str(RUNNER))
                    if agent == "antigravity":
                        event = {"event": "user", "message": {"content": prompt}}
                        self.assertEqual(call["raw"], json.dumps(event) + "\n")
                    else:
                        self.assertEqual(call["raw"], prompt)

    def test_explicit_options_and_binary(self):
        expected = {
            "codex": ["exec", "resume", "saved", "--json", "--skip-git-repo-check",
                      "--dangerously-bypass-approvals-and-sandbox", "--model", "custom",
                      "-c", 'model_reasoning_effort="high"', "-"],
            "claude": ["-p", "--permission-mode", "bypassPermissions", "--output-format",
                       "stream-json", "--verbose", "--model", "custom", "--effort", "high",
                       "--resume", "saved"],
            "antigravity": ["--dangerously-skip-permissions", "--settings",
                            '{"allowNonWorkspaceAccess": true}', "--output-format", "stream-json",
                            "--input-format", "stream-json", "--model", "custom", "--effort",
                            "high", "--conversation", "saved"],
        }
        for agent, binary in TARGETS.items():
            with self.subTest(agent=agent):
                cli = self.root / f"custom-{binary}"
                (self.root / binary).rename(cli)
                result = self.invoke(agent, "--bin", str(cli), "--resume", "saved",
                                     "--model", "custom", "--effort", "high")
                self.check_success(result, agent)
                call = self.record()
                self.assertEqual(call["binary"], cli.name)
                self.assertEqual(call["args"], expected[agent])

    def test_non_utf8_prompt(self):
        prompt = b"hello \xff"
        for agent in TARGETS:
            with self.subTest(agent=agent):
                result = subprocess.run(
                    [sys.executable, str(RUNNER), agent], input=prompt, capture_output=True,
                    cwd=self.root, env=self.env, timeout=15,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, b"final answer\n")
                raw = self.record()["raw"]
                if agent == "antigravity":
                    self.assertEqual(json.loads(raw)["message"]["content"], "hello \ufffd")
                else:
                    self.assertEqual(raw.encode("utf-8", errors="surrogateescape"), prompt)

    def test_codex_effort_escaping(self):
        for effort in ("high", 'a "quote" and a \\backslash\n'):
            with self.subTest(effort=effort):
                self.check_success(self.invoke("codex", "--effort", effort), "codex")
                option = f"model_reasoning_effort={json.dumps(effort)}"
                self.assertEqual(self.record()["args"][-3:], ["-c", option, "-"])

    def test_codex_filters_commentary(self):
        log = self.check_success(self.invoke("codex", MODE="late"), "codex")
        self.assertIn("still working", log.read_text())
        result = self.invoke("codex", MODE="commentary")
        self.assertEqual((result.returncode, result.stdout), (1, ""))
        self.assertIn("no final answer", result.stderr)

    def test_raw_events_and_binary_diagnostics(self):
        for agent in TARGETS:
            with self.subTest(agent=agent):
                log = self.check_success(self.invoke(agent, MODE="bytes"), agent)
                data = log.read_bytes()
                self.assertIn(b"stdout \xff\n", data)
                self.assertNotIn(b"native diagnostics", data)
                self.assertNotIn(b"stderr \xfe\n", data)
                diagnostics = log.with_name("stderr.log").read_bytes()
                self.assertEqual(diagnostics, b"native diagnostics\nstderr \xfe\n")
                self.assertIn(b"non-JSON progress", data)
                events = [json.loads(line) for line in data.splitlines() if line.startswith(b"{")]
                self.assertGreaterEqual(len(events), 3)
                self.assertIn(SESSIONS[agent], json.dumps(events))
                self.assertIn(r"  final answer\n ", json.dumps(events))

    def test_default_scratch_unset_or_empty(self):
        del self.env["CROSS_CLI_AGENT_SCRATCH_DIR"]
        first = self.check_success(self.invoke("codex"), "codex")
        second = self.check_success(self.invoke("codex", CROSS_CLI_AGENT_SCRATCH_DIR=""), "codex")
        for log in (first, second):
            self.assertEqual(log.parent.parent, self.root / "cross-cli-agent")
        self.assertNotEqual(first.parent, second.parent)

    def test_scratch_error(self):
        regular_file = self.root / "file"
        regular_file.touch()
        result = self.invoke("claude", CROSS_CLI_AGENT_SCRATCH_DIR=str(regular_file))
        self.assertEqual((result.returncode, result.stdout), (1, ""))
        self.assertIn("error:", result.stderr)
        self.assertIn(str(regular_file), result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        self.assert_no_launch()

    def check_chain(self, start, limit, *options, **env):
        result = self.invoke("codex", *options, prompt="next", MODE="recurse", **env)
        self.check_success(result, "codex", f"{start}/{limit}")
        for hop in range(start, limit + 1):
            call = self.record(hop)
            self.assertEqual((call["depth"], call["max"]), (str(hop), str(limit)))
            self.assertEqual(call["script"], str(RUNNER))
            self.assertEqual(call["raw"], "next")
            status = json.loads((self.root / f"status-{hop}").read_text())
            self.assertEqual(status, {"depth": hop, "max_depth": limit, "remaining": limit - hop})
            code, out, err = json.loads((self.root / f"result-{hop}").read_text())
            if hop < limit:
                self.assertEqual((code, out), (0, "final answer\n"), err)
                self.assertIn(f"depth={hop + 1}/{limit}", err)
            else:
                self.assertEqual((code, out), (2, ""))
                self.assertEqual(err, f"error: nesting depth {hop + 1} exceeds max depth {limit}\n")
        self.assertFalse((self.root / f"hop-{limit + 1}").exists())
        self.assertEqual(len(list(self.scratch.iterdir())), limit - start + 1)

    def test_default_two_hops(self):
        self.check_chain(1, 2)

    def test_root_can_raise_ceiling(self):
        self.check_chain(1, 3, "--max-depth", "3", CROSS_CLI_AGENT_MAX_DEPTH="1")

    def test_root_can_lower_ceiling(self):
        self.check_chain(1, 1, "--max-depth", "1")

    def test_nested_cannot_raise_ceiling(self):
        err = self.rejected("codex", "--max-depth", "3",
                            CROSS_CLI_AGENT_DEPTH="1", CROSS_CLI_AGENT_MAX_DEPTH="2")
        self.assertIn("cannot increase the inherited depth limit", err)

    def test_nested_can_tighten_ceiling(self):
        self.check_chain(2, 2, "--max-depth", "2",
                         CROSS_CLI_AGENT_DEPTH="1", CROSS_CLI_AGENT_MAX_DEPTH="4")

    def test_nested_can_keep_ceiling(self):
        self.check_chain(2, 2, "--max-depth", "2",
                         CROSS_CLI_AGENT_DEPTH="1", CROSS_CLI_AGENT_MAX_DEPTH="2")

    def test_depth_guard_precedes_stdin_and_scratch(self):
        err = self.rejected("claude", "--max-depth", "1",
                            CROSS_CLI_AGENT_DEPTH="1", CROSS_CLI_AGENT_MAX_DEPTH="3")
        self.assertEqual(err, "error: nesting depth 2 exceeds max depth 1\n")
        self.rejected("codex", "--max-depth", "0")
        self.rejected("antigravity", CROSS_CLI_AGENT_DEPTH="2")

    def test_unexecutable_binary(self):
        cli = self.root / "claude"
        cli.chmod(0o600)
        result = self.invoke("claude", "--bin", str(cli))
        self.assertEqual((result.returncode, result.stdout), (127, ""))
        self.assertIn(f"error: cannot start {cli}:", result.stderr)

    def test_cli_errors(self):
        for agent in TARGETS:
            with self.subTest(agent=agent):
                failed = self.invoke(agent, "--resume", "bad", MODE="fail")
                self.assertEqual((failed.returncode, failed.stdout), (7, ""))
                self.assertIn("session=bad exit=7", failed.stderr)
                missing = self.invoke(agent, "--bin", str(self.root / "absent"))
                self.assertEqual((missing.returncode, missing.stdout), (127, ""))
                self.assertIn("cannot start", missing.stderr)
                self.assertIn("exit=127", missing.stderr)
                for mode in ("silent", "blank"):
                    silent = self.invoke(agent, MODE=mode)
                    self.assertEqual((silent.returncode, silent.stdout), (1, ""))
                    self.assertIn("no final answer", silent.stderr)
                    self.assertIn("exit=1", silent.stderr)

    def test_usage_errors(self):
        for args in [(), ("unknown",), ("codex", "question"), ("claude", "--effort"),
                     ("--he",), ("status", "--he"), ("antigravity", "--mod", "name")]:
            with self.subTest(args=args):
                self.rejected(*args)
        for agent in TARGETS:
            with self.subTest(agent=agent):
                self.assertIn("unrecognized arguments: --task", self.rejected(agent, "--task"))

    def test_empty_prompt(self):
        for prompt in ("", " \n", "\t\r\n", "\u3000"):
            result = self.invoke("claude", prompt=prompt)
            self.assertEqual((result.returncode, result.stdout), (2, ""))
            self.assertEqual(result.stderr, "error: no prompt on stdin\n")
            self.assert_no_launch()

    def check_cleanup(self, interrupt):
        mode = "block" if interrupt else "leftover"
        with subprocess.Popen(
            [sys.executable, str(RUNNER), "codex"], cwd=self.root,
            env={**self.env, "MODE": mode}, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True,
        ) as runner:
            try:
                runner.stdin.write("test")
                runner.stdin.close()
                ready = self.root / "ready"
                deadline = time.monotonic() + 5
                while not ready.exists() or not ready.stat().st_size:
                    if runner.poll() is not None or time.monotonic() > deadline:
                        self.fail("fake tool did not start")
                    time.sleep(0.02)
                parent = int((self.root / "parent").read_text())
                child = int(ready.read_text())
                self.assertEqual(os.getpgid(child), parent)
                if interrupt:
                    runner.send_signal(signal.SIGINT)
                code = runner.wait(timeout=12)
                err = runner.stderr.read()
                self.assertEqual(code, 130 if interrupt else 0, err)
                self.assertIn(f"exit={code}", err)
                for pid in (parent, child):
                    with self.assertRaises(ProcessLookupError):
                        os.kill(pid, 0)
            finally:
                if runner.poll() is None:
                    runner.kill()
                if (self.root / "parent").exists():
                    try:
                        os.killpg(int((self.root / "parent").read_text()), signal.SIGKILL)
                    except ProcessLookupError:
                        pass

    def test_sigint_stops_cli_and_tool(self):
        self.check_cleanup(interrupt=True)

    def test_normal_exit_stops_tool_holding_stdout(self):
        self.check_cleanup(interrupt=False)


if __name__ == "__main__":
    unittest.main()
