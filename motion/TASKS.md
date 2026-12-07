# 任务清单（可断点续跑）

**规则：清单只往后追加、不回头重排；每完成一项就地打 `[x]` 并写日期。进度以 `progress.json` 为准，本文件是给人看的地图。**

- 资产根：`D:\data\autosocial\Easel\motion`
- 来源：https://github.com/Unclecheng-li/AI_Animation（master，2026-10-26 最后推送，524MB / 10700 文件 / 17 个 skill）
- 抓取工具：ego-browser v2.2.1（今日试点）→ 之后转 `tools/capture.mjs` 自动化
- 不重复：靠 `progress.json` 的 `source.file_sha1` + `id` 双键；重跑先查台账

---

## P0 地基（今天）

- [x] 2026-11-16 建目录骨架 `effects/ catalog/ tools/ _source/ _captures/`
- [x] 2026-11-16 `SCHEMA.md` 动效卡标准 v1（字段、判定 captured 的四条、三级去重）
- [x] 2026-11-16 `TAXONOMY.md` 12 个 L1 / 已注册 L2 词表 + 归类歧义规矩
- [x] 2026-11-16 `TASKS.md` 本清单
- [x] 2026-11-16 `catalog/index.json` 机器索引（1 条试点数据）
- [ ] `catalog/gallery.html` 一眼能翻的离线画廊（缩略图 → 点开看 mp4）

## P1 库存盘点（把 10700 个文件压成"能抓清单"）

- [x] 2026-11-16 拉仓库 `git/trees` 全量路径 → `_source/paths.txt`，确认 17 个 skill 与 `web_animation/`
- [x] 2026-11-16 生成 `catalog/inventory.json`：**1678 条**（ui2v 1262 包 + 其余 416 个 html），按 skill 分布见 progress.json
- [ ] 判定规则细化：`is_demo` 目前全 true，需排掉 `templates/`、`-v10/v11/v12` 迭代副本
- [ ] 盘点结论写进 `inventory.md`：随机抽 10 条验打开率 + 过滤 `web_animation/Pirated websites` 129 件
- [ ] 完成判据：`inventory.json` 条数稳定 + 随机抽 10 条能打开率 ≥ 8/10

## P2 试点（今天，1 个子链接）

- [x] 2026-11-16 选 `card-theater/assets/coverflow-classic.html`（3D 卡片流）用 ego-browser 渲染
- [x] 2026-11-16 抽 11 关键帧 + contact-sheet + 1.1s 循环 mp4 → `MOT-CAM-001/capture/`
- [x] 2026-11-16 读源码抽出 `timing` / `props` 实际数值（rotate 40 / depth 120 / speed 600 / 实测 420ms）
- [x] 2026-11-16 写 `meta.json`，登记 `progress.json`，`catalog/index.json` 加第 1 条
- [x] 完成判据：照 SCHEMA 第 3 节四条形全部满足 ✔

## P3 自动化管线（P2 验完再动手，别提前造轮子）

- [x] 2026-11-16 `tools/capture.py` 原型：CDP `Page.startScreencast` 真帧 + 真实时间戳 concat 合成（实测 headless 10.9fps / headful 8.0fps）
- [x] 2026-11-16 `tools/step_frames.py` 原型：WAAPI `getAnimations().pause()+currentTime` 逐档步进 + 截图 + ffmpeg 合成 + 拼图（实测 12 帧/16s）
- [ ] `tools/frames2clip.mjs` → 已并入上面两个 py 脚本，跳过
- [ ] `tools/auto_classify.py`：静态解析 `@keyframes`/`animation:`/`gsap.*`/`new Swiper(`/`canvas|webgl` + 读 ui2v 的 `registry-item.json` → `l1/l2/confidence`
- [ ] `tools/step_frames.py --hook` 注册表：`swiper-next` / `scroll-to` / `click-play` / `gsap-seek`
- [ ] `tools/fetch_blobs.py`：按 inventory 的 entry 从 blobless 克隆里按需取单文件
- [ ] `tools/batch_run.py`：取文件→建索引→抽帧→合成→写 meta 草稿→每 10 条落 `progress.json`
- [ ] CDN 本地化：把 Tailwind/Swiper/字体抓下来改相对路径（否则断网批量会抓出一堆白屏）
- [ ] 完成判据：连跑 10 条无人工干预，产出全过 SCHEMA 第 3 节

## P4 批量抓取（分批，每批 ≤ 30 条，跑完就记台账）

- [ ] 批 01–05：`card-theater` / `stacked-data-cards` / `ppt-animation` / `flowchart` / `network-protocol-viz`（体量小，先吃干净）
- [ ] 批 06–15：`web_animation/` 236 件（先人工过滤 `Pirated websites`）
- [ ] 批 16–25：`ui2v-motions` 1262 包（大头，按镜头用途分批，见仓库 `03_清单与索引/镜头用途总览.md`）
- [ ] 批 26+：`swiss-shot-demos` / `video-shot-demos` / `win11-ui-demos` / `phone-ui-demos` / `dynamic-archify` / `code-mv-render` / `hyperframes` / `lemo-opuscar` / `opus-video-skills`
- [ ] 完成判据：`inventory.json` 里 `is_demo=true` 的条目全部有终态（captured / partial / blocked）

## P5 分类收敛（每 5 批做一次）

- [ ] 复核 L2 词表：misc 超 3 条就开新类；同名不同实现的标 `variant_of`
- [ ] 近重复合并（dHash ≤ 4），保留质量最高那件，其余 `deprecated`
- [ ] `gallery.html` 按 L1 分组、按 `quality` 排序

## P6 复用封装（有 30 条 captured 后开始）

- [ ] 产出 `recipes/` 三套接入配方：OpenFilm 页面内直接搬 / HyperFrames composition seek 化 / Resolve Fusion 近似实现
- [ ] 每套配方配 1 个最小可跑示例 + 参数表（时长 `SPEED=1.0`、主色 `ACCENT=#FF5A1F`、字号）
- [ ] 完成判据：随便挑一条动效，不改源码、只改参数表就能换文案换色出片

---

## 今日进度（2026-11-16）

- 完成：P0 五件（骨架 + 四文档 + index.json）；P1 前两项（paths.txt、inventory 1678 条）；P2 试点 1 条全绿；P3 两个原型脚本跑通并留了实测数字
- 关键结论：ui2v 那 1262 包自带 `registry-item.json`，**不该抽帧，该走 HyperFrames 渲染**（见 AUTOMATION.md）
- 明日建议起点：P3 的 `auto_classify.py`（档 1 全量分类）→ `fetch_blobs.py` → `batch_run.py`
