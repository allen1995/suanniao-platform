"""VoxCPM voice provider: Gradio two-step contract, cloning switch, registry wiring."""

from __future__ import annotations

import json
import sys
from argparse import Namespace
from pathlib import Path

import pytest

SHARED = Path(__file__).resolve().parents[1] / "skills" / "shared" / "scripts"
if str(SHARED) not in sys.path:
    sys.path.insert(0, str(SHARED))

import model_registry  # noqa: E402
import multivoice  # noqa: E402
import voice_clone  # noqa: E402
import voice_library  # noqa: E402


def args(**overrides) -> Namespace:
    base = {
        "provider": "voxcpm",
        "text": "你好，这是一句测试。",
        "voice_id": None,
        "emotion": None,
        "sample": None,
        "sample_text": None,
        "instruction": None,
        "speed": 1.0,
        "output": "out.wav",
        "model": None,
    }
    base.update(overrides)
    return Namespace(**base)


def test_payload_follows_the_ten_tuple_contract(monkeypatch):
    monkeypatch.setenv("VOXCPM_CFG", "2.5")
    monkeypatch.setenv("VOXCPM_DIT_STEPS", "12")
    monkeypatch.delenv("VOXCPM_NORMALIZE", raising=False)
    monkeypatch.delenv("VOXCPM_DENOISE", raising=False)
    payload = voice_clone.voxcpm_payload("你好", "轻声读", None, None)
    assert len(payload) == 10
    assert payload[0] == "你好" and payload[1] == "轻声读"
    assert payload[2] is None and payload[3] is False and payload[4] == ""
    assert payload[5] == 2.5 and payload[6] is False and payload[7] is False
    assert payload[8] == 12 and isinstance(payload[9], str) and payload[9]


def test_ultimate_cloning_switches_on_only_with_reference_text():
    file_data = {"path": "/tmp/gradio/ref.wav", "meta": {"_type": "gradio.FileData"}}
    off = voice_clone.voxcpm_payload("你好", "", file_data, None)
    assert off[2] is file_data and off[3] is False
    on = voice_clone.voxcpm_payload("你好", "", file_data, "参考音频的转写")
    assert on[3] is True and on[4] == "参考音频的转写"


def test_sse_parsing_takes_the_last_data_line():
    sse = 'event: generating\ndata: {"progress": 0.4}\nevent: complete\ndata: [{"url": "x.wav"}]\n'
    assert voice_clone._sse_payload(sse) == [{"url": "x.wav"}]
    with pytest.raises(SystemExit):
        voice_clone._sse_payload("event: complete\n")
    with pytest.raises(SystemExit):
        voice_clone._sse_payload("data: null\n")
    with pytest.raises(SystemExit):
        voice_clone._sse_payload('data: {"error": "boom"}\n')


def test_audio_url_discovery_handles_filedata_and_bare_paths():
    base = "https://voxcpm.example"
    assert voice_clone._find_audio_url(
        {"data": [{"url": "https://cdn/x.wav"}]}, base) == "https://cdn/x.wav"
    assert voice_clone._find_audio_url(
        [{"path": "/tmp/gradio/y.wav"}], base) == base + "/tmp/gradio/y.wav"
    assert voice_clone._find_audio_url({"data": ["/tmp/gradio/z.mp3"]}, base).endswith("z.mp3")
    assert voice_clone._find_audio_url({"data": ["not-audio"]}, base) is None


def test_registry_exposes_voxcpm_as_a_keyless_provider():
    assert "voxcpm" in model_registry.provider_ids("voice")
    assert "voxcpm" in voice_clone.PROVIDERS
    required = model_registry.provider_required_env("voice")["voxcpm"]
    assert all(not flag for _name, flag in required), "自建 Gradio 不该强制要求任何凭证"
    settings = model_registry.model_group("voice")["settings"]
    choices = next(item["choices"] for item in settings if item["env"] == "VOICE_PROVIDER")
    assert "voxcpm" in choices


def test_check_passes_without_any_credentials():
    assert voice_clone.cmd_check(Namespace(provider="voxcpm")) == 0


