# 动效卡标准（Effect Card Spec v1）

> 每抓到一个动效，落一张 `meta.json`，字段固定。**字段名不改、不增删语义**；新增信息只往 `extra` 里放。
> 目的：任何产线（OpenFilm / HyperFrames / Resolve / 手写页面）都能不看仓库源码，只读这张卡就复现动效。

## 1. 目录约定

```
effects/<category>/<effect-id>/
  meta.json              # 效果卡（本规范）
  source/                # 原始素材（单文件 HTML 或抽取的 css/js 片段），只读
  capture/
    frames/              # 关键帧 PNG，命名 00_t0000ms.png
    contact-sheet.jpg    # 关键帧拼图（给人和模型看的一眼图）
    clip.mp4             # 录屏片段（无音轨）
    poster.jpg           # 首帧海报
  notes.md               # 人工补充：坑、翻车点、适配建议（可空）
```

`effect-id` 规则：`MOT-<L1>-<序号三位>`，例：`MOT-ENT-003`。ID **只增不删**；作废的卡在 `meta.json` 里 `status: "deprecated"`，目录保留。

## 2. meta.json 字段

### 身份
| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | string | `MOT-ENT-003` |
| `name_zh` | string | 中文名，动效圈通用叫法优先（"卡片 3D 覆盖流"） |
| `name_en` | string | 英文名（"coverflow-3d"） |
| `l1` | string | 一级分类码：ENT/EXIT/EMP/TRN/CAM/DAT/TYP/UIM/FLW/FX/CYC/CHR |
| `l2` | string | 二级细分（见 TAXONOMY.md），自由文本但要能归到已注册项 |
| `tags` | string[] | 检索标签：`竖版可用`、`无需交互`、`循环`、`可挂口播` … |

### 来源
| 字段 | 类型 | 说明 |
|---|---|---|
| `source.repo` | string | `Unclecheng-li/AI_Animation` |
| `source.commit` | string | 抓取时的 commit sha（去重与可追溯的关键） |
| `source.path` | string | 仓库内路径 |
| `source.url` | string | 可渲染的原始链接（raw / 本地 file:// 不留） |
| `source.license` | string | 仓库 LICENSE 或文件内声明 |
| `source.file_sha1` | string | 源文件 sha1，用于去重 |

### 技术实现
| 字段 | 类型 | 说明 |
|---|---|---|
| `tech` | string[] | `css-keyframes` / `gsap` / `canvas2d` / `webgl` / `svg` / `waapi` / `three` / `lottie` / `js-rAF` |
| `deps` | string[] | 外部依赖：`gsap@3`、CDN 地址、字体 |
| `trigger` | string | `load` / `scroll` / `click` / `hover` / `timeline`（自动播放时间轴） |
| `self_contained` | bool | 单文件可跑、无外部依赖 |
| `interactive_required` | bool | 是否必须点击/滚动才动（自动化录屏要额外脚本） |

### 时序（可复现的核心）
| 字段 | 类型 | 说明 |
|---|---|---|
| `timing.duration_ms` | number | 单程时长 |
| `timing.delay_ms` | number | 起始延迟 |
| `timing.stagger_ms` | number | 多元素错峰 |
| `timing.easing` | string[] | 原文照抄：`cubic-bezier(0.34,1.56,0.64,1)` / `power3.out` |
| `timing.loop` | bool | 是否无限循环 |
| `timing.cues` | object[] | `[{t_ms, what}]` 时间轴上发生什么（录制时标注） |

### 动作量（要复现就得知道动了什么）
| 字段 | 类型 | 说明 |
|---|---|---|
| `props` | object[] | `[{target, prop, from, to, unit}]`，例：`{target: ".card", prop: "rotateY", from: -45, to: 0, unit: "deg"}` |
| `layers` | number | 涉及几层（背景/中景/主体/文字/遮罩） |
| `text_dependent` | bool | 改字会不会破版（决定复用成本） |

### 录制
| 字段 | 类型 | 说明 |
|---|---|---|
| `capture.viewport` | `{w,h}` | 录制分辨率 |
| `capture.fps` | number | 抽帧/录制帧率 |
| `capture.container` | string | `webm-vp9` / `png-seq` / `cdp-screencast` |
| `capture.frames` | number | 关键帧张数 |
| `capture.clip` | string | 相对路径 `capture/clip.mp4` |
| `capture.captured_at` | string | ISO8601 带时区 |
| `capture.tool` | string | `ego-browser` / `capture.mjs@v1`（自动化跑出来的要能分辨） |

### 复用
| 字段 | 类型 | 说明 |
|---|---|---|
| `reuse.params` | object | 可替换参数表：文案、色值、尺寸、时长倍率 |
| `reuse.integration` | string[] | 接入方式：`gsap-timeline` / `css-import` / `openfilm-page` / `hyperframes-composition` / `resolve-fusion` |
| `reuse.orientation` | string | `16:9` / `9:16` / `both` |
| `reuse.risk` | string | 复用风险自由文本（字体缺失、外链图片、写死尺寸） |

### 状态
| 字段 | 类型 | 说明 |
|---|---|---|
| `status` | string | `todo` / `captured` / `partial` / `blocked` / `deprecated` |
| `quality` | number | 0-5，人工评级：5 = 拿来即用 |
| `notes` | string | 一句话结论 |

## 3. 判定标准（什么叫"抓到"）

一个动效算 `captured` 需要同时满足：

1. `capture/clip.mp4` 存在且 ≥ 1 个完整循环（或 ≥ 动效全程）；
2. `capture/contact-sheet.jpg` 有 ≥ 4 帧，能看出起、承、转、止；
3. `timing` 与 `props` 有实际数值，不是 `TODO`；
4. `source/file_sha1` 已记录，`progress.json` 里能反查。

只截了一张静图 → `partial`。页面白屏/需要登录/资源 404 → `blocked`，写清原因。

## 4. 去重

- 一级：`source.file_sha1` 相同 → 同一件（不同路径引用同一文件）。
- 二级：`name_zh + l1` 相同但实现不同 → 允许并存，记 `variant_of`。
- 三级：关键帧视觉指纹（首帧 dHash）差 ≤ 4 → 判定为近重复，`quality` 降级并在 `notes` 写 `near-dup of MOT-xxx`。
