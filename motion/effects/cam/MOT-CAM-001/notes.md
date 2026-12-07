# MOT-CAM-001 3D 卡片覆盖流 — 抓取笔记

## 怎么抓的（可复现）

1. `curl raw.githubusercontent.com/.../skills/card-theater/assets/coverflow-classic.html` → `source/`
2. ego-browser 打开本地 `file://`，CDP `Emulation.setDeviceMetricsOverride` 锁 1920×1080
3. 页面是 Swiper 实例，挂在 `document.querySelector('.swiper').swiper` 与 `window.swiper` 上
4. **位移曲线不能读 `sw.translate`**：它一次跳到终点（Swiper 把插值交给了 CSS/内部 tween）。
   改成 `getComputedStyle('.swiper-wrapper').transform` 逐帧读 matrix 的 tx → 拿到真实曲线
   （采样结果见 `capture/timeline-samples.log`，rAF 实测 ~22fps，时间误差 ±50ms）
5. 关键帧不是"边播边截"，而是**按 tx 等分 30px 一档 → `setTransition(0)` + `setTranslate(tx)` 定格截图**。
   coverflow 的每张卡姿态是 tx 的纯函数，所以这样抽出来的帧是精确可复现的，不受截图抖动影响。
6. ffmpeg：`-framerate 20` → h264 正放；`split/reverse/concat` 出 1.1s 循环版 `clip.mp4`

## 坑

- `page.evaluate()` 里第一次写 `sw.translate` 采样，拿到 11 个相同值 → 误以为动画没跑；实际是读数选错了对象。
- 侧栏文字是 JS 在 `setTimeout(300)` 后改 `innerText`，所以抽帧时侧栏内容会跳（正好是第二个动效，已在 cues 里记）。
- Tailwind CDN 是 JIT，页面首次渲染会有一次无样式闪白；等 2.5s 再截才稳定。

## 复用建议（给剪辑/工程）

- 这条最好的用法是**整段当"分层讲解"的一条镜头**：左侧讲一句、右侧推一张卡。
- 想做竖版：把 `slidesPerView` 保持 auto，容器改成 1080×1920，卡片宽度 720，同时把侧栏文字移到卡片下方，
  否则左侧栏在竖屏里吃满 1/3 宽度、卡片区只剩 600px 宽。
- 想改成 GSAP 可控（为了挂口播 cue）：把 tx 曲线抽成 `gsap.timeline()` 的 `x` 补间，
  每张卡的 rotateY/scale 用 `onUpdate` 按 `progress` 反算，即可逐帧 seek、可导出无损序列。
