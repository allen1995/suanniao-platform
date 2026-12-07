"""TTS Blue voice provider: request contract, word timestamps/VTT, registry wiring."""

from __future__ import annotations

import base64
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
import tts  # noqa: E402
import voice_clone  # noqa: E402


def args(**overrides) -> Namespace:
    base = {
        "provider": "tts",
        "text": "你好，这是一句测试。",
        "voice_id": None,
        "emotion": None,
        "instruction": None,
        "speed": 1.0,
        "output": "out.wav",
        "model": None,
        "word_timestamps": False,
    }
    base.update(overrides)
    return Namespace(**base)


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ("TTS_API_KEY", "TTS_FALLBACK_API_KEY", "TTS_FALLBACK_KEY", "TTS_ALT_KEY",
                 "TTS_BASE_URL", "TTS_MODEL", "TTS_VOICE", "TTS_LANGUAGE",
                 "TTS_INSTRUCTIONS", "VOICE_PROVIDER", "VOICE_NARRATOR_VOICE_ID"):
        monkeypatch.delenv(name, raising=False)
    yield


# ── 注册表 / 面板接线 ────────────────────────────────────────────────
def test_registry_exposes_tts_as_voice_provider():
    assert "tts" in model_registry.provider_ids("voice")
    assert "tts" in voice_clone.PROVIDERS
    required = model_registry.provider_required_env("voice")["tts"]
    assert ("TTS_API_KEY", True) in required
    # 其余字段都可选，否则面板会要求填一堆非必填项
    assert [name for name, must in required if must] == ["TTS_API_KEY"]


def test_tts_is_selectable_as_default_provider():
    choices = next(item["choices"] for item in model_registry.model_group("voice")["settings"]
                   if item["env"] == "VOICE_PROVIDER")
    assert "tts" in choices


def test_tts_registers_alias_names():
    aliases = model_registry.env_aliases("voice")
    assert {"TTS_FALLBACK_API_KEY", "TTS_ALT_KEY"} <= set(aliases["TTS_API_KEY"])


def test_registry_accepts_a_self_named_env_var_by_value_prefix(monkeypatch):
    # 名字不叫 TTS_API_KEY，只看变量名会误判「未配置」；值的形状是 tts_
    monkeypatch.setenv("SOMETHING_I_MADE_UP", "tts_selfnamed")
    ids = [p["id"] for p in model_registry.configured_providers("voice", model_registry.read_env_file())]
    assert "tts" in ids


def test_multivoice_knows_a_tts_narrator_voice():
    assert multivoice.PRESET_NARRATOR_VOICE["tts"] == voice_clone.TTS_DEFAULT_VOICE


def test_cast_init_picks_tts_narrator(tmp_path):
    cast_file = tmp_path / "cast.json"
    multivoice.cast_init(cast_file, "测试", narrator_provider="tts")
    narrator = json.loads(cast_file.read_text(encoding="utf-8"))["cast"][0]
    assert narrator["engine"] == "clone"
    assert narrator["provider"] == "tts"
    assert narrator["voice_id"] == "voc_u3nxkd5578wc"


# ── 请求正文 ────────────────────────────────────────────────────────
def test_payload_carries_text_model_language_instructions_and_speed():
    payload = voice_clone.tts_payload("你好", "tts-2", "zh", "轻快一点", 1.15)
    assert payload["text"] == "你好"
    assert payload["model_id"] == "tts-2"
    assert payload["language_code"] == "zh"
    assert payload["instructions"] == "轻快一点"
    assert payload["voice_settings"] == {"speed": 1.15}


def test_payload_omits_empty_language_and_clamps_speed():
    bare = voice_clone.tts_payload("hi", "m", "", "", 9.0)
    assert "language_code" not in bare
    assert "instructions" not in bare
    assert bare["voice_settings"]["speed"] == 2.0
    assert voice_clone.tts_payload("hi", "m", "zh", "", 0.1)["voice_settings"]["speed"] == 0.5


def test_output_suffix_maps_to_a_tts_format():
    assert voice_clone.TTS_FORMATS[".mp3"] == "mp3"
    assert voice_clone.TTS_FORMATS[".wav"] == "wav_24000"   # 24k 单声道，和本地配音链路一致
    assert ".m4a" not in voice_clone.TTS_FORMATS            # 未知后缀走 mp3 + ffmpeg 转码


# ── 词级时间戳 → VTT ────────────────────────────────────────────────
def test_words_parse_both_key_spellings():
    words = voice_clone.tts_words({"word_timestamps": [
        {"word": "先", "start": 0.0, "end": 0.2},
        {"text": "说", "start_time": 0.2, "end_time": 0.4},
        {"word": "", "start": 0.4, "end": 0.5},
    ]})
    assert [w["text"] for w in words] == ["先", "说"]
    assert words[1]["start"] == pytest.approx(0.2)


