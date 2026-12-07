# 动效分类体系 v1（L1 12 类 / L2 细分）

分类只回答一个问题：**剪辑台上我想找"那一种动"，我该翻哪一栏。**
不按技术分（CSS/GSAP/Canvas 不是分类，是 `tech` 字段），不按仓库分（仓库是来源，不是类型）。

| L1 | 代码 | 中文 | 一句话辨认 | 典型用途 |
|---|---|---|---|---|
| 01 | ENT | 入场 | 元素从无到有 | 标题出、卡出、数据出 |
| 02 | EXIT | 退场 | 元素从有到无 | 收尾、清场、转下一镜 |
| 03 | EMP | 强调 | 元素一直在，突然动一下 | 关键词砸一下、错-对提示 |
| 04 | TRN | 转场 | 整屏换画面 | 镜头之间、段落之间 |
| 05 | CAM | 空间/相机 | 画面本身在动，像摄影机 | 推拉、3D 透视、视差 |
| 06 | DAT | 数据叙事 | 数字/图形按真值长出来 | 图表、计数器、仪表盘 |
| 07 | TYP | 排版动效 | 字本身是主角 | 逐字、遮罩擦除、字重变形 |
| 08 | UIM | 界面动效 | 模拟真实 App/系统操作 | 手机演示、窗口、光标演出 |
| 09 | FLW | 流程/关系 | 有方向性，A 到 B | 流程图、数据包、时序图 |
| 10 | FX | 材质/光效 | 没有形状，只有质感 | 辉光、噪点、扫描线、粒子 |
| 11 | CYC | 循环/氛围 | 无限循环，可垫底 | 背景、呼吸、漂浮 |
| 12 | CHR | 角色/表情 | 有人/有脸在演 | 吉祥物、表情包、口播替身 |

## L2 细分（已注册，新增先在这里加一行）

**ENT 入场**
- `fade` 淡入 · `slide` 位移入场 · `scale-in` 缩放弹入 · `mask-reveal` 遮罩揭示 · `clip-path` 形状揭示 · `split-text` 拆字入场 · `blur-in` 模糊聚焦 · `3d-flip` 3D 翻转 · `draw-line` 描线生长 · `stagger-list` 列表级联

**EXIT 退场**
- `fade-out` · `scale-out` · `mask-close` · `slide-out` · `squash` 压扁消失

**EMP 强调**
- `pulse` 脉冲 · `shake` 抖动 · `glow-pulse` 光晕 · `bounce` 弹跳 · `color-flash` 闪色 · `count-up` 数字滚动（也归 DAT） · `underline-sweep` 下划线扫过

**TRN 转场**
- `wipe` 擦除 · `iris` 圆形开合 · `push` 推挤 · `zoom-blur` 缩放模糊 · `glitch` 故障 · `page-flip` 翻页 · `morph` 形变 · `dissolve-noise` 噪点溶解 · `whip-pan` 甩镜 · `light-leak` 漏光

**CAM 空间**
- `coverflow` 3D 卡片流 · `perspective-tilt` 透视倾斜 · `parallax` 视差 · `ken-burns` 缓推 · `dolly-in` 推近 · `orbit` 环绕 · `depth-of-field` 景深 · `scroll-3d-tilt` 滚动倾斜 · `card-stack` 卡堆叠

**DAT 数据叙事**
- `count-up` · `line-draw` 折线描边 · `bar-grow` 柱状生长 · `donut-gauge` 环形仪表 · `heat-matrix` 热力矩阵 · `timeline-scrub` 时间轴滚动 · `sparkline` 迷你趋势 · `scatter-pop` 散点弹出 · `number-odometer` 里程表

**TYP 排版**
- `split-char` 逐字 · `split-line` 逐行 · `typewriter` 打字机 · `highlight-marker` 荧光笔 · `weight-morph` 字重变形 · `mask-wipe-text` 文字擦除 · `kinetic-marquee` 跑马灯 · `variable-font` 可变字体

**UIM 界面**
- `phone-lock` 锁屏 · `notification` 通知横幅 · `chat-stream` 聊天流 · `settings-page` 设置页 · `app-launch` 启动页 · `window-open` 窗口开合 · `cursor-act` 光标演出 · `tooltip` 提示层 · `toast` 轻提示

**FLW 流程**
- `node-link` 节点连线 · `packet-travel` 数据包沿路径 · `sequence-diagram` 时序图 · `state-machine` 状态机 · `dataflow` 数据流 · `decision-branch` 分支判定

**FX 材质/光效**
- `aurora` 极光渐变 · `grain` 噪点 · `scanline` 扫描线 · `chromatic` 色散 · `bloom` 辉光 · `particle` 粒子 · `glass` 玻璃拟态 · `mesh-gradient` 网格渐变 · `vignette-pulse`

**CYC 循环**
- `ambient-float` 漂浮 · `breathe` 呼吸 · `orbit-loop` 环绕 · `marquee-loop` 无缝滚动 · `noise-loop` 噪点循环 · `gradient-shift` 渐变流动

**CHR 角色**
- `expression-swap` 表情切换 · `blink` 眨眼 · `bounce-idle` 待机弹跳 · `lip-sync` 口型 · `gesture` 手势

## 归类歧义处理（先定规矩，别每次吵）

1. **一个动效只归一类**，归"最想让观众注意到的那件事"。数据卡弹入 = `ENT`（观众看的是"卡出现"），不是 `DAT`。
2. 带数字滚动 + 卡片入场 → 主 `ENT`，`tags` 里写 `含count-up`。
3. 转场和空间都能描述时：**换不换画面**？换画面 = `TRN`；画面不动、只是视角动 = `CAM`。
4. 循环类如果也可当氛围底，一律 `CYC`，`tags` 标 `可垫底`。
5. 归不进去 → 进 `L2 = misc`，并在本文档的 misc 待办里登记，攒够 3 个再开新类。
