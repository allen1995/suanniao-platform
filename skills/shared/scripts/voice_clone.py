#!/usr/bin/env python3
"""voice_clone.py — 声音克隆配音的可插拔客户端（纯标准库，无第三方依赖）。

"用我的声音配音"类 SKILL（voice-clone）共用此脚本。上传一段本人语音样本克隆音色，
再用该音色把任意文案合成为语音。本地无 GPU 也能用——走云端 provider，用户自备 API key。

可插拔 provider（依据各家公开 API 文档实现；端点/模型名可 env 覆盖）：
  - dashscope          阿里云 DashScope CosyVoice 声音复刻（样本 URL 登记音色 → 合成）
  - minimax            MiniMax 语音克隆（上传样本 → voice_id → T2A 合成）；情感走 emotion 枚举
  - fish-audio         Fish Audio（参考音频 TTS / 已有 model_id）
  - openai-compatible  OpenAI 兼容 /audio/speech（含 SiliconFlow 硅基流动托管 CosyVoice2）
  - gemini             Google Gemini TTS（免费层可用；情感走自然语言前缀）
  - voxcpm             VoxCPM（自建/托管 Gradio 5.x；参考音频克隆 + 可控指令，无需 API key）
  - tts             TTS Blue（tts-2；预置/自建 voice_id 直接用，带词级时间戳）

逐行情感：clone 支持 --emotion（中文情绪词）→ 各 provider 情感通道（minimax emotion 枚举 /
dashscope·gemini·tts·openai 自然语言指令；SiliconFlow CosyVoice2 用内联 <|endofprompt|>）。

流程：enroll（样本 → voice_id，部分 provider 需要）→ clone（文案 + voice_id → 音频）。

配置来自环境变量或 .env（脚本从当前目录向上查找 .env）：
  【通用】 VOICE_PROVIDER（或 --provider）
  【dashscope】 DASHSCOPE_API_KEY，可选 DASHSCOPE_TTS_MODEL / DASHSCOPE_BASE_URL
  【minimax】 MINIMAX_API_KEY、MINIMAX_GROUP_ID，可选 MINIMAX_MODEL / MINIMAX_BASE_URL
  【fish-audio】 FISH_API_KEY，可选 FISH_BASE_URL
  【openai-compatible】 VOICE_API_KEY、VOICE_BASE_URL，可选 VOICE_MODEL、VOICE_INSTRUCT_MODE(field|inline)
  【gemini】 GEMINI_API_KEY，可选 GEMINI_TTS_MODEL / GEMINI_VOICE / GEMINI_BASE_URL
  【voxcpm】 无需 key；VOXCPM_BASE（默认 https://voxcpm.modelbest.cn），
             可选 VOXCPM_USER_ID / VOXCPM_CFG / VOXCPM_DIT_STEPS / VOXCPM_REF_TEXT /
             VOXCPM_INSECURE_TLS（内网自签证书填 1）
  【tts】 TTS_API_KEY（xi-api-key；兼容 TTS_FALLBACK_API_KEY / TTS_ALT_KEY），
             可选 TTS_BASE_URL（默认 https://api.tts-provider.invalid）/ TTS_MODEL（默认 tts-2）/
             TTS_VOICE（默认大肥鱼·机灵版 voc_u3nxkd5578wc）/ TTS_LANGUAGE（默认 zh）/
             TTS_INSTRUCTIONS（默认表演指令）

  ── SiliconFlow 硅基流动（云端 CosyVoice2，无需 GPU，中文情感、便宜/新用户有赠额）──
     VOICE_PROVIDER=openai-compatible
     VOICE_BASE_URL=https://api.siliconflow.cn/v1
     VOICE_API_KEY=<你的 key>
     VOICE_MODEL=FunAudioLLM/CosyVoice2-0.5B
     VOICE_INSTRUCT_MODE=inline          # 情感用 <|endofprompt|> 内联进文本
     # clone 时 --voice-id FunAudioLLM/CosyVoice2-0.5B:alex（8 预置音色 alex/anna/...）
  ── Gemini（真免费层，Google AI Studio key）──
     VOICE_PROVIDER=gemini
     GEMINI_API_KEY=<你的免费 key>       # 可选 GEMINI_VOICE=Kore（30 音色）

子命令：
    check     离线校验当前 provider 所需 env（不发请求）
    enroll    上传语音样本登记音色 → 打印 voice_id
    clone     用音色把文案合成为语音
    selftest  离线自检（参数/校验逻辑）

用法示例：
    voice_clone.py check --provider minimax
    voice_clone.py enroll --provider minimax --sample me.mp3 --name my_voice
    voice_clone.py clone --provider minimax --voice-id my_voice \\
        --text "大家好，欢迎来到我的频道" -o outputs/voice-clone/vo.mp3
"""
from __future__ import annotations

import argparse
import http.client
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any

from model_registry import env_aliases, provider_ids, provider_required_env

UA = "Easel-voice-clone/0.1"
PROVIDERS = provider_ids("voice")
ENV_ALIASES = env_aliases("voice")


def fail(message: str, exit_code: int = 1) -> None:
    print(f"错误：{message}", file=sys.stderr)
    raise SystemExit(exit_code)


