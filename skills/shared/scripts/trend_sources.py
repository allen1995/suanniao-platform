#!/usr/bin/env python3
"""trend_sources.py — 自定义数据源注册表 + AI 判定 / 归一化 / 打分层。

设计意图：热点采集不能只有「一句 prompt 让 agent 去 web_fetch」。这个脚本把
**源**变成可编排的一等公民：

    注册表                  outputs/_sources/sources.json（Schema 版本号 + 源数组）
    kind=ego                调同目录 ego_trends.py（ego 浏览器跑国内五渠道）
    kind=http               任意 JSON API（标准库 urllib，零依赖）
    kind=file               本地落盘 JSON / JSONL / CSV

抓回来的东西一律走 `normalize()` 落成统一行协议，之后的 AI 判定、跨源去重、
打分、排序全部与源无关 —— 这套协议和判定词表是从 autosocial
`pipeline/lib/sources/__init__.py` 原样移植的，别再发明一套。

统一行协议（dict）：
    source      来源 id（ego 渠道用渠道名，其它用注册表 id）
    title       标题原文
    url         可打开的链接
    raw_heat    原始热度（播放/热度值/点赞），不可比，仅供追溯
    pub         发布时间 ISO8601 或 ""（决定能不能算增长速率）
    author      作者/账号
    kw          命中的强关键词 + 实体词
    entity      命中的实体词（人/公司/产品）
    weak        命中的弱词（芯片/GPU/算力…），只做加权参考
    is_ai       是否 AI 选题
    extra       源私有字段（原样保留，便于二次挖掘）

注册表 JSON Schema（v2）：
    {
      "schema_version": 2,               # 整数，破坏性变更才 +1
      "updated_at": "ISO8601",
      "sources": [
        {
          "id": "ego-cn",                # ^[A-Za-z0-9][A-Za-z0-9._-]{0,47}$
          "kind": "ego|http|file",
          "label": "人读名称",
          "enabled": true,
          "group": "cn-hot",             # 槽位：同组互为备份（缺省 = 源 id）
          "role": "primary|backup",      # 组内角色（缺省 primary）
          "priority": 10,                # 组内顺序，小的先试（缺省 100）
          "added_at": "ISO8601",
          "builtin": true,               # 仅在预置源上出现；可禁用不可删
          "params": { ... },             # kind 相关，见下
          "last": {                      # 可选，最近一次运行结果（自动写）
            "at": "ISO8601", "ok": true, "count": 87, "error": ""
          }
        }
      ]
    }

    v1（没有 group/role/priority）的旧文件在 `load_registry()` 里**原地升级**：
    内置源按 BUILTIN_SOURCES 的槽位定义补，自定义源按缺省补，params/last/enabled
    原样保留，自定义源一条不丢。

    params / kind=ego   channels:[str] keywords:[str] xhs_kw:str timeout:int
                        cache:bool exe:str
    params / kind=http  url:str 或 urls:{channel:url}  items_path:"data.list"
                        title_key url_key heat_key author_key（支持点号路径）
                        headers:{k:v} timeout:int
    params / kind=file  path:str format:"json|jsonl|csv"
                        items_path title_key url_key heat_key author_key

采集编排（collect 默认语义）：
    以 group 为单位。组内先跑 role=primary（priority 升序），该组累计成功行数
    ≥ --min-rows 就**不再跑备源**；不够（报错/0 条/少于 min-rows）才按 priority
    试 role=backup，直到够或全试完。整组失败只进 errors，不中断其它组。
    报告体：{"groups": {"cn-hot": {"used","tried","fallback","rows"}}}
    每行 extra.via = "<group>:<source_id>:<role>"，一眼看出是谁给的。

用法：
    trend_sources.py list
    trend_sources.py add --id my-x --kind http --label "某榜单" --url https://… --items-path data
    trend_sources.py add --id my-back --kind http --group cn-hot --role backup --priority 30 …
    trend_sources.py remove --id my-x
    trend_sources.py test --id my-x --limit 5
    trend_sources.py collect --ids ego-cn --keywords AI,大模型 --limit 20
    trend_sources.py collect --min-rows 5            # 主源不够 5 条就降级
    trend_sources.py collect --no-fallback           # 退回旧行为：全都跑
    trend_sources.py selftest
"""
from __future__ import annotations

import argparse
import copy
import csv
import importlib
import importlib.util
import io
import json
import math
import re
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:  # 供 `from output_paths import …` 与同目录 import 使用
    sys.path.insert(0, str(_SCRIPT_DIR))

try:  # 输出路径规约（outputs/ 下的写入必须过它）
    from output_paths import OUTPUTS_DIR, validate_output_path
except Exception:  # noqa: BLE001 —— 脱离 Easel 仓库运行（例如临时目录里的冒烟）时降级
    OUTPUTS_DIR = Path.cwd() / "outputs"

    def validate_output_path(value: Any, **_kw: Any) -> Path:  # type: ignore[misc]
        return Path(value)


# ---------------------------------------------------------------- 渠道权重

#: 来源可信度/适配度权重。头条给 1.00 是因为它按热度排序、国内口径最齐；
#: 注册表里的自定义源没有专门权重时按 0.75 兜底（score_row 里）。
SOURCE_WEIGHT: dict[str, float] = {
    "youtube": 1.00,
    "douyin": 0.95,
    "bilibili": 0.90,
    "xiaohongshu": 0.88,
    "weibo": 0.85,
    "zhihu": 0.80,
    "toutiao": 1.00,
    "manual": 0.50,
}


# ---------------------------------------------------------------- AI 判定

#: 强关键词。命中任意一个即判为 AI 选题。
#: 注意 "AI" / "LLM" / "GPT" 这类短词必须走词边界，
#: 否则 TRAILER、MAIL、DETAILS 都会被当成 AI。
STRONG_KW = [
    "AI", "AIGC", "人工智能", "大模型", "智能体", "Agent", "GPT", "ChatGPT",
    "Claude", "Gemini", "DeepSeek", "豆包", "通义", "文心", "混元", "Kimi",
    "Sora", "文生视频", "文生图", "多模态", "大语言模型", "生成式", "数字人",
    "AI绘画", "AI视频", "AI编程", "提示词", "OpenAI", "Anthropic",
    "Midjourney", "LLM", "机器学习", "深度学习", "神经网络", "具身智能",
    "世界模型", "智算", "算力", "AGI", "AI agent", "copilot", "hugging face",
    "stable diffusion", "nvidia", "英伟达", "机器人", "自动驾驶",
]

#: 实体词：人 / 公司 / 产品。标题里出现这些说明话题绕不开 AI，
#: 关键词表漏掉时靠它兜住（例如 "Sam Altman is mad your PC…"）。
ENTITY_KW = [
    "Sam Altman", "Altman", "Jensen Huang", "黄仁勋", "Demis Hassabis",
    "Dario Amodei", "Mira Murati", "Yann LeCun", "李飞飞", "Ilya Sutskever",
    "DeepMind", "xAI", "Grok", "Qwen", "Mistral", "Llama", "Phi-3",
    "Stable Diffusion", "Flux", "Runway", "Pika", "ElevenLabs", "Suno",
    "Perplexity", "Cursor", "Copilot", "Hugging Face", "Groq", "Cerebras",
    "月之暗面", "智谱", "百川", "商汤", "讯飞", "阶跃", "MiniMax",
    "宇树", "优必选", "Figure 01", "Tesla Optimus", "算力中心",
]

WEAK_KW = ["芯片", "GPU", "数据中心", "算法", "科技", "编程", "开源"]

#: 权威信源：AI 媒体、深度测评、官方账号。
#: 命中这些频道的选题更适合做资讯/解读类内容，不只是梗视频。
AUTHORITY = {
    # 官方 / 一手
    "openai", "anthropic", "google deepmind", "deepmind", "nvidia", "microsoft",
    "meta ai", "tesla", "deepseek", "mistral ai", "hugging face", "runway",
    "elevenlabs", "perplexity", "cursor", "github", "veritasium",
    # 科技媒体
    "the verge", "techcrunch", "wired", "ars technica", "engadget", "the future",
    "bloomberg technology", "cnbc", "the wall street journal", "financial times",
    "mit technology review", "ieee spectrum", "bbc news", "reuters",
    # AI 垂直博主 / 测评
    "matt wolfe", "matthew berman", "ai explained", "the a.i. advantage",
    "lex fridman", "yannic kilcher", "bycloud", "aiexplained", "two minute papers",
    "marques brownlee", "mkbhd", "linus tech tips", "fireship", "jeff su",
    "ai jason", "wes roth", "david shapiro", "all-about-ai", "the a.i. daily",
    # 中文
    "机器之心", "量子位", "新智元", "36氪", "极客公园", "差评", "影视飓风",
    "老师好我叫何同学", "罗翔说刑法", "李沐", "跟李沐学ai", "自己动手写",
}

