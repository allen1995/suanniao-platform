#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""step_frames.py — 确定性步进抽帧 v0（P3 原型 · 主力方案）

思路：不"边播边录"，而是把时间轴钉死，逐档截图。
  - WAAPI：document.getAnimations() → pause() → currentTime = t   （覆盖 CSS animation/transition/WAAPI）
  - GSAP：window.gsap.globalTimeline.pause(t)                      （覆盖 gsap 时间轴）
  - Swiper 等自绘：--hook 传入自定义 JS（参数 __T__ 为 0..1 进度）
  - 兜底：什么都不认的页面 → 实时 screencast（capture.py）

用法：
  python tools/step_frames.py --file x.html --out DIR --frames 12 --span 1000 [--hook "js"]
"""
import argparse
import json
import pathlib
import subprocess
import sys

from playwright.sync_api import sync_playwright

FFMPEG = r"C:\Users\Administrator\AppData\Local\Microsoft\WinGet\Packages\Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe\ffmpeg-8.1-full_build\bin\ffmpeg.exe"

STEP_JS = """
(p) => {
  const t = p.t;
  let mode = 'none';
  try {
    if (window.gsap && window.gsap.globalTimeline) { window.gsap.globalTimeline.pause(t); mode = 'gsap'; }
  } catch (e) {}
  if (mode === 'none' && document.getAnimations) {
    const anims = document.getAnimations();
    if (anims.length) {
      anims.forEach((a) => { try { a.pause(); a.currentTime = t; } catch (e) {} });
      mode = 'waapi:' + anims.length;
    }
  }
  return mode;
}
"""


def main(a):
    out = pathlib.Path(a.out)
    (out / "frames").mkdir(parents=True, exist_ok=True)
    files = []
    with sync_playwright() as pw:
        b = pw.chromium.launch(args=["--force-device-scale-factor=1", "--hide-scrollbars"])
        ctx = b.new_context(viewport={"width": a.w, "height": a.h}, device_scale_factor=1)
        page = ctx.new_page()
        target = pathlib.Path(a.file).as_uri() if a.file else a.url
        page.goto(target, wait_until="load", timeout=60000)
        page.wait_for_timeout(a.settle)
        n_anim = page.evaluate("() => (document.getAnimations ? document.getAnimations().length : -1)")
        mode = None
        for i in range(a.frames):
            t = round(a.span * i / max(a.frames - 1, 1), 1)
            if a.hook:
                mode = page.evaluate(
                    "([js, p]) => { const f = new Function('__T__', js); f(p); return 'hook'; }",
                    [a.hook, i / max(a.frames - 1, 1)],
                )
            else:
                mode = page.evaluate(STEP_JS, {"t": t})
            fp = out / "frames" / f"f{i:02d}.png"
            page.screenshot(path=str(fp), animations="allow")
            files.append(fp.name)
        title = page.title()
        b.close()

    fps = a.fps
    mp4 = out / "clip.mp4"
    subprocess.run(
        [FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-framerate", str(fps),
         "-i", str(out / "frames" / "f%02d.png"), "-vf", "format=yuv420p",
         "-c:v", "libx264", "-crf", "18", "-preset", "medium", str(mp4)],
        check=False,
    )
    sheet = out / "contact-sheet.jpg"
    cols = a.cols
    rows = (a.frames + cols - 1) // cols
    subprocess.run(
        [FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-framerate", str(fps),
         "-i", str(out / "frames" / "f%02d.png"),
         "-vf", f"tile={cols}x{rows}:padding=6:margin=6:color=0x101014", "-frames:v", "1", "-q:v", "3", str(sheet)],
        check=False,
    )
    print(json.dumps({
        "ok": mp4.exists(),
        "frames": a.frames,
        "animations_in_page": n_anim,
        "step_mode": mode,
        "title": title,
        "clip": str(mp4),
        "sheet": str(sheet) if sheet.exists() else None,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--file")
    ap.add_argument("--url")
    ap.add_argument("--out", required=True)
    ap.add_argument("--w", type=int, default=1920)
    ap.add_argument("--h", type=int, default=1080)
    ap.add_argument("--frames", type=int, default=12)
    ap.add_argument("--span", type=float, default=1000, help="时间轴总长(ms)")
    ap.add_argument("--fps", type=int, default=12)
    ap.add_argument("--cols", type=int, default=4)
    ap.add_argument("--settle", type=int, default=2500)
    ap.add_argument("--hook", default="", help="自定义驱动 JS，参数 __T__ = 0..1 进度")
    main(ap.parse_args())