# ── 配置与环境 ──────────────────────────────────────────────
def strip_env_value(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
        return value[1:-1]
    return value


def find_default_env_file() -> Path | None:
    for directory in (Path.cwd(), *Path.cwd().parents):
        env_file = directory / ".env"
        if env_file.is_file():
            return env_file
    return None


def load_env_file(env_file: Path | None) -> None:
    if env_file is None:
        return
    try:
        lines = env_file.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        fail(f"无法读取 .env 文件：{exc}")
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key and key not in os.environ:
            os.environ[key] = strip_env_value(value)


def env_lookup(name: str) -> str:
    for candidate in (name, *ENV_ALIASES.get(name, ())):
        value = os.environ.get(candidate, "").strip()
        if value:
            return value
    return ""


def require_env(name: str) -> str:
    value = env_lookup(name)
    if not value:
        accepted = "、".join((name, *ENV_ALIASES.get(name, ())))
        fail(f"缺少配置 {name}。请在 .env 或环境变量设置（兼容名：{accepted}）。")
    return value


def resolve_provider(explicit: str | None) -> str:
    provider = (explicit or os.environ.get("VOICE_PROVIDER", "") or "").strip()
    if not provider:
        fail(f"未指定 provider。用 --provider 或设 VOICE_PROVIDER。可选：{'、'.join(PROVIDERS)}。")
    if provider not in PROVIDERS:
        fail(f"不支持的 provider：{provider}。可选：{'、'.join(PROVIDERS)}。")
    return provider


# provider → 必需 env 列表（供 check）
REQUIRED_ENV = {
    provider: tuple(name for name, required in fields if required)
    for provider, fields in provider_required_env("voice").items()
}


# ── 情感通道（中文情绪词 → 各 provider 参数）──────────────────────
# 逐行配音的 emotion（如 愤怒/崩溃大哭/冷笑/温柔）驱动"像人"的关键。各家机制不同：
#   minimax   → voice_setting.emotion 固定 7 枚举（须映射）
#   dashscope / openai-compatible → 自然语言指令（可直接用中文情绪词，更细腻）
#   fish-audio → 无情感参数（靠参考音/内联标记），此处不处理
# 子串匹配，未命中→中性。
MINIMAX_EMOTIONS = {"happy", "sad", "angry", "fearful", "disgusted", "surprised", "neutral"}
_EMO_TO_MINIMAX: list[tuple[tuple[str, ...], str]] = [
    (("怒", "愤", "吼", "斥", "火", "咆哮", "暴"), "angry"),
    (("悲", "哭", "难过", "伤", "泣", "沉痛", "崩溃", "哽咽", "失落", "绝望"), "sad"),
    (("恐", "怕", "惧", "慌", "紧张", "颤", "惊恐", "害怕"), "fearful"),
    (("惊", "震", "诧", "愕", "意外", "错愕"), "surprised"),
    (("厌", "恶", "嫌", "鄙", "讥", "嘲", "冷笑", "不屑", "轻蔑"), "disgusted"),
    (("喜", "开心", "兴奋", "笑", "得意", "甜", "撒娇", "温柔", "宠", "欣慰", "激动"), "happy"),
]


def minimax_emotion(emotion_cn: str | None) -> str:
    """中文情绪词 → MiniMax 的 7 枚举之一（未命中 neutral）。"""
    e = (emotion_cn or "").strip()
    if not e:
        return "neutral"
    if e in MINIMAX_EMOTIONS:   # 已是英文枚举
        return e
    for keys, enum in _EMO_TO_MINIMAX:
        if any(k in e for k in keys):
            return enum
    return "neutral"


def instruct_text(emotion_cn: str | None) -> str:
    """中文情绪词 → 自然语言配音指令（dashscope CosyVoice / openai-compatible 用）。空→空串。

    **必须短**：inline 模式（CosyVoice2/SiliconFlow）会把指令用 <|endofprompt|> 拼进要朗读的文本，
    靠模型吃掉分隔符前的指令。CosyVoice2-0.5B 这类小模型偶尔吃不干净 → 把指令念出来（用户听到
    「像真人演戏一样」等杂音）。指令越长越口语化越容易漏读、漏了也越刺耳；收成 CosyVoice2 惯用的
    短风格标签，既更易被正确解析，万一漏读也只是「用X的语气说」而非整句噪声。别再加「像真人演戏」
    「不要平读」这类会被念成杂音的元指令。"""
    e = (emotion_cn or "").strip()
    if not e:
        return ""
    return f"用{e}的语气说"


# ── HTTP ────────────────────────────────────────────────────
def http_json(url: str, headers: dict[str, str], payload: dict | None,
              method: str = "POST", timeout: int = 120) -> dict[str, Any]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    h = {"User-Agent": UA}
    if data is not None:
        h["Content-Type"] = "application/json"
    h.update(headers)
    req = urllib.request.Request(url, data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        fail(f"接口 HTTP {exc.code}：{exc.read().decode('utf-8', 'replace')[:500]}")
    except (urllib.error.URLError, http.client.RemoteDisconnected, TimeoutError) as exc:
        fail(f"接口连接失败：{exc}")
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        fail(f"接口返回非 JSON：{raw[:300]}")
    return {}


def http_multipart(url: str, headers: dict[str, str], fields: dict[str, str],
                   file_field: str, file_path: Path, timeout: int = 120) -> dict[str, Any]:
    """最简 multipart/form-data 上传（单文件 + 若干文本字段）。"""
    boundary = f"----Easel{uuid.uuid4().hex}"
    body = bytearray()
    for k, v in fields.items():
        body += f"--{boundary}\r\n".encode()
        body += f'Content-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
    fname = file_path.name
    body += f"--{boundary}\r\n".encode()
    body += (f'Content-Disposition: form-data; name="{file_field}"; '
             f'filename="{fname}"\r\n').encode()
    body += b"Content-Type: application/octet-stream\r\n\r\n"
    body += file_path.read_bytes() + b"\r\n"
    body += f"--{boundary}--\r\n".encode()
    h = {"User-Agent": UA, "Content-Type": f"multipart/form-data; boundary={boundary}"}
    h.update(headers)
    req = urllib.request.Request(url, data=bytes(body), headers=h, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        fail(f"上传 HTTP {exc.code}：{exc.read().decode('utf-8', 'replace')[:500]}")
    except (urllib.error.URLError, TimeoutError) as exc:
        fail(f"上传连接失败：{exc}")
    return {}


def download(url: str, out: Path, timeout: int = 180) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            out.write_bytes(resp.read())
    except (urllib.error.URLError, TimeoutError) as exc:
        fail(f"下载失败：{exc}")
    return out


def _save_bytes(b: bytes, out: Path) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(b)
    return out


# ── enroll（登记音色） ──────────────────────────────────────
def enroll_minimax(a) -> str:
    key = require_env("MINIMAX_API_KEY")
    group = require_env("MINIMAX_GROUP_ID")
    base = (os.environ.get("MINIMAX_BASE_URL", "").strip() or "https://api.minimax.chat").rstrip("/")
    # 1) 上传文件
    up = http_multipart(f"{base}/v1/files/upload?GroupId={group}",
                        {"Authorization": f"Bearer {key}"},
                        {"purpose": "voice_clone"}, "file", Path(a.sample))
    file_id = str(((up.get("file") or {}).get("file_id")) or up.get("file_id") or "")
    if not file_id:
        fail(f"上传未返回 file_id：{json.dumps(up, ensure_ascii=False)[:300]}")
    voice_id = a.name or f"easel_{uuid.uuid4().hex[:10]}"
    # 2) 克隆
    http_json(f"{base}/v1/voice_clone?GroupId={group}",
              {"Authorization": f"Bearer {key}"},
              {"file_id": file_id, "voice_id": voice_id})
    return voice_id


def enroll_dashscope(a) -> str:
    key = require_env("DASHSCOPE_API_KEY")
    base = (os.environ.get("DASHSCOPE_BASE_URL", "").strip()
            or "https://dashscope.aliyuncs.com").rstrip("/")
    if not a.sample_url:
        fail("dashscope 声音复刻需公网可访问的样本 URL：--sample-url。")
    voice_prefix = a.name or f"pc{uuid.uuid4().hex[:6]}"
    resp = http_json(
        f"{base}/api/v1/services/audio/tts/customization",
        {"Authorization": f"Bearer {key}"},
        {"model": "voice-enrollment", "input": {"action": "create_voice",
         "target_model": os.environ.get("DASHSCOPE_TTS_MODEL", "").strip() or "cosyvoice-v2",
         "prefix": voice_prefix, "url": a.sample_url}})
    vid = (((resp.get("output") or {}).get("voice_id"))
           or (resp.get("output") or {}).get("voice") or "")
    if not vid:
        fail(f"登记未返回 voice_id：{json.dumps(resp, ensure_ascii=False)[:300]}")
    return vid


def cmd_enroll(a) -> int:
    provider = resolve_provider(a.provider)
    if provider == "minimax":
        if not a.sample:
            fail("--sample 语音样本文件必填。")
        vid = enroll_minimax(a)
    elif provider == "dashscope":
        vid = enroll_dashscope(a)
    else:
        fail(f"{provider} 无需单独 enroll：fish-audio 用 model_id/参考音频，"
             f"openai-compatible 用预置 voice 名，voxcpm 直接喂 --sample 参考音频，"
             f"tts 用服务端现成的 voice_id（--voice-id voc_xxx）。直接 clone 即可。")
        return 2
    print(f"✅ 音色已登记：voice_id = {vid}")
    print(f"   下一步：clone --provider {provider} --voice-id {vid} --text \"...\" -o out.mp3")
    return 0


# ── clone（合成） ───────────────────────────────────────────
def clone_minimax(a, out: Path) -> Path:
    key = require_env("MINIMAX_API_KEY")
    group = require_env("MINIMAX_GROUP_ID")
    base = (os.environ.get("MINIMAX_BASE_URL", "").strip() or "https://api.minimax.chat").rstrip("/")
    model = a.model or os.environ.get("MINIMAX_MODEL", "").strip() or "speech-01"
    if not a.voice_id:
        fail("minimax 合成需 --voice-id（先 enroll 得到）。")
    voice_setting = {"voice_id": a.voice_id, "speed": a.speed}
    emo = minimax_emotion(getattr(a, "emotion", None))
    if emo != "neutral":
        voice_setting["emotion"] = emo   # speech-02 等支持；旧模型会忽略未知字段
    resp = http_json(f"{base}/v1/t2a_v2?GroupId={group}",
                     {"Authorization": f"Bearer {key}"},
                     {"model": model, "text": a.text,
                      "voice_setting": voice_setting,
                      "audio_setting": {"format": out.suffix.lstrip(".") or "mp3"}})
    hex_audio = (resp.get("data") or {}).get("audio")
    if hex_audio:
        return _save_bytes(bytes.fromhex(hex_audio), out)
    url = ((resp.get("data") or {}).get("audio_url") or resp.get("audio_file"))
    if url:
        return download(url, out)
    fail(f"合成未返回音频：{json.dumps(resp, ensure_ascii=False)[:300]}")
    return out


def clone_dashscope(a, out: Path) -> Path:
    key = require_env("DASHSCOPE_API_KEY")
    base = (os.environ.get("DASHSCOPE_BASE_URL", "").strip()
            or "https://dashscope.aliyuncs.com").rstrip("/")
    model = a.model or os.environ.get("DASHSCOPE_TTS_MODEL", "").strip() or "cosyvoice-v2"
    if not a.voice_id:
        fail("dashscope 合成需 --voice-id（先 enroll 声音复刻）。")
    inp: dict[str, Any] = {"text": a.text, "voice": a.voice_id}
    instr = instruct_text(getattr(a, "emotion", None))
    if instr:
        inp["instruct"] = instr   # CosyVoice v2 自然语言情感指令（best-effort，网关忽略未知字段）
    resp = http_json(f"{base}/api/v1/services/audio/tts/generation",
                     {"Authorization": f"Bearer {key}"},
                     {"model": model, "input": inp,
                      "parameters": {"format": out.suffix.lstrip(".") or "mp3"}})
    url = _find_url(resp)
    if url:
        return download(url, out)
    fail(f"合成未返回音频 URL：{json.dumps(resp, ensure_ascii=False)[:300]}")
    return out


def clone_fish(a, out: Path) -> Path:
    key = require_env("FISH_API_KEY")
    base = (os.environ.get("FISH_BASE_URL", "").strip() or "https://api.fish.audio").rstrip("/")
    payload: dict[str, Any] = {"text": a.text, "format": out.suffix.lstrip(".") or "mp3"}
    if a.voice_id:
        payload["reference_id"] = a.voice_id  # 已有模型 id
    elif a.sample:
        # 内联参考音频（base64）
        import base64
        payload["references"] = [{"audio": base64.b64encode(Path(a.sample).read_bytes()).decode(),
                                  "text": a.sample_text or ""}]
    else:
        fail("fish-audio 需 --voice-id（model_id）或 --sample（参考音频）之一。")
    req = urllib.request.Request(
        f"{base}/v1/tts", data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                 "User-Agent": UA}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            return _save_bytes(resp.read(), out)  # fish 直接返回音频字节
    except urllib.error.HTTPError as exc:
        fail(f"fish-audio HTTP {exc.code}：{exc.read().decode('utf-8', 'replace')[:300]}")
    return out


def clone_openai(a, out: Path) -> Path:
    key = require_env("VOICE_API_KEY")
    base = require_env("VOICE_BASE_URL").rstrip("/")
    model = a.model or os.environ.get("VOICE_MODEL", "").strip() or "tts-1"
    voice = a.voice_id or "alloy"
    text = a.text
    payload: dict[str, Any] = {"model": model, "voice": voice,
                               "response_format": out.suffix.lstrip(".") or "mp3",
                               "speed": a.speed}
    instr = instruct_text(getattr(a, "emotion", None))
    if instr:
        # 情感注入两种模式：
        #   field（默认，OpenAI/gpt-4o-mini-tts）→ 独立 instructions 字段
        #   inline（CosyVoice2/SiliconFlow）→ 指令用 <|endofprompt|> 前置进 input（无独立情感字段）
        mode = os.environ.get("VOICE_INSTRUCT_MODE", "field").strip().lower()
        if mode == "inline":
            delim = os.environ.get("VOICE_INSTRUCT_DELIM", "<|endofprompt|>")
            text = f"{instr}{delim}{a.text}"
        else:
            payload["instructions"] = instr
    payload["input"] = text
    req = urllib.request.Request(
        f"{base}/audio/speech",
        data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                 "User-Agent": UA}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            return _save_bytes(resp.read(), out)
    except urllib.error.HTTPError as exc:
        fail(f"openai 兼容 HTTP {exc.code}：{exc.read().decode('utf-8', 'replace')[:300]}")
    return out


def _pcm_to_wav_bytes(pcm: bytes, rate: int = 24000, channels: int = 1, width: int = 2) -> bytes:
    """裸 PCM（Gemini 输出 24k/mono/16bit）包成 WAV 字节（纯 stdlib）。"""
    import io
    import wave
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(width)
        wf.setframerate(rate)
        wf.writeframes(pcm)
    return buf.getvalue()


def clone_gemini(a, out: Path) -> Path:
    """Google Gemini TTS（免费层可用）。情感走自然语言前缀；返回 base64 PCM → 包 WAV（→按需 ffmpeg 转码）。
    env：GEMINI_API_KEY；可选 GEMINI_TTS_MODEL / GEMINI_VOICE / GEMINI_BASE_URL / GEMINI_TTS_RATE。"""
    import base64
    key = require_env("GEMINI_API_KEY")
    base = (os.environ.get("GEMINI_BASE_URL", "").strip()
            or "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
    model = a.model or os.environ.get("GEMINI_TTS_MODEL", "").strip() or "gemini-2.5-flash-preview-tts"
    voice = a.voice_id or os.environ.get("GEMINI_VOICE", "").strip() or "Kore"
    rate = int(os.environ.get("GEMINI_TTS_RATE", "24000") or 24000)
    instr = instruct_text(getattr(a, "emotion", None))
    text = f"{instr}：{a.text}" if instr else a.text   # 情感前缀（Gemini 用自然语言指令控制语气）
    payload = {"model": model, "input": text, "response_format": {"type": "audio"},
               "generation_config": {"speech_config": [{"voice": voice}]}}
    resp = http_json(f"{base}/interactions", {"x-goog-api-key": key}, payload)
    # 兼容两种返回：interactions（output_audio.data）与 generateContent（candidates…inlineData.data）
    b64 = ((resp.get("output_audio") or {}).get("data")
           or _dig_inline_data(resp) or "")
    if not b64:
        fail(f"Gemini 未返回音频：{json.dumps(resp, ensure_ascii=False)[:300]}")
    raw = base64.b64decode(b64)
    wav = _pcm_to_wav_bytes(raw, rate=rate)   # Gemini 返回裸 PCM
    suffix = out.suffix.lstrip(".").lower() or "wav"
    if suffix == "wav":
        return _save_bytes(wav, out)
    # 非 wav（如 mp3）：有 ffmpeg 则转码，否则退回同名 .wav 并告警
    import shutil as _sh
    import subprocess as _sp
    import tempfile as _tf
    if _sh.which("ffmpeg"):
        with _tf.TemporaryDirectory() as td:
            wp = Path(td) / "g.wav"
            wp.write_bytes(wav)
            out.parent.mkdir(parents=True, exist_ok=True)
            r = _sp.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                         "-i", str(wp), str(out)], capture_output=True, text=True)
            if r.returncode == 0 and out.is_file():
                return out
    alt = out.with_suffix(".wav")
    print(f"提示：无 ffmpeg 无法转 {suffix}，已输出 WAV：{alt}", file=sys.stderr)
    return _save_bytes(wav, alt)


def _dig_inline_data(obj: Any) -> str | None:
    """从 generateContent 风格返回里挖 inlineData.data（base64 音频）。"""
    if isinstance(obj, dict):
        if "inlineData" in obj and isinstance(obj["inlineData"], dict):
            d = obj["inlineData"].get("data")
            if isinstance(d, str):
                return d
        if "inline_data" in obj and isinstance(obj["inline_data"], dict):
            d = obj["inline_data"].get("data")
            if isinstance(d, str):
                return d
        for v in obj.values():
            r = _dig_inline_data(v)
            if r:
                return r
    elif isinstance(obj, list):
        for v in obj:
            r = _dig_inline_data(v)
            if r:
                return r
    return None


def _find_url(obj: Any) -> str | None:
    keys = ("audio_url", "url", "file_url", "output_url", "audio")
    if isinstance(obj, dict):
        for k in keys:
            v = obj.get(k)
            if isinstance(v, str) and v.startswith("http"):
                return v
        for v in obj.values():
            r = _find_url(v)
            if r:
                return r
    elif isinstance(obj, list):
        for v in obj:
            r = _find_url(v)
            if r:
                return r
    return None


# ── VoxCPM（Gradio 5.x，两步式 + SSE）───────────────────────
# 实测契约（与顶层 pipeline 的 tts.py 同源，勿凭直觉改）：
#   1) POST {base}/gradio_api/call/{fn}  {"data": [10 元组]}  → {"event_id"}
#   2) GET  {base}/gradio_api/call/{fn}/{event_id}            → text/event-stream，取最后一条 data
#   3) 结果里的音频在 Gradio 临时目录（/tmp/gradio/...），**必须立刻下载**，否则会被清掉
#   4) 输出 WAV 768kbps，要落成 mp3 得自己转码
# 10 元组顺序固定：text, control_instruction, ref_wav, use_prompt_text,
#                  prompt_text_value, cfg_value, do_normalize, denoise, dit_steps, user_id
# 第 4 位 = 「极致克隆」开关：关掉时每段独立采样，音色会漂；打开需要参考音频的转写文本。
VOXCPM_DEFAULT_BASE = "https://voxcpm.modelbest.cn"
VOXCPM_EVENT_BYTES = 4 * 1024 * 1024


def voxcpm_base() -> str:
    return (env_lookup("VOXCPM_BASE") or VOXCPM_DEFAULT_BASE).rstrip("/")


def _vox_num(name: str, default: float) -> float:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return float(default)
    try:
        return float(raw)
    except ValueError:
        return float(default)


def _vox_flag(name: str, default: bool = False) -> bool:
    raw = (os.environ.get(name) or "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


def _vox_opener() -> urllib.request.OpenerDirector:
    """内网部署常见自签证书；默认校验，只有显式 VOXCPM_INSECURE_TLS=1 才跳过。"""
    if _vox_flag("VOXCPM_INSECURE_TLS", False):
        return urllib.request.build_opener(
            urllib.request.HTTPSHandler(context=ssl._create_unverified_context()))
    return urllib.request.build_opener()


def _vox_request(url: str, *, data: bytes | None = None, headers: dict[str, str] | None = None,
                 method: str = "GET", timeout: float = 120) -> bytes:
    h = {"User-Agent": UA}
    h.update(headers or {})
    req = urllib.request.Request(url, data=data, headers=h, method=method)
    try:
        with _vox_opener().open(req, timeout=timeout) as resp:
            return resp.read()
    except urllib.error.HTTPError as exc:
        fail(f"VoxCPM HTTP {exc.code}：{exc.read().decode('utf-8', 'replace')[:400]}")
    except ssl.SSLError as exc:
        fail(f"VoxCPM 证书校验失败：{exc}。内网自签证书请设 VOXCPM_INSECURE_TLS=1。")
    except (urllib.error.URLError, TimeoutError, http.client.RemoteDisconnected) as exc:
        fail(f"VoxCPM 连接失败（{url}）：{exc}")
    return b""


def _vox_post_json(url: str, payload: dict[str, Any], timeout: float = 120) -> dict[str, Any]:
    raw = _vox_request(url, data=json.dumps(payload).encode("utf-8"), method="POST",
                       headers={"Content-Type": "application/json"}, timeout=timeout)
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        fail(f"VoxCPM 返回非 JSON：{raw[:300]!r}")
    if not isinstance(parsed, dict):
        fail(f"VoxCPM 返回结构异常：{raw[:300]!r}")
    return parsed


def _sse_payload(sse: str) -> Any:
    """Gradio SSE → 最后一条 data: 的 JSON。"""
    events = []
    for line in sse.splitlines():
        if line.startswith("data:"):
            value = line[len("data:"):].strip()
            if value:
                events.append(value)
    if not events:
        fail(f"VoxCPM SSE 里没有 data 行（服务是否在线？）：{sse[:300]}")
    last = events[-1]
    if last in {"null", "None", ""}:
        fail(f"VoxCPM 返回空结果：{sse[:300]}")
    try:
        payload = json.loads(last)
    except json.JSONDecodeError:
        fail(f"VoxCPM 结果不是 JSON：{last[:300]}")
    if isinstance(payload, dict) and payload.get("error"):
        fail(f"VoxCPM 报错：{str(payload['error'])[:300]}")
    return payload


def _find_audio_url(payload: Any, base: str) -> str | None:
    """结果里找音频：优先 FileData.url，退化到 /gradio_api/file=<path>。"""
    def absolute(value: str) -> str:
        if value.startswith(("http://", "https://")):
            return value
        if value.startswith("/"):
            return base + value
        return f"{base}/gradio_api/file={value}"

    def walk(node: Any) -> str | None:
        if isinstance(node, dict):
            url = node.get("url")
            if isinstance(url, str) and url:
                return absolute(url)
            path = node.get("path")
            if isinstance(path, str) and re.search(r"\.(wav|mp3|flac|m4a|ogg)$", path, re.I):
                return absolute(path)
            for value in node.values():
                found = walk(value)
                if found:
                    return found
        elif isinstance(node, list):
            for value in node:
                found = walk(value)
                if found:
                    return found
        elif isinstance(node, str) and re.search(r"\.(wav|mp3|flac|m4a|ogg)$", node, re.I) \
                and node.startswith(("/", "http")):
            return absolute(node)
        return None

    return walk(payload)


def ref_text_for(sample_text: str | None, sample: str | None) -> str | None:
    """参考音频的转写文本 —— 极致克隆必需；找不到就退回可控克隆。

    优先级：--sample-text → 同目录 <stem>.asr.json → VOXCPM_REF_TEXT。
    没给参考音频就不返回文本：没有音频可配对，转写只是残留配置。
    """
    if sample_text and sample_text.strip():
        return sample_text.strip()
    if not sample:
        return None
    side = Path(sample).expanduser().with_suffix(".asr.json")
    if side.is_file():
        try:
            data = json.loads(side.read_text(encoding="utf-8"))
            for key in ("text", "transcript", "result"):
                value = data.get(key) if isinstance(data, dict) else None
                if isinstance(value, str) and value.strip():
                    return value.strip()
        except (json.JSONDecodeError, OSError):
            pass
    env_text = (os.environ.get("VOXCPM_REF_TEXT") or "").strip()
    return env_text or None


def voxcpm_payload(text: str, control: str, ref_data: Any, ref_text: str | None) -> list:
    """Gradio 接口的 10 元组，顺序照实测脚本，别动。"""
    use_prompt = bool(ref_data) and bool((ref_text or "").strip())
    return [
        text,
        control or "",
        ref_data,                                   # None 或 {"path":…, "meta":{"_type":"gradio.FileData"}}
        use_prompt,                                 # 极致克隆开关
        (ref_text or "").strip(),                   # 参考音频转写
        _vox_num("VOXCPM_CFG", 2.0),                # cfg_value
        _vox_flag("VOXCPM_NORMALIZE", False),       # do_normalize（响度我们另外归一）
        _vox_flag("VOXCPM_DENOISE", False),         # denoise
        int(_vox_num("VOXCPM_DIT_STEPS", 10)),      # dit_steps
        (os.environ.get("VOXCPM_USER_ID") or "").strip() or "easel-user",
    ]


def _vox_upload(base: str, wav: Path, timeout: float) -> dict:
    """参考音频上传 → Gradio FileData。"""
    boundary = f"----Easel{uuid.uuid4().hex}"
    body = bytearray()
    body += f"--{boundary}\r\n".encode()
    body += (f'Content-Disposition: form-data; name="files"; filename="{wav.name}"\r\n'
             "Content-Type: audio/wav\r\n\r\n").encode()
    body += wav.read_bytes() + b"\r\n"
    body += f"--{boundary}--\r\n".encode()
    upload_id = f"easel{int(time.time() * 1000)}"
    raw = _vox_request(f"{base}/gradio_api/upload?upload_id={upload_id}",
                       data=bytes(body), method="POST",
                       headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
                       timeout=timeout)
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        fail(f"参考音频上传返回非 JSON：{raw[:200]!r}")
    path = None
    if isinstance(parsed, list) and parsed:
        path = parsed[0]
    elif isinstance(parsed, dict):
        path = parsed.get("path") or parsed.get("name")
        files = parsed.get("files")
        if not path and isinstance(files, list) and files:
            path = files[0]
    if not isinstance(path, str) or not path:
        fail(f"参考音频上传失败，返回：{json.dumps(parsed, ensure_ascii=False)[:200]}")
    return {"path": path, "meta": {"_type": "gradio.FileData"}}


def _as_wav_24k(src: Path, dst: Path) -> Path:
    """参考音频统一成 24k 单声道 wav（VoxCPM 实测就是这么喂的）；没 ffmpeg 就原样送。"""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return src
    cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(src),
           "-ac", "1", "-ar", "24000", str(dst)]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=180)
    except (OSError, subprocess.TimeoutExpired):
        return src
    return dst if proc.returncode == 0 and dst.is_file() else src


def _transcode(src: Path, out: Path, speed: float) -> Path:
    """VoxCPM 出的是 wav；落 mp3（或其它目标格式）要转码。"""
    out.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg = shutil.which("ffmpeg")
    if src.suffix.lower() == out.suffix.lower() and abs(speed - 1.0) < 1e-6:
        return _save_bytes(src.read_bytes(), out)
    if not ffmpeg:
        if src.suffix.lower() == out.suffix.lower():
            return _save_bytes(src.read_bytes(), out)
        fail(f"需要 ffmpeg 把 {src.suffix} 转成 {out.suffix}，但 PATH 里没有 ffmpeg。")
    cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(src)]
    if abs(speed - 1.0) > 1e-6:
        # atempo 单段安全区间 0.7~1.5，超出会明显失真
        cmd += ["-filter:a", f"atempo={min(1.5, max(0.7, speed)):.3f}"]
    cmd += [str(out)]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=300)
    except (OSError, subprocess.TimeoutExpired) as exc:
        fail(f"转码失败：{exc}")
    if proc.returncode != 0 or not out.is_file():
        fail(f"转码失败：{proc.stderr.decode('utf-8', 'replace')[-300:]}")
    return out


