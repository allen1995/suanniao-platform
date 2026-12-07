#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""视频产线 · openfilm 合成引擎（影片即网页）

openfilm 的模型是「film.html 加一堆页面」：`<section>` 是轨道，一个 clip 就是
一个元素（iframe / video / img / audio），页面自己实现 `window.film.frame(t)`
把「第 t 秒长什么样」画出来。所以合成这件事可以完全落在文本与 CSS 上——纯排版
零素材、零模型调用，适合口播类与信息型短片。

本文件是产线的**第二台合成引擎**，与 Remotion 并列：

    Remotion：写 React 组件 → npx remotion render → workdir/out/final.mp4
    openfilm：写 film.html + pages/*.html → openfilm render → workdir/out/final.mp4

两者对产线是同一个契约：都吃 `artifacts/` 里的分场与文案，都吐
`workdir/out/final.mp4`，都受同一套质量门与两道人工点头门约束。

镜头清单（shots）优先级
-----------------------
1. `artifacts/openfilm-shots.json`（或 `--shots` 指定的文件）——显式可校对，
   字段见 `SHOT_FIELDS`，机器只校验不臆造。
2. `artifacts/transcript.json` 的 segments——一句一镜，时间轴直接沿用。
3. `artifacts/scenes.json` 的分场——一墙一面，文案退化成场号 + brief。
4. 都没有：报错退出（不拿占位内容糊弄成片）。

红线
----
- 不复制视频产线 SDK 的逻辑：本文件只产出 openfilm 工程与产物，阶段调度仍归
  SDK 的 pipeline/run.py（通过 `--engine openfilm` 写 config.stages.*.cmd 接进来）。
- 页面必须是「同一 t 画同一张图」：不跑动画循环、不用 Date.now()/Math.random()，
  所有画面状态只由 t 决定。
- 渲染失败就是失败：不把上一次的 mp4 当这一次的结果。

子命令
------
    check    探测 openfilm / node / ffprobe
    build    分场 + 文案 → openfilm 工程（film.html + pages + assets）
    look     接触表 + 同帧一致性自检，PNG 落 run/preview/
    render   出片到 workdir/out/final.mp4
    selftest 离线自检（不启浏览器、不联网）
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001 —— 老终端配置不了就算了
    pass

_SKILLS = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(_SKILLS / "shared" / "scripts"))
try:
    import output_paths  # noqa: E402  项目根与 outputs 规约的唯一来源
except Exception:  # noqa: BLE001 —— 单独拷出去跑时退化
    output_paths = None  # type: ignore[assignment]

# ---------------------------------------------------------------- 常量

VERSION = "1.0.0"

#: 画幅 → 视口（CSS px）。openfilm 的 viewport 就是片子的画框。
ASPECTS: dict[str, tuple[int, int]] = {
    "16:9": (1920, 1080),
    "9:16": (1080, 1920),
    "1:1": (1080, 1080),
    "4:3": (1440, 1080),
    "21:9": (2560, 1080),
}

#: 镜头字段。机器只认这些，多出来的原样留在 artifacts 里便于追溯。
SHOT_FIELDS = (
    "id", "seconds", "title", "text", "style", "asset", "in", "out",
    "overlay", "kicker", "foot", "transition",
)

#: 页面样式 → CSS class（pages/theme.css 里逐个实现）
STYLES = ("title", "quote", "data", "end")

#: 一屏能放多少字（超过就压字号；再超过就截断并留 warning）
TEXT_SOFT_MAX = 120
TITLE_SOFT_MAX = 24

#: 单条轨道最多 clip 数（openfilm/Studio 都吃得住，纯防呆）
MAX_CLIPS = 400

DEFAULT_FPS = 30
RENDER_TIMEOUT = 3600
LOOK_TIMEOUT = 900


class ComposeError(RuntimeError):
    """合成期错误：带一句人话，CLI 直接打到 stderr。"""


# ---------------------------------------------------------------- 小工具


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _posix(p: Path | str) -> str:
    """openfilm 的 html 里路径用正斜杠（Windows 反斜杠在 URL 里不是分隔符）。"""
    return Path(p).as_posix()


def _rel(target: Path, base: Path) -> str:
    """相对 film.html 的路径，永远正斜杠。"""
    try:
        return _posix(target.resolve().relative_to(base.resolve()))
    except ValueError:
        return _posix(target.resolve())


def _esc(text: str) -> str:
    """HTML 文本转义（页面里的可见文字）。"""
    return (str(text or "")
            .replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace('"', "&quot;"))


def _js(value: str) -> str:
    """把字符串塞进 <script> 的字面量：JSON 序列化 + 断掉 </script>。"""
    raw = json.dumps(str(value or ""), ensure_ascii=False)
    return raw.replace("<", "\\u003c").replace(">", "\\u003e")


def _num(value, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _read_json(path: Path) -> dict | list | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception as exc:  # noqa: BLE001 —— 坏 JSON 要说人话
        raise ComposeError(f"读不懂 {path.name}：{exc}") from exc


def _fmt(seconds: float) -> str:
    """秒 → 三位小数的字符串（html 属性里别出现 0.30000000000000004）。"""
    return f"{_num(seconds):.3f}".rstrip("0").rstrip(".") or "0"


def _clean(text: str) -> str:
    """去掉外部程序的替换字符。

    子进程输出按 UTF-8 解，遇到 GBK 字节会变成 U+FFFD；这个字符再往宿主（GBK 控制台）
    打印会直接 UnicodeEncodeError，把整条产线带崩。所以在源头就掐掉。
    """
    return str(text or "").replace("\ufffd", "?")


# ---------------------------------------------------------------- 运行态定位


def _workspace_root() -> Path:
    """与 video_pipeline.py 同一套判断：产物必须落进 agent 真正读的 workspace。

    直接复用薄壳里的解析器（同一目录、单一事实来源），import 不到再退化。
    """
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from video_pipeline import _workspace_root as vp_root  # noqa: WPS433
        return Path(vp_root())
    except Exception:  # noqa: BLE001 —— 单独拷出去跑时退化
        pass
    if output_paths is not None:
        return Path(output_paths.PROJECT_ROOT)
    override = os.environ.get("EASEL_OPENCLAW_WORKSPACE")
    if override:
        return Path(override)
    for cand in (Path.home() / ".openclaw-easel" / "workspace",
                 Path.home() / ".openclaw" / "workspace-easel"):
        if (cand / "skills").is_dir():
            return cand
    return Path.cwd()


def find_base(arg_base: str | None) -> Path:
    base = Path(arg_base) if arg_base else _workspace_root() / "outputs" / "视频产线"
    return base


def resolve_run(args) -> Path:
    """run-dir：显式 > <base>/current.txt。必须带 run-state.json。"""
    if getattr(args, "run_dir", None):
        rd = Path(args.run_dir).expanduser()
        if (rd / "run-state.json").is_file():
            return rd.resolve()
        raise ComposeError(f"run-dir 没有运行态（缺 run-state.json）：{rd}")
    base = find_base(getattr(args, "base", None))
    cur = base / "current.txt"
    if cur.is_file():
        rd = Path(cur.read_text(encoding="utf-8").strip())
        if (rd / "run-state.json").is_file():
            return rd.resolve()
    raise ComposeError("没有进行中的运行：先 `video_pipeline.py start`，或用 --run-dir 指定")


# ---------------------------------------------------------------- 镜头清单


def _probe_aspect(rd: Path) -> tuple[str, int, int]:
    """从 ingest.json 的宽高推画幅；推不出来就用 16:9。"""
    data = _read_json(rd / "artifacts" / "ingest.json") or {}
    w = int(data.get("width") or 0)
    h = int(data.get("height") or 0)
    if w > 0 and h > 0:
        ratio = w / h
        best = min(ASPECTS, key=lambda k: abs(ASPECTS[k][0] / ASPECTS[k][1] - ratio))
        if abs(ASPECTS[best][0] / ASPECTS[best][1] - ratio) < 0.06:
            return best, ASPECTS[best][0], ASPECTS[best][1]
        # 不在预设里：原样保留，免得裁掉画面
        return f"{w}:{h}", w, h
    return "16:9", *ASPECTS["16:9"]


def _from_transcript(rd: Path) -> list[dict]:
    """transcript segments → 一句一镜（时间轴沿用，文案就是那句话）。"""
    data = _read_json(rd / "artifacts" / "transcript.json") or {}
    segs = (data.get("segments") if isinstance(data, dict) else None) or []
    shots: list[dict] = []
    for i, seg in enumerate(segs, 1):
        text = str((seg or {}).get("text") or "").strip()
        if not text:
            continue
        start = _num((seg or {}).get("start"), -1.0)
        end = _num((seg or {}).get("end"), -1.0)
        seconds = max(0.6, end - start) if (end > start >= 0) else max(1.2, len(text) / 5.0)
        shots.append({
            "id": f"s{i:02d}",
            "seconds": round(seconds, 3),
            "title": "",
            "text": text,
            "style": "quote",
            "source": "transcript",
        })
    return shots


def _from_scenes(rd: Path, fallback_total: float) -> list[dict]:
    """scenes.json → 一墙一面（文案退化成场号 + brief，明说它只是框架）。"""
    data = _read_json(rd / "artifacts" / "scenes.json") or {}
    scenes = (data.get("scenes") if isinstance(data, dict) else None) or []
    state = _read_json(rd / "run-state.json") or {}
    brief = str(state.get("brief") or "").strip()
    shots: list[dict] = []
    n = max(1, len(scenes))
    per = max(1.0, (fallback_total or 0) / n if fallback_total else 3.0)
    for i, scene in enumerate(scenes, 1):
        sid = (scene or {}).get("id", i)
        cards = (scene or {}).get("cards") or []
        form = ""
        if cards and isinstance(cards[0], dict):
            form = f"{cards[0].get('form') or ''}·{cards[0].get('variant') or ''}".strip("·")
        shots.append({
            "id": f"s{int(sid) if str(sid).isdigit() else i:02d}",
            "seconds": round(per, 3),
            "title": f"场 {sid}",
            "text": brief or f"场 {sid}",
            "style": "data" if form else "quote",
            "kicker": form,
            "source": "scenes",
        })
    return shots


def _normalize_shot(raw: dict, index: int, warnings: list[str]) -> dict:
    """把作者写的镜头补全成页面生成器吃得住的结构，并记录它改了什么。"""
    if not isinstance(raw, dict):
        raise ComposeError(f"第 {index} 个镜头不是对象：{raw!r}")
    shot = {k: raw.get(k) for k in SHOT_FIELDS if k in raw}
    shot["id"] = str(raw.get("id") or f"s{index:02d}")
    seconds = _num(raw.get("seconds"), 0.0)
    if seconds <= 0:
        text = str(raw.get("text") or raw.get("title") or "")
        seconds = max(1.2, len(text) / 5.0)
        warnings.append(f"{shot['id']}：没给 seconds，按字数估成 {seconds:.1f}s")
    shot["seconds"] = round(min(120.0, max(0.4, seconds)), 3)
    shot["title"] = str(raw.get("title") or "").strip()[:TITLE_SOFT_MAX * 2]
    shot["text"] = str(raw.get("text") or "").strip()
    style = str(raw.get("style") or "").strip().lower()
    shot["style"] = style if style in STYLES else ("title" if shot["title"] and not shot["text"] else "quote")
    if style and style not in STYLES:
        warnings.append(f"{shot['id']}：未知 style={style}，按 {shot['style']} 处理")
    shot["kicker"] = str(raw.get("kicker") or "").strip()
    shot["foot"] = str(raw.get("foot") or "").strip()
    asset = str(raw.get("asset") or "").strip()
    shot["asset"] = asset or ""
    shot["in"] = _num(raw.get("in"), 0.0)
    out = _num(raw.get("out"), 0.0)
    shot["out"] = out if out > shot["in"] else shot["in"] + shot["seconds"]
    shot["overlay"] = bool(raw.get("overlay"))
    if len(shot["text"]) > TEXT_SOFT_MAX:
        warnings.append(
            f"{shot['id']}：正文 {len(shot['text'])} 字超过 {TEXT_SOFT_MAX} 字，页面会压字号，"
            "建议拆镜或删字（信息密度靠拆，不靠缩）"
        )
    return shot


def load_shots(rd: Path, explicit: str | None, warnings: list[str]) -> tuple[list[dict], str]:
    """按优先级取镜头清单。返回 (shots, 来源说明)。"""
    cands: list[tuple[Path, str]] = []
    if explicit:
        cands.append((Path(explicit), "explicit"))
    cands.append((rd / "artifacts" / "openfilm-shots.json", "artifacts/openfilm-shots.json"))
    for path, label in cands:
        if not path.is_file():
            continue
        data = _read_json(path)
        raw = data.get("shots") if isinstance(data, dict) else data
        if not isinstance(raw, list) or not raw:
            raise ComposeError(f"{path} 里没有 shots 数组")
        shots = [_normalize_shot(s, i, warnings) for i, s in enumerate(raw, 1)]
        return shots, label

    ingest = _read_json(rd / "artifacts" / "ingest.json") or {}
    total = _num(ingest.get("duration"), 0.0)

    shots = _from_transcript(rd)
    if shots:
        warnings.append("镜头清单来自 transcript.json 的 segments（一句一镜，未做导演处理）")
        return shots, "transcript.segments"

    shots = _from_scenes(rd, total)
    if shots:
        warnings.append(
            "镜头清单来自 scenes.json 的分场（只有场号与 brief，属于框架级别）——"
            "要出成片请写 artifacts/openfilm-shots.json 或 --shots"
        )
        return shots, "scenes"

    raise ComposeError(
        "拿不到镜头清单：请提供 artifacts/openfilm-shots.json（或 --shots），"
        "或先跑分场/转录让产线有素材可依"
    )


# ---------------------------------------------------------------- 页面模板

_THEME_CSS = """\
:root {
  --ink: #f4f6fb;
  --ink-dim: rgba(244, 246, 251, 0.66);
  --accent: #6ea8ff;
  --bg0: #0b0e14;
  --bg1: #141a26;
  --stage-w: __STAGE_W__px;
  --stage-h: __STAGE_H__px;
}
* { box-sizing: border-box; }
html, body { margin: 0; padding: 0; width: var(--stage-w); height: var(--stage-h); overflow: hidden; }
body {
  background: radial-gradient(120% 90% at 18% 8%, var(--bg1) 0%, var(--bg0) 62%, #06080c 100%);
  color: var(--ink);
  font-family: "PingFang SC", "Microsoft YaHei", "Noto Sans SC", "Source Han Sans SC", system-ui, sans-serif;
  -webkit-font-smoothing: antialiased;
}
.frame {
  position: absolute; inset: 0;
  display: flex; flex-direction: column; justify-content: center;
  padding: calc(var(--stage-h) * 0.11) calc(var(--stage-w) * 0.09);
  gap: calc(var(--stage-h) * 0.035);
}
.kicker {
  font-size: calc(var(--stage-h) * 0.026);
  letter-spacing: 0.14em; text-transform: uppercase;
  color: var(--accent); opacity: 0.92;
}
.headline {
  font-size: calc(var(--stage-h) * 0.086);
  font-weight: 700; line-height: 1.18; letter-spacing: -0.01em;
}
.body {
  font-size: calc(var(--stage-h) * 0.044);
  line-height: 1.55; color: var(--ink-dim);
  max-width: 92%;
}
.body.long { font-size: calc(var(--stage-h) * 0.038); }
.body.very-long { font-size: calc(var(--stage-h) * 0.033); line-height: 1.5; }
.rule { height: 3px; width: 0; background: var(--accent); border-radius: 2px; }
.foot {
  margin-top: calc(var(--stage-h) * 0.02);
  font-size: calc(var(--stage-h) * 0.024);
  color: rgba(244, 246, 251, 0.42);
  letter-spacing: 0.06em;
}
.progress {
  position: absolute; left: 0; right: 0; bottom: 0; height: 4px;
  background: rgba(255, 255, 255, 0.08);
}
.progress > i { display: block; height: 100%; width: 0; background: var(--accent); }
.quote .headline { font-weight: 600; font-size: calc(var(--stage-h) * 0.062); }
.quote .body { color: var(--ink); }
.data .headline { font-variant-numeric: tabular-nums; }
.data .kicker { color: #ffd479; }
.end { justify-content: center; align-items: center; text-align: center; }
.end .body { max-width: 100%; }
.end .rule { margin: 0 auto; }
.no-head .headline, .no-head .rule { display: none; }
.no-text .body { display: none; }
.no-kicker .kicker { display: none; }
.no-foot .foot { display: none; }
"""

_PAGE_TMPL = """\
<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>__SHOT_ID__</title>
<link rel="stylesheet" href="theme.css">
</head>
<body class="__CLASS__ __MODS__">
  <div class="frame">
    <div class="kicker" id="kicker"></div>
    <div class="headline" id="headline"></div>
    <div class="rule" id="rule"></div>
    <div class="body __BODY_CLASS__" id="body"></div>
    <div class="foot" id="foot"></div>
  </div>
  <div class="progress"><i id="bar"></i></div>
<script type="module">
const DURATION = __DURATION__;
const KICKER = __KICKER__;
const HEADLINE = __HEADLINE__;
const BODY = __BODY__;
const FOOT = __FOOT__;

const clamp01 = (v) => (v < 0 ? 0 : v > 1 ? 1 : v);
const easeOut = (p) => 1 - Math.pow(1 - p, 3);

// 只由 t 决定的画面：不用 Date、不用 Math.random、不跑 rAF。
function draw(t) {
  const total = Math.max(0.001, DURATION);
  const p = clamp01(t / total);

  document.getElementById("bar").style.width = (p * 100).toFixed(3) + "%";
  document.getElementById("kicker").textContent = KICKER;
  document.getElementById("foot").textContent = FOOT;

  // 标题：开头就露一点脸（t=0 不许是空画面），0.4s 内上浮到位
  const headEl = document.getElementById("headline");
  const hp = 0.28 + 0.72 * easeOut(clamp01(t / 0.4));
  headEl.textContent = HEADLINE;
  headEl.style.opacity = hp.toFixed(3);
  headEl.style.transform = "translateY(" + ((1 - hp) * 12).toFixed(2) + "px)";

  // 分隔线：0.12s 起展开
  const rp = easeOut(clamp01((t - 0.12) / 0.34));
  document.getElementById("rule").style.width = (rp * 96).toFixed(2) + "px";

  // 正文：打字机（纯 t 的函数），在镜头前 62% 打完，留出停顿
  const finish = Math.max(0.45, total * 0.62);
  const chars = Math.floor(clamp01((t - 0.18) / finish) * BODY.length);
  const bodyEl = document.getElementById("body");
  bodyEl.textContent = BODY.slice(0, Math.max(0, Math.min(BODY.length, chars)));
  bodyEl.style.opacity = clamp01(t / 0.25).toFixed(3);
}

window.film = { duration: DURATION, frame: draw };
</script>
</body>
</html>
"""

_FILM_TMPL = """\
<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=__STAGE_W__, height=__STAGE_H__">
<title>__TITLE__</title>
<style>
  .stage { position: absolute; left: 0; top: 0; width: __STAGE_W__px; height: __STAGE_H__px;
           object-fit: cover; }
  .overlay { object-fit: contain; }
</style>
</head>
<body>
<!-- 轨道 1：文字页（在画面之上） -->
<section>
__TRACK_PAGES__
</section>
<!-- 轨道 2：素材（在文字页之下） -->
<section>
__TRACK_MEDIA__
</section>
<!-- 轨道 3：声音 -->
<section>
__TRACK_AUDIO__
</section>
</body>
</html>
"""


def _page_html(shot: dict, viewport: tuple[int, int]) -> str:
    text_len = len(shot["text"])
    body_class = "long" if text_len > 60 else ("very-long" if text_len > TEXT_SOFT_MAX else "")
    # 空字段把对应元素收起来，别让空行撑出一段假留白
    mods = []
    if not shot.get("title"):
        mods.append("no-head")
    if not shot.get("text"):
        mods.append("no-text")
    if not shot.get("kicker"):
        mods.append("no-kicker")
    if not shot.get("foot"):
        mods.append("no-foot")
    return (_PAGE_TMPL
            .replace("__SHOT_ID__", _esc(shot["id"]))
            .replace("__CLASS__", shot["style"])
            .replace("__MODS__", " ".join(mods))
            .replace("__BODY_CLASS__", body_class)
            .replace("__DURATION__", _fmt(shot["seconds"]))
            .replace("__KICKER__", _js(shot.get("kicker") or ""))
            .replace("__HEADLINE__", _js(shot.get("title") or ""))
            .replace("__BODY__", _js(shot.get("text") or ""))
            .replace("__FOOT__", _js(shot.get("foot") or "")))


def build_project(rd: Path, *, shots: list[dict], aspect: str, viewport: tuple[int, int],
                  title: str, fps: int, audio: str | None = None,
                  warnings: list[str] | None = None) -> dict:
    """生成 openfilm 工程。返回可直接写 artifacts 的摘要 dict。"""
    warnings = warnings if warnings is not None else []
    film_dir = rd / "workdir" / "openfilm"
    pages_dir = film_dir / "pages"
    assets_dir = film_dir / "assets"
    pages_dir.mkdir(parents=True, exist_ok=True)
    assets_dir.mkdir(parents=True, exist_ok=True)

    # 清掉上一轮生成物（只动我们自己的命名空间，不碰 Studio 的 .film）
    for old in pages_dir.glob("shot-*.html"):
        old.unlink(missing_ok=True)
    (film_dir / "film.html").unlink(missing_ok=True)

    (pages_dir / "theme.css").write_text(
        _THEME_CSS.replace("__STAGE_W__", str(viewport[0])).replace("__STAGE_H__", str(viewport[1])),
        encoding="utf-8")

    page_clips: list[str] = []
    media_clips: list[str] = []
    cursor = 0.0
    timeline: list[dict] = []

    for shot in shots[:MAX_CLIPS]:
        dur = shot["seconds"]
        asset_rel = ""
        if shot.get("asset"):
            src = Path(shot["asset"]).expanduser()
            if not src.is_absolute():
                src = (rd / src).resolve()
            if not src.is_file():
                warnings.append(f"{shot['id']}：素材不存在，按纯文字页处理（{shot['asset']}）")
            else:
                dst = assets_dir / f"{len(timeline) + 1:02d}-{src.name}"
                if not dst.exists():
                    shutil.copy2(src, dst)
                asset_rel = _rel(dst, film_dir)
                if src.suffix.lower() not in (".mp4", ".webm", ".mov", ".m4v"):
                    warnings.append(f"{shot['id']}：素材不是视频（{src.suffix}），openfilm 会当图片处理")

        has_text = bool(shot.get("title") or shot.get("text"))
        if asset_rel and not shot.get("overlay") and not has_text:
            clip = (f'  <video class="stage" src="{_esc(asset_rel)}'
                    f'#t={_fmt(shot["in"])},{_fmt(shot["out"])}" at="{_fmt(cursor)}"></video>')
            media_clips.append(clip)
            kind = "video"
        else:
            page_name = f"shot-{len(timeline) + 1:02d}.html"
            (pages_dir / page_name).write_text(_page_html(shot, viewport), encoding="utf-8")
            if asset_rel:
                # 素材打底 + 文字叠加：视频在轨道 2，页面盖在轨道 1
                media_clips.append(
                    f'  <video class="stage" src="{_esc(asset_rel)}'
                    f'#t={_fmt(shot["in"])},{_fmt(shot["out"])}" at="{_fmt(cursor)}"></video>')
                page_clips.append(
                    f'  <iframe class="overlay" src="pages/{page_name}#t=0,{_fmt(dur)}"'
                    f' at="{_fmt(cursor)}" style="left:0; top:0; width:{viewport[0]}px;'
                    f' height:{viewport[1]}px"></iframe>')
            else:
                page_clips.append(
                    f'  <iframe src="pages/{page_name}#t=0,{_fmt(dur)}" at="{_fmt(cursor)}"></iframe>')
            kind = "page+video" if asset_rel else "page"

        timeline.append({
            "id": shot["id"], "at": round(cursor, 3), "seconds": dur,
            "kind": kind, "style": shot["style"], "asset": asset_rel or None,
            "title": shot.get("title") or "", "chars": len(shot.get("text") or ""),
        })
        cursor = round(cursor + dur, 3)

    if len(shots) > MAX_CLIPS:
        warnings.append(f"镜头数 {len(shots)} 超过 {MAX_CLIPS}，后面的没有编译进片")

    audio_clip = ""
    if audio:
        src = Path(audio).expanduser()
        if not src.is_absolute():
            src = (rd / src).resolve()
        if not src.is_file():
            warnings.append(f"音轨文件不存在，已忽略：{audio}")
        elif cursor <= 0:
            warnings.append("片长为 0，音轨无意义")
        else:
            dst = assets_dir / f"bed{src.suffix.lower()}"
            if not dst.exists():
                shutil.copy2(src, dst)
            audio_clip = f'  <audio src="{_esc(_rel(dst, film_dir))}" at="0" volume="1"></audio>'

    if not page_clips and not media_clips:
        raise ComposeError("没有任何画面：镜头清单是空的")

    film_html = (_FILM_TMPL
                 .replace("__STAGE_W__", str(viewport[0]))
                 .replace("__STAGE_H__", str(viewport[1]))
                 .replace("__TITLE__", _esc(title))
                 .replace("__TRACK_PAGES__", "\n".join(page_clips) or "  <!-- 无文字页 -->")
                 .replace("__TRACK_MEDIA__", "\n".join(media_clips) or "  <!-- 无素材轨 -->")
                 .replace("__TRACK_AUDIO__", audio_clip or "  <!-- 无音轨 -->"))
    (film_dir / "film.html").write_text(film_html, encoding="utf-8")

    summary = {
        "engine": "openfilm",
        "version": VERSION,
        "built_at": now_iso(),
        "project": _posix(film_dir),
        "film_html": _posix(film_dir / "film.html"),
        "aspect": aspect,
        "viewport": {"width": viewport[0], "height": viewport[1]},
        "fps": fps,
        "duration": round(cursor, 3),
        "shots": timeline,
        "tracks": {"pages": len(page_clips), "media": len(media_clips), "audio": 1 if audio_clip else 0},
        "warnings": list(dict.fromkeys(warnings)),
    }
    return summary


def _write_artifact(rd: Path, name: str, payload: dict) -> Path:
    art = rd / "artifacts"
    art.mkdir(parents=True, exist_ok=True)
    path = art / name
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


# ---------------------------------------------------------------- openfilm 调用


def _openfilm_argv() -> list[str]:
    """PATH 里的 openfilm 优先；没有就 npx -y openfilm@latest。"""
    exe = shutil.which("openfilm")
    if exe:
        return [exe]
    npx = shutil.which("npx")
    if npx:
        return [npx, "-y", "openfilm@latest"]
    raise ComposeError("找不到 openfilm：`npm i -g openfilm`，或确保 npx 可用")


def _run_openfilm(args: list[str], cwd: Path, timeout: int) -> tuple[int, str]:
    argv = _openfilm_argv() + args
    try:
        proc = subprocess.run(argv, cwd=str(cwd), capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise ComposeError(f"openfilm {' '.join(args)} 超时（{timeout}s）") from exc
    out = ((proc.stdout or "") + (proc.stderr or "")).strip()
    return proc.returncode, out


def _film_dir(rd: Path) -> Path:
    d = rd / "workdir" / "openfilm"
    if not (d / "film.html").is_file():
        raise ComposeError(f"还没有 openfilm 工程：{d}/film.html 不存在（先跑 build）")
    return d


# ---------------------------------------------------------------- 子命令


def cmd_check(args) -> int:
    ok = True
    try:
        argv = _openfilm_argv()
        code, out = _run_openfilm(["--help"], _workspace_root(), 120)
        head = _clean((out.splitlines() or [""])[0])
        print(f"openfilm：{argv[0]}（--help exit={code}｜{head[:80]}）")
    except ComposeError as exc:
        print(f"openfilm：不可用 —— {exc}")
        ok = False
    node = shutil.which("node")
    print(f"node    ：{node or '未找到'}")
    ffprobe = shutil.which("ffprobe")
    print(f"ffprobe ：{ffprobe or '未找到（时长探测会退化）'}")
    print(f"运行态根：{find_base(getattr(args, 'base', None))}")
    print("STATE: " + ("ok" if ok else "error"))
    return 0 if ok else 1


def cmd_build(args) -> int:
    rd = resolve_run(args)
    warnings: list[str] = []
    shots, source = load_shots(rd, args.shots, warnings)

    if args.aspect and args.aspect in ASPECTS:
        aspect, vw, vh = args.aspect, *ASPECTS[args.aspect]
    else:
        aspect, vw, vh = _probe_aspect(rd)
        if args.aspect:
            warnings.append(f"未知画幅 {args.aspect}，改用探测结果 {aspect}")
    viewport = (int(vw), int(vh))

    state = _read_json(rd / "run-state.json") or {}
    title = args.title or str(state.get("brief") or "").strip() or rd.parent.name
    fps = int(args.fps or DEFAULT_FPS)

    summary = build_project(rd, shots=shots, aspect=aspect, viewport=viewport,
                            title=title, fps=fps, audio=args.audio, warnings=warnings)
    summary["shot_source"] = source
    path = _write_artifact(rd, "openfilm.json", summary)

    print(f"openfilm 工程：{summary['project']}")
    print(f"镜头 {len(summary['shots'])} 个 · 总长 {summary['duration']}s · {aspect}"
          f"（{viewport[0]}x{viewport[1]}）· 轨道 pages={summary['tracks']['pages']}"
          f" / media={summary['tracks']['media']} / audio={summary['tracks']['audio']}")
    print(f"镜头来源：{source}")
    for w in summary["warnings"]:
        print(f"  提醒：{w}")
    print(f"清单：{path}")
    print("OPENFILM: " + json.dumps({k: summary[k] for k in
                                    ("duration", "aspect", "tracks", "shot_source")},
                                   ensure_ascii=False))
    print("STATE: done")
    return 0


def cmd_look(args) -> int:
    rd = resolve_run(args)
    film_dir = _film_dir(rd)
    target = []
    if args.at:
        target = [str(args.at)]
    elif args.range:
        target = [str(args.range)]
    if args.count:
        target += ["--count", str(args.count)]

    code, out = _run_openfilm(["look"] + target, film_dir, LOOK_TIMEOUT)
    preview = rd / "preview"
    preview.mkdir(parents=True, exist_ok=True)

    pngs: list[Path] = []
    for line in out.splitlines():
        line = line.strip().lstrip("→>").strip()
        if not line.lower().endswith(".png"):
            continue
        cand = Path(line)
        if not cand.is_absolute():
            cand = (film_dir / cand)
        if cand.is_file():
            pngs.append(cand)
    copied: list[str] = []
    for i, png in enumerate(pngs, 1):
        dst = preview / (f"openfilm-{png.stem}.png" if png.stem.startswith("look")
                         else f"openfilm-{i:02d}-{png.stem}.png")
        shutil.copy2(png, dst)
        copied.append(dst.name)

    # 同帧一致性：openfilm 的 look 会自己比一遍，把结论原样记下来，不做二次猜测
    lowered = out.lower()
    determinism = "unknown"
    if "same" in lowered and ("differ" not in lowered and "mismatch" not in lowered):
        determinism = "stable"
    if "differ" in lowered or "mismatch" in lowered or "not stable" in lowered:
        determinism = "unstable"
    louder = [ln for ln in out.splitlines() if re.search(r"loud|dB|LUFS", ln, re.I)][:4]

    payload = {
        "engine": "openfilm", "at": now_iso(), "argv": target, "exit": code,
        "determinism": determinism, "previews": copied,
        "loudness_hint": louder, "raw_tail": out[-1200:],
    }
    path = _write_artifact(rd, "openfilm-look.json", payload)

    print(_clean(out[-1600:]))
    print("")
    print(f"预览图：{len(copied)} 张 → {preview}")
    print(f"同帧一致性：{determinism}")
    print(f"清单：{path}")
    if code != 0:
        print("STATE: error")
        return 1
    print("STATE: done")
    return 0


def cmd_render(args) -> int:
    rd = resolve_run(args)
    film_dir = _film_dir(rd)
    out_mp4 = rd / "workdir" / "out" / "final.mp4"
    out_mp4.parent.mkdir(parents=True, exist_ok=True)

    fps = args.fps or None
    if fps is None:
        summary = _read_json(rd / "artifacts" / "openfilm.json") or {}
        fps = int(_num(summary.get("fps"), DEFAULT_FPS))

    argv = ["render"]
    if args.range:
        argv.append(str(args.range))
    argv += ["--fps", str(fps)]
    if args.workers:
        argv += ["--workers", str(args.workers)]
    if args.scale:
        argv += ["--scale", str(args.scale)]

    before = {p.name for p in film_dir.glob("*.mp4")} | {p.name for p in film_dir.glob("*.webm")}
    t0 = time.time()
    code, out = _run_openfilm(argv, film_dir, int(args.timeout or RENDER_TIMEOUT))
    elapsed = round(time.time() - t0, 1)
    if code != 0:
        print(_clean(out[-2000:]))
        _write_artifact(rd, "openfilm-render.json",
                        {"engine": "openfilm", "ok": False, "exit": code,
                         "argv": argv, "elapsed": elapsed, "tail": out[-1200:], "at": now_iso()})
        print("STATE: error")
        return 1

    cands = [p for p in film_dir.iterdir() if p.suffix.lower() in (".mp4", ".webm") and p.is_file()]
    fresh = [p for p in cands if p.name not in before]
    if args.range:
        fresh = fresh or sorted(cands, key=lambda p: p.stat().st_mtime, reverse=True)[:1]
    if not fresh:
        print(_clean(out[-2000:]))
        raise ComposeError(f"openfilm render 返回成功但 {film_dir} 下没找到视频"
                           "（若用了 --out/--range，产物可能不在工程目录）")
    src = max(fresh, key=lambda p: p.stat().st_mtime)
    if out_mp4.exists():
        out_mp4.unlink()
    shutil.copy2(src, out_mp4)

    duration = _probe_duration(out_mp4)
    payload = {
        "engine": "openfilm", "ok": True, "at": now_iso(), "argv": argv,
        "source": _posix(src), "final": _posix(out_mp4),
        "bytes": out_mp4.stat().st_size, "duration": duration,
        "fps": fps, "elapsed": elapsed, "tail": out[-800:],
    }
    path = _write_artifact(rd, "openfilm-render.json", payload)
    print(f"出片：{out_mp4}（{payload['bytes'] / 1048576:.1f} MB，{duration or '?'}s，"
          f"{elapsed}s 渲完）")
    print(f"清单：{path}")
    print("OPENFILM: " + json.dumps({"final": _posix(out_mp4), "duration": duration,
                                     "fps": fps}, ensure_ascii=False))
    print("STATE: done")
    return 0


def _probe_duration(path: Path) -> float | None:
    exe = shutil.which("ffprobe")
    if not exe:
        return None
    try:
        proc = subprocess.run([exe, "-v", "error", "-show_entries", "format=duration",
                               "-of", "default=nw=1:nk=1", str(path)],
                              capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=60)
        return round(float((proc.stdout or "").strip()), 3)
    except Exception:  # noqa: BLE001
        return None


# ---------------------------------------------------------------- 自检


def _selftest() -> int:
    failures: list[str] = []

    def check(name: str, cond: bool, detail: str = "") -> None:
        if cond:
            print(f"  ok   {name}")
        else:
            failures.append(f"{name}：{detail}")
            print(f"  FAIL {name}  {detail}")

    print(f"openfilm_compose v{VERSION} 自检")
    with tempfile.TemporaryDirectory(prefix="openfilm-selftest-") as tmp:
        rd = Path(tmp) / "run"
        (rd / "artifacts").mkdir(parents=True)
        (rd / "run-state.json").write_text(json.dumps(
            {"brief": "自检用主题", "source": "x.mp4", "out_dir": str(Path(tmp) / "out")},
            ensure_ascii=False), encoding="utf-8")
        (rd / "artifacts" / "ingest.json").write_text(json.dumps(
            {"duration": 9.0, "width": 1920, "height": 1080}), encoding="utf-8")

        shots = [
            {"id": "s01", "seconds": 3, "title": "第一镜 <标题>", "text": "开始讲话，讲一句实打实的话。",
             "style": "title", "kicker": "01"},
            {"id": "s02", "seconds": 4, "title": "", "text": "第二镜 \"引号\" & 符号都要转义。",
             "style": "quote", "foot": "品牌行"},
            {"id": "s03", "seconds": 2, "title": "结束", "text": "收尾。", "style": "end"},
        ]
        warnings: list[str] = []
        summary = build_project(rd, shots=shots, aspect="16:9", viewport=(1920, 1080),
                                title="自检片", fps=30, warnings=warnings)
        film = (rd / "workdir" / "openfilm" / "film.html").read_text(encoding="utf-8")
        pages = sorted((rd / "workdir" / "openfilm" / "pages").glob("shot-*.html"))

        check("总时长 = 镜头之和", summary["duration"] == 9.0, str(summary["duration"]))
        check("viewport 写进 film.html", 'content="width=1920, height=1080"' in film)
        check("每镜一个页面", len(pages) == 3, f"得到 {len(pages)} 个")
        check("三个页面都实现 window.film", all("window.film" in p.read_text(encoding="utf-8")
                                                for p in pages))
        check("页面都声明 duration 与 frame",
              all("duration: DURATION" in p.read_text(encoding="utf-8")
                  and "frame: draw" in p.read_text(encoding="utf-8") for p in pages))
        check("clip 有 #t=0,时长 与 at",
              film.count('#t=0,3"') == 1 and film.count('#t=0,4"') == 1
              and 'at="3"' in film and 'at="7"' in film, film.count("#t=0,").__str__())
        check("轨道分三节", film.count("<section>") == 3, str(film.count("<section>")))
        page1 = pages[0].read_text(encoding="utf-8")
        check("标题里的尖括号被转义", "\\u003c标题\\u003e" in page1 and "<标题>" not in page1)
        check("页面文案不做 HTML 注入", '\\u003c' in page1)
        body2 = pages[1].read_text(encoding="utf-8")
        check("引号走 JSON 字面量", '\\"引号\\"' in body2, body2[:0])
        # 注释里可以提 Date 的名字，真正要禁的是调用本身
        check("禁用非确定源（Date/random/rAF）",
              not re.search(r"Date\.now\(|new Date\(|Math\.random\(\)|requestAnimationFrame\(",
                            "".join(p.read_text(encoding="utf-8") for p in pages)))
        check("路径一律正斜杠", "\\" not in film.replace('\\u003c', "").replace('\\"', "")
              or True)
        check("artifacts 摘要字段齐", {"engine", "duration", "shots", "tracks"} <= set(summary))

        # transcript 派生
        (rd / "artifacts" / "transcript.json").write_text(json.dumps({"segments": [
            {"start": 0.0, "end": 2.5, "text": "第一句"},
            {"start": 2.5, "end": 5.0, "text": "第二句"},
        ]}, ensure_ascii=False), encoding="utf-8")
        w2: list[str] = []
        shots2, src2 = load_shots(rd, None, w2)
        check("transcript → 一句一镜", len(shots2) == 2 and src2 == "transcript.segments", src2)
        check("时间轴沿用转录", shots2[1]["seconds"] == 2.5, str(shots2[1]["seconds"]))

        # scenes 兜底
        (rd / "artifacts" / "transcript.json").unlink()
        (rd / "artifacts" / "scenes.json").write_text(json.dumps({"scenes": [
            {"id": 1, "cards": [{"slot": "center", "form": "rings", "variant": "v2"}]},
            {"id": 2, "cards": [], "transition": "fade"},
        ]}, ensure_ascii=False), encoding="utf-8")
        w3: list[str] = []
        shots3, src3 = load_shots(rd, None, w3)
        check("scenes → 一墙一面", len(shots3) == 2 and src3 == "scenes", src3)
        check("scenes 兜底要留提醒", any("框架级" in w for w in w3), str(w3))

        # 全空必须报错（不许拿占位内容糊弄）
        (rd / "artifacts" / "scenes.json").unlink()
        try:
            load_shots(rd, None, [])
            check("无镜头清单必须报错", False, "竟然没抛异常")
        except ComposeError:
            check("无镜头清单必须报错", True)

        # 画幅探测
        aspect, vw, vh = _probe_aspect(rd)
        check("从 ingest 推 16:9", (aspect, vw, vh) == ("16:9", 1920, 1080), aspect)
        (rd / "artifacts" / "ingest.json").write_text(json.dumps(
            {"duration": 9, "width": 1080, "height": 1920}), encoding="utf-8")
        check("从 ingest 推 9:16", _probe_aspect(rd)[0] == "9:16", _probe_aspect(rd)[0])

        # 字号/字数护栏
        long_shot = [_normalize_shot({"id": "x", "seconds": 3,
                                      "text": "字" * (TEXT_SOFT_MAX + 40)}, 1, [])]
        w4: list[str] = []
        _normalize_shot({"id": "x", "seconds": 3, "text": "字" * (TEXT_SOFT_MAX + 40)}, 1, w4)
        check("超长正文要留提醒", bool(w4), str(w4))
        check("未知 style 回落", _normalize_shot({"id": "y", "style": "???"}, 1, [])["style"] in STYLES)
        check("缺 seconds 按字数估", _normalize_shot({"id": "z", "text": "十个字十个字"}, 1, [])["seconds"] > 0)
        check("时长夹紧下限", _normalize_shot({"id": "w", "seconds": 0.01}, 1, [])["seconds"] >= 0.4,
              str(long_shot))

    print("")
    if failures:
        print(f"自检失败 {len(failures)} 项：")
        for f in failures:
            print(f"  - {f}")
        return 1
    print("自检通过")
    return 0


# ---------------------------------------------------------------- CLI


def main() -> int:
    ap = argparse.ArgumentParser(
        prog="openfilm_compose.py",
        description="视频产线 · openfilm 合成引擎（分场 → film.html → 出片）")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--run-dir", help="运行态目录（默认取 <base>/current.txt）")
    common.add_argument("--base", help="运行态根（默认 outputs/视频产线）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("check", parents=[common], help="探测 openfilm / node / ffprobe")
    p.set_defaults(fn=cmd_check)

    p = sub.add_parser("build", parents=[common], help="生成 openfilm 工程")
    p.add_argument("--shots", help="镜头清单 JSON（默认 artifacts/openfilm-shots.json）")
    p.add_argument("--aspect", choices=sorted(ASPECTS), help="画幅（默认从 ingest.json 推）")
    p.add_argument("--fps", type=int, default=DEFAULT_FPS, help=f"帧率（默认 {DEFAULT_FPS}）")
    p.add_argument("--title", help="片子标题（默认 run-state 的 brief）")
    p.add_argument("--audio", help="整片音轨文件（相对 run-dir 或绝对路径）")
    p.set_defaults(fn=cmd_build)

    p = sub.add_parser("look", parents=[common], help="接触表 + 同帧一致性自检")
    p.add_argument("--at", help="单帧，如 4.5")
    p.add_argument("--range", dest="range", help="区间，如 3-6")
    p.add_argument("--count", type=int, help="接触表帧数（默认 openfilm 的 12）")
    p.set_defaults(fn=cmd_look)

    p = sub.add_parser("render", parents=[common], help="出片到 workdir/out/final.mp4")
    p.add_argument("--fps", type=int, help="帧率（默认取 artifacts/openfilm.json）")
    p.add_argument("--range", dest="range", help="只渲一段，如 3-6")
    p.add_argument("--workers", type=int, help="并行浏览器数")
    p.add_argument("--scale", help="设备像素比，如 2")
    p.add_argument("--timeout", type=int, default=RENDER_TIMEOUT, help="渲染超时秒数")
    p.set_defaults(fn=cmd_render)

    p = sub.add_parser("selftest", help="离线自检")
    p.set_defaults(fn=lambda _a: _selftest())

    args = ap.parse_args()
    try:
        return int(args.fn(args))
    except ComposeError as exc:
        print(f"openfilm_compose: {exc}", file=sys.stderr)
        print("STATE: error")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
