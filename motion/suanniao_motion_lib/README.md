# 蒜鸟 (Suanniao) IP 视频视觉设计与动效代码库

本代码库专为 **蒜鸟 IP**（软萌 3D 粘土质感、左粉紫右冰青双色边缘光、橙色小喙与腮红）打造，适用于 **剪映 / CapCut、Premiere / AE、Remotion、OBS / Playwright 网页录屏** 等工作流。

## 目录结构
- `tokens/suanniao-design-tokens.json` & `.css`：全套色彩、字号（1080p 基准）、Q 弹贝塞尔曲线、16:9 / 9:16 安全区规范。
- `web-overlays/suanniao-motion.css` & `.js`：零依赖 CSS 3D + JS 动效库（支持逐字波浪、重点词自动放大高亮、3D 粘土卡片自动视差）。
- `web-overlays/suanniao-gif.js`：**（新）IP 帧序列播放器**——按真实帧时长播放 `png-cutout/<state>/fNN.png`，支持 loop / pingpong / once / seek 到指定秒，带 alpha 与呼吸视差。
- `remotion/SuanniaoComponents.tsx`：React / Remotion 工程化组件，内置物理弹簧 `spring()` 动效。
- `remotion/SuanniaoGif.tsx`：**（新）**按 `useCurrentFrame()` 取帧的 IP 组件，不用 `<Gif>` 解码，并发渲染不错帧。
- `python-render/export_greenscreen_or_alpha.py`：Python + MoviePy 一键渲染带 Q 弹缓动的绿幕卡片视频脚本。

## ★ IP 从「一张静态图」改成「GIF 帧序列」（2026-11-17）

旧做法：拿 `png-matched/*-still.png` 一张图，靠 CSS/弹簧给它加位移——人物不动，换表情还会跳位跳大小。
新做法：**帧本身在动**，外壳只负责进场与呼吸。

素材出入口是项目内技能 `suanniao-ip-motion`（`D:/data/autosocial/.dsh/skills/suanniao-ip-motion/`）：

```bash
# 看素材底细（帧数/真实时长/底色/画幅分组）
python .dsh/skills/suanniao-ip-motion/scripts/ip_gif.py probe

# 达芬奇 / PR：ProRes 4444 带 alpha，24fps，乒乓 3 秒，统一基准不跳位
python .dsh/skills/suanniao-ip-motion/scripts/ip_gif.py alpha-mov ip-chirp \
    --fps 24 --duration 3 --loop pingpong -o out/ip-chirp_alpha.mov

# 剪映：绿幕
python .dsh/skills/suanniao-ip-motion/scripts/ip_gif.py green ip-shock \
    --fps 30 --duration 2 --loop once -o out/ip-shock_green.mp4

# 网页：动画 WebP  /  canvas：精灵表
python .dsh/skills/suanniao-ip-motion/scripts/ip_gif.py webp  ip-smile -o out/ip-smile.webp
python .dsh/skills/suanniao-ip-motion/scripts/ip_gif.py sprite ip-wave --cols 3 -o out/ip-wave
```

产物统一落 `out/`：`ip-<state>_alpha.mov` / `_green.mp4` / `.webp` / `.png+.json`。
契约（7 状态语义、画幅分组、禁忌、≤2 次/分钟）见技能内 `references/ip-contract.md`；
平台参数见 `references/output-targets.md`。

**和本库的关系**：tokens/CSS/Remotion 组件继续管"壳"（色值、字号、安全区、Q 弹曲线），
帧动画由 `png-cutout` 序列供；两者叠起来才是现在的蒜鸟 IP。


## 快速上手
1. **网页 / OBS / Playwright 透明录屏**：引入 `suanniao-design-tokens.css` 与 `suanniao-motion.css`，调用 `SuanniaoMotion.renderEmphasisSubtitle(el, "今天教你**不内耗**")` 即可。
2. **Remotion 批量出片**：将 `remotion/SuanniaoComponents.tsx` 拷入你的 Remotion 项目，直接传入文案即可渲染 60fps MP4。
3. **剪映 / PR 绿幕叠加**：运行 `python3 python-render/export_greenscreen_or_alpha.py` 导出绿幕 MP4，在剪映中使用「色度抠图」一键去绿。
