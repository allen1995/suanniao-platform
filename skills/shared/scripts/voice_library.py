#!/usr/bin/env python3
"""voice_library.py — 本地参考音频音色库的扫描 / 转写 / 解析。

给 VoxCPM 这类"用参考音频克隆"的 provider 用的音色库：一个目录 + 一堆音色样本 +
（重要）每个样本的转写文本。VoxCPM 的「极致克隆」把参考音频当作已说出口的前文做
音频续写，没有转写就只能退回可控克隆，音色会漂——所以本脚本的核心动作是补
`<stem>.asr.json` 侧车，转一次存下来复用，不必每句重跑 ASR。

目录里的 `index.html`（顶层项目导出的音色清单）若存在会被读取，用来补性别 / 音色
标签 / 实测时长；没有就退化成 ffprobe 测时长。

子命令：
    scan       列出音色（id / 时长 / 性别 / 音色 / 是否已有转写）
    transcribe 为缺转写的样本生成 <stem>.asr.json（调 asr.py，faster-whisper）
    resolve    按 id 解析出一个音色（路径 + 转写），供选角表引用
    selftest   离线自检

用法：
    voice_library.py scan --dir D:/voices
    voice_library.py transcribe --dir D:/voices --model base
    voice_library.py resolve --dir D:/voices --voice voice-D98wWYqh
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

AUDIO_EXTS = (".mp3", ".wav", ".m4a", ".flac", ".ogg")
#: 参考音频的理想长度（秒）——VoxCPM 类克隆模型在这个区间最稳。
GOOD_MIN, GOOD_MAX = 3.0, 10.0
LONG_MAX = 20.0


def _die(message: str, code: int = 1) -> None:
    print(f"错误：{message}", file=sys.stderr)
    raise SystemExit(code)


def transcript_path(audio: Path) -> Path:
    return audio.with_suffix(".asr.json")


def load_transcript(audio: Path) -> str | None:
    """读侧车转写；兼容 {"text":…} 与 {"segments":[{text}]} 两种形态。"""
    side = transcript_path(audio)
    if not side.is_file():
        return None
    try:
        data = json.loads(side.read_text(encoding="utf-8-sig"))
    except (json.JSONDecodeError, OSError):
        return None
    if not isinstance(data, dict):
        return None
    text = data.get("text")
    if isinstance(text, str) and text.strip():
        return text.strip()
    segments = data.get("segments")
    if isinstance(segments, list):
        joined = "".join(str(seg.get("text") or "") for seg in segments if isinstance(seg, dict))
        return joined.strip() or None
    return None


def _probe_duration(audio: Path) -> float:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return 0.0
    try:
        proc = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", str(audio)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        return float((proc.stdout or "0").strip() or 0)
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return 0.0


def read_index_catalog(directory: Path) -> dict[str, dict]:
    """从 index.html 的 ROWS 里取性别/音色/时长标注；没有就返回空。"""
    index = directory / "index.html"
    if not index.is_file():
        return {}
    try:
        html = index.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return {}
    match = re.search(r"const\s+ROWS\s*=\s*(\[.*?\]);", html, re.S)
    if not match:
        return {}
    try:
        rows = json.loads(match.group(1))
    except json.JSONDecodeError:
        return {}
    catalog: dict[str, dict] = {}
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        filename = str(row.get("file") or "")
        if filename:
            catalog[Path(filename).stem] = row
    return catalog


def fit_label(duration: float) -> str:
    if duration <= 0:
        return "unknown"
    if duration < GOOD_MIN:
        return "too_short"
    if duration <= GOOD_MAX:
        return "good"
    if duration <= LONG_MAX:
        return "long"
    return "too_long"


# ── 参考音频裁剪（长样本 → 最佳区间）──────────────────────────
_SILENCE_START = re.compile(r"silence_start:\s*([0-9.]+)")
_SILENCE_END = re.compile(r"silence_end:\s*([0-9.]+)")


def speech_segments(stderr: str, total: float) -> list[tuple[float, float]]:
    """把 ffmpeg silencedetect 输出反转成「有声区间」列表。

    长参考音频直接喂给克隆模型既慢又不涨质量，裁到一句话最稳；按静音切能避免
    把词切两半（半个字的参考比长参考更伤音色）。
    """
    silences: list[tuple[float, float]] = []
    pending: float | None = None
    for line in stderr.splitlines():
        found = _SILENCE_START.search(line)
        if found:
            pending = float(found.group(1))
            continue
        found = _SILENCE_END.search(line)
        if found and pending is not None:
            silences.append((pending, float(found.group(1))))
            pending = None
    if pending is not None:
        silences.append((pending, total))
    segments: list[tuple[float, float]] = []
    cursor = 0.0
    for start, end in sorted(silences):
        if start > cursor:
            segments.append((cursor, min(start, total)))
        cursor = max(cursor, end)
    if cursor < total:
        segments.append((cursor, total))
    return [(round(s, 3), round(e, 3)) for s, e in segments if e - s > 0.2]


def pick_window(segments: list[tuple[float, float]], total: float,
                target: float = 7.0, max_len: float = GOOD_MAX,
                max_gap: float = 0.4) -> tuple[float, float]:
    """挑一段连续有声的窗口：优先凑够 target 秒，绝不超 max_len，跨大静音就停。"""
    if not segments:
        return 0.0, round(min(total, max_len), 3)
    best = (segments[0][0], min(segments[0][1], segments[0][0] + max_len))
    for index, (start, end) in enumerate(segments):
        cursor_end = end
        for follow_start, follow_end in segments[index + 1:]:
            if follow_start - cursor_end > max_gap:
                break
            if follow_end - start > max_len:
                break
            cursor_end = follow_end
            if cursor_end - start >= target:
                break
        candidate = (start, min(cursor_end, start + max_len))
        if (candidate[1] - candidate[0]) > (best[1] - best[0]):
            best = candidate
        if best[1] - best[0] >= target:
            break
    return round(best[0], 3), round(best[1], 3)


def probe_speech_segments(audio: Path, total: float) -> list[tuple[float, float]]:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return []
    try:
        proc = subprocess.run(
            [ffmpeg, "-hide_banner", "-nostats", "-i", str(audio),
             "-af", "silencedetect=noise=-35dB:d=0.3", "-f", "null", "-"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
    except (OSError, subprocess.TimeoutExpired):
        return []
    return speech_segments(proc.stderr or "", total)


def crop(src: Path, dst: Path, start: float, end: float) -> Path:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        _die("需要 ffmpeg 裁剪参考音频")
    dst.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{start:.3f}",
         "-to", f"{end:.3f}", "-i", str(src), "-ac", "1", "-ar", "24000", str(dst)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
    if proc.returncode != 0 or not dst.is_file() or dst.stat().st_size == 0:
        _die(f"裁剪失败（{src.name}）：{(proc.stderr or '').strip()[-200:]}")
    return dst


# ── 形象原型归类（按同性别内的基频分位排挡）────────────────────
FEMALE_LADDER = ("少女 / 元气女主", "温婉女主 / 治愈系", "御姐 / 成熟女", "低沉女声 / 冷静女配")
MALE_LADDER = ("少年 / 清朗男", "冷峻男主 / 都市精英", "深情熟男 / 磁性男", "霸总 / 大叔 / 旁白")
NEUTRAL_LADDER = ("中性 / 旁白叙述",)


def _ladder(gender: str) -> tuple[str, ...]:
    if "女" in gender:
        return FEMALE_LADDER
    if "男" in gender:
        return MALE_LADDER
    return NEUTRAL_LADDER


def classify(entries: list[dict]) -> dict[str, list[dict]]:
    """按性别分组、组内按基频从高到低分成 4 档（高低 → 年轻/清亮 vs 低沉/成熟）。"""
    groups: dict[str, list[dict]] = {}
    for entry in entries:
        f0 = float(entry.get("f0_med") or 0)
        if f0 <= 0:
            continue
        groups.setdefault(entry.get("gender") or "中性", []).append(entry)
    result: dict[str, list[dict]] = {}
    for gender, items in groups.items():
        ladder = _ladder(gender)
        ordered = sorted(items, key=lambda e: float(e.get("f0_med") or 0), reverse=True)
        for rank, entry in enumerate(ordered):
            slot = min(len(ladder) - 1, rank * len(ladder) // max(1, len(ordered)))
            label = ladder[slot]
            result.setdefault(label, []).append(entry)
    return result


def scan(directory: Path) -> list[dict]:
    if not directory.is_dir():
        _die(f"音色库目录不存在：{directory}")
    catalog = read_index_catalog(directory)
    entries: list[dict] = []
    for audio in sorted(directory.iterdir()):
        if not audio.is_file() or audio.suffix.lower() not in AUDIO_EXTS:
            continue
        meta = catalog.get(audio.stem, {})
        # 实测优先：裁剪后的样本与 index.html 里的原始时长已经对不上，标注只用来补性别/基频
        duration = _probe_duration(audio) or float(meta.get("dur") or 0)
        text = load_transcript(audio)
        entries.append({
            "id": audio.stem,
            "path": str(audio),
            "bytes": audio.stat().st_size,
            "duration": round(duration, 2),
            "fit": fit_label(duration),
            "gender": meta.get("gender") or "",
            "timbre": meta.get("timbre") or "",
            "f0_med": round(float(meta.get("f0_med") or 0), 1),
            "pace": meta.get("pace") or "",
            "has_transcript": bool(text),
            "transcript_chars": len(text or ""),
            "transcript_head": (text or "")[:24],
        })
    return entries


def resolve_voice(directory: Path, voice_id: str) -> dict | None:
    """按 id 找参考音频；转写取侧车。找不到返回 None。"""
    stem = Path(voice_id).stem
    for audio in sorted(directory.iterdir()) if directory.is_dir() else []:
        if audio.is_file() and audio.suffix.lower() in AUDIO_EXTS and audio.stem == stem:
            return {"id": audio.stem, "path": str(audio), "text": load_transcript(audio)}
    return None


def _asr_cli() -> Path:
    return Path(__file__).resolve().parent / "asr.py"


def _to_simplified(text: str) -> str:
    """whisper 对中文常出繁体（"感覺/鬆弱"）。装了就转简体，没装就原样保留。"""
    try:
        import zhconv
    except ImportError:
        return text
    try:
        return zhconv.convert(text, "zh-cn")
    except Exception:  # noqa: BLE001 — 转换只是润色，失败不该毁掉转写
        return text


def transcribe_one(audio: Path, model: str, force: bool = False) -> tuple[bool, str]:
    """生成 <stem>.asr.json。返回 (是否成功, 说明)。"""
    side = transcript_path(audio)
    if side.is_file() and not force:
        return True, "已存在，跳过"
    asr = _asr_cli()
    if not asr.is_file():
        return False, f"找不到 asr.py：{asr}"
    with_out = side.with_suffix(".tmp.json")
    cmd = [sys.executable, str(asr), "transcribe", "-i", str(audio),
           "--format", "json", "-o", str(with_out), "--model", model]
    proc = subprocess.run(cmd, capture_output=True, text=True,
                          encoding="utf-8", errors="replace")
    if proc.returncode != 0 or not with_out.is_file():
        with_out.unlink(missing_ok=True)
        tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-1:]
        return False, f"ASR 失败：{tail[0] if tail else '无输出'}"
    try:
        data = json.loads(with_out.read_text(encoding="utf-8-sig"))
    except (json.JSONDecodeError, OSError) as exc:
        with_out.unlink(missing_ok=True)
        return False, f"ASR 输出不可解析：{exc}"
    segments = data.get("segments") or []
    text = "".join(str(seg.get("text") or "") for seg in segments if isinstance(seg, dict)).strip()
    if not text:
        with_out.unlink(missing_ok=True)
        return False, "ASR 结果为空（样本可能是纯音乐/静音）"
    text = _to_simplified(text)
    side.write_text(json.dumps({
        "text": text,
        "language": data.get("language") or "",
        "model": data.get("model") or model,
        "source": audio.name,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    with_out.unlink(missing_ok=True)
    return True, f"已写入 {side.name}（{len(text)} 字）"


def cmd_scan(a) -> int:
    entries = scan(Path(a.dir).expanduser().resolve())
    if a.json:
        Path(a.json).expanduser().write_text(
            json.dumps(entries, ensure_ascii=False, indent=2), encoding="utf-8")
    ready = sum(1 for e in entries if e["has_transcript"])
    print(f"音色库：{a.dir}\n共 {len(entries)} 个样本，{ready} 个已有转写")
    for e in entries:
        mark = "✅" if e["has_transcript"] else "—"
        print(f"  {mark} {e['id']:<24} {e['duration']:>5.2f}s {e['fit']:<9} "
              f"{e['gender']:<6} {e['timbre']}")
    return 0


def cmd_transcribe(a) -> int:
    directory = Path(a.dir).expanduser().resolve()
    entries = [e for e in scan(directory) if a.force or not e["has_transcript"]]
    if a.limit:
        entries = entries[: a.limit]
    if not entries:
        print("没有需要转写的样本。")
        return 0
    print(f"待转写 {len(entries)} 个（model={a.model}）")
    failed = 0
    for i, entry in enumerate(entries, 1):
        ok, note = transcribe_one(Path(entry["path"]), a.model, force=a.force)
        print(f"  [{i}/{len(entries)}] {entry['id']}: {'✅' if ok else '❌'} {note}")
        failed += 0 if ok else 1
    print(f"完成：成功 {len(entries) - failed}，失败 {failed}")
    return 0 if failed == 0 else 1


def cmd_resolve(a) -> int:
    found = resolve_voice(Path(a.dir).expanduser().resolve(), a.voice)
    if not found:
        _die(f"音色库里找不到 {a.voice}")
    print(json.dumps(found, ensure_ascii=False, indent=2))
    return 0


def cmd_trim(a) -> int:
    source = Path(a.dir).expanduser().resolve()
    out = (Path(a.out).expanduser().resolve() if a.out
           else source.parent / f"{source.name}-fit")
    out.mkdir(parents=True, exist_ok=True)
    index = source / "index.html"
    if index.is_file():
        shutil.copy2(index, out / "index.html")  # 性别/基频标注要跟着走，否则原型分档会全空
    entries = scan(source)
    trimmed: list[tuple[str, float, float]] = []
    for entry in entries:
        audio = Path(entry["path"])
        if entry["duration"] <= GOOD_MAX:
            shutil.copy2(audio, out / audio.name)
            side = transcript_path(audio)
            if side.is_file():
                shutil.copy2(side, out / side.name)
            continue
        segments = probe_speech_segments(audio, entry["duration"])
        start, end = pick_window(segments, entry["duration"],
                                 target=a.target, max_len=a.max_len)
        note = ""
        if end - start < GOOD_MIN:
            # 静音检测把样本切得过碎（背景音乐/呼吸被当成语音）→ 整体前段比 1.7s 碎片更稳
            start, end = 0.0, min(entry["duration"], max(a.max_len, GOOD_MIN))
            note = "（语音段过短，回退为开头窗口）"
        crop(audio, out / (audio.stem + ".wav"), start, end)
        kept = end - start
        trimmed.append((entry["id"], entry["duration"], round(kept, 2)))
        print(f"  ✂ {entry['id']}: {entry['duration']:.2f}s → {kept:.2f}s"
              f"（{start:.2f}-{end:.2f}）{note}")
    print(f"\n输出：{out}")
    print(f"共 {len(entries)} 个样本，裁剪 {len(trimmed)} 个，其余原样复制")
    if trimmed:
        print("⚠️ 裁剪后的样本需用新转写："
              f"voice_library.py transcribe --dir \"{out}\" --force")
    return 0


_ARCHETYPE_ORDER = (
    "少女 / 元气女主", "温婉女主 / 治愈系", "御姐 / 成熟女", "低沉女声 / 冷静女配",
    "少年 / 清朗男", "冷峻男主 / 都市精英", "深情熟男 / 磁性男", "霸总 / 大叔 / 旁白",
    "中性 / 旁白叙述",
)


def cmd_mapping(a) -> int:
    entries = scan(Path(a.dir).expanduser().resolve())
    grouped = classify(entries)
    print("| 形象原型 | 音色 id | 基频中位 | 参考时长 | 转写开头 |")
    print("|---|---|---|---|---|")
    for label in _ARCHETYPE_ORDER:
        for entry in sorted(grouped.get(label, []),
                            key=lambda e: float(e.get("f0_med") or 0),
                            reverse=True)[: a.per_group]:
            suffix = "" if entry["fit"] == "good" else f"（{entry['fit']}）"
            print(f"| {label} | `{entry['id']}` | {entry['f0_med']} Hz | "
                  f"{entry['duration']}s{suffix} | {entry['transcript_head']} |")
    return 0


def _selftest() -> int:
    print("voice_library 自检（离线）...", file=sys.stderr)
    assert fit_label(0) == "unknown" and fit_label(2) == "too_short"
    assert fit_label(5) == "good" and fit_label(15) == "long" and fit_label(30) == "too_long"
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        audio = root / "voice-abc.mp3"
        audio.write_bytes(b"ID3fake")
        assert load_transcript(audio) is None
        transcript_path(audio).write_text(json.dumps({"text": "参考音频的转写"}), encoding="utf-8")
        assert load_transcript(audio) == "参考音频的转写"
        transcript_path(audio).write_text(
            json.dumps({"segments": [{"text": "第一段"}, {"text": "第二段"}]}), encoding="utf-8")
        assert load_transcript(audio) == "第一段第二段"
        (root / "index.html").write_text(
            'const ROWS=[{"file":"voice-abc.mp3","dur":6.5,"gender":"女声","timbre":"清亮"}];',
            encoding="utf-8")
        entries = scan(root)
        assert len(entries) == 1 and entries[0]["fit"] == "good", "扫描/时长标注"
        assert entries[0]["gender"] == "女声" and entries[0]["has_transcript"], "index 标注与转写"
        resolved = resolve_voice(root, "voice-abc")
        assert resolved and resolved["text"] == "第一段第二段", "resolve 取侧车"
        assert resolve_voice(root, "nope") is None, "未知 id 返回 None"
    # 静音反转 + 窗口挑选（纯函数）
    segs = speech_segments("silence_start: 0.0\nsilence_end: 1.0\n"
                           "silence_start: 4.0\nsilence_end: 4.5\n", 10.0)
    assert segs[0] == (1.0, 4.0) and segs[-1][1] == 10.0, "有声区间反转"
    start, end = pick_window([(0.5, 3.0), (3.2, 6.0), (6.1, 9.0)], 12.0, target=7.0, max_len=10.0)
    assert start == 0.5 and 7.0 <= end - start <= 10.0, "窗口不超过上限且尽量凑够目标"
    start2, end2 = pick_window([], 30.0, target=7.0, max_len=10.0)
    assert (start2, end2) == (0.0, 10.0), "无静音信息时按上限截"
    assert pick_window([(0.0, 3.0)], 5.0, target=7.0, max_len=10.0) == (0.0, 3.0), "整段有声就全留"
    # 原型分档：同性别内基频从高到低排
    grouped = classify([
        {"gender": "女声", "f0_med": 300}, {"gender": "女声", "f0_med": 250},
        {"gender": "女声", "f0_med": 200}, {"gender": "女声", "f0_med": 150},
        {"gender": "男声", "f0_med": 210}, {"gender": "男声", "f0_med": 150},
        {"gender": "男声", "f0_med": 120}, {"gender": "男声", "f0_med": 90},
    ])
    assert len(grouped["少女 / 元气女主"]) == 1 and len(grouped["御姐 / 成熟女"]) == 1
    assert grouped["少女 / 元气女主"][0]["f0_med"] == 300, "最高基频进最高档"
    assert grouped["霸总 / 大叔 / 旁白"][0]["f0_med"] == 90, "最低基频进最低档"
    print("✅ selftest 通过（时长分级 / 侧车解析 / index 读取 / resolve / 裁剪窗口 / 原型分档）")
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="本地参考音频音色库（扫描 / 转写 / 解析）")
    sub = ap.add_subparsers(dest="cmd")

    ps = sub.add_parser("scan", help="列出音色")
    ps.add_argument("--dir", required=True)
    ps.add_argument("--json", help="把清单写到该路径")
    ps.set_defaults(func=cmd_scan)

    pt = sub.add_parser("transcribe", help="生成参考音频转写侧车")
    pt.add_argument("--dir", required=True)
    pt.add_argument("--model", default="base")
    pt.add_argument("--force", action="store_true", help="已有转写也重跑")
    pt.add_argument("--limit", type=int, default=0, help="只处理前 N 个（试跑用）")
    pt.set_defaults(func=cmd_transcribe)

    pr = sub.add_parser("resolve", help="按 id 解析参考音频 + 转写")
    pr.add_argument("--dir", required=True)
    pr.add_argument("--voice", required=True)
    pr.set_defaults(func=cmd_resolve)

    ptr = sub.add_parser("trim", help="把过长样本裁到最佳参考区间")
    ptr.add_argument("--dir", required=True)
    ptr.add_argument("--out", help="输出目录（默认 <库名>-fit）")
    ptr.add_argument("--target", type=float, default=7.0, help="目标窗口秒数（默认 7）")
    ptr.add_argument("--max-len", dest="max_len", type=float, default=GOOD_MAX,
                     help=f"窗口上限秒数（默认 {GOOD_MAX}）")
    ptr.set_defaults(func=cmd_trim)

    pm = sub.add_parser("mapping", help="生成「形象原型 → 音色」markdown 表")
    pm.add_argument("--dir", required=True)
    pm.add_argument("--per-group", dest="per_group", type=int, default=4,
                    help="每档最多列几个（默认 4）")
    pm.set_defaults(func=cmd_mapping)

    pst = sub.add_parser("selftest", help="离线自检")
    pst.set_defaults(func=lambda _a: _selftest())
    return ap


def main() -> int:
    ap = build_parser()
    args = ap.parse_args()
    if not getattr(args, "func", None):
        ap.print_help()
        return 2
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
