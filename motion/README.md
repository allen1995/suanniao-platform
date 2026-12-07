# 动效库（Motion Library）

来源仓库：**https://github.com/Unclecheng-li/AI_Animation**（master @ `3d17ba3`，2026-10-26 最后推送，524MB / 10700 文件 / 17 个 skill）
用途：把仓库里的动效抓成"**能查、能看、能直接搬**"的卡片，供 `Easel` 产线（OpenFilm / HyperFrames / Resolve）当镜头零件用。

## 现在有什么

| 项 | 数 |
|---|---|
| 可抓单元（inventory） | **1678** |
| ├ ui2v-motions 动效包 | 1262（全部自带 `registry-item.json` 元数据） |
| └ 其余仓库 demo（html） | 416 |
| 已抓成卡（captured） | **1**（MOT-CAM-001） |
| 分类体系 | 12 个 L1 / 已注册 L2 词表 |

进度以 `progress.json` 为准，任务地图看 `TASKS.md`。

## 目录

```
Easel/motion/
├─ README.md          ← 你在看的这份：库总纲
├─ SCHEMA.md          ← 动效卡字段规范 + "什么算抓到了"的四条件 + 三级去重
├─ TAXONOMY.md        ← 12 类分类体系 + L2 词表 + 归类歧义规矩
├─ TASKS.md           ← 任务清单（P0–P6，可断点续跑）
├─ AUTOMATION.md      ← 要不要自动化、三条抓取路线的实测对比、排期
├─ progress.json      ← 机器台账：已抓 / 待抓 / 去重键 / 批次
├─ catalog/
│   ├─ inventory.json ← 1678 条可抓单元（来源路径 + 入口文件 + skill 归属）
│   └─ index.json     ← 成品索引（现在是 1 条）
├─ effects/<l1>/<id>/  ← 动效卡本体：meta.json + source/ + capture/ + notes.md
├─ tools/
│   ├─ inventory.py   ← 从 GitHub tree 生成 inventory.json
│   ├─ step_frames.py ← 确定性步进抽帧（主力，WAAPI/GSAP 钉时间轴）
│   └─ capture.py     ← CDP screencast 真帧录制（交互页兜底，~11fps）
├─ tools/ego/         ← 今天试点用的 ego-browser 轮次脚本（留档，可复现）
├─ _source/           ← 仓库镜像：paths.txt / 稀疏克隆 / 单文件 raw
└─ _captures/         ← 抓取过程中的中间产物（跑完可清理）
```

## 怎么用（找一条动效 → 搬进片子）

1. **找**：翻 `catalog/index.json`（按 `l1` 分组、`quality` 排序），或直接 `grep` 标签 —— 比如要找转场：`grep '"TRN"' catalog/index.json`。
2. **看**：打开卡里的 `capture/contact-sheet.jpg`（一眼看四五个阶段）→ 再看 `capture/clip.mp4`（动感对不对）。
3. **读参数**：`meta.json` 的 `timing`（多快、什么缓动）和 `props`（哪个属性从多少到多少）是复现的核心，**不用读源码就能重做**。
4. **搬**：`source/` 里的原始 HTML 直接开改；想挂口播 cue 就按 `reuse.integration` 走 GSAP 化改写（`notes.md` 里有具体改法）。
5. **换内容**：只改 `reuse.params` 里列的几项（文案长度上限、色值、rotate/depth、speed）。

## 命名与状态

- ID：`MOT-<L1>-<三位序号>`，只增不删；作废标 `deprecated`，目录保留。
- 状态：`todo`（清单里有、没抓）/ `captured`（过四条件）/ `partial`（只有静图）/ `blocked`（白屏、要登录、资源 404）/ `deprecated`。
- 去重三键：`source.file_sha1` → `name_zh+l1` → 首帧 dHash（≤4 视为近重复）。

## 今天（2026-11-16）干了什么

- 建库 + 四份规范文档（SCHEMA / TAXONOMY / TASKS / AUTOMATION）
- 拉全量路径 → `inventory.json`（1678 条，和仓库 README 自称的 1262 ui2v 包对上了）
- **试点 1 条**：`MOT-CAM-001` 3D 卡片覆盖流（card-theater/coverflow-classic）
  - ego-browser 打开本地 html，锁 1920×1080
  - 位移曲线从 computed transform 采（**不能用 `sw.translate`，它一次跳到终点**）
  - 按 tx 每 30px 一档定格 11 帧 → contact sheet + 1.1s 循环 mp4
  - 参数抽干净：coverflow rotate 40 / depth 120 / speed 600 / 实测 ease-out ≈420ms 到位
- 自动化评估：三条路线实测（步进抽帧 / screencast 真帧 / HyperFrames 渲染），结论是**要自动化，且 ui2v 那 1262 条该走渲染器而不是抽帧**

## 下一步

见 `TASKS.md`。近期三件事：
1. 档 1 全量自动分类（1678 条索引 + L1 初判），跑完就能回答"库里有多少转场"
2. `step_frames.py` 补 hook 注册表 + `batch_run.py`，先把 card-theater 剩 6 条、stacked-data-cards 3 条吃掉
3. ui2v 专项：验证 `hyperframes render` 能不能一条命令出 mp4 —— 通了这 1262 条就基本白给
