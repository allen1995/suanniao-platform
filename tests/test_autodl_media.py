"""AutoDL 出图网关 + 云端 ComfyUI（ZEALMAN-H3）接入：路径、鉴权、生命周期。"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pytest

SHARED = Path(__file__).resolve().parents[1] / "skills" / "shared" / "scripts"
if str(SHARED) not in sys.path:
    sys.path.insert(0, str(SHARED))

import ai_image  # noqa: E402
import autodl_art  # noqa: E402
import model_registry  # noqa: E402
import zealman_h3  # noqa: E402


class _Response:
    def __init__(self, payload: bytes):
        self._payload = payload

    def read(self) -> bytes:
        return self._payload

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False


# ── AutoDL 出图网关 ────────────────────────────────────────


def test_autodl_image_uses_its_own_path_and_raw_token(monkeypatch):
    captured = {}

    def fake_open(req, timeout):
        captured["url"] = req.full_url
        captured["headers"] = dict(req.header_items())
        captured["body"] = json.loads(req.data.decode("utf-8"))
        return _Response(json.dumps({"data": [{"b64_json": "QUJD"}],
                                     "usage": {"total_tokens": 12}}).encode())

    monkeypatch.setattr(ai_image, "_open", fake_open)
    result = ai_image._autodl_generate("https://www.autodl.art", "tok-123",
                                       "gpt-image-2.5-flare", "a glowing card on dark background",
                                       "9:16")
    assert captured["url"] == "https://www.autodl.art/api/v1/images/generations"
    assert captured["headers"].get("Authorization") == "tok-123", "AutoDL 鉴权头不带 Bearer"
    assert captured["body"]["response_format"] == "b64_json"
    assert captured["body"]["size"] == "1024x1536", "9:16 应转成竖版像素"
    assert captured["body"]["model"] == "gpt-image-2.5-flare"
    assert result["data"][0]["b64_json"] == "QUJD"


def test_autodl_image_rejects_chinese_prompt(monkeypatch):
    with pytest.raises(SystemExit):
        ai_image._autodl_generate("https://www.autodl.art", "t", "m", "深色背景上的发光卡片", "1:1")


def test_autodl_size_translates_ratios_and_keeps_pixels(monkeypatch):
    monkeypatch.delenv("AUTODL_IMAGE_SIZE", raising=False)
    assert ai_image.autodl_size("16:9") == "1536x1024"
    assert ai_image.autodl_size("1:1") == "1024x1024"
    assert ai_image.autodl_size("768x1344") == "768x1344"
    assert ai_image.autodl_size(None) == "1024x1536", "空值取默认竖版"
    monkeypatch.setenv("AUTODL_IMAGE_SIZE", "1536x1024")
    assert ai_image.autodl_size(None) == "1536x1024"


def test_detect_provider_recognises_autodl(monkeypatch):
    monkeypatch.delenv("IMG_PROVIDER", raising=False)
    assert ai_image.detect_provider("https://www.autodl.art") == "autodl"
    assert ai_image.detect_provider("https://autodl.art") == "autodl"
    assert ai_image.detect_provider("https://api.openai.com/v1") == "openai"
    monkeypatch.setenv("IMG_PROVIDER", "autodl")
    assert ai_image.detect_provider("https://anything.example") == "autodl"


# ── 实例生命周期 ───────────────────────────────────────────


def test_ensure_running_boots_once_and_reuses_running_instance(monkeypatch):
    monkeypatch.setenv("AUTODL_ART_TOKEN", "tok")
    state = {"status": "shutdown", "power_on": 0}

    def transport(url, headers, body):
        path = url.split("?")[0]
        if path.endswith("/status"):
            return {"code": "Success", "data": state["status"]}
        if path.endswith("/power_on"):
            state["power_on"] += 1
            state["status"] = "running"
            return {"code": "Success", "data": None}
        raise AssertionError(url)

    client = autodl_art.AutoDLClient(transport, base="https://fake")
    assert autodl_art.ensure_running("pro-x", client=client, poll_s=0.01) == "running"
    assert state["power_on"] == 1
    # 已经 running 时不该再发开机请求
    assert autodl_art.ensure_running("pro-x", client=client, poll_s=0.01) == "running"
    assert state["power_on"] == 1


def test_gpu_shortage_surfaces_actionable_timeout(monkeypatch):
    monkeypatch.setenv("AUTODL_ART_TOKEN", "tok")

    def transport(url, headers, body):
        path = url.split("?")[0]
        if path.endswith("/status"):
            return {"code": "Success", "data": "starting"}   # 一直排队 = 没有空闲 GPU
        if path.endswith("/power_on"):
            return {"code": "Success", "data": None}
        raise AssertionError(url)

    client = autodl_art.AutoDLClient(transport, base="https://fake")
    with pytest.raises(autodl_art.AutoDLError, match="没有空闲 GPU"):
        autodl_art.ensure_running("pro-x", client=client, timeout_s=0.05, poll_s=0.01)


def test_idle_shutdown_arms_and_cancels(monkeypatch):
    monkeypatch.setenv("AUTODL_ART_TOKEN", "tok")

    def transport(url, headers, body):
        return {"code": "Success", "data": None}

    client = autodl_art.AutoDLClient(transport, base="https://fake")
    record = autodl_art.set_auto_shutdown("pro-idle", 30, client=client)
    assert record["minutes"] == 30
    assert "pro-idle" in autodl_art.auto_shutdown_status()
    assert autodl_art.cancel_auto_shutdown("pro-idle")
    assert "pro-idle" not in autodl_art.auto_shutdown_status()


def test_endpoint_write_back_is_idempotent(tmp_path):
    detail = autodl_art._detail({"status": "running",
                                 "service_6008_domain": "https://new:8443/",
                                 "payg_price": 1680}, uuid="pro-x")
    env = tmp_path / ".env"
    env.write_text("ZEALMAN_H3_BASE=https://old\nOTHER=1\n", encoding="utf-8")
    first = autodl_art.apply_endpoints(detail, env_path=env, mapping={"6008": "ZEALMAN_H3_BASE"})
    text = env.read_text(encoding="utf-8")
    assert first["changed"] and "https://new:8443" in text and "OTHER=1" in text
    second = autodl_art.apply_endpoints(detail, env_path=env, mapping={"6008": "ZEALMAN_H3_BASE"})
    assert not second["changed"], "值没变不该重写文件"


# ── 云端 ComfyUI ──────────────────────────────────────────


def test_h3_normalizes_endpoint_and_rejects_bad_input():
    assert zealman_h3.normalize_base("https://a.b:8443/api/x?y=1") == "https://a.b:8443"
    assert zealman_h3.normalize_base("a.b:8443") == "https://a.b:8443"
    assert zealman_h3.check_input_values({"prompt": "hello"}) == []
    assert zealman_h3.check_input_values({"prompt": "x", "ref_image_1": "a.png"})
    assert zealman_h3.check_input_values({"prompt": "x", "ref_image_0": "http://127.0.0.1/a.png"})
    assert zealman_h3.check_input_values({"prompt": "x <Picture 2>", "ref_image_0": "a.png"})
    assert zealman_h3.check_input_values({"prompt": "x", "ref_audio_0": "a.mp3"},
                                         workflow_id="API-U32")


def test_h3_generate_keeps_only_three_fields_and_saves_results(tmp_path):
    def transport(url, headers, body, method, timeout):
        path = url.split("?")[0]
        if path.endswith("/api/workflow/generate"):
            return 200, json.dumps({"success": True, "prompt_id": "p1",
                                    "resolved_inputs": {"ref_image_0": "a.png"},
                                    "nodes": {"huge": "graph"}}).encode()
        if path.endswith("/api/workflow/result"):
            return 200, b'{"pending": false, "results": [{"url": "/output/v.mp4"}]}'
        if path.endswith("/output/v.mp4"):
            return 200, b"VIDEO"
        raise AssertionError(url)

    client = zealman_h3.H3Client("https://x:8443", transport)
    job = client.generate("API-U08", {"prompt": "p", "ref_image_0": "a.png"})
    assert set(job) == {"success", "prompt_id", "resolved_inputs"}, "节点图不该带出来"
    payload = client.wait("p1", timeout=5, interval=0.01)
    saved = client.download(payload["results"], tmp_path)
    assert saved[0].read_bytes() == b"VIDEO"


def test_registry_exposes_both_new_channels():
    assert "autodl" in model_registry.provider_ids("image")
    assert "zealman-h3" in model_registry.provider_ids("video")
    image_required = dict(model_registry.provider_required_env("image")["autodl"])
    assert image_required["AUTODL_IMAGE_TOKEN"] is True, "出图必须 token"
    video_required = model_registry.provider_required_env("video")["zealman-h3"]
    assert all(not flag for _name, flag in video_required), "端点可由实例自动解析，不强制填"
    choices = next(item["choices"] for item in model_registry.model_group("video")["settings"]
                   if item["env"] == "VIDEO_PROVIDER")
    assert "zealman-h3" in choices


def test_zealman_needs_an_endpoint_or_an_instance_before_being_advertised():
    """端点/实例都没配时不能算「可用」，否则 Agent 会选到一个跑不起来的渠道。"""
    empty = model_registry.configured_providers("video", {})
    assert "zealman-h3" not in [row["id"] for row in empty]
    with_base = model_registry.configured_providers(
        "video", {"ZEALMAN_H3_BASE": "https://x:8443"})
    assert "zealman-h3" in [row["id"] for row in with_base]
    with_instance = model_registry.configured_providers(
        "video", {"AUTODL_INSTANCE_UUID": "pro-x"})
    assert "zealman-h3" in [row["id"] for row in with_instance]
    # 自建 Gradio 有公网默认端点，没配任何 env 也应算可用（与上面形成对照）
    assert "voxcpm" in [row["id"] for row in model_registry.configured_providers("voice", {})]


# ── 看门狗：脱离进程也要能关机 ─────────────────────────────


def test_watchdog_powers_off_a_past_deadline_and_clears_the_record(tmp_path, monkeypatch):
    monkeypatch.setattr(autodl_art, "_state_file", lambda: tmp_path / "timers.json")
    autodl_art._write_state_record("pro-w", time_past(), 0.01)
    calls: list[str] = []

    def transport(url, headers, body):
        if url.split("?")[0].endswith("/power_off"):
            calls.append("power_off")
            return {"code": "Success", "data": None}
        raise AssertionError(url)

    monkeypatch.setenv("AUTODL_ART_TOKEN", "tok")
    outcome = autodl_art.watch("pro-w", step_s=0.01,
                               client=autodl_art.AutoDLClient(transport, base="https://fake"))
    assert outcome == "fired" and calls == ["power_off"]
    assert autodl_art._read_state() == {}, "关机后要清掉记录，别重启又关一次"


def test_watchdog_exits_without_power_off_when_record_is_cleared(tmp_path, monkeypatch):
    monkeypatch.setattr(autodl_art, "_state_file", lambda: tmp_path / "timers.json")
    calls: list[str] = []

    def transport(url, headers, body):
        calls.append(url)
        return {"code": "Success", "data": None}

    monkeypatch.setenv("AUTODL_ART_TOKEN", "tok")
    assert autodl_art.watch("pro-none", step_s=0.01,
                            client=autodl_art.AutoDLClient(transport, base="https://fake")) == "cancelled"
    assert calls == [], "没有记录就不该发任何请求"


def test_touch_extends_the_persisted_deadline_for_other_processes(tmp_path, monkeypatch):
    monkeypatch.setattr(autodl_art, "_state_file", lambda: tmp_path / "timers.json")
    autodl_art._write_state_record("pro-t", time.time() + 60, 1.0)
    monkeypatch.setenv("AUTODL_ART_TOKEN", "tok")
    monkeypatch.setattr(autodl_art, "_AUTO", {})
    record = autodl_art.touch_auto_shutdown("pro-t", extend_minutes=5)
    assert record["minutes"] >= 5
    assert autodl_art._read_state()["pro-t"]["deadline"] == record["deadline"]


def test_idle_spawns_a_detached_watchdog_process(tmp_path, monkeypatch):
    monkeypatch.setattr(autodl_art, "_state_file", lambda: tmp_path / "timers.json")
    captured = {}

    class FakeProc:
        pid = 4242

    def fake_popen(cmd, **kwargs):
        captured["cmd"] = cmd
        captured["kwargs"] = kwargs
        return FakeProc()

    import subprocess

    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    record = autodl_art.spawn_watchdog("pro-spawn", 1.0)
    assert record["pid"] == 4242
    assert "watch" in captured["cmd"] and "pro-spawn" in captured["cmd"]
    assert captured["kwargs"].get("start_new_session") is True, "必须脱离父进程会话"
    assert autodl_art._read_state()["pro-spawn"]["minutes"] == 1.0


def time_past() -> float:
    return time.time() - 5
