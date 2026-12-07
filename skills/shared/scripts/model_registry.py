"""Shared media-model provider metadata for scripts and the Web configuration UI."""
from __future__ import annotations

import argparse
import json
import os
import re
from typing import Any
from pathlib import Path


def _key(env: str, label: str, *, required: bool = True, secret: bool = True,
         aliases: tuple[str, ...] = (), choices: tuple[str, ...] = ()) -> dict[str, Any]:
    return {
        "env": env,
        "label": label,
        "required": required,
        "secret": secret,
        "aliases": aliases,
        "choices": choices,
    }


MODEL_GROUPS: dict[str, dict[str, Any]] = {
    "image": {
        "label": "AI 生图",
        "settings": [],
        "providers": [{
            "id": "openai",
            "name": "OpenAI 兼容 / apimart / 小红书 MaaS",
            "keys": [
                _key("IMG_API_KEY", "API Key", aliases=("OPENAI_API_KEY", "API_KEY")),
                _key("IMG_BASE_URL", "API 根地址", secret=False,
                     aliases=("OPENAI_BASE_URL", "OPENAI_API_BASE", "BASE_URL")),
                _key("IMG_MODEL", "模型", required=False, secret=False),
                _key("IMG_API_KEY_HEADER", "鉴权头名", required=False, secret=False),
                _key("IMG_API_VERSION", "api-version", required=False, secret=False),
                _key("IMG_NO_PROXY", "内网直连（填 1）", required=False, secret=False),
            ],
        }, {
            # AutoDL.Art 推理网关：路径固定 /api/v1/images/generations，鉴权头不带 Bearer，
            # 且会拦中文 prompt（中文先在本地翻译成英文）。
            "id": "autodl",
            "name": "AutoDL.Art 出图网关",
            "keys": [
                _key("AUTODL_IMAGE_TOKEN", "出图 Token", aliases=("AUTODL_ART_TOKEN",)),
                _key("AUTODL_ART_BASE", "网关根地址", required=False, secret=False),
                _key("AUTODL_IMAGE_MODEL", "出图模型", required=False, secret=False),
                _key("AUTODL_IMAGE_SIZE", "默认尺寸", required=False, secret=False),
            ],
        }],
    },
    "video": {
        "label": "AI 视频生成",
        "settings": [
            _key("VIDEO_PROVIDER", "默认视频 provider", required=False, secret=False,
                 choices=("dashscope", "ark", "kling", "openai-compatible", "xhs-maas",
                          "agnes", "zealman-h3")),
            _key("VIDEO_CAPABILITIES_JSON", "模型能力覆盖 JSON", required=False, secret=False),
        ],
        "providers": [
            {
                "id": "dashscope", "name": "阿里通义万相 Wan", "keys": [
                    _key("DASHSCOPE_API_KEY", "DashScope API Key",
                         aliases=("DASHSCOPE_KEY", "ALIYUN_API_KEY")),
                    _key("DASHSCOPE_VIDEO_MODEL", "视频模型", required=False, secret=False,
                         aliases=("DASHSCOPE_MODEL",)),
                    _key("DASHSCOPE_BASE_URL", "根地址", required=False, secret=False),
                ],
            },
            {
                "id": "ark", "name": "火山引擎 Seedance", "keys": [
                    _key("ARK_API_KEY", "Ark API Key",
                         aliases=("VOLCENGINE_API_KEY", "VOLC_ARK_API_KEY")),
                    _key("ARK_MODEL", "视频模型", required=False, secret=False),
                    _key("ARK_BASE_URL", "根地址", required=False, secret=False),
                ],
            },
            {
                "id": "kling", "name": "快手可灵", "keys": [
                    _key("KLING_ACCESS_KEY", "Access Key"),
                    _key("KLING_SECRET_KEY", "Secret Key"),
                    _key("KLING_BASE_URL", "根地址", required=False, secret=False),
                ],
            },
            {
                "id": "openai-compatible", "name": "OpenAI 兼容 /videos", "keys": [
                    _key("VIDEO_API_KEY", "API Key", aliases=("OPENAI_API_KEY", "API_KEY")),
                    _key("VIDEO_BASE_URL", "API 根地址", secret=False,
                         aliases=("OPENAI_BASE_URL", "BASE_URL")),
                    _key("VIDEO_MODEL", "视频模型", required=False, secret=False,
                         aliases=("VIDEO_MODEL_NAME",)),
                ],
            },
            {
                "id": "xhs-maas", "name": "小红书 MaaS（happyhorse）", "keys": [
                    _key("XHS_MAAS_API_KEY", "MaaS api-key"),
                    _key("XHS_MAAS_VIDEO_BASE", "视频端点根地址", required=False, secret=False),
                    _key("XHS_MAAS_T2V_MODEL", "文生视频模型", required=False, secret=False),
                    _key("XHS_MAAS_I2V_MODEL", "图生视频模型", required=False, secret=False),
                    _key("XHS_MAAS_RESOLUTION", "分辨率", required=False, secret=False),
                ],
            },
            {
                "id": "agnes", "name": "Agnes Video", "keys": [
                    _key("AGNES_API_KEY", "Agnes API Key"),
                    _key("AGNES_BASE_URL", "创建端点根地址", required=False, secret=False),
                    _key("AGNES_POLL_BASE", "轮询端点", required=False, secret=False),
                    _key("AGNES_MODEL", "视频模型", required=False, secret=False),
                    _key("AGNES_SIZE", "分辨率", required=False, secret=False),
                ],
            },
            {
                # 云端 ComfyUI：端点来自 ZEALMAN-H3 镜像机的 6008 面板，**每次开机都会变**；
                # 配了 AUTODL_INSTANCE_UUID 就能自动开机取新端点，跑完续命、空闲自动关机。
                "id": "zealman-h3", "name": "云端 ComfyUI（ZEALMAN-H3 面板）",
                # 端点与实例 uuid 二选一：给了端点直接用，只给 uuid 就自动开机取端点
                "requires_any": ("ZEALMAN_H3_BASE", "AUTODL_INSTANCE_UUID"),
                "keys": [
                    _key("ZEALMAN_H3_BASE", "面板端点（开机后刷新）", required=False, secret=False),
                    _key("ZEALMAN_WORKFLOW_ID", "默认工作流", required=False, secret=False),
                    _key("ZEALMAN_INPUT_JSON",
                         "额外输入 JSON（时长/比例等键名随工作流变）", required=False, secret=False),
                    _key("AUTODL_INSTANCE_UUID", "AutoDL 实例 uuid（自动开机/关机）",
                         required=False, secret=False),
                    _key("AUTODL_ART_TOKEN", "AutoDL Token（开机用）", required=False),
                    _key("AUTODL_IDLE_MINUTES", "空闲多少分钟自动关机",
                         required=False, secret=False),
                ],
            },
        ],
    },
    "music": {
        "label": "AI 音乐 / BGM",
        "settings": [
            _key("MUSIC_PROVIDER", "默认音乐 provider", required=False, secret=False,
                 choices=("dashscope", "suno-compatible")),
        ],
        "providers": [
            {
                "id": "dashscope", "name": "阿里 DashScope", "keys": [
                    _key("DASHSCOPE_API_KEY", "DashScope API Key",
                         aliases=("DASHSCOPE_KEY", "ALIYUN_API_KEY")),
                    _key("DASHSCOPE_MUSIC_MODEL", "音乐模型", required=False, secret=False,
                         aliases=("DASHSCOPE_MODEL",)),
                    _key("DASHSCOPE_BASE_URL", "根地址", required=False, secret=False),
                ],
            },
            {
                "id": "suno-compatible", "name": "Suno 类第三方 API", "keys": [
                    _key("MUSIC_API_KEY", "API Key", aliases=("SUNO_API_KEY", "API_KEY")),
                    _key("MUSIC_BASE_URL", "API 根地址", secret=False,
                         aliases=("SUNO_BASE_URL", "BASE_URL")),
                    _key("MUSIC_MODEL", "音乐模型", required=False, secret=False),
                ],
            },
        ],
    },
    "voice": {
        "label": "云端语音 / 声音克隆",
        "settings": [
            _key("VOICE_PROVIDER", "默认语音 provider", required=False, secret=False,
                 choices=("dashscope", "minimax", "fish-audio", "openai-compatible",
                          "gemini", "voxcpm", "tts")),
            _key("VOICE_NARRATOR_VOICE_ID", "默认旁白 voice-id", required=False, secret=False),
        ],
        "providers": [
            {
                "id": "dashscope", "name": "阿里 CosyVoice", "keys": [
                    _key("DASHSCOPE_API_KEY", "DashScope API Key",
                         aliases=("DASHSCOPE_KEY", "ALIYUN_API_KEY")),
                    _key("DASHSCOPE_TTS_MODEL", "TTS 模型", required=False, secret=False),
                    _key("DASHSCOPE_BASE_URL", "根地址", required=False, secret=False),
                ],
            },
            {
                "id": "minimax", "name": "MiniMax", "keys": [
                    _key("MINIMAX_API_KEY", "API Key"),
                    _key("MINIMAX_GROUP_ID", "Group ID", secret=False),
                    _key("MINIMAX_MODEL", "TTS 模型", required=False, secret=False),
                    _key("MINIMAX_BASE_URL", "根地址", required=False, secret=False),
                ],
            },
            {
                "id": "fish-audio", "name": "Fish Audio", "keys": [
                    _key("FISH_API_KEY", "API Key"),
                    _key("FISH_BASE_URL", "根地址", required=False, secret=False),
                ],
            },
            {
                "id": "openai-compatible", "name": "OpenAI 兼容 /audio/speech", "keys": [
                    _key("VOICE_API_KEY", "API Key", aliases=("OPENAI_API_KEY", "API_KEY")),
                    _key("VOICE_BASE_URL", "API 根地址", secret=False,
                         aliases=("OPENAI_BASE_URL", "BASE_URL")),
                    _key("VOICE_MODEL", "TTS 模型", required=False, secret=False),
                    _key("VOICE_INSTRUCT_MODE", "情感指令模式", required=False, secret=False,
                         choices=("field", "inline")),
                    _key("VOICE_INSTRUCT_DELIM", "内联指令分隔符", required=False, secret=False),
                ],
            },
            {
                "id": "gemini", "name": "Google Gemini TTS", "keys": [
                    _key("GEMINI_API_KEY", "Gemini API Key",
                         aliases=("GOOGLE_API_KEY", "GOOGLE_GENAI_API_KEY")),
                    _key("GEMINI_TTS_MODEL", "TTS 模型", required=False, secret=False),
                    _key("GEMINI_VOICE", "预置音色", required=False, secret=False),
                    _key("GEMINI_BASE_URL", "根地址", required=False, secret=False),
                    _key("GEMINI_TTS_RATE", "采样率", required=False, secret=False),
                ],
            },
            {
                # 自建 Gradio 服务，走 gradio_api/call 两步式 + SSE，本身不需要 API key；
                # 只需要根地址，默认指向官方公网实例。
                "id": "voxcpm", "name": "VoxCPM（Gradio 自建/托管）", "keys": [
                    _key("VOXCPM_BASE", "Gradio 根地址", required=False, secret=False),
                    _key("VOXCPM_USER_ID", "user_id（服务端分桶用）", required=False, secret=False),
                    _key("VOXCPM_CFG", "cfg_value（贴合参考音色强度）", required=False, secret=False),
                    _key("VOXCPM_INSECURE_TLS", "跳过证书校验（内网自签证书填 1）",
                         required=False, secret=False),
                ],
            },
            {
                # TTS Blue（tts-2）：预置/自建 voice_id 直接用，不用 enroll；
                # 中文「大肥鱼·机灵版」等音色现成，另带词级时间戳（可直接出 VTT）。
                # key 形如 key-xxx：就算存进自起名的环境变量，也按值前缀认出来。
                "id": "tts", "name": "TTS Blue TTS",
                "accept_value_prefix": "tts_",
                "keys": [
                    _key("TTS_API_KEY", "TTS API Key",
                         aliases=("TTS_FALLBACK_API_KEY", "TTS_FALLBACK_KEY", "TTS_ALT_KEY")),
                    _key("TTS_BASE_URL", "API 根地址", required=False, secret=False,
                         aliases=("TTS_API_BASE",)),
                    _key("TTS_MODEL", "TTS 模型", required=False, secret=False,
                         aliases=("TTS_ALT_MODEL",)),
                    _key("TTS_VOICE", "默认音色 voice_id", required=False, secret=False,
                         aliases=("TTS_VOICE_ID",)),
                    _key("TTS_LANGUAGE", "语言码（zh / en）", required=False, secret=False),
                    _key("TTS_INSTRUCTIONS", "默认表演指令", required=False, secret=False),
                ],
            },
        ],
    },
}