def test_reference_text_priority(tmp_path, monkeypatch):
    sample = tmp_path / "ref.wav"
    sample.write_bytes(b"RIFF")
    assert voice_clone.ref_text_for("显式文本", str(sample)) == "显式文本"
    sample.with_suffix(".asr.json").write_text(json.dumps({"text": "旁车转写"}), encoding="utf-8")
    assert voice_clone.ref_text_for(None, str(sample)) == "旁车转写"
    monkeypatch.setenv("VOXCPM_REF_TEXT", "环境变量转写")
    other = tmp_path / "other.wav"
    other.write_bytes(b"RIFF")
    assert voice_clone.ref_text_for(None, str(other)) == "环境变量转写"
    assert voice_clone.ref_text_for(None, None) is None


def test_clone_runs_the_two_step_call_and_writes_audio(tmp_path, monkeypatch):
    captured = {}

    def fake_post(url, payload, timeout=120):
        captured["url"] = url
        captured["payload"] = payload
        return {"event_id": "ev-1"}

    def fake_request(url, *, data=None, headers=None, method="GET", timeout=120):
        if url.endswith("/gradio_api/call/generate/ev-1"):
            return b'event: complete\ndata: [{"url": "https://fake/out.wav"}]\n'
        if url == "https://fake/out.wav":
            return b"RIFFfake-audio"
        raise AssertionError(f"unexpected request {url}")

    monkeypatch.setattr(voice_clone, "_vox_post_json", fake_post)
    monkeypatch.setattr(voice_clone, "_vox_request", fake_request)
    monkeypatch.setenv("VOXCPM_BASE", "https://fake")

    out = tmp_path / "vo.wav"
    voice_clone.clone_voxcpm(
        args(output=str(out), instruction="平静地讲述", emotion="愤怒"), out)

    assert captured["url"] == "https://fake/gradio_api/call/generate"
    sent = captured["payload"]["data"]
    assert len(sent) == 10
    assert sent[0] == "你好，这是一句测试。"
    assert sent[1] == "平静地讲述", "--instruction 优先于情绪词"
    assert sent[2] is None and sent[3] is False
    assert out.read_bytes() == b"RIFFfake-audio"


def test_clone_uploads_reference_audio_and_enables_ultimate_cloning(tmp_path, monkeypatch):
    sample = tmp_path / "me.wav"
    sample.write_bytes(b"RIFF-ref")
    captured = {}
    file_data = {"path": "/tmp/gradio/ref.wav", "meta": {"_type": "gradio.FileData"}}

    monkeypatch.setattr(voice_clone, "_as_wav_24k", lambda src, dst: src)
    monkeypatch.setattr(voice_clone, "_vox_upload",
                        lambda base, wav, timeout: file_data)

    def fake_post(url, payload, timeout=120):
        captured["payload"] = payload
        return {"event_id": "ev-2"}

    def fake_request(url, *, data=None, headers=None, method="GET", timeout=120):
        if url.endswith("/ev-2"):
            return b'data: [{"url": "https://fake/out.wav"}]\n'
        if url == "https://fake/out.wav":
            return b"RIFFcloned"
        raise AssertionError(url)

    monkeypatch.setattr(voice_clone, "_vox_post_json", fake_post)
    monkeypatch.setattr(voice_clone, "_vox_request", fake_request)
    monkeypatch.setenv("VOXCPM_BASE", "https://fake")

    out = tmp_path / "clone.wav"
    voice_clone.clone_voxcpm(
        args(output=str(out), sample=str(sample), sample_text="我的参考文本"), out)

    sent = captured["payload"]["data"]
    assert sent[2] is file_data
    assert sent[3] is True and sent[4] == "我的参考文本"
    assert out.read_bytes() == b"RIFFcloned"


# ── 音色库 + 多角色接线（voxcpm 用参考音频，不吃 voice_id）────────────────


def _library(tmp_path) -> Path:
    library = tmp_path / "voices"
    library.mkdir()
    for name, text in (("voice-aaa", "第一段参考"), ("voice-bbb", "第二段参考")):
        (library / f"{name}.mp3").write_bytes(b"ID3")
        voice_library.transcript_path(library / f"{name}.mp3").write_text(
            json.dumps({"text": text}), encoding="utf-8")
    return library


def test_voice_library_resolve_returns_audio_and_transcript(tmp_path):
    library = _library(tmp_path)
    found = voice_library.resolve_voice(library, "voice-aaa")
    assert found and found["text"] == "第一段参考" and found["path"].endswith("voice-aaa.mp3")
    assert voice_library.resolve_voice(library, "voice-zzz") is None


