# 要不要自动化？——结论与方案（2026-11-16 实测版）

## 一句话结论

**要，但只自动化"重复到无聊"的那 80%：静态建索引 + 确定性抽帧 + 合成。分类终审和质量打分留人。**
理由不是"量大"三个字，而是实测出来的三个事实（见下）。而且 **1262 个 ui2v 包不用抽帧**——它们自带元数据，能直接渲染成片，抽帧那套对它们是浪费。

---

## 一、先看事实（今天真跑出来的，不是估的）

| 观察 | 数字 | 出处 |
|---|---|---|
| 仓库文件总数 / 可抓单元 | 10700 文件 → **1678 个单元** | `catalog/inventory.json` |
| ui2v-motions 包 | **1262**，其中带 `registry-item.json` **1262/1262**、带 `_meta.json` 1262/1262、带 `index.html` 1083 | paths.txt 统计 |
| registry-item.json 有什么 | `title / description / tags / dimensions{1920,1080} / duration` + `preview.poster` | `_source/raw/ui2v/confetti/registry-item.json` |
| 其余仓库 demo | 416 个 html（web_animation 154、swiss-shot 123、video-shot 46、win11 23…） | inventory |
| SCREENCAST 真帧采集速度 | headless 10.9fps（92 帧/8.4s，墙钟 15.8s）；headful 8.0fps（墙钟 36.7s） | `progress.json.pipeline_probe.capture_py` |
| WAAPI 步进抽帧 | 12 帧/16s 墙钟，`document.getAnimations()` 命中 5 条动画，时间轴钉死可复现 | `_captures/_step-test-aurora` |
| 手工单条耗时 | 今天那条 coverflow 从打开到成卡 ≈ **25 分钟**（含踩坑） | 本机 |

**手工口径**：1678 × 20~25 分钟 ≈ **560~700 小时**。这不是"加班能解决"，是必须上机器。

---

## 二、分三档自动化，别一把梭

### 档 1｜静态建索引（必做，几乎零成本）

- **输入**：`_source/paths.txt`（GitHub tree 全量，已有）+ 每个包的元数据文件。
- **做什么**：
  - ui2v 1262 包 → 直接读 `registry-item.json` 的 `title/description/tags/duration/dimensions`，把 `tags` 映射进 L1 词表（`effect`→FX/CYC、`transition`→TRN、`text`→TYP…），`duration` 直接填 `timing.duration_ms`。
  - 其余 416 条 → 抓源码做静态特征：`@keyframes ×N`、`animation:` 简写、`gsap.to/fromTo/timeline`、`new Swiper(`、`canvas`/`webgl`、`<lottie-player>`；用特征命中表给 L1/L2 初判。
- **产出**：`catalog/auto-classify.json` —— 每条带 `l1_guess / l2_guess / confidence / evidence`。
- **多久**：写脚本半天 + 跑 3 分钟。**这是纯收益，不用问。**

### 档 2｜视觉成果抓取（分路线，别用一种工具打天下）

| 路线 | 用什么 | 适用 | 实测帧率 | 成本 |
|---|---|---|---|---|
| **A 确定性步进**（主力） | `tools/step_frames.py`：`getAnimations().pause()` → `currentTime=t` → 截图 | CSS animation/transition、WAAPI 页面（预计占 416 条里的多数） | 任意 fps（由帧数决定，不是抓的） | 1.3s/帧 |
| **B 真帧录制**（兜底） | `tools/capture.py`：CDP `Page.startScreencast` + 真实时间戳 concat | 交互驱动页（Swiper/滚动/点击才动） | **~11fps** | 2s/秒素材 |
| **C HyperFrames 渲染**（最优，专项） | ui2v 包本身就是 `hyperframes:block`，`hyperframes render` 确定性 seek | **1262 个 ui2v 包** | 30/60fps 无损 | 一条命令/包 |

**关键取舍**：B 路线 11fps 是硬上限（浏览器无头绘制不给你更多帧），所以**别指望 screencast 出 30fps 成品**。要平滑就只能 A（钉时间轴）或 C（渲染器）。

### 档 3｜分类终审 + 质量分（留人，别外包给模型）

模型给初判（`confidence<0.8` 的挑出来），人只做两件事：改类目、打分。1678 条里预计需要人手碰的 200~300 条。

---

## 三、方案（P3 要写的东西，按顺序）

1. `tools/fetch_blobs.py`：按 inventory 的 `entry` 从 blobless 克隆里 `git show` 取单文件（不拉 500MB）。
2. `tools/step_frames.py` 补 `--hook` 注册表：把已知交互模式做成 hook（`swiper-next` / `scroll-to` / `click-play` / `gsap-seek`），按页面命中自动挑。
3. `tools/auto_classify.py`：档 1 的特征 + 元数据 → `l1/l2/confidence`。
4. `tools/batch_run.py`：读 inventory → 取文件 → 建索引 → 抽帧 → 合成 → 写 `meta.json` 草稿 → 更新 `progress.json`（**每 10 条落一次盘，断了能续**）。
5. `tools/build_catalog.py`：扫 `effects/**/meta.json` → 重建 `index.json` + `gallery.html`。
6. `ui2v 专项`：验证 `hyperframes render` 能否直接吃 `index.html` 出 mp4；能就写 `tools/render_ui2v.py`，一条命令批量出片。

**验收标准**：连跑 10 条无人工干预，产出全过 `SCHEMA.md` 第 3 节的四条件。

---

## 四、什么时候**不**该自动化

- 只想看某个动效长什么样 → 直接开 ego 浏览器看，别跑批。
- 少于 50 条 → 手工更快，脚本开发成本回不来。
- 要"审美判断"的活（这条动效够不够高级）→ 机器给不了，别硬凑。

## 五、已知风险（踩过或会踩）

1. **CDN 依赖**：今天这条 coverflow 挂了 Tailwind JIT + Swiper + Google Fonts 四个外链。断网 → 页面静止、字体掉成系统字体。批量前要先做 **本地化镜像**（把 CDN 文件抓下来改成相对路径），否则 416 条里会有一批抓成"白屏/错版"。
2. **`file://` 限制**：Chrome 对 file:// 的 fetch/XHR 有限制，部分 demo 会加载失败 → 起一个本地静态服务器（`http://127.0.0.1:PORT`）更稳。
3. **交互页卡死**：个别页面 `interactive_required=true` 且没有可调用的 API（纯鼠标事件），只能 `--hook` 模拟 click 序列；模拟失败就标 `partial`，别硬等。
4. **磁盘**：1678 × (11 帧 PNG ≈ 3.5MB + mp4 250KB) ≈ **6GB**。建议 PNG 转 WEBP/JPG 存（≈1GB），原帧跑完即删。
5. **Tailwind CDN 首帧闪白**：`settle` 少于 2.5s 会拍到无样式帧（今天实测）。

## 六、我的建议排期

- 明天：档 1 全跑（1678 条索引 + 自动初判）→ 当天就能回答"库里到底有多少转场/多少入场"。
- 后天：P3 的 4 个脚本 + 先跑 `card-theater` 剩 6 条 + `stacked-data-cards` 3 条（小、纯 CSS，验证 A 路线）。
- 之后：ui2v 专项（C 路线），这是 1262 条的大头，先验证一条渲染通不通。