def model_group(name: str) -> dict[str, Any]:
    return MODEL_GROUPS[name]


def provider_ids(group: str) -> tuple[str, ...]:
    return tuple(provider["id"] for provider in MODEL_GROUPS[group]["providers"])


def provider_required_env(group: str) -> dict[str, tuple[tuple[str, bool], ...]]:
    return {
        provider["id"]: tuple((key["env"], bool(key["required"])) for key in provider["keys"])
        for provider in MODEL_GROUPS[group]["providers"]
    }


def env_aliases(group: str) -> dict[str, tuple[str, ...]]:
    aliases: dict[str, tuple[str, ...]] = {}
    spec = MODEL_GROUPS[group]
    for key in [*spec.get("settings", []),
                *(key for provider in spec["providers"] for key in provider["keys"])]:
        if key.get("aliases"):
            aliases[key["env"]] = tuple(key["aliases"])
    return aliases


_PLACEHOLDER_RE = re.compile(r"replace_me|your[-_]?api[-_]?key|xxx|^\.{3}$|^<.*>$", re.I)


def read_env_file(path: Path | None = None) -> dict[str, str]:
    """Read KEY=value without evaluating shell syntax; process env takes precedence."""
    if path is None:
        for directory in (Path.cwd(), *Path.cwd().parents):
            candidate = directory / ".env"
            if candidate.is_file():
                path = candidate
                break
    values: dict[str, str] = {}
    if path and path.is_file():
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            values[key.strip()] = value
    values.update({key: value for key, value in os.environ.items() if value})
    return values


