#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""batch_run.py —— 动效库批处理 v0

流程（一次跑一个或多个 skill）：
  1. 从 inventory.json 读待抓单元（只过滤 status != todo / is_demo）
  2. 从本地 sparse repo 把源文件 copy 到 effects/<l1>/<id>/source/
  3. step_frames.py 抽帧（WAAPI/GSAP 钉时间轴；失败则走 capture.py screencast）
  4. ffmpeg 合成 clip.mp4 + contact-sheet.jpg
  5. 写 meta.json 草稿（status=pending_review，等人工复核 l1/质量）
  6. 进度写进 progress.json（每 10 条落一次盘，断了能续）

用法：
  python tools/batch_run.py --skills card-theater stacked-data-cards --frames 12 --span 1500
  python tools/batch_run.py --file skills/card-theater/assets/coverflow-focus.html --l1 CAM --l2 coverflow --id MOT-CAM-002
"""
import argparse
import base64
import json
import pathlib
import re
import shutil
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
INVENTORY = ROOT / "catalog" / "inventory.json"
PROGRESS = ROOT / "progress.json"
REPO = ROOT / "_source" / "repo"
EFFECTS = ROOT / "effects"

FFMPEG = r"C:\Users\Administrator\AppData\Local\Microsoft\WinGet\Packages\Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe\ffmpeg-8.1-full_build\bin\ffmpeg.exe"


def load_json(p):
    return json.load(open(p, encoding="utf-8"))


def save_json(p, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    json.dump(obj, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    json.dump(obj, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def next_id(l1, taken):
    n = 1
    while f"MOT-{l1}-{n:03d}" in taken:
        n += 1
    return f"MOT-{l1}-{n:03d}"


def guess_l1_l2(entry, skill):
    """按路径/文件名做粗分，人工后续复核。"""
    name = entry.lower()
    l2 = entry.rsplit("/", 1)[-1].replace(".html", "")
    if skill == "card-theater":
        if "coverflow" in name:
            return "CAM", "coverflow"
        if "scroll-3d-tilt" in name:
            return "CAM", "scroll-3d-tilt"
        if "aurora" in name:
            return "FX", "aurora"
        if "vuln" in name or "ai-vulnerability" in name:
            return "FX", "ai-vulnerability-showcase"
        return "CAM", l2
    if skill == "stacked-data-cards":
        if "template" in name:
            return "ENT", "stacked-card-template"
        return "ENT", l2
    if skill == "flowchart":
        return "FLW", l2
    if skill == "ppt-animation":
        return "ENT", "ppt-slide"
    return "ENT", l2


def source_local_path(entry):
    """优先本地 sparse repo；没有则返回 None（后续可 git show 取）。"""
    cand = REPO / entry
    return cand if cand.exists() else None


def run_step_frames(html_path, out_dir, frames=12, span=1500, fps=12, cols=4, settle=3000, hook=None):
    """调用 tools/step_frames.py；返回 (ok, report_json_or_None, stderr)."""
    script = ROOT / "tools" / "step_frames.py"
    cmd = [
        sys.executable, str(script),
        "--file", str(html_path),
        "--out", str(out_dir),
        "--frames", str(frames), "--span", str(span),
        "--fps", str(fps), "--cols", str(cols),
        "--settle", str(settle),
    ]
    if hook:
        cmd += ["--hook", hook]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=300000)
    report = None
    if r.stdout:
        try:
            report = json.loads(r.stdout)
        except Exception:
            pass
    return r.returncode == 0, report, r.stderr


def capture_fallback(html_path, out_dir, drive=None, steps=2, gap=1200):
    """step_frames 全失败时，走 capture.py screencast（~11fps，只能当参考）。"""
    script = ROOT / "tools" / "capture.py"
    cmd = [sys.executable, str(script),
           "--file", str(html_path), "--out", str(out_dir),
           "--settle", "3000", "--keepalive"]
    if drive:
        cmd += ["--drive", drive, "--steps", str(steps), "--gap", str(gap)]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=300000)
    try:
        report = json.loads(r.stdout)
    except Exception:
        report = {"raw": r.stdout, "stderr": r.stderr}
    return r.returncode == 0, report


def probe_animations(html_path):
    """先看页面里有几个 WAAPI 动画，为 step_frames 选 span 参数做参考。"""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        b = pw.chromium.launch(args=["--force-device-scale-factor=1", "--hide-scrollbars"])
        ctx = b.new_context(viewport={"width": 1920, "height": 1080}, device_scale_factor=1)
        page = ctx.new_page()
        page.goto(pathlib.Path(html_path).as_uri(), wait_until="load", timeout=60000)
        page.wait_for_timeout(2500)
        n = page.evaluate("() => (document.getAnimations ? document.getAnimations().length : -1)")
        gsap = page.evaluate("() => typeof window.gsap !== 'undefined'")
        swiper = page.evaluate("() => typeof window.Swiper !== 'undefined'")
        b.close()
    return n, gsap, swiper


def build_meta(rec, l1, l2, source_sha1, source_bytes, timing, props_guess):
    return {
        "schema": "effect-card/1",
        "id": rec["id"],
        "name_zh": "",
        "name_en": rec["l2"],
        "l1": l1,
        "l2": l2,
        "tags": [],
        "source": {
            "repo": "Unclecheng-li/AI_Animation",
            "commit": "3d17ba3eb0b0ea631b593bc646b01b83c8d861e4",
            "path": rec["entry"],
            "url": f"https://github.com/Unclecheng-li/AI_Animation/blob/master/{rec['entry']}",
            "license": "MIT（仓库根 LICENSE）",
            "file_sha1": source_sha1,
            "file_bytes": source_bytes,
        },
        "tech": ["html", "css-js"],
        "deps": [],
        "trigger": "load",
        "self_contained": True,
        "interactive_required": False,
        "timing": timing or {"duration_ms": None, "easing": None, "loop": False},
        "props": props_guess or [],
        "layers": None,
        "text_dependent": None,
        "capture": {},
        "reuse": {"params": {}, "integration": [], "orientation": "16:9", "risk": "待人工复核"},
        "status": "pending_review",
        "quality": None,
        "notes": "批量脚本自动生成草稿，待人工复核 l1/l2/时序/风险",
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--skills", nargs="*", default=[], help="只抓这些 skill（如 card-theater stacked-data-cards）")
    ap.add_argument("--file", default="", help="单文件抓取（仓库内相对路径）")
    ap.add_argument("--l1", default="", help="--file 时指定 L1，否则自动猜")
    ap.add_argument("--l2", default="", help="--file 时指定 L2，否则用文件名")
    ap.add_argument("--id", default="", help="--file 时指定 ID，否则自动编号")
    ap.add_argument("--frames", type=int, default=12)
    ap.add_argument("--span", type=float, default=1500, help="时间轴总长(ms)")
    ap.add_argument("--fps", type=int, default=12)
    ap.add_argument("--limit", type=int, default=0, help="本次最多抓多少条（0=全部）")
    args = ap.parse_args()

    inv = load_json(INVENTORY)
    progress = load_json(PROGRESS)
    taken = set(progress.get("captured", {}).keys())

    todos = []
    if args.file:
        entry = args.file
        it = next((x for x in inv["items"] if x["entry"] == entry), None)
        if not it:
            print("entry not in inventory:", entry); return 1
        l1 = args.l1 or guess_l1_l2(entry, it["skill"])[0]
        l2 = args.l2 or guess_l1_l2(entry, it["skill"])[1]
        mid = args.id or next_id(l1, taken)
        todos.append((mid, l1, l2, it))
    else:
        for it in inv["items"]:
            if args.skills and it["skill"] not in args.skills:
                continue
            if not it.get("is_demo"):
                continue
            mid = it.get("id") or next_id(it.get("l1") or guess_l1_l2(it["entry"], it["skill"])[0], taken)
            if mid in taken:
                continue
            l1 = it.get("l1") or guess_l1_l2(it["entry"], it["skill"])[0]
            l2 = it.get("l2") or guess_l1_l2(it["entry"], it["skill"])[1]
            todos.append((mid, l1, l2, it))
            if args.limit and len(todos) >= args.limit:
                break

    print(f"本批待抓：{len(todos)} 条")

    batch_ok = []
    batch_fail = []

    for idx, (mid, l1, l2, it) in enumerate(todos, 1):
        entry = it["entry"]
        print(f"\n[{idx}/{len(todos)}] {mid}  {l1}/{l2}  {entry}")
        local = source_local_path(entry)
        if not local:
            print("  SKIP：本地无源文件"); batch_fail.append((mid, entry, "no local source")); continue

        eff_dir = EFFECTS / l1.lower() / mid
        (eff_dir / "source").mkdir(parents=True, exist_ok=True)
        (eff_dir / "capture").mkdir(parents=True, exist_ok=True)
        dest_html = eff_dir / "source" / pathlib.Path(entry).name
        shutil.copy2(local, dest_html)
        sha1 = subprocess.run(["powershell", "-NoProfile", "-Command",
                               f"(Get-FileHash '{dest_html}' -Algorithm SHA1).Hash.ToLower()"],
                              capture_output=True, text=True).stdout.strip()
        size = dest_html.stat().st_size

        # 探测页面动画特征，用于给 span 做参考
        try:
            n_anim, gsap, swiper = probe_animations(str(dest_html))
        except Exception as e:
            n_anim, gsap, swiper = -1, False, False
            print("  probe err:", e)

        # 先试 step_frames（确定性），失败再 screencast 兜底
        ok, report, err = run_step_frames(
            str(dest_html), str(eff_dir / "capture"),
            frames=args.frames, span=args.span, fps=args.fps,
        )
        used = "step_frames"
        if not ok:
            print("  step_frames 失败，走 screencast 兜底：", err[-200:] if err else "")
            ok, report = capture_fallback(str(dest_html), str(eff_dir / "capture"))
            used = "screencast"

        if not ok:
            print("  失败：", (report or {}).get("raw", "")[-300:] if isinstance(report, dict) else "")
            batch_fail.append((mid, entry, "capture failed"))
            continue

        # 生成 poster（取中间帧）
        import glob
        frames_png = sorted(glob.glob(str(eff_dir / "capture" / "frames" / "*.png")))
        poster = eff_dir / "capture" / "poster.jpg"
        if frames_png:
            mid_frame = frames_png[len(frames_png) // 2]
            subprocess.run([FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-i", mid_frame, "-q:v", "2", str(poster)], check=False)

        # 复制 source 到 capture/frames？不行，frames 已在 capture 下。把 frames 也留一份到 source 参考不必要。
        meta = build_meta(
            {"id": mid, "l1": l1, "l2": l2, "entry": entry},
            l1, l2, sha1, size,
            timing={"duration_ms": args.span, "note": "待人工测实测曲线"},
            props_guess=[],
        )
        meta["capture"] = {
            "viewport": {"w": 1920, "h": 1080},
            "fps": report.get("effective_fps", args.fps) if isinstance(report, dict) else args.fps,
            "method": used,
            "span_s": (report or {}).get("span_s"),
            "frames": len(frames_png),
            "clip": "capture/clip.mp4",
            "contact_sheet": "capture/contact-sheet.jpg",
            "poster": "capture/poster.jpg",
            "captured_at": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
            "tool": "step_frames.py / capture.py + ffmpeg",
            "probe": {"animations": n_anim, "gsap": gsap, "swiper": swiper},
        }
        meta["reuse"]["risk"] = "批量脚本自动生成，待人工复核 CDN 依赖与交互方式"
        save_json(eff_dir / "meta.json", meta)

        progress.setdefault("captured", {})[mid] = {
            "source_path": entry,
            "file_sha1": sha1,
            "status": "pending_review",
            "captured_at": meta["capture"]["captured_at"],
            "tool": used,
            "dir": f"effects/{l1.lower()}/{mid}",
            "frames": len(frames_png),
        }
        batch_ok.append((mid, entry, l1, l2, len(frames_png)))
        print(f"  OK：{len(frames_png)} 帧，method={used}")

        # 每 10 条落盘
        if idx % 10 == 0:
            save_json(PROGRESS, progress)

    save_json(PROGRESS, progress)

    print("\n=== 批次汇总 ===")
    print("成功：", len(batch_ok))
    for m in batch_ok:
        print("  ", m)
    print("失败：", len(batch_fail))
    for m in batch_fail:
        print("  ", m)
    return 0 if not batch_fail else 1


if __name__ == "__main__":
    sys.exit(main())
