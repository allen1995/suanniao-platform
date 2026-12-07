"""DeepSeek Harness (`dsh`) adapter over its one-shot headless run projection.

`dsh --profile headless --json` answers exactly one task per process and reports
the run as newline-delimited events on stdout: `session`, `status`, `text`,
`thinking`, `tool_call`, `tool_result`, and a terminal `final`. Text arrives
when a step's assistant message commits, not token by token, and the exit code
is the authority on the outcome: 0 means the final turn ended normally, 1 means
aborted or failed.

Headless exposes no interactive authorization channel, so this adapter never
calls `ask`. The capability boundary is the DSH permission mode derived from the
蒜鸟自媒体平台 sandbox, so extra tool permissions stay unavailable rather than silently
granted. Models and credentials remain DSH's own: a model override is rejected
with a hint to configure it in the DSH profile.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import signal

from easel.timeouts import TIMEOUT_HARNESS_CANCEL

from .base import Descriptor, HarnessError, RunRequest
from .commands import dsh_launcher
from .workspace import harness_instructions

MAX_EVENT_BYTES = 256 * 1024      # dsh caps one projected event at 32 KiB
MAX_STDERR_BYTES = 8 * 1024
MAX_DIAGNOSTIC_CHARS = 300
_SECRET = re.compile(r"(sk-[A-Za-z0-9_\-]{6,}|Bearer\s+\S+|"
                     r"(?:api[_-]?key|token|secret)\s*[=:]\s*\S+)", re.IGNORECASE)


def _clip(value, limit: int = MAX_DIAGNOSTIC_CHARS) -> str:
    text = value if isinstance(value, str) else str(value or "")
    return " ".join(text.split())[:limit]


def _diagnostic(stderr: bytes) -> str:
    """The documented `dsh:` diagnostic lines only, scrubbed and capped."""
    lines = [line.strip() for line in stderr.decode("utf-8", "replace").splitlines()
             if line.strip().startswith("dsh:")]
    message = _SECRET.sub("[已隐藏]", _clip(" ".join(lines), MAX_DIAGNOSTIC_CHARS * 4))
    return message or "DSH 执行失败，请检查 dsh 的凭据与 profile 配置"


class DshAdapter:
    descriptor = Descriptor("dsh", "DSH", "headless --json",
                            "安装 DeepSeek Harness 并让 dsh 进入 PATH，或用 EASEL_DSH_CLI 指定启动脚本")

    async def run(self, request: RunRequest, emit, ask, bind):
        if request.sandbox not in ("read-only", "workspace-write"):
            raise HarnessError("DSH 只允许只读或工作区写入权限")
        if request.model:
            raise HarnessError("DSH 的模型由 profile 配置决定；请在 DSH 中改选模型，"
                               "或清空蒜鸟自媒体平台的模型覆盖")
        if request.command:
            argv, launcher_env = list(request.command), {}
        else:
            launcher = dsh_launcher()
            argv, launcher_env = list(launcher.argv), dict(launcher.env)
        argv += ["--profile", "headless", "--json"]
        if request.native_id:
            argv += ["--session-id", request.native_id]
        # Permission mode is pinned per run from the 蒜鸟自媒体平台 sandbox; DSH's own
        # danger-full-access preset is never selectable from here.
        env = {**request.env, **launcher_env, "DSH_PERMISSION_MODE": request.sandbox}
        prompt = harness_instructions(request) + "\n\n" + request.prompt

        state = {"bound": False, "final": "", "reason": "", "error": "", "spoke": False}

        def handle(event: dict) -> None:
            kind = event.get("type")
            if kind == "session":
                identifier = event.get("sessionId")
                if not isinstance(identifier, str) or not identifier:
                    raise HarnessError("DSH 未报告会话标识")
                if request.native_id and identifier != request.native_id:
                    raise HarnessError("DSH 返回了不同的原生会话 ID，不会替换已有历史")
                if not state["bound"]:
                    state["bound"] = True
                    bind(identifier)
            elif kind == "text":
                text = event.get("text")
                if isinstance(text, str) and text:
                    state["spoke"] = True
                    emit("token", text)
            elif kind == "thinking":
                text = event.get("text")
                if isinstance(text, str) and text:
                    emit("thinking", text)
            elif kind == "tool_call":
                emit("activity", f"工具：{_clip(event.get('tool') or 'tool', 80)}")
            elif kind == "tool_result":
                if event.get("status") == "error":
                    emit("activity", "工具失败：" + _clip(event.get("result"), 120))
            elif kind == "status":
                if event.get("phase") == "turn_end":
                    # `turn/end` carries a structured reason (`{kind: ...}`),
                    # not a bare string; only `kind` is meaningful here.
                    reason = event.get("reason")
                    if isinstance(reason, dict):
                        state["reason"] = _clip(reason.get("kind"), 80)
                    else:
                        state["reason"] = _clip(reason, 80)
            elif kind == "final":
                text = event.get("text")
                state["final"] = text if isinstance(text, str) else ""
            elif kind == "error":
                state["error"] = _clip(event.get("message") or "DSH 执行失败")

        async def consume() -> None:
            assert process.stdout is not None
            while True:
                try:
                    line = await process.stdout.readline()
                except (UnicodeDecodeError, ValueError) as error:
                    # Undecodable bytes or an over-long line both surface as
                    # ValueError here; either way the stream is unusable.
                    raise HarnessError("DSH 事件流不是可解析的 UTF-8 行，已停止本次运行") from error
                if not line:
                    return
                if len(line) > MAX_EVENT_BYTES:
                    raise HarnessError("DSH 事件流过长，已停止本次运行")
                text = line.strip()
                if not text:
                    continue
                try:
                    event = json.loads(text)
                except ValueError as error:
                    raise HarnessError("DSH 事件流不是逐行 JSON，已停止本次运行") from error
                if isinstance(event, dict):
                    handle(event)

        async def drain() -> bytes:
            assert process.stderr is not None
            chunks: list[bytes] = []
            size = 0
            while chunk := await process.stderr.read(65536):
                if size < MAX_STDERR_BYTES:
                    chunks.append(chunk)
                    size += len(chunk)
            return b"".join(chunks)[:MAX_STDERR_BYTES]

        try:
            process = await asyncio.create_subprocess_exec(
                *argv, cwd=str(request.cwd), env=env,
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE, start_new_session=os.name != "nt")
        except (OSError, ValueError) as error:
            raise HarnessError(f"无法启动 dsh：{_clip(error)}") from None

        try:
            assert process.stdin is not None
            process.stdin.write(prompt.encode("utf-8"))
            await process.stdin.drain()
            process.stdin.close()
            reader = asyncio.create_task(consume())
            diagnostics = asyncio.create_task(drain())
            try:
                await reader
            except HarnessError:
                await self._terminate(process)
                await asyncio.gather(reader, diagnostics, return_exceptions=True)
                raise
            code = await process.wait()
            stderr = await diagnostics
        except asyncio.CancelledError:
            await self._terminate(process)
            raise

        if state["error"]:
            raise HarnessError(state["error"])
        # An explicit turn reason is more informative than a bare nonzero exit:
        # an in-turn failure still ends with `final` and exit 1.
        reason = state["reason"].strip().lower()
        if reason and reason not in ("completed", "end_turn", "done"):
            raise HarnessError(f"DSH 本轮未正常完成：{state['reason']}")
        if code != 0:
            raise HarnessError(_diagnostic(stderr))
        # `final` repeats the committed answer. It is the fallback when no
        # `text` event survived (stream caps), not an extra message.
        if not state["spoke"] and state["final"]:
            emit("token", state["final"])

    @staticmethod
    async def _terminate(process) -> None:
        """Stop the run; DSH is a one-shot process with no cancel channel."""
        if process.returncode is None:
            try:
                if os.name != "nt":
                    os.killpg(process.pid, signal.SIGKILL)
                else:
                    process.kill()
            except (ProcessLookupError, OSError):
                pass
        # Reap without letting the cancellation that triggered it cut the wait
        # short, or the child transport stays open for the rest of the process.
        try:
            await asyncio.shield(asyncio.wait_for(process.wait(), TIMEOUT_HARNESS_CANCEL))
        except (asyncio.CancelledError, asyncio.TimeoutError):
            pass