def _configured_value(key: dict[str, Any], env: dict[str, str]) -> str:
    for name in (key["env"], *key.get("aliases", ())):
        value = str(env.get(name, "")).strip()
        if value and not _PLACEHOLDER_RE.search(value):
            return value
    return ""


def provider_value_prefix_hit(provider: dict[str, Any], env: dict[str, str]) -> bool:
    """provider 声明了 accept_value_prefix 时，按「值的前缀」兜底认 key。

    有人把 key 存进自己顺手起名的环境变量（名字不叫 TTS_API_KEY），只看变量名会误判成
    「未配置」，面板和技能链路就白配一场；值的形状（tts_…）才是真正可验证的证据。
    """
    prefix = provider.get("accept_value_prefix") or ""
    if not prefix:
        return False
    return any(str(value).strip().startswith(prefix) for value in env.values())


def configured_providers(group: str, env: dict[str, str]) -> list[dict[str, Any]]:
    """Return usable providers and non-secret model names without exposing credentials."""
    configured = []
    for provider in MODEL_GROUPS[group]["providers"]:
        required = [key for key in provider["keys"] if key["required"]]
        if not all(_configured_value(key, env) for key in required):
            # 变量名对不上，但值形状对得上（accept_value_prefix）也算配置好
            if not provider_value_prefix_hit(provider, env):
                continue
        # requires_any：没有「必填键」但至少要有其中一个（如云端 ComfyUI 的端点 **或** 实例 uuid）。
        # 没有这条，全部字段可选的 provider 会永远算「已配置」，把跑不起来的渠道推给 Agent。
        needs_any = provider.get("requires_any") or ()
        if needs_any and not any((env.get(name) or "").strip() for name in needs_any):
            continue
        models = {
            key["env"]: _configured_value(key, env)
            for key in provider["keys"]
            if not key["secret"] and "MODEL" in key["env"] and _configured_value(key, env)
        }
        configured.append({"id": provider["id"], "name": provider["name"], "models": models})
    return configured


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="查询已配置的媒体模型 provider（不输出密钥）")
    sub = parser.add_subparsers(dest="command", required=True)
    configured = sub.add_parser("configured", help="列出必填凭证已齐全的 provider")
    configured.add_argument("--group", required=True, choices=tuple(MODEL_GROUPS))
    configured.add_argument("--env-file", type=Path)
    args = parser.parse_args(argv)
    providers = configured_providers(args.group, read_env_file(args.env_file))
    print(json.dumps({"group": args.group, "count": len(providers), "configured": providers},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