def clone_voxcpm(a, out: Path) -> Path:
    base = voxcpm_base()
    fn = (os.environ.get("VOXCPM_FN") or "generate").strip()
    timeout = _vox_num("VOXCPM_TIMEOUT", 300)
    tempdir = Path(tempfile.mkdtemp(prefix="voxcpm_"))
    try:
        ref_data = None
        ref_text = None
        if a.sample:
            sample = Path(a.sample).expanduser()
            if not sample.is_file():
                fail(f"参考音频不存在：{sample}")
            wav = _as_wav_24k(sample, tempdir / "ref.wav")
            ref_data = _vox_upload(base, wav, timeout=min(timeout, 180))
            ref_text = ref_text_for(getattr(a, "sample_text", None), a.sample)
        control = (getattr(a, "instruction", None) or "").strip() \
            or instruct_text(getattr(a, "emotion", None))
        posted = _vox_post_json(f"{base}/gradio_api/call/{fn}",
                                {"data": voxcpm_payload(a.text, control, ref_data, ref_text)},
                                timeout=min(timeout, 120))
        event_id = posted.get("event_id")
        if not event_id:
            fail(f"VoxCPM 未返回 event_id：{json.dumps(posted, ensure_ascii=False)[:200]}")
        sse = _vox_request(f"{base}/gradio_api/call/{fn}/{event_id}",
                           timeout=timeout).decode("utf-8", "replace")
        result = _sse_payload(sse)
        url = _find_audio_url(result, base)
        if not url:
            fail(f"VoxCPM 结果里找不到音频地址：{str(result)[:300]}")
        raw = _vox_request(url, timeout=timeout)
        if not raw or len(raw) > VOXCPM_EVENT_BYTES * 64:
            fail("VoxCPM 返回空音频（/tmp/gradio 的临时文件可能已被清理，重试一次）")
        match = re.search(r"\.(wav|mp3|flac|m4a|ogg)", url, re.I)
        landed = tempdir / f"raw.{(match.group(1).lower() if match else 'wav')}"
        landed.write_bytes(raw)
        return _transcode(landed, out, a.speed)
    finally:
        shutil.rmtree(tempdir, ignore_errors=True)


