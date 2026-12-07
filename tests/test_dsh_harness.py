"""DSH (DeepSeek Harness) headless adapter: event projection, session, failures."""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

import pytest

from easel.harnesses import ADAPTERS, describe, store
from easel.harnesses.base import HarnessError, RunRequest
from easel.harnesses.commands import dsh_command, dsh_launcher
from easel.harnesses.dsh import DshAdapter

FIXTURE = Path(__file__).parent / "fixtures" / "fake_dsh.py"


def request_for(tmp_path, mode="normal", native_id="", model="",
                sandbox="workspace-write"):
    env = {**os.environ, "FAKE_DSH_MODE": mode}
    return RunRequest("hello", tmp_path, env, native_id, model, sandbox, 30,
                      (sys.executable, str(FIXTURE)))


async def run_adapter(request):
    events: list[tuple[str, str]] = []
    identifiers: list[str] = []

    async def ask(questions):
        raise AssertionError("DSH headless must never request interactive approval")

    await DshAdapter().run(request, lambda kind, text: events.append((kind, text)),
                           ask, identifiers.append)
    return events, identifiers


def test_projects_json_events_and_binds_the_session(tmp_path):
    events, identifiers = asyncio.run(run_adapter(request_for(tmp_path)))
    assert identifiers == ["session-fake"]
    assert ("thinking", "先看目录") in events
    assert ("activity", "工具：shell") in events
    assert ("activity", "工具失败：permission denied") in events
    tokens = [text for kind, text in events if kind == "token"]
    assert any("含工作区说明=True" in text for text in tokens)
    # `final` repeats the committed answer; emitting it too would duplicate.
    assert "完成" not in tokens
    assert not [kind for kind, _text in events if kind not in ("token", "thinking", "activity")]


def test_resume_passes_the_native_session_and_rejects_a_different_one(tmp_path):
    events, identifiers = asyncio.run(
        run_adapter(request_for(tmp_path, native_id="session-fake")))
    assert identifiers == ["session-fake"]
    with pytest.raises(HarnessError, match="不会替换已有历史"):
        asyncio.run(run_adapter(
            request_for(tmp_path, mode="mismatch", native_id="session-fake")))


def test_unknown_native_session_fails_before_reporting_text(tmp_path):
    with pytest.raises(HarnessError, match="unknown_session"):
        asyncio.run(run_adapter(request_for(tmp_path, mode="error-event")))


def test_exit_code_failure_reports_only_scrubbed_diagnostics(tmp_path):
    with pytest.raises(HarnessError) as caught:
        asyncio.run(run_adapter(request_for(tmp_path, mode="exit1")))
    message = str(caught.value)
    assert "provider_error" in message
    assert "sk-live-abcdef123456" not in message


def test_empty_final_is_a_successful_run(tmp_path):
    events, identifiers = asyncio.run(
        run_adapter(request_for(tmp_path, mode="empty-final")))
    assert identifiers == ["session-fake"]
    assert any(kind == "token" for kind, _text in events)


def test_structured_abort_reason_fails_the_turn(tmp_path):
    with pytest.raises(HarnessError, match="未正常完成"):
        asyncio.run(run_adapter(request_for(tmp_path, mode="aborted")))


def test_final_is_the_fallback_when_no_text_event_arrives(tmp_path):
    events, identifiers = asyncio.run(
        run_adapter(request_for(tmp_path, mode="final-only")))
    assert identifiers == ["session-fake"]
    assert [text for kind, text in events if kind == "token"] == ["只在 final 里"]


def test_rejects_model_override_and_unknown_sandbox(tmp_path):
    with pytest.raises(HarnessError, match="profile"):
        asyncio.run(run_adapter(request_for(tmp_path, model="deepseek-flash")))
    with pytest.raises(HarnessError, match="只读或工作区写入"):
        asyncio.run(run_adapter(request_for(tmp_path, sandbox="danger-full-access")))


def test_windows_shim_is_rebuilt_into_its_electron_command(tmp_path, monkeypatch):
    shim = (tmp_path / "DeepSeek Harness" / "resources" / "runtime" / "cli" / "bin"
            / "dsh.cmd")
    shim.parent.mkdir(parents=True)
    shim.write_text(
        '@echo off\n'
        'set "ELECTRON_RUN_AS_NODE=1"\n'
        '"%~dp0..\\..\\..\\..\\DeepSeek Harness.exe" --expose-internals '
        '"%~dp0..\\..\\..\\app.asar\\dsh\\node_modules\\@deepseek-ai'
        '\\dsh-desktop-host\\lib\\cli.js" %*\n',
        encoding="utf-8")
    monkeypatch.setenv("EASEL_DSH_CLI", str(shim))
    monkeypatch.setattr("easel.harnesses.commands.shutil.which", lambda name: None)
    launcher = dsh_launcher()
    assert launcher.argv[0].endswith("DeepSeek Harness.exe")
    assert launcher.argv[1] == "--expose-internals"
    assert launcher.argv[2].endswith(os.path.join("lib", "cli.js"))
    assert launcher.env == {"ELECTRON_RUN_AS_NODE": "1"}


def test_missing_launcher_is_reported_not_guessed(tmp_path, monkeypatch):
    monkeypatch.setenv("EASEL_DSH_CLI", str(tmp_path / "missing.cmd"))
    monkeypatch.setattr("easel.harnesses.commands.shutil.which", lambda name: None)
    for name in ("LOCALAPPDATA", "ProgramFiles", "ProgramW6432", "ProgramFiles(x86)"):
        monkeypatch.setenv(name, str(tmp_path / "nowhere"))
    with pytest.raises(HarnessError, match="dsh"):
        dsh_command()


def test_describe_reports_install_state_without_raising(tmp_path, monkeypatch):
    monkeypatch.setattr("easel.harnesses.commands.shutil.which", lambda name: None)
    for name in ("LOCALAPPDATA", "ProgramFiles", "ProgramW6432", "ProgramFiles(x86)"):
        monkeypatch.setenv(name, str(tmp_path / "nowhere"))
    monkeypatch.setenv("EASEL_DSH_CLI", str(tmp_path / "missing.cmd"))
    assert describe("dsh")["installed"] is False
    shim = tmp_path / "dsh.cmd"
    shim.write_text('"%~dp0ds.exe" --expose-internals "%~dp0cli.js"\n', encoding="utf-8")
    monkeypatch.setenv("EASEL_DSH_CLI", str(shim))
    info = describe("dsh")
    assert info["installed"] is True
    assert info["id"] == "dsh" and info["protocol"] == "headless --json"


def test_dsh_is_a_first_class_engine_id(tmp_path):
    assert "dsh" in store.IDS
    assert ADAPTERS["dsh"].descriptor.label == "DSH"
    store.bind(tmp_path / "sessions", "conversation", "dsh", "session-1")
    assert store.binding(tmp_path / "sessions", "conversation")["runtime"] == "dsh"


def test_cancel_stops_the_one_shot_process(tmp_path):
    async def scenario():
        task = asyncio.create_task(
            run_adapter(request_for(tmp_path, mode="slow")))
        await asyncio.sleep(0.8)
        assert not task.done()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(asyncio.wait_for(scenario(), 30))