def test_resolve_sample_prefers_explicit_path_then_library(tmp_path):
    library = _library(tmp_path)
    explicit = tmp_path / "mine.wav"
    explicit.write_bytes(b"RIFF")
    assert multivoice._resolve_sample({"sample": str(explicit)}, None) == str(explicit)
    assert multivoice._resolve_sample({"sample": str(tmp_path / "missing.wav")}, None) is None
    resolved = multivoice._resolve_sample(
        {"voice": "voice-bbb", "voice_library": str(library)}, None)
    assert resolved and resolved.endswith("voice-bbb.mp3")


def test_build_plan_carries_the_resolved_reference_audio(tmp_path):
    library = _library(tmp_path)
    cast = {"voice_library": str(library), "cast": [
        {"name": "旁白", "engine": "clone", "provider": "voxcpm", "voice": "voice-aaa",
         "role": "narrator"},
        {"name": "小美", "engine": "clone", "provider": "voxcpm", "voice": "voice-bbb"},
    ]}
    plan, warns = multivoice.build_plan(cast, [
        {"speaker": "旁白", "text": "第一句"},
        {"speaker": "小美", "text": "第二句"},
    ])
    assert not warns
    assert [Path(p["sample"]).stem for p in plan] == ["voice-aaa", "voice-bbb"]
    assert multivoice.cast_check(cast, closed_source_configured=True) == []


def test_reference_audio_counts_as_closed_source(tmp_path):
    library = _library(tmp_path)
    entry = {"speaker": "小美", "engine": "clone", "provider": "voxcpm",
             "voice": "voice-aaa", "voice_library": str(library)}
    resolved = dict(entry, sample=multivoice._resolve_sample(entry, None))
    assert multivoice._edge_resolved([resolved]) == []
    assert multivoice._edge_resolved([{"engine": "clone"}]) != []


# ── 音色库：参考音频裁剪与原型分档 ─────────────────────────────────


def test_speech_segments_invert_silence_detection():
    stderr = ("silence_start: 0.0\nsilence_end: 1.2\n"
              "silence_start: 5.0\nsilence_end: 5.6\n")
    segments = voice_library.speech_segments(stderr, 9.0)
    assert segments[0] == (1.2, 5.0)
    assert segments[-1] == (5.6, 9.0)


def test_pick_window_respects_max_length_and_prefers_contiguous_speech():
    start, end = voice_library.pick_window(
        [(0.5, 3.0), (3.2, 6.5), (6.6, 9.4)], 20.0, target=7.0, max_len=10.0)
    assert start == 0.5
    assert 7.0 <= end - start <= 10.0
    assert voice_library.pick_window([], 30.0, target=7.0, max_len=10.0) == (0.0, 10.0)
    assert voice_library.pick_window([(2.0, 4.0)], 30.0, target=7.0, max_len=10.0) == (2.0, 4.0)


def test_classify_buckets_by_pitch_within_gender():
    grouped = voice_library.classify([
        {"gender": "女声", "f0_med": 320}, {"gender": "女声", "f0_med": 270},
        {"gender": "女声", "f0_med": 220}, {"gender": "女声", "f0_med": 160},
        {"gender": "男声", "f0_med": 170}, {"gender": "男声", "f0_med": 140},
        {"gender": "男声", "f0_med": 110}, {"gender": "男声", "f0_med": 90},
    ])
    assert grouped[voice_library.FEMALE_LADDER[0]][0]["f0_med"] == 320
    assert grouped[voice_library.FEMALE_LADDER[-1]][0]["f0_med"] == 160
    assert grouped[voice_library.MALE_LADDER[0]][0]["f0_med"] == 170
    assert grouped[voice_library.MALE_LADDER[-1]][0]["f0_med"] == 90


def test_bom_prefixed_cast_and_sidecar_files_are_accepted(tmp_path):
    """Windows 记事本/PowerShell 写的 JSON 常带 BOM；读不了就等于选角/转写全废。"""
    cast = tmp_path / "cast.json"
    cast.write_bytes(b"\xef\xbb\xbf" + json.dumps({"cast": []}).encode("utf-8"))
    assert multivoice._load_json(cast, None) == {"cast": []}
    audio = tmp_path / "voice-bom.mp3"
    audio.write_bytes(b"ID3")
    voice_library.transcript_path(audio).write_bytes(
        b"\xef\xbb\xbf" + json.dumps({"text": "带 BOM 的转写"}).encode("utf-8"))
    assert voice_library.load_transcript(audio) == "带 BOM 的转写"