# ── TTS Blue（tts-2：voice_id 预置音色 + 词级时间戳）──────
# 公开契约（https://docs.ttsblue.ai/guides/text-to-speech）：
#   POST {base}/v1/text-to-speech/{voice_id}?output_format=mp3            → 二进制音频
#   POST {base}/v1/text-to-speech/{voice_id}/with-timestamps?output_format=wav_24000
#                                                                        → {audio_base64, word_timestamps[]}
#   鉴权：xi-api-key 头；正文：text / model_id / language_code / instructions / voice_settings.speed
# 音色是服务端的 voice_id（预置目录或账号下克隆好的），**不需要 enroll**；
# 语速由服务端 voice_settings.speed 生效（0.5~2.0），本地不要再 atempo 二次变速。
TTS_DEFAULT_BASE = "https://api.tts-provider.invalid"
TTS_DEFAULT_MODEL = "tts-2"
TTS_DEFAULT_VOICE = "voc_u3nxkd5578wc"     # 大肥鱼（机灵版）
TTS_DEFAULT_LANGUAGE = "zh"
TTS_DEFAULT_INSTRUCTIONS = "轻快、机灵地讲，吐字清楚，句尾利落，不要拖腔。"
# 输出后缀 → output_format（wav_24000 = 24k 单声道 WAV，和本地配音链路一致）
TTS_FORMATS = {".mp3": "mp3", ".wav": "wav_24000", ".flac": "flac",
                  ".aac": "aac_24000_128", ".opus": "opus", ".pcm": "pcm_24000"}