def test_vtt_cues_break_on_punctuation_and_tag_every_word():
    words = [{"text": "先", "start": 0.0, "end": 0.2},
             {"text": "说", "start": 0.2, "end": 0.4},
             {"text": "结论：", "start": 0.4, "end": 0.9},
             {"text": "别装", "start": 1.2, "end": 1.8}]
    vtt = voice_clone.words_to_vtt(words)
    assert vtt.startswith("WEBVTT")
    assert "<00:00.000>先<00:00.200>说<00:00.400>结论：" in vtt
    cues = [line for line in vtt.splitlines() if "-->" in line]
    assert len(cues) == 2, "标点应断行"
    assert cues[1].startswith("00:01.200")


# ── 合成（假 HTTP，只验证落地物）────────────────────────────────────
def test_clone_writes_audio_and_sidecar_timestamps(tmp_path, monkeypatch):
    monkeypatch.setenv("TTS_API_KEY", "tts_test")
    calls = {}

    def fake_post(url, key, payload, timeout=300):
        calls.update(url=url, key=key, payload=payload)
        audio = b"RIFFfakewav"
        words = [{"word": "你好", "start": 0.0, "end": 0.5},
                 {"word": "世界。", "start": 0.5, "end": 1.0}]
        return json.dumps({"audio_base64": base64.b64encode(audio).decode(),
                           "word_timestamps": words}).encode(), "application/json"

    monkeypatch.setattr(voice_clone, "_tts_post", fake_post)
    out = tmp_path / "line.wav"
    result = voice_clone.clone_tts(args(word_timestamps=True, voice_id="voc_abc"), out)

    assert result == out and out.read_bytes() == b"RIFFfakewav"
    assert "/v1/text-to-speech/voc_abc/with-timestamps" in calls["url"]
    assert "output_format=wav_24000" in calls["url"]
    assert calls["key"] == "tts_test"
    assert calls["payload"]["voice_settings"]["speed"] == 1.0

    side = tmp_path / "line.timestamps.json"
    assert json.loads(side.read_text(encoding="utf-8"))["words"][0]["text"] == "你好"
    vtt = (tmp_path / "line.vtt").read_text(encoding="utf-8")
    assert vtt.startswith("WEBVTT") and "<00:00.500>世界。" in vtt


def test_clone_defaults_to_the_jiling_voice_and_requested_format(tmp_path, monkeypatch):
    monkeypatch.setenv("TTS_API_KEY", "tts_test")
    seen = {}

    def fake_post(url, key, payload, timeout=300):
        seen["url"] = url
        seen["payload"] = payload
        return b"\x00" * 64, "audio/mpeg"

    monkeypatch.setattr(voice_clone, "_tts_post", fake_post)
    out = tmp_path / "line.mp3"
    voice_clone.clone_tts(args(), out)
    assert "/text-to-speech/voc_u3nxkd5578wc?" in seen["url"]
    assert "output_format=mp3" in seen["url"]
    assert seen["payload"]["instructions"] == voice_clone.TTS_DEFAULT_INSTRUCTIONS
    assert out.read_bytes() == b"\x00" * 64


def test_emotion_overrides_the_default_instructions(tmp_path, monkeypatch):
    monkeypatch.setenv("TTS_API_KEY", "tts_test")
    seen = {}

    def fake_post(url, key, payload, timeout=300):
        seen["payload"] = payload
        return b"x", "audio/wav"

    monkeypatch.setattr(voice_clone, "_tts_post", fake_post)
    voice_clone.clone_tts(args(emotion="冷笑"), tmp_path / "a.wav")
    assert seen["payload"]["instructions"] == "用冷笑的语气说"


def test_word_timestamps_needs_the_tts_provider():
    with pytest.raises(SystemExit):
        voice_clone.cmd_clone(args(provider="minimax", word_timestamps=True,
                                   output="out.mp3", voice_id="some"))



def test_missing_key_fails_with_the_accepted_names(monkeypatch, capsys):
    with pytest.raises(SystemExit):
        voice_clone.tts_api_key()
    err = capsys.readouterr().err
    assert "TTS_API_KEY" in err and "TTS_ALT_KEY" in err


# ── tts.py 闭源旁白接线 ─────────────────────────────────────────────
def test_tts_passes_tts_voice_ids_through(monkeypatch):
    monkeypatch.setenv("VOICE_PROVIDER", "tts")
    assert tts._closed_voice_id("voc_u3nxkd5578wc") == "voc_u3nxkd5578wc"
    assert tts._closed_voice_id(None) == "voc_u3nxkd5578wc"     # tts 旁白默认
    monkeypatch.setenv("TTS_VOICE", "voc_other")
    assert tts._closed_voice_id(None) == "voc_other"


def test_check_reports_a_clean_tts_config(monkeypatch, capsys):
    monkeypatch.setenv("TTS_API_KEY", "tts_test")
    assert voice_clone.cmd_check(Namespace(provider="tts")) == 0
    assert "TTS_API_KEY" in capsys.readouterr().out
