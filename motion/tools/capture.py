#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""capture.py — 动效抓取管线 v0（P3 原型）

真实帧 + 真实时间戳：
  1) playwright chromium，锁 1920x1080
  2) CDP Page.startScreencast 拿浏览器每次绘制的真帧（不是定时截图）
  3) 每帧带 metadata.timestamp → 写 concat 清单 → ffmpeg 按真实时长合成 mp4

用法：
  python tools/capture.py --file <本地html> --out <目录> [--drive "<每步执行的JS>"] [--steps 3] [--gap 900]
  python tools/capture.py --url  <http地址>  --out <目录>
驱动：--drive 每 gap 毫秒执行一次（用于 Swiper 这类必须交互的页面）；不给则只录首屏。
"""
import argparse
import base64
import json
import pathlib
import subprocess
import sys
import time

from playwright.sync_api import sync_playwright

FFMPEG = r"C:\Users\Administrator\AppData\Local\Microsoft\WinGet\Packages\Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe\ffmpeg-8.1-full_build\bin\ffmpeg.exe"


def run(args):
    out = pathlib.Path(args.out)
    (out / "frames").mkdir(parents=True, exist_ok=True)
    frames = []

    with sync_playwright() as p:
        launch_args = ["--force-device-scale-factor=1", "--hide-scrollbars"]
        browser = p.chromium.launch(headless=not args.headful, args=launch_args)
        ctx = browser.new_context(viewport={"width": args.w, "height": args.h}, device_scale_factor=1)
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))

        cdp = ctx.new_cdp_session(page)
        cdp.send(
            "Page.startScreencast",
            {"format": "jpeg", "quality": args.quality, "maxWidth": args.w, "maxHeight": args.h, "everyNthFrame": 1},
        )

        def on_frame(params):
            frames.append((params["metadata"]["timestamp"], params["data"]))
            try:
                cdp.send("Page.screencastFrameAck", {"sessionId": params["sessionId"]})
            except Exception:
                pass

        cdp.on("Page.screencastFrame", on_frame)

        target = pathlib.Path(args.file).as_uri() if args.file else args.url
        page.goto(target, wait_until="load", timeout=60000)
        page.wait_for_timeout(args.settle)
        page.evaluate("document.fonts && document.fonts.ready")
        if args.keepalive:
            page.evaluate(
                """() => {
                  const d = document.createElement('div');
                  d.style.cssText = 'position:fixed;left:0;top:0;width:1px;height:1px;opacity:.999;pointer-events:none';
                  document.body.appendChild(d);
                  const loop = () => {
                    d.style.transform = `translateY(${performance.now() % 2}px)`;
                    requestAnimationFrame(loop);
                  };
                  requestAnimationFrame(loop);
                }"""
            )

        t_start = time.time()
        if args.drive:
            for i in range(args.steps):
                page.evaluate(args.drive)
                page.wait_for_timeout(args.gap)
        else:
            page.wait_for_timeout(args.gap)

        cdp.send("Page.stopScreencast")
        info = page.evaluate(
            """() => ({title: document.title, size: [document.documentElement.clientWidth, document.documentElement.clientHeight]})"""
        )
        browser.close()

    # 写帧 + concat 清单（按真实帧间隔）
    if not frames:
        print(json.dumps({"ok": False, "reason": "no frames from screencast"}, ensure_ascii=False))
        return 1

    name_prev = None
    lines = []
    for i, (ts, data) in enumerate(frames):
        name = f"frames/s{i:04d}.jpg"
        (out / name).write_bytes(base64.b64decode(data))
        if name_prev is not None:
            dur = max(ts - prev_ts, 0.008)
            lines.append(f"file '{name_prev}'\nduration {dur:.4f}")
        name_prev, prev_ts = name, ts
    lines.append(f"file '{name_prev}'\nduration {0.2:.4f}")
    lines.append(f"file '{name_prev}'")
    (out / "concat.txt").write_text("\n".join(lines), encoding="utf-8")

    mp4 = out / "clip.mp4"
    cmd = [
        FFMPEG, "-y", "-hide_banner", "-loglevel", "error",
        "-f", "concat", "-safe", "0", "-i", str(out / "concat.txt"),
        "-vsync", "vfr", "-pix_fmt", "yuv420p", "-crf", "20", "-preset", "medium", str(mp4),
    ]
    subprocess.run(cmd, check=False)

    dur = prev_ts - frames[0][0]
    report = {
        "ok": mp4.exists(),
        "frames": len(frames),
        "span_s": round(dur, 3),
        "effective_fps": round(len(frames) / dur, 1) if dur > 0 else None,
        "wall_s": round(time.time() - t_start, 2),
        "clip": str(mp4),
        "title": info.get("title"),
        "page_errors": errors[:5],
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--file")
    ap.add_argument("--url")
    ap.add_argument("--out", required=True)
    ap.add_argument("--w", type=int, default=1920)
    ap.add_argument("--h", type=int, default=1080)
    ap.add_argument("--quality", type=int, default=92)
    ap.add_argument("--headful", action="store_true")
    ap.add_argument("--keepalive", action="store_true", help="注入 rAF 保活，提高 screencast 出帧率")
    ap.add_argument("--settle", type=int, default=2500, help="打开后静置毫秒，等 CDN 字体/样式")
    ap.add_argument("--drive", default="", help="每步执行的 JS")
    ap.add_argument("--steps", type=int, default=1)
    ap.add_argument("--gap", type=int, default=1500)
    sys.exit(run(ap.parse_args()))