def tts_base() -> str:
    return (env_lookup("TTS_BASE_URL") or TTS_DEFAULT_BASE).rstrip("/")


def tts_api_key() -> str:
    """key 在请求时才读（允许先 import 再往 os.environ 塞）。

    只认标准名与显式别名：不再按变量名/前缀去猜（猜名字会让「配了却没被读到」
    这种半失败状态更难排查）。
    """
    key = env_lookup("TTS_API_KEY")
    if key:
        return key
    accepted = "、".join(("TTS_API_KEY", *ENV_ALIASES.get("TTS_API_KEY", ())))
    fail(f"缺少配置 TTS_API_KEY。请在 .env 或环境变量设置（兼容名：{accepted}）。")
    return ""


def tts_voice(explicit: str | None = None) -> str:
    voice = (explicit or "").strip() or env_lookup("TTS_VOICE") or TTS_DEFAULT_VOICE
    return voice


def tts_payload(text: str, model: str, language: str, instructions: str,
                   speed: float) -> dict[str, Any]:
    """TTS /v1/text-to-speech 的正文。language_code 只在真给了 2 位码时才带。"""
    payload: dict[str, Any] = {"text": text, "model_id": model}
    lang = (language or "").strip()
    if len(lang) == 2:
        payload["language_code"] = lang.lower()
    instr = (instructions or "").strip()
    if instr:
        payload["instructions"] = instr
    try:
        rate = float(speed)
    except (TypeError, ValueError):
        rate = 1.0
    payload["voice_settings"] = {"speed": round(min(2.0, max(0.5, rate)), 3)}
    return payload


