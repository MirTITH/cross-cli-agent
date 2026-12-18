"""Offline stand-in for the three CLI protocols. Used only by test_run_agent.py."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

binary, *args = sys.argv[1:]
script = os.environ["CROSS_CLI_AGENT_SCRIPT"]
raw = sys.stdin.buffer.read()
prompt = raw.decode("utf-8", errors="surrogateescape")
with Path("started").open("a") as started:
    print(binary, file=started)


def option(name):
    return args[args.index(name) + 1] if name in args else None


def emit(**event):
    print(json.dumps(event), flush=True)


if binary == "codex":
    assert args[0] == "exec" and "--json" in args and args[-1] == "-"
    access = "--dangerously-bypass-approvals-and-sandbox" in args
    resume = option("resume")
    effort = option("-c")
    if effort:
        key, effort = effort.split("=", 1)
        assert key == "model_reasoning_effort"
        effort = effort.strip('"')
elif binary == "claude":
    assert "-p" in args and option("--output-format") == "stream-json"
    access = option("--permission-mode") == "bypassPermissions"
    resume, effort = option("--resume"), option("--effort")
else:
    assert option("--input-format") == option("--output-format") == "stream-json"
    access = "--dangerously-skip-permissions" in args and json.loads(
        option("--settings"))["allowNonWorkspaceAccess"]
    resume, effort = option("--conversation"), option("--effort")
    prompt = json.loads(prompt)["message"]["content"]

print("native diagnostics", file=sys.stderr)
if resume == "bad":
    sys.exit(7)
if prompt == "bytes":
    os.write(1, b"stdout \xff\n")
    os.write(2, b"stderr \xfe\n")

if prompt == "nested-block":
    subprocess.run([sys.executable, script, "claude"], input=b"block", check=True)

if prompt in ("block", "leftover"):
    # This tool inherits stdout. Its late side effect must never happen.
    tool = """import time
from pathlib import Path
Path('ready').touch()
for _ in range(300):
    if Path('release').exists():
        Path('late').touch()
        break
    time.sleep(0.05)
"""
    subprocess.Popen([sys.executable, "-c", tool])
    while not Path("ready").exists():
        time.sleep(0.01)
    if prompt == "block":
        time.sleep(30)

if prompt.startswith("chain "):
    hops = json.loads(prompt[6:])
    runner = [sys.executable, script]
    states = [json.loads(subprocess.check_output(runner + ["status"]))]
    if hops:
        child = subprocess.run(runner + hops[0], input="chain " + json.dumps(hops[1:]),
                               text=True, stdout=subprocess.PIPE)
        if child.returncode:
            sys.exit(child.returncode)
        states.extend(json.loads(child.stdout))
    answer = json.dumps(states)
else:
    answer = json.dumps(dict(prompt=prompt, model=option("--model"), effort=effort,
                             session=resume, access=access), ensure_ascii=False)

session = resume or binary + "-id"
if binary == "codex":
    emit(type="thread.started", thread_id=session)
    emit(type="item.completed", item=dict(type="agent_message", phase="commentary", text="working"))
    if prompt != "silent":
        emit(type="item.completed", item=dict(type="agent_message", text=answer))
    emit(type="turn.completed")
elif binary == "claude":
    emit(type="system", session_id=session)
    if prompt != "silent":
        emit(type="result", result=answer)
else:
    emit(event="init", conversation_id=session)
    if prompt != "silent":
        emit(event="result", result=dict(conversation_id=session, response=answer))