#: 内容形态对选题价值的加成。60 秒以内的 Shorts 播放量虚高，
#: 但不适合做资讯解读类选题，所以要压权重而不是直接丢掉。
FORM_BONUS = {"short": -0.12, "mid": 0.0, "long": 0.03}


def _compile(kw: str) -> re.Pattern[str]:
    """ASCII 词走边界匹配；中文词走子串匹配。

    边界用 (?<![A-Za-z0-9])…(?![A-Za-z0-9]) 而不是 \\b，
    因为 "AI芯片"、"AI-powered" 里的 AI 后面紧跟中文或连字符，
    \\b 在中文上不可靠。
    """
    if kw.isascii():
        return re.compile(r"(?<![A-Za-z0-9])" + re.escape(kw) + r"(?![A-Za-z0-9])", re.I)
    return re.compile(re.escape(kw))


#: 否定式：标题里明确说「不是 AI」「不用 AI」的，不该算 AI 选题。
#: 只在「AI 是唯一命中词」时生效，避免误伤 "No AI without regulation" 这类讨论。
#: （"不是/并非/绝非" 是在上游词表基础上补的中文否定式。）
_NEG_AI = re.compile(
    r"(?:not|no|non|without|zero)\s*[-–]?\s*(?:ai|a\.i\.)"
    r"|非\s*ai|无\s*ai|不用\s*ai|不靠\s*ai|不是\s*ai|并非\s*ai|绝非\s*ai",
    re.I,
)

_STRONG_PAT = [(kw, _compile(kw)) for kw in STRONG_KW]
_ENTITY_PAT = [(kw, _compile(kw)) for kw in ENTITY_KW]
_WEAK_PAT = [(kw, _compile(kw)) for kw in WEAK_KW]


def match_ai(text: str) -> dict[str, Any]:
    """返回命中的强关键词/实体词/弱词。强命中或实体命中都算 AI 选题。"""
    t = str(text or "")
    if not t:
        return {"strong": [], "entity": [], "weak": [], "is_ai": False}
    strong = [kw for kw, p in _STRONG_PAT if p.search(t)]
    entity = [kw for kw, p in _ENTITY_PAT if p.search(t)]
    weak = [kw for kw, p in _WEAK_PAT if p.search(t)]
    # 词表里有重复项（Claude/Claude AI、Copilot/copilot），去重保序
    strong = list(dict.fromkeys(strong))
    entity = list(dict.fromkeys(entity))

    is_ai = bool(strong or entity)
    # "(Not Tesla / Not AI)" 这种标题，AI 只是被否定的词，不是话题
    if is_ai and strong == ["AI"] and not entity and _NEG_AI.search(t):
        is_ai = False

    return {"strong": strong, "entity": entity, "weak": weak, "is_ai": is_ai}


# ---------------------------------------------------------------- 归一化


def normalize(
    source: str,
    title: str,
    *,
    url: str = "",
    raw_heat: float = 0.0,
    pub: str = "",
    author: str = "",
    extra: dict | None = None,
    kw: list[str] | None = None,
) -> dict[str, Any]:
    """统一行协议。所有 kind 抓回来的条目都要过这里再往下游走。"""
    m = match_ai(f"{title} {author}")
    hits = list(dict.fromkeys(list(kw or []) + m["strong"] + m["entity"]))
    return {
        "source": source,
        "title": str(title or "").strip()[:300],
        "url": str(url or "")[:800],
        "raw_heat": float(raw_heat or 0),
        "pub": str(pub or ""),
        "author": str(author or "")[:120],
        "kw": hits,
        "entity": m["entity"],
        "weak": m["weak"],
        "is_ai": bool(m["is_ai"]),
        "extra": extra or {},
    }


# ---------------------------------------------------------------- 打分


def heat_norm(values: list[float]) -> Callable[[float], float]:
    """对数归一。各源热度量级差两个数量级（播放 vs 热度值 vs 点赞），
    直接线性归一会把小源全压成 0，所以统一走 log1p。"""
    mx = max((v for v in values if v > 0), default=0.0)
    top = math.log1p(mx) if mx else 0.0

    def f(v: float) -> float:
        if not top or not v or v <= 0:
            return 0.0
        return math.log1p(v) / top

    return f


def score_row(row: dict, heat_fn: Callable[[float], float],
              vel_fn: Callable[[float], float], cover: int = 1) -> float:
    """0~100 分。四个维度：绝对热度 / 增长速度 / 来源权重 / 跨源覆盖。"""
    w = SOURCE_WEIGHT.get(row["source"], 0.75)
    h = heat_fn(row.get("raw_heat") or 0)
    v = vel_fn((row.get("extra") or {}).get("velocity") or 0)
    cover_n = min(cover, 3) / 3
    ai_bonus = 0.10 if row.get("is_ai") else 0.0
    t = row.get("title") or ""
    len_pen = 0.12 if (len(t) > 48 or len(t) < 6) else 0.0
    return round(100 * max(0.0, 0.40 * h + 0.25 * v + 0.20 * w + 0.15 * cover_n
                           + ai_bonus - len_pen), 2)


def content_form(title: str, duration_s: float) -> str:
    """内容形态：short(<61s) / mid(61~600s) / long(>600s)。"""
    if re.search(r"#shorts?\b|#fyp\b|#viral\b|#reels?\b", str(title or ""), re.I):
        return "short"
    d = float(duration_s or 0)
    if not d:
        return "mid"
    if d <= 61:
        return "short"
    return "long" if d > 600 else "mid"


def is_authority(author: str) -> bool:
    a = str(author or "").strip().lower()
    if not a:
        return False
    if a in AUTHORITY:
        return True
    return any(a.startswith(x) or x in a for x in AUTHORITY if len(x) > 4)


# ---------------------------------------------------------------- 注册表

SCHEMA_VERSION = 2  # v2 起每个源带 group/role/priority（主备编排），旧文件原地升级
REGISTRY_FILENAME = "sources.json"
SOURCES_DIRNAME = "_sources"
KINDS = ("ego", "http", "file")
#: 主备角色。primary 先跑，凑不够 min_rows 才轮到 backup。
ROLES = ("primary", "backup")
#: 没写 priority 时的缺省值（同组内小的先试）。
DEFAULT_PRIORITY = 100
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,47}$")

#: 测试注入点：设置后所有注册表读写都走这个文件（monkeypatch 用，别写死）。
REGISTRY_PATH: Path | None = None

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/156.0.0.0 Safari/537.36")

#: 内置预置源。首次写注册表时落盘；可禁用，不可删。
#: 国内热榜是一个「槽位」（group=cn-hot）：ego 主源先跑，拿不到才降级到 60s 备源。
BUILTIN_SOURCES: list[dict[str, Any]] = [
    {
        "id": "ego-cn",
        "kind": "ego",
        "label": "ego 浏览器 · 国内五渠道（微博/头条/B站/抖音/小红书）",
        "enabled": True,
        "builtin": True,
        "group": "cn-hot",
        "role": "primary",
        "priority": 10,
        "params": {
            "channels": ["weibo", "toutiao", "bilibili", "douyin", "xiaohongshu"],
            "keywords": ["AI", "人工智能", "大模型", "AI副业"],
            "xhs_kw": "AI",
            "timeout": 300,
            "cache": True,
        },
    },
    {
        "id": "xxapi-hot",
        "kind": "http",
        "label": "xxapi · 微博热榜镜像（第三方，与 60s 不同基建）",
        "enabled": True,
        "builtin": True,
        "group": "cn-hot",
        "role": "backup",
        "priority": 20,
        "params": {
            # 只挂实测「返回对象数组」的端点：xxapi 的 /api/bilibilihot 给的是纯标题字符串、
            # 没有 url，套 key 映射没意义，宁可不接（要 B 站热榜请让主源 ego-cn 去拿）。
            "urls": {"weibo": "https://v2.xxapi.cn/api/weibohot"},
            "items_path": "data",
            "title_key": "title",
            "url_key": "url",
            "heat_key": "hot",
            "headers": {"User-Agent": UA, "Accept": "application/json"},
            "timeout": 12,
        },
    },
    {
        "id": "60s",
        "kind": "http",
        "label": "60s API · 中文社媒热榜（公益源，v2 路径）",
        "enabled": True,
        "builtin": True,
        "group": "cn-hot",
        "role": "backup",
        "priority": 30,
        "params": {
            # 同一个源按渠道给 url，抓回来逐条打 channel 标记
            "urls": {
                "weibo": "https://60s.viki.moe/v2/weibo",
                "douyin": "https://60s.viki.moe/v2/douyin",
                "zhihu": "https://60s.viki.moe/v2/zhihu",
                "toutiao": "https://60s.viki.moe/v2/toutiao",
                "xiaohongshu": "https://60s.viki.moe/v2/rednote",
                "ai-news": "https://60s.viki.moe/v2/ai-news",
                "it-news": "https://60s.viki.moe/v2/it-news",
            },
            "items_path": "data",
            "title_key": "title",
            "url_key": "url",
            "heat_key": "hot",
            "author_key": "author",
            "headers": {"User-Agent": UA, "Accept": "application/json"},
            "timeout": 12,
        },
    },
]


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def sources_dir() -> Path:
    return Path(OUTPUTS_DIR) / SOURCES_DIRNAME


