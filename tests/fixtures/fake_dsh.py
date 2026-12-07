"""Fake `dsh --profile headless --json` that mimics the documented event stream."""
from __future__ import annotations

import json
import os
import sys
import time

MODE = os.environ.get("FAKE_DSH_MODE", "normal")
ARGS = sys.argv[1:]

# The real `dsh` is a Node/Electron process: its event stream and its task pipe
# are always UTF-8, while a Python child on Windows defaults to the ANSI code
# page on both.
sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")
sys.stdin.reconfigure(encoding="utf-8")

TASK = sys.stdin.read()


def emit(**event) -> None:
    sys.stdout.write(json.dumps(event, ensure_ascii=False) + "\n")
    sys.stdout.flush()


session_id = "session-fake"
if "--session-id" in ARGS:
    session_id = ARGS[ARGS.index("--session-id") + 1]
if MODE == "mismatch":
    session_id = "session-other"

emit(type="session", sessionId=session_id, cwd=os.getcwd())

if MODE == "error-event":
    emit(type="error", message="dsh: unknown_session: 该会话不存在")
    raise SystemExit(1)

if MODE == "slow":
    time.sleep(120)

emit(type="status", phase="turn_start", turn=1, step=1)
emit(type="thinking", text="先看目录")
emit(type="tool_call", callId="c1", tool="shell", input={"command": "ls"})
emit(type="tool_result", callId="c1", status="completed", result="a.txt")
emit(type="tool_call", callId="c2", tool="shell", input={"command": "rm -rf /"})
emit(type="tool_result", callId="c2", status="error", result="permission denied")
if MODE != "final-only":
    emit(type="text", text=f"任务长度={len(TASK)}；含工作区说明={'共享工作区' in TASK}")
# Real `dsh` reports a structured reason: {"kind": "completed"}.
emit(type="status", phase="turn_end", turn=1,
     reason={"kind": "aborted" if MODE == "aborted" else "completed"})

if MODE == "aborted":
    emit(type="final", text="")
    raise SystemExit(1)

if MODE == "exit1":
    sys.stderr.write("thinking about secret sk-live-abcdef123456\n")
    sys.stderr.write("dsh: provider_error: 认证失败 sk-live-abcdef123456\n")
    raise SystemExit(1)

if MODE == "final-only":
    emit(type="final", text="只在 final 里")
    raise SystemExit(0)

if MODE == "empty-final":
    emit(type="final", text="")
    raise SystemExit(0)

emit(type="final", text="完成")
raise SystemExit(0)