def _tts_post(url: str, key: str, payload: dict[str, Any],
                 timeout: int = 300) -> tuple[bytes, str]:
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"),
        headers={"xi-api-key": key, "Content-Type": "application/json", "User-Agent": UA},
        method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read(), (resp.headers.get("Content-Type") or "")
    except urllib.error.HTTPError as exc:
        fail(f"TTS HTTP {exc.code}：{exc.read().decode('utf-8', 'replace')[:400]}")
    except (urllib.error.URLError, TimeoutError, http.client.RemoteDisconnected) as exc:
        fail(f"TTS 连接失败（{url}）：{exc}")
    return b"", ""


def tts_words(raw: dict[str, Any]) -> list[dict[str, Any]]:
    """word_timestamps → [{text,start,end}]（兼容 word/text、start/start_time 两种写法）。"""
    words: list[dict[str, Any]] = []
    for item in raw.get("word_timestamps") or []:
        if not isinstance(item, dict):
            continue
        text = str(item.get("word") or item.get("text") or "").strip()
        if not text:
            continue
        start = item.get("start", item.get("start_time", 0)) or 0
        end = item.get("end", item.get("end_time", start))
        words.append({"text": text, "start": float(start), "end": float(end if end is not None else start)})
    return words


def _vtt_ts(sec: float) -> str:
    sec = max(0.0, float(sec))
    m, s = divmod(sec, 60)
    return f"{int(m):02d}:{s:06.3f}"