def registry_file() -> Path:
    """注册表落盘位置：默认 outputs/_sources/sources.json，测试可覆盖。"""
    return Path(REGISTRY_PATH) if REGISTRY_PATH else sources_dir() / REGISTRY_FILENAME


def default_registry() -> dict[str, Any]:
    now = _now()
    sources = []
    for builtin in BUILTIN_SOURCES:
        item = dict(copy.deepcopy(builtin), added_at=now)
        _apply_source_defaults(item, builtin)
        sources.append(item)
    return {"schema_version": SCHEMA_VERSION, "updated_at": now, "sources": sources}


def save_registry(registry: dict[str, Any], path: str | Path | None = None) -> Path:
    """写注册表（UTF-8 无 BOM）。父目录自动创建。"""
    target = Path(path) if path else registry_file()
    registry["schema_version"] = SCHEMA_VERSION
    registry["updated_at"] = _now()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(registry, ensure_ascii=False, indent=2) + "\n",
                      encoding="utf-8")
    return target


def _group_of(src: dict) -> str:
    """源所属的「槽位」。缺省就是源自己的 id（一源一组，行为等同旧的并列）。"""
    return str(src.get("group") or src.get("id") or "")


def _role_of(src: dict) -> str:
    role = str(src.get("role") or "primary")
    return role if role in ROLES else "primary"


def _priority_of(src: dict) -> int:
    try:
        return int(src.get("priority"))
    except (TypeError, ValueError):
        return DEFAULT_PRIORITY


def _apply_source_defaults(src: dict, spec: dict | None = None) -> bool:
    """补齐 group / role / priority 三个字段，返回是否改动过。

    `spec` 是内置源的定义：v1 注册表升级时，内置源按它补值（cn-hot / primary /
    10 这种），自定义源按通用缺省补（group=自身 id、role=primary、priority=100）。
    只补缺的字段 —— 已有 params / last / enabled 一律不碰。
    """
    changed = False
    spec = spec or {}
    sid = str(src.get("id") or "")

    if not str(src.get("group") or "").strip():
        src["group"] = str(spec.get("group") or sid)
        changed = True

    if str(src.get("role") or "") not in ROLES:
        src["role"] = str(spec.get("role") or "primary")
        changed = True

    pri = src.get("priority")
    if isinstance(pri, bool) or not isinstance(pri, int):
        new_pri = DEFAULT_PRIORITY
        if isinstance(spec.get("priority"), int) and not isinstance(spec.get("priority"), bool):
            new_pri = int(spec["priority"])
        else:
            try:
                new_pri = int(str(pri).strip())
            except (TypeError, ValueError):
                new_pri = DEFAULT_PRIORITY
        src["priority"] = new_pri
        changed = True
    return changed


def load_registry(path: str | Path | None = None) -> dict[str, Any]:
    """读注册表；不存在/坏文件就重建（内置源补齐，用户禁用状态保留）。

    v1 以前的注册表（没有 group/role/priority）在这里**原地升级**：
    内置源按 BUILTIN_SOURCES 的槽位定义补主备字段，自定义源按通用缺省补，
    params / last / enabled / added_at 原样保留，绝不丢用户自定义源。
    """
    target = Path(path) if path else registry_file()
    registry: dict[str, Any] | None = None
    if target.is_file():
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and isinstance(raw.get("sources"), list):
                registry = raw
        except (OSError, ValueError):
            registry = None  # 坏文件不阻断采集，重建一份
    if registry is None:
        registry = default_registry()
        save_registry(registry, target)
        return registry

    builtin_by_id = {str(b["id"]): b for b in BUILTIN_SOURCES}
    have: set[str] = set()
    changed = False

    # 已有的源：补 group/role/priority（内置源用内置定义补，其它用缺省补）
    for src in registry["sources"]:
        if not isinstance(src, dict):
            continue
        sid = str(src.get("id") or "")
        have.add(sid)
        changed |= _apply_source_defaults(src, builtin_by_id.get(sid))
        # 内置源的「槽位拓扑」（group/role/priority）归代码所有：代码里调了降级顺序，
        # 老注册表要跟着走，否则会出现「代码写 30、注册表还是 20」的错位（实测踩过）。
        # params / enabled / last / label / added_at 仍然归用户，不覆盖。
        slot = builtin_by_id.get(sid)
        if slot is not None:
            for key in ("group", "role", "priority"):
                want = slot.get(key)
                if want is not None and src.get(key) != want:
                    src[key] = want
                    changed = True

    # 内置源补齐（可禁用不可删；缺了才补，补的时候按内置定义带上主备字段）
    for builtin in BUILTIN_SOURCES:
        if builtin["id"] in have:
            continue
        item = dict(copy.deepcopy(builtin), added_at=_now())
        _apply_source_defaults(item, builtin)
        registry["sources"].append(item)
        changed = True

    if registry.get("schema_version") != SCHEMA_VERSION or changed:
        save_registry(registry, target)
    return registry


def get_source(source_id: str, registry: dict[str, Any] | None = None) -> dict[str, Any]:
    """按 id 取一个源，取不到抛 ValueError。"""
    reg = registry or load_registry()
    for src in reg.get("sources") or []:
        if isinstance(src, dict) and str(src.get("id")) == str(source_id):
            return src
    raise ValueError(f"数据源不存在：{source_id}")


