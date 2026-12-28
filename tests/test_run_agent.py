"""Exercise the runner through its public CLI without calling any model."""

import importlib.util
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

RUNNER = Path(__file__).resolve().parents[1] / "scripts/run_agent.py"
FAKE = Path(__file__).resolve().with_name("fake_cli.py")
TARGETS = {"codex": "codex", "claude": "claude", "antigravity": "agy"}
PROMPT = '  中文 "quoted" & $(test)\r\nlast line  '

if os.name == "posix":
    spec = importlib.util.spec_from_file_location("run_agent", RUNNER)
    run_agent = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(run_agent)


@unittest.skipUnless(os.name == "posix", "POSIX process groups")
class StopGroupTests(unittest.TestCase):
    def test_probe_permission_error_before_leader_exits(self):
        process = mock.Mock(pid=123)
        process.poll.side_effect = [None, None, 0]
        with mock.patch.object(run_agent.os, "killpg",
                               side_effect=[None, PermissionError, ProcessLookupError]) as killpg, \
             mock.patch.object(run_agent.time, "sleep"):
            run_agent.stop_group(process)
        self.assertEqual(killpg.call_args_list, [
            mock.call(123, signal.SIGTERM), mock.call(123, 0), mock.call(123, 0)])
        process.wait.assert_called_once_with()

    def test_probe_permission_error_after_leader_exits(self):
        process = mock.Mock(pid=123)
        process.poll.side_effect = [None, 0]
        with mock.patch.object(run_agent.os, "killpg",
                               side_effect=[None, PermissionError]) as killpg:
            run_agent.stop_group(process)
        self.assertEqual(killpg.call_args_list, [
            mock.call(123, signal.SIGTERM), mock.call(123, 0)])
        process.wait.assert_called_once_with()

    def test_probe_permission_error_escalates_if_leader_remains(self):
        process = mock.Mock(pid=123)
        process.poll.return_value = None
        with mock.patch.object(run_agent.os, "killpg",
                               side_effect=[None, PermissionError, None, ProcessLookupError]) as killpg, \
             mock.patch.object(run_agent.time, "monotonic", side_effect=[0, 0, 3, 3, 3]), \
             mock.patch.object(run_agent.time, "sleep"):
            run_agent.stop_group(process)
        self.assertEqual(killpg.call_args_list, [
            mock.call(123, signal.SIGTERM), mock.call(123, 0),
            mock.call(123, signal.SIGKILL), mock.call(123, 0)])
        process.wait.assert_called_once_with()

    def test_signal_permission_error_with_live_leader_is_raised(self):
        process = mock.Mock(pid=123)
        process.poll.return_value = None
        with mock.patch.object(run_agent.os, "killpg", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                run_agent.stop_group(process)


class RunnerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.scratch = self.root / "日志 space"
        self.env = dict(PATH=str(self.root), HOME=str(self.root), TMPDIR=str(self.root),
                        PYTHONUTF8="1", CROSS_CLI_AGENT_SCRATCH_DIR=str(self.scratch))
        if os.name == "nt":
            for key in ("SYSTEMROOT", "COMSPEC", "PATHEXT"):
                self.env[key] = os.environ[key]
        for binary in TARGETS.values():
            self.make_cli(binary, binary)

    def make_cli(self, name, binary):
        path = self.root / name
        if os.name == "nt":
            path = path.with_suffix(".cmd")
            path.write_text(f'@"{sys.executable}" "{FAKE}" {binary} %*\n', encoding="utf-8")
            return path
        path.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{FAKE}" {binary} "$@"\n')
        path.chmod(0o700)
        return path

    def invoke(self, *args, prompt=PROMPT, code=0):
        command = [sys.executable, str(RUNNER), *args]
        options = dict(capture_output=True, env=self.env, cwd=self.root, timeout=15)
        if prompt is None:
            # An open pipe checks that status and depth errors never wait for input.
            reader, writer = os.pipe()
            with os.fdopen(reader, "rb") as stream, os.fdopen(writer, "wb"):
                result = subprocess.run(command, stdin=stream, **options)
        else:
            result = subprocess.run(command, input=prompt.encode(), **options)
        result.stdout = result.stdout.decode()
        result.stderr = result.stderr.decode()
        if result.returncode != code:
            logs = [p.read_text(encoding="utf-8", errors="replace")[-1200:]
                    for p in self.scratch.glob("*/stderr.log")]
            self.fail(f"Expected exit {code}, got {result.returncode}\n" + result.stderr + "\n".join(logs))
        return result

    def test_status(self):
        for depth, limit in [(0, 2), (1, 3), (2, 2)]:
            if depth:
                self.env.update(CROSS_CLI_AGENT_DEPTH=str(depth), CROSS_CLI_AGENT_MAX_DEPTH=str(limit))
            result = self.invoke("status", prompt=None)
            self.assertEqual(json.loads(result.stdout),
                             dict(depth=depth, max_depth=limit, remaining=limit - depth))
        self.assertFalse(self.scratch.exists())

    def test_prompt_defaults_and_access(self):
        for target, binary in TARGETS.items():
            with self.subTest(target=target):
                result = self.invoke(target)
                self.assertEqual(json.loads(result.stdout),
                                 dict(prompt=PROMPT, model=None, effort=None, session=None, access=True))
                self.assertIn("session=" + binary + "-id", result.stderr)

    def test_resume_and_overrides(self):
        for target, binary in TARGETS.items():
            with self.subTest(target=target):
                path = self.make_cli("custom " + binary, binary)
                result = self.invoke(target, "--bin", str(path), "--resume", "saved",
                                     "--model", "custom", "--effort", "high", prompt=PROMPT + "\n")
                self.assertEqual(json.loads(result.stdout),
                                 dict(prompt=PROMPT + "\n", model="custom", effort="high",
                                      session="saved", access=True))
                self.assertIn("session=saved", result.stderr)

    def test_separate_logs(self):
        result = self.invoke("codex", prompt="bytes")
        log = Path(result.stderr.strip().rsplit("log=", 1)[1])
        self.assertEqual(log.parent.parent, self.scratch)
        self.assertIn(b"stdout \xff", log.read_bytes())
        self.assertNotIn(b"native diagnostics", log.read_bytes())
        self.assertIn(b"stderr \xfe", log.with_name("stderr.log").read_bytes())

    def test_default_log_location(self):
        del self.env["CROSS_CLI_AGENT_SCRATCH_DIR"]
        self.invoke("claude")
        self.invoke("claude")
        self.assertEqual(len(list((self.root / "cross-cli-agent").glob("*/events.jsonl"))), 2)

    def test_cross_cli_chain(self):
        result = self.invoke("codex", "--max-depth", "3",
                             prompt='chain [["claude"], ["antigravity"]]')
        self.assertEqual(json.loads(result.stdout), [
            dict(depth=1, max_depth=3, remaining=2),
            dict(depth=2, max_depth=3, remaining=1),
            dict(depth=3, max_depth=3, remaining=0),
        ])
        self.assertEqual((self.root / "started").read_text().splitlines(), ["codex", "claude", "agy"])

    def test_limit_stops_before_launch(self):
        self.invoke("codex", prompt='chain [["claude"], ["antigravity"]]', code=2)
        self.assertEqual((self.root / "started").read_text().splitlines(), ["codex", "claude"])

    def test_nested_limit_can_only_decrease(self):
        result = self.invoke("antigravity", "--max-depth", "4",
                             prompt='chain [["codex", "--max-depth", "2"]]')
        self.assertEqual(json.loads(result.stdout)[-1], dict(depth=2, max_depth=2, remaining=0))
        self.invoke("claude", prompt='chain [["codex", "--max-depth", "3"]]', code=2)

    def test_invalid_input_does_not_launch(self):
        for args in [(), ("unknown",), ("status", "--model", "m"), ("codex", "--task"),
                     ("claude", "--max-depth", "-1"), ("codex", "--max-depth", "0"),
                     ("codex", "--max-depth", "abc")]:
            with self.subTest(args=args):
                self.invoke(*args, prompt=None, code=2)
        self.invoke("claude", prompt=" \n", code=2)
        self.env["CROSS_CLI_AGENT_DEPTH"] = "bad"
        self.invoke("codex", prompt=None, code=2)
        self.assertFalse(self.scratch.exists())
        self.assertFalse((self.root / "started").exists())

    def test_errors(self):
        for target in TARGETS:
            with self.subTest(target=target):
                self.assertFalse(self.invoke(target, prompt="silent", code=1).stdout)
                self.assertFalse(self.invoke(target, "--resume", "bad", code=7).stdout)
        self.invoke("codex", "--bin", str(self.root / "missing"), code=127)
        self.env["CROSS_CLI_AGENT_SCRATCH_DIR"] = str(self.root / "started")
        self.invoke("claude", code=1)

    def check_cleanup(self, sig=None, prompt="block"):
        with subprocess.Popen([sys.executable, str(RUNNER), "codex"], cwd=self.root,
                              env=self.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE) as runner:
            try:
                runner.stdin.write(prompt.encode())
                runner.stdin.close()
                deadline = time.monotonic() + 8
                while not (self.root / "ready").exists():
                    if runner.poll() is not None or time.monotonic() > deadline:
                        self.fail("fake tool did not start")
                    time.sleep(0.02)
                if sig:
                    runner.send_signal(sig)
                code = runner.wait(timeout=10)
                if sig and os.name == "nt":
                    self.assertNotEqual(code, 0)
                else:
                    self.assertEqual(code, 128 + sig if sig else 0, runner.stderr.read())
                (self.root / "release").touch()
                time.sleep(0.25)
                self.assertFalse((self.root / "late").exists())
            finally:
                if runner.poll() is None:
                    runner.kill()

    @unittest.skipIf(os.name == "nt", "POSIX signal")
    def test_interrupt(self):
        self.check_cleanup(signal.SIGINT)

    def test_terminate_nested_cli(self):
        self.check_cleanup(signal.SIGTERM, prompt="nested-block")

    def test_normal_exit_stops_tool_holding_stdout(self):
        self.check_cleanup(prompt="leftover")


if __name__ == "__main__":
    unittest.main()