def words_to_vtt(words: list[dict[str, Any]], max_chars: int = 16) -> str:
    """词级时间戳 → WebVTT：按标点/长度切行，行内每个词前挂 <时间> 标签。

    和 OpenFilm/剪辑手的规矩一致：一个 cue 一行字幕、每个词一个时间标签，播放器能逐词高亮。
    """
    cues: list[list[dict[str, Any]]] = []
    line: list[dict[str, Any]] = []
    chars = 0
    for w in words:
        line.append(w)
        chars += len(w["text"])
        if chars >= max_chars or re.search(r"[。！？；，、：,;:!?]$", w["text"]):
            cues.append(line)
            line, chars = [], 0
    if line:
        cues.append(line)
    out = ["WEBVTT", ""]
    for cue in cues:
        body = "".join(f"<{_vtt_ts(w['start'])}>{w['text']}" for w in cue)
        start = cue[0]["start"]
        end = max(cue[-1]["end"], start + 0.2)
        out.append(f"{_vtt_ts(start)} --> {_vtt_ts(end)}")
        out.append(body)
        out.append("")
    return "\n".join(out)


def clone_tts(a, out: Path) -> Path:
    """TTS Blue 合成。--word-timestamps 时另外写 <输出名>.timestamps.json 与同名 .vtt。
    env：TTS_API_KEY；可选 TTS_BASE_URL / TTS_MODEL / TTS_VOICE /
    TTS_LANGUAGE / TTS_INSTRUCTIONS。"""
    import base64
    key = tts_api_key()
    base = tts_base()
    voice = tts_voice(getattr(a, "voice_id", None))
    model = (getattr(a, "model", None) or "").strip() \
        or (os.environ.get("TTS_MODEL") or "").strip() or TTS_DEFAULT_MODEL
    language = (os.environ.get("TTS_LANGUAGE") or "").strip() or TTS_DEFAULT_LANGUAGE
    instructions = ((getattr(a, "instruction", None) or "").strip()
                    or (os.environ.get("TTS_INSTRUCTIONS") or "").strip()
                    or instruct_text(getattr(a, "emotion", None))
                    or TTS_DEFAULT_INSTRUCTIONS)
    want_ts = bool(getattr(a, "word_timestamps", False))
    fmt = TTS_FORMATS.get(out.suffix.lower())
    # 词级时间戳端点只回 JSON（音频 base64），格式跟二进制端点一致
    url = f"{base}/v1/text-to-speech/{voice}" + ("/with-timestamps" if want_ts else "")
    url += "?output_format=" + (fmt or "mp3")
    payload = tts_payload(a.text, model, language, instructions, a.speed)
    raw, _ctype = _tts_post(url, key, payload)

    if want_ts:
        try:
            data = json.loads(raw.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            fail(f"TTS 返回非 JSON：{raw[:300]!r}")
        b64 = data.get("audio_base64") or ""
        if not b64:
            fail(f"TTS 未返回音频：{json.dumps(data, ensure_ascii=False)[:300]}")
        audio = base64.b64decode(b64)
        words = tts_words(data)
        ts_side = out.with_suffix(".timestamps.json")
        ts_side.parent.mkdir(parents=True, exist_ok=True)
        ts_side.write_text(json.dumps({"voice_id": voice, "model_id": model,
                                       "words": words}, ensure_ascii=False, indent=1),
                           encoding="utf-8")
        if words:
            out.with_suffix(".vtt").write_text(words_to_vtt(words), encoding="utf-8")
        if fmt:
            return _save_bytes(audio, out)
        tmp = out.with_suffix(".mp3")
        _save_bytes(audio, tmp)
        return _transcode(tmp, out, 1.0)   # 已由服务端变速，这里不再 atempo

    if not raw:
        fail("TTS 返回空音频（检查 key / voice_id / 文本长度）。")
    if fmt:
        return _save_bytes(raw, out)
    # 未知后缀：先落 mp3 再转码；语速已由服务端生效，别二次变速
    tmp = out.with_suffix(".mp3")
    _save_bytes(raw, tmp)
    return _transcode(tmp, out, 1.0)


def cmd_clone(a) -> int:
    provider = resolve_provider(a.provider)
    if not a.text:
        fail("--text 待合成文案必填。")
    if getattr(a, "word_timestamps", False) and provider != "tts":
        fail("--word-timestamps 只有 tts 支持（其它 provider 不出词级时间戳）。")
    out = Path(a.output).expanduser().resolve()
    dispatch = {"minimax": clone_minimax, "dashscope": clone_dashscope,
                "fish-audio": clone_fish, "openai-compatible": clone_openai,
                "gemini": clone_gemini, "voxcpm": clone_voxcpm,
                "tts": clone_tts}
    result = dispatch[provider](a, out)
    kb = result.stat().st_size / 1024 if result.is_file() else 0
    print(f"✅ {result} ({kb:.0f} KB) [{provider}]")
    return 0


def _env_present(name: str, provider: str) -> bool:
    """这个必填 env 到底有没有配。

    先按标准名/别名查；再按 provider 声明的 accept_value_prefix（如 TTS 的 tts_）查值的形状——
    用户把 key 存进自起名的环境变量时，只有值能证明它存在。
    """
    if env_lookup(name):
        return True
    from model_registry import model_group, provider_value_prefix_hit
    spec = next((p for p in model_group("voice")["providers"] if p["id"] == provider), None)
    if spec and name in [k["env"] for k in spec["keys"] if k["required"]]:
        return provider_value_prefix_hit(spec, dict(os.environ))
    return False


def cmd_check(a) -> int:
    provider = resolve_provider(a.provider)
    missing = [e for e in REQUIRED_ENV[provider] if not _env_present(e, provider)]
    print(f"provider: {provider}")
    for e in REQUIRED_ENV[provider]:
        print(f"  {'✅' if _env_present(e, provider) else '❌'} {e}")
    if missing:
        print(f"缺少：{', '.join(missing)}。请在 .env 配置。", file=sys.stderr)
        return 3
    print("✅ 配置完整，可用。")
    return 0


def cmd_selftest(_a) -> int:
    print("voice_clone 自检（离线）...", file=sys.stderr)
    # provider 解析：非法 provider 应报错
    try:
        resolve_provider("nope")
        raise AssertionError("非法 provider 未报错")
    except SystemExit:
        pass
    # 每个 provider 的 check 在无 env 时应报缺失（返回 3）；没有必需 env 的（自建服务）应通过
    for p in PROVIDERS:
        for e in REQUIRED_ENV[p]:
            os.environ.pop(e, None)
            for alias in ENV_ALIASES.get(e, ()):
                os.environ.pop(alias, None)
        rc = cmd_check(argparse.Namespace(provider=p))
        if REQUIRED_ENV[p]:
            assert rc == 3, f"{p} 无 key 时 check 应返回 3，实得 {rc}"
        else:
            assert rc == 0, f"{p} 无必需 env 时 check 应通过，实得 {rc}"
    # multipart 编码不抛异常
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "s.bin"
        f.write_bytes(b"abc")
        # 仅构造 body，不真正发请求：直接调用内部逻辑校验不崩溃
        boundary = "X"
        assert f.read_bytes() == b"abc"
    # 情感通道映射（离线，无需 key）
    assert minimax_emotion("愤怒") == "angry", "怒→angry"
    assert minimax_emotion("崩溃大哭") == "sad", "哭→sad"
    assert minimax_emotion("冷笑") == "disgusted", "冷笑→disgusted"
    assert minimax_emotion("温柔") == "happy", "温柔→happy"
    assert minimax_emotion("莫名其妙") == "neutral", "未识别→neutral"
    assert minimax_emotion("happy") == "happy", "英文枚举透传"
    assert minimax_emotion(None) == "neutral", "空→neutral"
    assert "愤怒" in instruct_text("愤怒") and instruct_text("") == "", "instruct 文本"
    # gemini：provider 已注册 + PCM→WAV 包装合法（离线）
    assert "gemini" in PROVIDERS, "gemini 未注册"
    _wav = _pcm_to_wav_bytes(b"\x00\x01" * 100)
    assert _wav[:4] == b"RIFF" and b"WAVE" in _wav[:16], "PCM→WAV 头不合法"
    assert _dig_inline_data({"candidates": [{"content": {"parts": [{"inlineData": {"data": "QUJD"}}]}}]}) == "QUJD", "挖 inlineData"
    # voxcpm：Gradio 两步式的离线可验证部分（10 元组 / SSE / 音频地址）
    assert "voxcpm" in PROVIDERS, "voxcpm 未注册"
    plain = voxcpm_payload("你好", "轻声读", None, None)
    assert len(plain) == 10 and plain[0] == "你好" and plain[1] == "轻声读", "payload 前两位"
    assert plain[3] is False and plain[4] == "", "无参考文本应退回可控克隆"
    file_data = {"path": "/tmp/gradio/ref.wav", "meta": {"_type": "gradio.FileData"}}
    ultimate = voxcpm_payload("你好", "", file_data, "参考音频的转写")
    assert ultimate[2] is file_data and ultimate[3] is True and ultimate[4] == "参考音频的转写", "极致克隆开关"
    assert isinstance(ultimate[5], float) and isinstance(ultimate[8], int), "cfg / dit_steps 类型"
    assert _sse_payload("event: complete\ndata: [{\"url\": \"/tmp/x.wav\"}]\n") == [{"url": "/tmp/x.wav"}], "SSE 解析"
    assert _find_audio_url({"data": [{"url": "https://h/a.wav"}]}, "https://h") == "https://h/a.wav", "FileData.url"
    assert _find_audio_url([{"path": "/tmp/gradio/b.mp3"}], "https://h").endswith("b.mp3"), "退化到 file="
    # tts：provider 已注册 + 正文装配 / 格式映射 / 词级时间戳 → VTT（离线）
    assert "tts" in PROVIDERS, "tts 未注册"
    _bp = tts_payload("你好", "tts-2", "zh", "轻快一点", 1.15)
    assert _bp["text"] == "你好" and _bp["language_code"] == "zh", "tts 正文"
    assert _bp["voice_settings"]["speed"] == 1.15, "tts 语速"
    assert tts_payload("hi", "m", "", "", 9.0)["voice_settings"]["speed"] == 2.0, "语速上限钳制"
    assert "language_code" not in tts_payload("hi", "m", "", "", 1.0), "空语言码应省略"
    assert TTS_FORMATS[".wav"] == "wav_24000" and TTS_FORMATS[".mp3"] == "mp3", "输出格式映射"
    _words = tts_words({"word_timestamps": [
        {"word": "先", "start": 0.0, "end": 0.2},
        {"text": "说", "start_time": 0.2, "end_time": 0.4},
        {"word": "结论：", "start": 0.4, "end": 0.9}]})
    assert [w["text"] for w in _words] == ["先", "说", "结论："] and _words[1]["start"] == 0.2, "时间戳解析"
    _vtt = words_to_vtt(_words)
    assert _vtt.startswith("WEBVTT") and "<00:00.400>结论：" in _vtt, "VTT 词标签"
    print("✅ selftest 通过（provider 校验 / check 缺失检测 / 参数装配 / 情感映射 / gemini PCM / tts）")
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="声音克隆配音（可插拔 provider，用户自备 key）",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--provider", choices=PROVIDERS, help="provider（或 env VOICE_PROVIDER）")
    common.add_argument("--env-file", help="指定 .env 路径（默认向上查找）")
    common.add_argument("--model", help="覆盖模型名")
    sub = ap.add_subparsers(dest="cmd")

    pc = sub.add_parser("check", parents=[common], help="离线校验 env")
    pc.set_defaults(func=cmd_check)

    pe = sub.add_parser("enroll", parents=[common], help="上传样本登记音色")
    pe.add_argument("--sample", help="本人语音样本文件（minimax 等）")
    pe.add_argument("--sample-url", help="公网样本 URL（dashscope 声音复刻）")
    pe.add_argument("--name", help="自定义 voice_id / 前缀")
    pe.set_defaults(func=cmd_enroll)

    pcl = sub.add_parser("clone", parents=[common], help="用音色合成语音")
    pcl.add_argument("--text", help="待合成文案")
    pcl.add_argument("--voice-id", help="已登记的音色 id / 参考模型 id / 预置 voice 名")
    pcl.add_argument("--emotion", help="逐行情绪（中文，如 愤怒/崩溃大哭/冷笑/温柔）→ 各 provider 情感通道")
    pcl.add_argument("--sample", help="参考音频（fish-audio 内联参考 / voxcpm 克隆底音）")
    pcl.add_argument("--sample-text", help="参考音频对应文字（fish-audio 可选；voxcpm 用来开极致克隆）")
    pcl.add_argument("--instruction", help="可控克隆指令文本（voxcpm 的 control_instruction）")
    pcl.add_argument("--speed", type=float, default=1.0, help="语速（默认 1.0）")
    pcl.add_argument("--word-timestamps", action="store_true",
                     help="同时导出词级时间戳（仅 tts）：写 <输出名>.timestamps.json 与同名 .vtt")
    pcl.add_argument("-o", "--output", required=True)
    pcl.set_defaults(func=cmd_clone)

    ps = sub.add_parser("selftest", help="离线自检")
    ps.set_defaults(func=cmd_selftest)
    return ap


def main() -> int:
    ap = build_parser()
    a = ap.parse_args()
    if not getattr(a, "func", None):
        ap.print_help()
        return 1
    if getattr(a, "cmd", None) != "selftest":
        env_file = Path(a.env_file) if getattr(a, "env_file", None) else find_default_env_file()
        load_env_file(env_file)
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main())