def list_sources(only_enabled: bool = False,
                 registry: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    reg = registry or load_registry()
    out = [s for s in reg.get("sources") or [] if isinstance(s, dict)]
    if only_enabled:
        out = [s for s in out if s.get("enabled", True)]
    return out


def _clean_params(kind: str, params: Any) -> dict[str, Any]:
    """把参数整理成注册表里的规范形态（列表/布尔/数值都不留字符串）。"""
    if params is None:
        return {}
    if isinstance(params, str):
        params = json.loads(params or "{}")
    if not isinstance(params, dict):
        raise ValueError("params 必须是 JSON 对象")
    clean: dict[str, Any] = dict(params)
    if kind == "ego":
        if "channels" in clean:
            clean["channels"] = _as_list(clean["channels"])
        if "keywords" in clean:
            clean["keywords"] = _as_list(clean["keywords"])
        if "timeout" in clean:
            clean["timeout"] = int(clean["timeout"] or 300)
        if "cache" in clean:
            clean["cache"] = bool(clean["cache"])
    if kind in ("http", "file"):
        if "timeout" in clean:
            clean["timeout"] = int(clean["timeout"] or 20)
        if "headers" in clean:
            hdrs = clean["headers"] or {}
            if isinstance(hdrs, list):  # ["k: v", …] 也接受
                hdrs = dict(_split_header(h) for h in hdrs)
            clean["headers"] = {str(k): str(v) for k, v in dict(hdrs).items()}
    return clean


def add_source(spec: dict[str, Any], path: str | Path | None = None) -> dict[str, Any]:
    """新增自定义源。内置源 id 不允许被覆盖。"""
    if not isinstance(spec, dict):
        raise ValueError("spec 必须是 JSON 对象")
    sid = str(spec.get("id") or "").strip()
    if not _ID_RE.match(sid):
        raise ValueError(f"id 不合法（字母数字开头，允许 . _ -，最长 48）：{sid or '(空)'}")
    kind = str(spec.get("kind") or "").strip()
    if kind not in KINDS:
        raise ValueError(f"kind 必须是 {'/'.join(KINDS)}：{kind or '(空)'}")
    label = str(spec.get("label") or "").strip() or sid
    params = _clean_params(kind, spec.get("params"))
    if kind == "http" and not (params.get("url") or params.get("urls")):
        raise ValueError("http 源需要 params.url 或 params.urls")
    if kind == "file" and not params.get("path"):
        raise ValueError("file 源需要 params.path")

    group = str(spec.get("group") or sid).strip() or sid
    role = str(spec.get("role") or "primary").strip() or "primary"
    if role not in ROLES:
        raise ValueError(f"role 必须是 {'/'.join(ROLES)}：{role}")
    priority = spec.get("priority", DEFAULT_PRIORITY)
    try:
        priority = int(priority)
    except (TypeError, ValueError):
        raise ValueError(f"priority 必须是整数：{priority!r}") from None

    registry = load_registry(path)
    for src in registry["sources"]:
        if str((src or {}).get("id")) == sid:
            raise ValueError(f"数据源已存在（内置源不可覆盖，先 remove 再 add）：{sid}")

    item = {
        "id": sid,
        "kind": kind,
        "label": label,
        "enabled": bool(spec.get("enabled", True)),
        "group": group,
        "role": role,
        "priority": priority,
        "added_at": _now(),
        "params": params,
    }
    registry["sources"].append(item)
    save_registry(registry, path)
    return item


def remove_source(source_id: str, path: str | Path | None = None) -> dict[str, Any]:
    """删除自定义源。内置源只可禁用，不可删。"""
    sid = str(source_id or "").strip()
    registry = load_registry(path)
    kept: list[dict[str, Any]] = []
    removed: dict[str, Any] | None = None
    for src in registry["sources"]:
        if not isinstance(src, dict):
            continue
        if str(src.get("id")) == sid:
            if src.get("builtin"):
                raise ValueError(f"内置源不可删除，只能禁用：{sid}")
            removed = src
            continue
        kept.append(src)
    if removed is None:
        raise ValueError(f"数据源不存在：{sid}")
    registry["sources"] = kept
    save_registry(registry, path)
    return removed


def set_enabled(source_id: str, enabled: bool, path: str | Path | None = None) -> dict[str, Any]:
    """启用/禁用一个源（内置源也能禁用）。"""
    registry = load_registry(path)
    for src in registry["sources"]:
        if isinstance(src, dict) and str(src.get("id")) == str(source_id):
            src["enabled"] = bool(enabled)
            save_registry(registry, path)
            return src
    raise ValueError(f"数据源不存在：{source_id}")


def _record_state(source_id: str, *, ok: bool, count: int, error: str = "",
                 path: str | Path | None = None) -> None:
    """把「上次结果」写回注册表（`list` 要展示它）。写失败不影响采集。"""
    try:
        registry = load_registry(path)
        for src in registry["sources"]:
            if isinstance(src, dict) and str(src.get("id")) == str(source_id):
                src["last"] = {"at": _now(), "ok": bool(ok), "count": int(count),
                               "error": str(error or "")[:200]}
                save_registry(registry, path)
                return
    except OSError:
        pass


# ---------------------------------------------------------------- 抓取工具


def fetch_json(url: str, headers: dict | None = None, timeout: int = 20) -> Any:
    """默认抓取实现：标准库 urllib，返回解析后的 JSON（零依赖，不用 requests）。"""
    hdrs = {"User-Agent": UA, "Accept": "application/json, text/plain, */*"}
    hdrs.update({str(k): str(v) for k, v in dict(headers or {}).items()})
    req = urllib.request.Request(str(url), headers=hdrs)
    with urllib.request.urlopen(req, timeout=max(1, int(timeout or 20))) as resp:
        raw = resp.read().decode("utf-8", "replace")
    return json.loads(raw)


def _fetcher(explicit: Callable[..., Any] | None = None) -> Callable[..., Any]:
    """取抓取函数：显式注入优先，否则用模块级 fetch_json（测试 monkeypatch 它）。"""
    if explicit is not None:
        return explicit
    return globals()["fetch_json"]


def _as_list(value: Any) -> list[str]:
    """把 "a,b" / ["a","b"] / None 统一成去空的字符串列表。"""
    if value is None:
        return []
    parts: Iterable[Any] = value.split(",") if isinstance(value, str) else value
    return [str(p).strip() for p in parts if str(p).strip()]


def _split_header(text: str) -> tuple[str, str]:
    """把 "Key: Value" 拆成键值对。"""
    key, _, val = str(text or "").partition(":")
    return key.strip(), val.strip()


def _pick(obj: Any, path: str, default: Any = None) -> Any:
    """点号路径取值：`data.list` / `data.0.title`。取不到返回 default。"""
    cur = obj
    for seg in str(path or "").split("."):
        if not seg:
            continue
        if isinstance(cur, dict):
            cur = cur.get(seg)
        elif isinstance(cur, list) and seg.lstrip("-").isdigit():
            idx = int(seg)
            cur = cur[idx] if -len(cur) <= idx < len(cur) else None
        else:
            return default
        if cur is None:
            return default
    return default if cur is None else cur


def _items(payload: Any, items_path: str = "data") -> list[Any]:
    """从 API/文件 payload 里拿出条目列表（60s 那种 data 可能再嵌一层）。"""
    node = _pick(payload, items_path) if items_path else payload
    if isinstance(node, list):
        return [x for x in node if isinstance(x, (dict, str))]
    if isinstance(node, dict):
        for key in ("data", "list", "items", "result", "rows", "word_list"):
            cand = node.get(key)
            if isinstance(cand, list) and cand:
                return [x for x in cand if isinstance(x, (dict, str))]
    return []


_NUM_RE = re.compile(r"-?\d+(?:\.\d+)?")


def _num(value: Any) -> float:
    """热度值解析："118万" → 1180000，"3.2w" → 32000，"1,234" → 1234。"""
    if isinstance(value, bool) or value is None:
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace(",", "")
    if not text:
        return 0.0
    m = _NUM_RE.search(text)
    if not m:
        return 0.0
    n = float(m.group())
    if "亿" in text:
        n *= 1e8
    elif "万" in text:
        n *= 1e4
    elif re.search(r"\d\s*[wW]\b", text):
        n *= 1e4
    return n


def _mapping(params: dict) -> dict[str, str]:
    """key 映射（支持点号路径）。"""
    return {
        "title": str(params.get("title_key") or "title"),
        "url": str(params.get("url_key") or "url"),
        "heat": str(params.get("heat_key") or "hot"),
        "author": str(params.get("author_key") or "author"),
    }


def _row_from_item(source_id: str, item: Any, mapping: dict[str, str],
                   index: int = 0) -> dict | None:
    """一条原始条目 → 统一行协议（标题为空就丢掉）。"""
    if isinstance(item, str):
        title, url, heat, author, extra = item, "", 0.0, "", {"index": index}
    elif isinstance(item, dict):
        title = _pick(item, mapping["title"], "")
        url = _pick(item, mapping["url"], "")
        heat = _pick(item, mapping["heat"], 0)
        author = _pick(item, mapping["author"], "")
        used = {mapping["title"], mapping["url"], mapping["heat"], mapping["author"]}
        raw = {k: v for k, v in item.items()
               if k not in used and isinstance(v, (str, int, float)) and not isinstance(v, bool)}
        extra = {"index": index, "raw": dict(list(raw.items())[:12])} if raw else {"index": index}
    else:
        return None
    title = str(title or "").strip()
    if not title:
        return None
    return normalize(source_id, title, url=str(url or ""), raw_heat=_num(heat),
                     author=str(author or ""), extra=extra)


def _import_ego() -> Any:
    """同目录 import ego_trends（进程内调用，不走子进程）。"""
    try:
        return importlib.import_module("ego_trends")
    except ImportError:  # 极端情况下（sys.path 被清）按文件路径兜底加载
        name = "ego_trends"
        if name in sys.modules:
            return sys.modules[name]
        spec = importlib.util.spec_from_file_location(name, _SCRIPT_DIR / "ego_trends.py")
        if spec is None or spec.loader is None:
            raise ImportError("无法加载 ego_trends.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
        return module


# ---------------------------------------------------------------- 三种 kind


def _collect_ego(source: dict, keywords: Sequence[str] | None,
                 soft_errors: list[str]) -> list[dict]:
    """kind=ego：直接调 ego_trends.collect（同进程）。渠道级失败只记错误。"""
    params = source.get("params") or {}
    sid = str(source.get("id"))
    ego = _import_ego()
    payload = ego.collect(
        channels=_as_list(params.get("channels")) or None,
        keywords=_as_list(keywords) if keywords else (_as_list(params.get("keywords")) or None),
        xhs_kw=str(params.get("xhs_kw") or ""),
        timeout=int(params.get("timeout") or 300),
        use_cache=bool(params.get("cache", True)),
        exe=str(params.get("exe") or ""),
    )
    for err in payload.get("errors") or []:
        soft_errors.append(f"{sid}: {str(err)[:250]}")

    rows: list[dict] = []
    for channel, items in (payload.get("sources") or {}).items():
        for item in items or []:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()
            if not title:
                continue
            extra = {k: v for k, v in item.items()
                     if k not in ("title", "url", "hot", "author")}
            extra["sid"] = sid
            rows.append(normalize(str(channel), title, url=str(item.get("url") or ""),
                                  raw_heat=_num(item.get("hot")),
                                  author=str(item.get("author") or ""), extra=extra))
    return rows


def _collect_http(source: dict, fetcher: Callable[..., Any],
                  soft_errors: list[str]) -> list[dict]:
    """kind=http：任意 JSON API。urls 可按渠道给多个地址，逐个抓、单个失败不影响其它。"""
    params = source.get("params") or {}
    sid = str(source.get("id"))
    mapping = _mapping(params)
    headers = params.get("headers") or {}
    timeout = int(params.get("timeout") or 20)
    items_path = str(params.get("items_path") if params.get("items_path") is not None else "data")

    urls = params.get("urls")
    targets: list[tuple[str, str]] = []
    if isinstance(urls, dict) and urls:
        targets = [(str(k), str(v)) for k, v in urls.items() if str(v or "").strip()]
    elif params.get("url"):
        targets = [("", str(params["url"]))]
    else:
        raise ValueError("http 源缺少 params.url 或 params.urls")

    rows: list[dict] = []
    failures = 0
    causes: list[str] = []
    soft_before = len(soft_errors)
    for chan, url in targets:
        try:
            payload = fetcher(url, headers=headers, timeout=timeout)
            items = _items(payload, items_path)
            if not items:
                soft_errors.append(f"{sid}{('/' + chan) if chan else ''}: 返回 0 条")
                continue
            for idx, item in enumerate(items):
                row = _row_from_item(sid, item, mapping, idx)
                if row:
                    if chan:
                        row["extra"]["channel"] = chan
                    rows.append(row)
        except Exception as e:  # noqa: BLE001 —— 单渠道/单 url 隔离
            failures += 1
            causes.append(f"{type(e).__name__}: {e}"[:300])
            soft_errors.append(
                f"{sid}{('/' + chan) if chan else ''}: {causes[-1]}")
    if targets and failures >= len(targets):
        # 全挂：只留一条带原因的异常，别让 errors 里出现「软错误 + 异常」两份
        del soft_errors[soft_before:]
        raise RuntimeError(causes[-1] if causes else "全部 url 抓取失败")
    return rows


def _read_file_items(path: Path, fmt: str, items_path: str) -> list[Any]:
    """读本地落盘文件（json / jsonl / csv）。"""
    text = path.read_text(encoding="utf-8-sig")
    if fmt == "json":
        return _items(json.loads(text), items_path)
    if fmt in ("jsonl", "ndjson"):
        items: list[Any] = []
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                items.append(json.loads(line))
            except ValueError:
                continue
        return items
    if fmt == "csv":
        return list(csv.DictReader(io.StringIO(text)))
    raise ValueError(f"不支持的 format：{fmt}")


def _collect_file(source: dict, fetcher: Callable[..., Any],
                  soft_errors: list[str]) -> list[dict]:
    """kind=file：本地 JSON / JSONL / CSV 落盘文件。"""
    params = source.get("params") or {}
    sid = str(source.get("id"))
    raw_path = str(params.get("path") or "").strip()
    if not raw_path:
        raise ValueError("file 源缺少 params.path")
    path = Path(raw_path).expanduser()
    if not path.is_file():
        raise FileNotFoundError(f"文件不存在：{path}")
    fmt = str(params.get("format") or path.suffix.lstrip(".") or "json").lower()
    items_path = str(params.get("items_path") if params.get("items_path") is not None else "")
    mapping = _mapping(params)
    rows: list[dict] = []
    for idx, item in enumerate(_read_file_items(path, fmt, items_path)):
        row = _row_from_item(sid, item, mapping, idx)
        if row:
            row["extra"].setdefault("file", str(path))
            rows.append(row)
    return rows


def _fetch_source(source: dict, fetcher: Callable[..., Any], soft_errors: list[str],
                  keywords: Sequence[str] | None = None) -> list[dict]:
    kind = str(source.get("kind") or "")
    if kind == "ego":
        return _collect_ego(source, keywords, soft_errors)
    if kind == "http":
        return _collect_http(source, fetcher, soft_errors)
    if kind == "file":
        return _collect_file(source, fetcher, soft_errors)
    raise ValueError(f"未知 kind：{kind or '(空)'}")


# ---------------------------------------------------------------- 打分装配


def score_rows(rows: list[dict]) -> list[dict]:
    """跨源去重 + 打分 + 排序。

    去重口径：标题去掉所有空白后小写相同即视为同一话题；保留原始热度最高的那条，
    并把「被几个源同时提到」记成 extra.cover —— 这是选题价值里最硬的信号。
    """
    if not rows:
        return []
    heat_fn = heat_norm([float(r.get("raw_heat") or 0) for r in rows])
    vel_fn = heat_norm([float((r.get("extra") or {}).get("velocity") or 0) for r in rows])

    groups: dict[str, list[dict]] = {}
    order: list[str] = []
    for row in rows:
        key = "".join(str(row.get("title") or "").split()).lower()
        if not key:
            continue
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(row)

    merged: list[dict] = []
    for key in order:
        group = groups[key]
        best = dict(max(group, key=lambda r: float(r.get("raw_heat") or 0)))
        sources = [str(r.get("source") or "") for r in group]
        cover = len(set(sources))
        extra = dict(best.get("extra") or {})
        extra["cover"] = cover
        extra["also_in"] = sorted({s for s in sources if s != best.get("source")})
        best["extra"] = extra
        best["score"] = score_row(best, heat_fn, vel_fn, cover=cover)
        best["form"] = content_form(best.get("title") or "",
                                    float(extra.get("duration") or 0))
        best["authority"] = is_authority(best.get("author"))
        merged.append(best)

    merged.sort(key=lambda r: (-float(r.get("score") or 0), -float(r.get("raw_heat") or 0)))
    return merged


def _select(registry: dict[str, Any], ids: Sequence[str] | str | None) -> tuple[list[dict], list[str]]:
    """挑要跑的源。给了 --ids 就按 id 挑（不管 enabled），否则全跑启用的。"""
    sources = [s for s in registry.get("sources") or [] if isinstance(s, dict)]
    wanted = _as_list(ids)
    if not wanted:
        return [s for s in sources if s.get("enabled", True)], []
    by_id = {str(s.get("id")): s for s in sources}
    picked = [by_id[i] for i in wanted if i in by_id]
    missing = [i for i in wanted if i not in by_id]
    return picked, missing


def _ordered_groups(sources: list[dict]) -> list[tuple[str, list[dict]]]:
    """按 group 分槽位，槽位顺序 = 组内最小 priority → 组名（稳定可复现）。"""
    groups: dict[str, list[dict]] = {}
    for src in sources:
        groups.setdefault(_group_of(src), []).append(src)
    return [(gid, groups[gid])
            for gid in sorted(groups, key=lambda g: (min(_priority_of(s) for s in groups[g]), g))]


def _run_one(source: dict, fetcher: Callable[..., Any], keywords: list[str] | None,
             group_id: str, rows: list[dict], counts: dict[str, int], errors: list[str],
             path: str | Path | None, record_state: bool) -> tuple[int, bool, str]:
    """跑一个源并给它产出的每一行打上 extra.via。返回 (行数, 是否算成功, 错误文本)。"""
    sid = str(source.get("id"))
    role = _role_of(source)
    soft: list[str] = []
    got: list[dict] = []
    try:
        got = _fetch_source(source, fetcher, soft, keywords=keywords or None)
        ok, err = bool(got), ""
    except Exception as e:  # noqa: BLE001 —— 源隔离，一个源挂了不中断编排
        ok, err = False, f"{type(e).__name__}: {e}"[:300]
        errors.append(f"{sid}: {err}")

    via = f"{group_id}:{sid}:{role}"
    for row in got:
        extra = row.get("extra")
        if not isinstance(extra, dict):
            extra = {}
        extra["via"] = via
        extra["group"] = group_id
        extra["role"] = role
        row["extra"] = extra

    rows.extend(got)
    counts[sid] = len(got)
    errors.extend(soft)
    if record_state:
        _record_state(sid, ok=ok, count=len(got), error=err, path=path)
    return len(got), ok, err


def _collect_with_fallback(sources: list[dict], fetcher: Callable[..., Any],
                           keywords: list[str] | None, min_rows: int, rows: list[dict],
                           counts: dict[str, int], errors: list[str],
                           path: str | Path | None, record_state: bool) -> dict[str, dict]:
    """主备编排：组内先跑 primary（priority 升序），凑够 min_rows 就不跑 backup。"""
    report: dict[str, dict] = {}
    need = max(1, int(min_rows or 1))

    for gid, members in _ordered_groups(sources):
        primaries = sorted([m for m in members if _role_of(m) == "primary"], key=_priority_of)
        backups = sorted([m for m in members if _role_of(m) != "primary"], key=_priority_of)
        tried: list[str] = []
        contributors: list[tuple[str, str, int]] = []
        total = 0
        enough = False

        for source, role in [(s, "primary") for s in primaries] + [(s, "backup") for s in backups]:
            if enough:
                break
            sid = str(source.get("id"))
            tried.append(sid)
            n, _ok, _err = _run_one(source, fetcher, keywords, gid, rows, counts, errors,
                                    path, record_state)
            contributors.append((sid, role, n))
            total += n
            enough = total >= need

        # used = 让该组达标的那个源；始终没达标则取第一个有数据的源
        order = list(reversed(contributors)) if enough else list(contributors)
        used, used_role = "", ""
        for sid, role, n in order:
            if n:
                used, used_role = sid, role
                break

        report[gid] = {
            "used": used,
            "tried": tried,
            "fallback": used_role == "backup",
            "rows": total,
        }
    return report


def _collect_all_sources(sources: list[dict], fetcher: Callable[..., Any],
                         keywords: list[str] | None, rows: list[dict],
                         counts: dict[str, int], errors: list[str],
                         path: str | Path | None, record_state: bool) -> dict[str, dict]:
    """旧行为（--no-fallback）：所有选中的源都跑一遍，行合并后统一去重。"""
    report: dict[str, dict] = {}
    best: dict[str, int] = {}
    for source in sources:
        gid = _group_of(source)
        sid = str(source.get("id"))
        n, _ok, _err = _run_one(source, fetcher, keywords, gid, rows, counts, errors,
                                path, record_state)
        entry = report.setdefault(gid, {"used": "", "tried": [], "fallback": False, "rows": 0})
        entry["tried"].append(sid)
        entry["rows"] += n
        if n and n >= best.get(gid, 0):
            best[gid] = n
            entry["used"] = sid
    return report


def collect(
    ids: Sequence[str] | str | None = None,
    keywords: Sequence[str] | str | None = None,
    limit: int = 30,
    min_score: float = 0.0,
    include_non_ai: bool = False,
    *,
    fetch_json: Callable[..., Any] | None = None,
    path: str | Path | None = None,
    record_state: bool = True,
    min_rows: int = 1,
    fallback: bool = True,
) -> dict[str, Any]:
    """按「槽位（group）」编排采集：归一化 + AI 判定 + 打分 + 跨源去重 + 排序。

    默认主备语义：组内先跑 role=primary（priority 升序），累计成功行数 ≥ min_rows
    就跳过该组 backup；不够才逐个试 backup。每个源独立 try/except，一个组全挂只进
    errors，不中断其它组。`fallback=False` 退回旧行为：所有源都跑 + 合并去重。

    返回 {"generatedAt","elapsed","counts","errors","groups","total_rows","kept","rows"}。
    """
    t0 = time.time()
    registry = load_registry(path)
    picked, missing = _select(registry, ids)
    fetcher = _fetcher(fetch_json)
    kw_list = _as_list(keywords)

    errors: list[str] = [f"{i}: 数据源不存在" for i in missing]
    counts: dict[str, int] = {}
    rows: list[dict] = []
    need = max(1, int(min_rows or 1))

    if fallback:
        groups = _collect_with_fallback(picked, fetcher, kw_list or None, need, rows,
                                        counts, errors, path, record_state)
    else:
        groups = _collect_all_sources(picked, fetcher, kw_list or None, rows,
                                      counts, errors, path, record_state)

    merged = score_rows(rows)

    threshold = float(min_score or 0)
    kept: list[dict] = []
    for row in merged:
        if float(row.get("score") or 0) < threshold:
            continue
        if not include_non_ai and not row.get("is_ai"):
            continue
        kept.append(row)
    if limit and int(limit) > 0:
        kept = kept[: int(limit)]

    return {
        "generatedAt": _now(),
        "elapsed": round(time.time() - t0, 1),
        "counts": counts,
        "errors": errors,
        "groups": groups,
        "total_rows": len(rows),
        "kept": len(kept),
        "filters": {
            "ids": _as_list(ids),
            "keywords": kw_list,
            "limit": int(limit or 0),
            "min_score": threshold,
            "include_non_ai": bool(include_non_ai),
            "min_rows": need,
            "fallback": bool(fallback),
        },
        "rows": kept,
    }


# ---------------------------------------------------------------- 输出


def _resolve_out(path: str) -> Path:
    """`--out` 路径整形。落在 outputs/ 下的必须过统一路径规约。"""
    target = Path(str(path)).expanduser()
    probe = target if target.is_absolute() else (Path.cwd() / target)
    try:
        probe.resolve().relative_to(Path(OUTPUTS_DIR).resolve())
    except ValueError:
        return target  # 不在 outputs/ 下，不归 path 规约管
    return Path(validate_output_path(target, allow_system=True, create_parent=True))


def write_json(payload: Any, path: str) -> Path:
    """写 UTF-8 无 BOM 的 JSON 文件。"""
    target = _resolve_out(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                      encoding="utf-8")
    return target


# ---------------------------------------------------------------- 子命令


def _utf8_stdio() -> None:
    """Windows 控制台默认 GBK，JSON 里的中文/emoji 会直接抛 UnicodeEncodeError。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError):
            pass


def _last_text(src: dict) -> str:
    last = src.get("last") or {}
    if not last:
        return "—"
    at = str(last.get("at") or "")[5:16].replace("T", " ")
    if last.get("ok"):
        return f"{at} ok {int(last.get('count') or 0)} 条"
    return f"{at} fail {str(last.get('error') or '')[:20]}"


def cmd_list(a: argparse.Namespace) -> int:
    reg = load_registry()
    rows = [s for s in reg.get("sources") or [] if isinstance(s, dict)]
    if a.enabled:
        rows = [s for s in rows if s.get("enabled", True)]
    if a.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0

    def short(text: Any, width: int) -> str:
        """按显示宽度截断（中文按 2 宽算），保证表格不撑爆。"""
        s = str(text or "")
        out, used = "", 0
        for ch in s:
            w = 2 if ord(ch) > 0x2E7F else 1
            if used + w > width:
                return out + "…" if used < width else out
            out += ch
            used += w
        return out

    def pad(text: Any, width: int) -> str:
        s = short(text, width)
        shown = sum(2 if ord(ch) > 0x2E7F else 1 for ch in s)
        return s + " " * max(0, width - shown)

    print(f"{pad('ID', 16)} {pad('KIND', 5)} {pad('ON', 3)} {pad('GROUP', 12)} "
          f"{pad('ROLE', 8)} {'PRI':>4} {pad('上次结果', 22)} LABEL")
    print("-" * 100)
    for src in rows:
        print(f"{pad(src.get('id'), 16)} {pad(src.get('kind'), 5)} "
              f"{pad('on' if src.get('enabled', True) else 'off', 3)} "
              f"{pad(_group_of(src), 12)} {pad(_role_of(src), 8)} "
              f"{_priority_of(src):>4} {pad(_last_text(src), 22)} "
              f"{src.get('label') or ''}{'  [内置]' if src.get('builtin') else ''}")
    # 主备关系一眼可见：同组里 primary 先跑，凑不够 min-rows 才降级
    groups: dict[str, list[dict]] = {}
    for src in rows:
        groups.setdefault(_group_of(src), []).append(src)
    for gid, members in sorted(groups.items()):
        if len(members) < 2:
            continue
        chain = " → ".join(f"{m.get('id')}({_role_of(m)},{_priority_of(m)})"
                           for m in sorted(members, key=_priority_of))
        print(f"  组 {gid}：{chain}")
    print(f"\n共 {len(rows)} 个数据源；注册表：{registry_file()}", file=sys.stderr)
    return 0


def cmd_add(a: argparse.Namespace) -> int:
    if a.json_spec:
        spec = json.loads(a.json_spec)
    else:
        if not a.id or not a.kind:
            print("ERROR: 需要 --id 与 --kind（或用 --json 给完整对象）", file=sys.stderr)
            return 2
        params: dict[str, Any] = {}
        if a.kind == "ego":
            if a.channels:
                params["channels"] = _as_list(a.channels)
            if a.keywords:
                params["keywords"] = _as_list(a.keywords)
            if a.xhs_kw:
                params["xhs_kw"] = a.xhs_kw
            if a.timeout is not None:
                params["timeout"] = int(a.timeout)
        elif a.kind == "http":
            if a.url:
                params["url"] = a.url
            if a.items_path is not None:
                params["items_path"] = a.items_path
            if a.headers:
                params["headers"] = dict(_split_header(h) for h in a.headers)
            if a.timeout is not None:
                params["timeout"] = int(a.timeout)
        elif a.kind == "file":
            if a.path:
                params["path"] = a.path
            if a.format:
                params["format"] = a.format
            if a.items_path is not None:
                params["items_path"] = a.items_path
        for opt, key in (("title_key", "title_key"), ("url_key", "url_key"),
                         ("heat_key", "heat_key"), ("author_key", "author_key")):
            val = getattr(a, opt, None)
            if val is not None:
                params[key] = val
        spec = {
            "id": a.id,
            "kind": a.kind,
            "label": a.label or a.id,
            "enabled": not a.disabled,
            "group": a.group or a.id,
            "role": a.role or "primary",
            "priority": a.priority if a.priority is not None else DEFAULT_PRIORITY,
            "params": params,
        }
    try:
        item = add_source(spec)
    except ValueError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2
    print(json.dumps(item, ensure_ascii=False, indent=2))
    return 0


def cmd_remove(a: argparse.Namespace) -> int:
    try:
        removed = remove_source(a.id)
    except ValueError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2
    print(json.dumps({"removed": removed.get("id")}, ensure_ascii=False))
    return 0


def cmd_enable(a: argparse.Namespace) -> int:
    try:
        src = set_enabled(a.id, not a.disable)
    except ValueError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2
    print(json.dumps({"id": src.get("id"), "enabled": src.get("enabled")},
                     ensure_ascii=False))
    return 0


def cmd_test(a: argparse.Namespace) -> int:
    """单源冒烟：只跑一个源，打印前 N 条（人读）。"""
    try:
        source = get_source(a.id)
    except ValueError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2
    soft: list[str] = []
    try:
        rows = _fetch_source(source, _fetcher(None), soft)
    except Exception as e:  # noqa: BLE001
        _record_state(a.id, ok=False, count=0, error=f"{type(e).__name__}: {e}")
        print(f"ERROR: {a.id}: {type(e).__name__}: {e}", file=sys.stderr)
        for err in soft:
            print(f"  ! {err}", file=sys.stderr)
        return 1
    _record_state(a.id, ok=bool(rows), count=len(rows),
                 error="; ".join(soft)[:200])
    gid, role = _group_of(source), _role_of(source)
    scored = score_rows(rows)
    shown = scored[: max(1, int(a.limit))]
    ai_hits = sum(1 for r in rows if r.get("is_ai"))
    print(f"源 {a.id}（{source.get('kind')} · 组 {gid} · {role} · 优先级 {_priority_of(source)}）："
          f"抓到 {len(rows)} 条，其中 AI 相关 {ai_hits} 条（展示前 {len(shown)} 条）")
    for i, row in enumerate(shown, 1):
        flag = "AI" if row.get("is_ai") else "--"
        print(f"[{i:>2}] {row.get('score'):>6} {flag} {row.get('title')}"
              f"  · heat={int(row.get('raw_heat') or 0)}"
              f" · src={row.get('source')}"
              f"{' · ' + row.get('url') if a.urls and row.get('url') else ''}")
    for err in soft:
        print(f"  ! {err}", file=sys.stderr)
    return 0


def cmd_collect(a: argparse.Namespace) -> int:
    try:
        payload = collect(
            ids=a.ids,
            keywords=a.keywords,
            limit=a.limit,
            min_score=a.min_score,
            include_non_ai=a.include_non_ai,
            min_rows=a.min_rows,
            fallback=not a.no_fallback,
        )
    except Exception as e:  # noqa: BLE001 —— 失败也要有结构化输出
        print(json.dumps({"generatedAt": _now(), "errors": [f"{type(e).__name__}: {e}"],
                          "rows": [], "counts": {}, "groups": {}, "kept": 0},
                         ensure_ascii=False))
        return 1
    if a.out:
        try:
            path = write_json(payload, a.out)
        except Exception as e:  # noqa: BLE001 —— 路径规约拦下时给干净报错，别甩 traceback
            print(json.dumps(payload, ensure_ascii=False, indent=2 if a.pretty else None))
            print(f"ERROR: 写文件失败：{type(e).__name__}: {e}", file=sys.stderr)
            return 2
        print(f"已写入 {path}（{payload['kept']} 条）", file=sys.stderr)
    print(json.dumps(payload, ensure_ascii=False, indent=2 if a.pretty else None))
    return 0


def cmd_selftest(_a: argparse.Namespace) -> int:
    """离线自检：AI 判定 + 归一化 + 注册表 roundtrip + fake 抓取全链路。"""
    import tempfile

    print("trend_sources 自检（离线，不联网）...", file=sys.stderr)

    # 1) AI 判定：短词边界 / 中文子串 / 否定式 / 实体兜底
    for bad in ("TRAILER", "MAIL", "DETAILS", "weekly report"):
        assert match_ai(bad)["is_ai"] is False, bad
    assert match_ai("AI芯片")["is_ai"] is True
    assert match_ai("AI-powered editor")["is_ai"] is True
    assert match_ai("这不是AI")["is_ai"] is False
    ent = match_ai("Sam Altman 谈算力")
    assert ent["is_ai"] is True and "Sam Altman" in ent["entity"], ent

    # 2) 归一化：字段形状固定
    row = normalize("weibo", "  大模型价格战  ", url="https://x/1", raw_heat=12.0,
                    author="机器之心", extra={"rank": 1})
    assert set(row) == {"source", "title", "url", "raw_heat", "pub", "author",
                        "kw", "entity", "weak", "is_ai", "extra"}, row.keys()
    assert row["title"] == "大模型价格战" and row["is_ai"] is True
    assert is_authority("机器之心") is True and is_authority("路人甲") is False

    # 3) 热度解析 + 打分
    assert _num("118万") == 1180000.0 and _num("3.2w") == 32000.0
    assert _num("1,234") == 1234.0 and _num(None) == 0.0
    two = score_rows([normalize("weibo", "AI 芯片出口新规", raw_heat=100),
                      normalize("toutiao", " ai芯片出口新规 ", raw_heat=80)])
    assert len(two) == 1 and two[0]["extra"]["cover"] == 2, two

    # 4) 注册表 roundtrip（全在临时目录，绝不碰真的 outputs）
    saved = globals()["REGISTRY_PATH"]
    tmpdir = Path(tempfile.mkdtemp(prefix="easel-src-"))
    try:
        globals()["REGISTRY_PATH"] = tmpdir / "sources.json"
        reg = load_registry()
        ids = [s["id"] for s in reg["sources"]]
        assert "ego-cn" in ids and "60s" in ids, ids
        add_source({"id": "selftest-http", "kind": "http", "label": "自检源",
                    "params": {"url": "https://example.invalid/api", "items_path": "data"}})
        assert "selftest-http" in [s["id"] for s in list_sources()]
        try:
            add_source({"id": "ego-cn", "kind": "ego", "label": "x", "params": {}})
            raise AssertionError("内置源 id 不该被覆盖")
        except ValueError:
            pass
        try:
            remove_source("60s")
            raise AssertionError("内置源不该被删除")
        except ValueError:
            pass
        remove_source("selftest-http")
        assert "selftest-http" not in [s["id"] for s in list_sources()]

        # 5) fake fetch_json 跑通 collect（归一化 / 去重 / 单源异常隔离）
        add_source({"id": "fake-ok", "kind": "http", "label": "假源",
                    "params": {"url": "https://example.invalid/ok", "items_path": "data"}})
        add_source({"id": "fake-bad", "kind": "http", "label": "坏源",
                    "params": {"url": "https://example.invalid/bad"}})
        add_source({"id": "fake-file", "kind": "file", "label": "假文件",
                    "params": {"path": str(tmpdir / "nope.json")}})

        def fake_fetch(url, headers=None, timeout=20):
            if "bad" in url:
                raise OSError("boom")
            return {"data": [{"title": "AI 编程助手实测", "hot": 1000, "url": "https://a/1"},
                             {"title": "ai编程助手实测", "hot": 800, "url": "https://a/2"},
                             {"title": "周末去哪玩", "hot": 10}]}

        payload = collect(ids=["fake-ok", "fake-bad", "fake-file"], fetch_json=fake_fetch)
        assert payload["counts"]["fake-ok"] == 3, payload["counts"]
        assert payload["counts"]["fake-bad"] == 0, payload["counts"]
        assert any("fake-bad" in e for e in payload["errors"]), payload["errors"]
        assert any("fake-file" in e for e in payload["errors"]), payload["errors"]
        assert payload["total_rows"] == 3, payload["counts"]
        assert payload["kept"] == 1, [r["title"] for r in payload["rows"]]
        assert payload["rows"][0]["is_ai"] is True, payload["rows"][0]

        # 6) 主备编排：主源够行就绝不碰备源
        calls: list[str] = []

        def pb_fetch(url, headers=None, timeout=20):
            calls.append(url)
            if "down" in url:
                raise OSError("boom")
            if "empty" in url:
                return {"data": []}
            if "backup" in url:
                return {"data": [{"title": "备源拿到的 AI 话题", "hot": 42}]}
            return {"data": [{"title": "主源 AI 话题", "hot": 99, "url": "https://p/1"}]}

        def reg_http(sid, group, role, pri, url):
            add_source({"id": sid, "kind": "http", "label": sid, "group": group,
                        "role": role, "priority": pri,
                        "params": {"url": url, "items_path": "data"}})

        reg_http("pb-main", "sel-pb", "primary", 10, "https://pb.test/primary")
        reg_http("pb-back", "sel-pb", "backup", 20, "https://pb.test/backup")
        reg_http("pb-down", "sel-down", "primary", 10, "https://pb.test/down-a")
        reg_http("pb-down-b", "sel-down", "backup", 20, "https://pb.test/backup-b")
        reg_http("pb-empty", "sel-empty", "primary", 10, "https://pb.test/empty-a")
        reg_http("pb-empty-b", "sel-empty", "backup", 20, "https://pb.test/backup-c")
        reg_http("pb-dead", "sel-dead", "primary", 10, "https://pb.test/down-d")
        reg_http("pb-dead-b", "sel-dead", "backup", 20, "https://pb.test/down-e")

        calls.clear()
        ok = collect(ids=["pb-main", "pb-back"], fetch_json=pb_fetch)
        assert ok["groups"]["sel-pb"] == {"used": "pb-main", "tried": ["pb-main"],
                                          "fallback": False, "rows": 1}, ok["groups"]
        assert "https://pb.test/backup" not in calls, "主源够行时备源不该被调用"
        assert ok["rows"][0]["extra"]["via"] == "sel-pb:pb-main:primary", ok["rows"][0]

        # 7) 主源抛异常 → 切备源，via 指备源，fallback 为真
        down = collect(ids=["pb-down", "pb-down-b"], fetch_json=pb_fetch)
        assert down["groups"]["sel-down"] == {"used": "pb-down-b",
                                              "tried": ["pb-down", "pb-down-b"],
                                              "fallback": True, "rows": 1}, down["groups"]
        assert down["rows"][0]["extra"]["via"] == "sel-down:pb-down-b:backup"

        # 8) 主源返回 0 条 → 同样切备源
        empty = collect(ids=["pb-empty", "pb-empty-b"], fetch_json=pb_fetch)
        assert empty["groups"]["sel-empty"]["fallback"] is True
        assert empty["groups"]["sel-empty"]["used"] == "pb-empty-b"

        # 9) 主备全挂 → 该组进 errors，函数正常返回
        dead = collect(ids=["pb-dead", "pb-dead-b"], fetch_json=pb_fetch)
        assert dead["groups"]["sel-dead"]["rows"] == 0
        assert dead["groups"]["sel-dead"]["used"] == ""
        assert any("pb-dead" in e for e in dead["errors"]), dead["errors"]
        assert dead["rows"] == []

        # 10) --min-rows 提高门槛 → 主源不够也会跑备源
        need = collect(ids=["pb-main", "pb-back"], fetch_json=pb_fetch, min_rows=5)
        assert need["groups"]["sel-pb"]["tried"] == ["pb-main", "pb-back"], need["groups"]

        # 11) --no-fallback 退回旧行为：全都跑，合并去重
        every = collect(ids=["pb-main", "pb-back"], fetch_json=pb_fetch, fallback=False)
        assert every["counts"] == {"pb-main": 1, "pb-back": 1}, every["counts"]
        assert every["groups"]["sel-pb"]["tried"] == ["pb-main", "pb-back"]
        assert every["groups"]["sel-pb"]["fallback"] is False
        assert every["total_rows"] == 2
    finally:
        globals()["REGISTRY_PATH"] = saved

    print("✅ trend_sources 自检通过")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    _utf8_stdio()
    ap = argparse.ArgumentParser(
        prog="trend_sources.py",
        description="自定义数据源注册表 + AI 判定 / 归一化 / 打分（ego / http / file 三种源）")
    sub = ap.add_subparsers(dest="cmd", metavar="{list,add,remove,enable,test,collect,selftest}")

    p = sub.add_parser("list", help="列出所有数据源（含上次结果）")
    p.add_argument("--enabled", action="store_true", help="只列启用的源")
    p.add_argument("--json", action="store_true", help="输出 JSON（默认人读表格）")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("add", help="新增自定义数据源")
    p.add_argument("--id", help="源 id（字母数字开头，允许 . _ -）")
    p.add_argument("--kind", choices=list(KINDS), help="源类型：ego / http / file")
    p.add_argument("--label", default="", help="人读名称")
    p.add_argument("--json", dest="json_spec", default="",
                   help="直接给完整 JSON 对象（给了就忽略其它参数）")
    p.add_argument("--disabled", action="store_true", help="新增但不启用")
    p.add_argument("--group", default="", help="槽位名（同组互为备份，默认 = 源 id）")
    p.add_argument("--role", choices=list(ROLES), default="",
                   help="组内角色：primary 先跑，backup 兜底（默认 primary）")
    p.add_argument("--priority", type=int, default=None,
                   help=f"组内优先级，小的先试（默认 {DEFAULT_PRIORITY}）")
    p.add_argument("--channels", help="[ego] 渠道，逗号分隔")
    p.add_argument("--keywords", help="[ego] 搜索关键词，逗号分隔")
    p.add_argument("--xhs-kw", dest="xhs_kw", help="[ego] 小红书搜索关键词")
    p.add_argument("--url", help="[http] JSON API 地址")
    p.add_argument("--path", help="[file] 本地文件路径")
    p.add_argument("--format", choices=["json", "jsonl", "csv"], help="[file] 文件格式")
    p.add_argument("--items-path", dest="items_path", help="条目列表的点号路径，如 data.list")
    p.add_argument("--title-key", dest="title_key", help="标题字段（支持点号路径）")
    p.add_argument("--url-key", dest="url_key", help="链接字段（支持点号路径）")
    p.add_argument("--heat-key", dest="heat_key", help="热度字段（支持点号路径）")
    p.add_argument("--author-key", dest="author_key", help="作者字段（支持点号路径）")
    p.add_argument("--header", dest="headers", action="append",
                   help="[http] 请求头，可重复，如 --header 'Referer: https://x/'")
    p.add_argument("--timeout", type=int, help="[ego/http] 超时秒数")
    p.set_defaults(func=cmd_add)

    p = sub.add_parser("remove", help="删除自定义数据源（内置源不可删）")
    p.add_argument("--id", required=True, help="源 id")
    p.set_defaults(func=cmd_remove)

    p = sub.add_parser("enable", help="启用/禁用一个源（内置源也可禁用）")
    p.add_argument("--id", required=True, help="源 id")
    p.add_argument("--off", dest="disable", action="store_true", help="禁用而不是启用")
    p.set_defaults(func=cmd_enable)

    p = sub.add_parser("test", help="单源冒烟，打印前 N 条")
    p.add_argument("--id", required=True, help="源 id")
    p.add_argument("--limit", type=int, default=5, help="展示条数（默认 5）")
    p.add_argument("--urls", action="store_true", help="顺带打印链接")
    p.set_defaults(func=cmd_test)

    p = sub.add_parser("collect", help="跑源并输出归一化 + 打分后的清单")
    p.add_argument("--ids", default="", help="只跑这些源，逗号分隔（默认所有启用源）")
    p.add_argument("--keywords", default="", help="覆盖 ego 源的搜索关键词，逗号分隔")
    p.add_argument("--limit", type=int, default=30, help="返回条数上限（默认 30）")
    p.add_argument("--min-score", dest="min_score", type=float, default=0.0,
                   help="分数下限（默认 0）")
    p.add_argument("--include-non-ai", dest="include_non_ai", action="store_true",
                   help="保留非 AI 条目（默认只留 AI 选题）")
    p.add_argument("--min-rows", dest="min_rows", type=int, default=1,
                   help="组内累计多少行才算拿到数据，够了就不跑备源（默认 1）")
    p.add_argument("--no-fallback", dest="no_fallback", action="store_true",
                   help="退回旧行为：所有启用源都跑 + 合并去重（不做主备降级）")
    p.add_argument("--out", default="", help="另存 JSON 的路径（UTF-8 无 BOM）")
    p.add_argument("--pretty", action="store_true", help="缩进输出")
    p.set_defaults(func=cmd_collect)

    sub.add_parser("selftest", help="离线自检（不联网）").set_defaults(func=cmd_selftest)

    a = ap.parse_args(argv)
    if not getattr(a, "func", None):
        ap.print_help()
        return 1
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main())
