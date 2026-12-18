"""Launch a Windows CLI inside a job owned by run_agent.py."""

import ctypes as ct
import os
import shutil
import signal
import subprocess
import sys
from ctypes.wintypes import DWORD, HANDLE
from pathlib import Path

kernel = ct.WinDLL("kernel32", use_last_error=True)
kernel.CreateJobObjectW.restype = HANDLE
JobObjectExtendedLimitInformation = 9
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000


class ExtendedLimits(ct.Structure):
    """Win32 JOBOBJECT_EXTENDED_LIMIT_INFORMATION, with unused fields grouped."""

    _fields_ = [
        ("times", ct.c_longlong * 2), ("flags", DWORD),
        ("working_sets", ct.c_size_t * 2), ("process_limit", DWORD),
        ("affinity", ct.c_size_t), ("priority", DWORD), ("scheduling", DWORD),
        ("io_counters", ct.c_ulonglong * 6), ("memory_limits", ct.c_size_t * 4),
    ]


def start_group(stack, cmd, **options):
    executable = shutil.which(cmd[0])
    if not executable:
        raise FileNotFoundError(cmd[0])
    cmd[0] = executable
    job = kernel.CreateJobObjectW(None, None)
    if not job:
        raise ct.WinError(ct.get_last_error())
    stack.callback(kernel.CloseHandle, HANDLE(job))
    limits = ExtendedLimits(flags=JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE)
    if not kernel.SetInformationJobObject(HANDLE(job), JobObjectExtendedLimitInformation,
                                         ct.byref(limits), ct.sizeof(limits)):
        raise ct.WinError(ct.get_last_error())

    # The launcher joins before spawning the CLI, so even its first
    # child is covered. Only the runner retains the job handle during execution.
    os.set_handle_inheritable(job, True)
    startup = subprocess.STARTUPINFO(lpAttributeList={"handle_list": [job]})
    return subprocess.Popen(
        [sys.executable, __file__, str(job), *cmd], startupinfo=startup,
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP, **options,
    )


def wait(process):
    # Windows may defer Ctrl+C for the entire duration of an infinite wait.
    try:
        while True:
            try:
                return process.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                continue
    except KeyboardInterrupt:
        try:
            process.send_signal(signal.CTRL_BREAK_EVENT)
            process.wait(timeout=2)
        except (OSError, subprocess.TimeoutExpired):
            pass  # Closing the job below also works without a console.
        return 130


def launch(job, cmd):
    if not kernel.AssignProcessToJobObject(job, HANDLE(-1)):  # current process
        raise ct.WinError(ct.get_last_error())
    kernel.CloseHandle(job)
    streams = dict(stdin=sys.stdin, stdout=sys.stdout, stderr=sys.stderr)
    if Path(cmd[0]).suffix.lower() in (".cmd", ".bat"):
        # Batch launchers go through cmd.exe. Never interpolate prompt text.
        if any(c in arg for arg in cmd[1:] for c in "&|<>^%!\r\n"):
            raise ValueError("shell metacharacters in batch arguments require a native --bin")
        line = subprocess.list2cmdline(cmd)
        return subprocess.call(f'"{os.environ["COMSPEC"]}" /d /s /c "{line}"', **streams)
    return subprocess.call(cmd, **streams)


if __name__ == "__main__":
    sys.exit(launch(HANDLE(int(sys.argv[1])), sys.argv[2:]))
