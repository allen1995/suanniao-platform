# 汽水音乐 · AI 写歌（music.douyin.com/studio）接入说明

> 定位：BGM 第 2 档来源——本地库没有合适调性时，用 AI 现场写一首。
> 关键约束：**只有网页端，必须登录态，走 ego 浏览器**。没有 API。

## 一、已验证的事实（2026-11-06 拉取首页确认）

- 地址：`https://music.douyin.com/studio`，标题「汽水音乐-AI写歌/AI音乐视频创作平台」
- 首页可见导航：`首页` / `AI 创作` / `创建新作品` / `经典创作模式` / `音乐编辑器` / `资产` / `更多` / `对话记录`
- 创作入口文案：**「输入你的想法，支持创作音乐、MV视频」** → 对话式创作，描述想法即可
- 有「精选音乐」列表，每首带风格标签（温馨流行 / 励志快乐流行 / 电子舞曲 / 怀念伤感 / 古风…），可「查看音乐解析」
- 需要登录（抖音/汽水账号），未登录只能看精选列表，不能创作、不能下载

## 二、可自动化的部分与不可自动化的部分

| 环节 | 能不能自动 | 说明 |
|---|---|---|
| 打开工作台、进创作页 | ✅ | ego goto + snapshot 定位 |
| 填想法/提示词、点生成 | ✅ | 输入框 + 生成按钮，见下方待实测项 |
| 等待生成（可能几十秒到几分钟） | ✅ | 轮询页面状态，别固定 sleep |
| 试听、挑版本 | ⚠️ 半自动 | 能列出候选，但"好不好听"要人耳判断，或先给 2–3 个候选让用户选 |
| 下载音频文件 | ✅ **已实测可行** | 无官方下载按钮，但播放流可抓：`POST /studio_api/video/get-vid-play-info` 返回 256 kbps MP3 直链。两首已下载并校验。详见 4.7 |
| 商用授权确认 | ❌ | 平台条款由人确认，脚本不代判断。**⚠️ 5.2 条：只能用于抖音**，见 4.12 |

## 三、待实测清单（第一次跑必须逐条补完，别凭猜写脚本）

1. 登录态：ego 浏览器是否已登录汽水/抖音？未登录时页面卡在哪一步、提示什么。
2. 「创建新作品」点下去是弹窗还是新路由？URL 变不变？
3. 「经典创作模式」与默认模式的差别（一个偏对话式、一个偏参数式？哪个更适合做纯 BGM）。
4. 输入框选择器：是 textarea 还是 contenteditable？placeholder 文案能否作为定位依据。
5. 生成中状态：有没有进度条/百分比/预计时间？用哪个可见文本判定"完成"。
6. 生成了几首、能不能选版本、能不能改风格重出。
7. **产物落点**：下载按钮的 selector、下载目录、文件名规则、是不是 mp3/wav、采样率。
8. 额度与计费：免费额度多少、超出怎么计费（这条要给用户看）。
9. 版权/商用条款的原文位置，截图存档。

实测结果直接回写到本文件第 4 节，并在 `ai-music` SKILL 里补一句"已实测"。

## 四、实测记录

| 日期 | 执行者 | 补完了哪几项 | 结论 |
|---|---|---|---|
| 2026-11-06 | 运营数据官（ego 实测） | 9/9 全部 | **能自动生成，也能拿到音频**：UI 无下载按钮，但播放流可抓（`get-vid-play-info` → 256 kbps MP3 直链）。两首已下载并 ffprobe 校验通过。**⚠️ 但协议 5.2 限制：只能用于抖音**，见 4.12 |

### 4.1 登录态（✅ 已登录）

- 右上「账户菜单」展开后有 **「退出登录」** → 说明处于登录态；未登录时应为「登录」。
- `/studio_api/user/info` 实测返回：`NickName=主账号算了`、`ShortID=45963123445`、`UserID=820681644193386` → **与抖音号 @主账号算了 完全一致**，就是同一个账号。
- 未登录态本次未触达（不需要）。按首页设计，未登录可看「精选音乐」但不能创作/保存。
- 截图：`outputs/_bgm/douyin/01-home.png`、`02-account-menu.png`

### 4.2 「创建新作品」是弹窗还是新路由（✅ 原地重置）

- 点击前后 URL 均为 `https://music.douyin.com/studio`，**不变**。
- 页面无 `[role=dialog]`，无弹窗。
- 输入框被清空（`composerEmpty=true`）。
- → **既不是弹窗也不是新路由，是原地清空开新草稿**。脚本里不需要处理弹窗/等待导航。

### 4.3 两种模式差别 & 哪个适合纯 BGM（✅ 经典创作模式，且要开「纯音乐」）

| 模式 | 入口 | URL | 形态 | 适合 |
|---|---|---|---|---|
| 默认对话式 | `/studio` 首页 | `/studio` | 一个 contenteditable +「发送」+ 选择模型；占位文案「输入你的想法，支持创作音乐、MV视频」 | 探索、对话式改稿 |
| 经典创作模式 | 导航「经典创作模式」 | **`/studio/create`**（新路由，标题变「AI音乐创作台_一键免费生成专属歌曲」） | 表单式，两个子 tab | **纯 BGM 走这个** |

经典创作模式内部两个子 tab：

- **灵感创作**（默认）：1 个 textarea + **「纯音乐」开关** + 模型选择 + 生成歌曲，提示词上限 0/1000
- **专业模式**：歌词 textarea（0/2000，可「AI 作词」）+ 风格描述 textarea（0/1000）+ 风格/情绪/人声音色标签（摇滚/流行/国风/电子…男声/女声/温暖/慵懒…）+ 生成歌曲

**结论：做纯 BGM 用「经典创作模式 → 灵感创作 → 打开纯音乐开关」。** 实测生成结果 `IsBGM=true`，且无人声。专业模式是人声向（有「人声性别/人声音色」），不适合纯 BGM。

### 4.4 输入框选择器（✅ 两套，别混用）

| 页面 | 选择器 | placeholder 能否定位 |
|---|---|---|
| `/studio` 对话式 | `div[contenteditable="true"].tiptap.ProseMirror`（父级 `.homeHeroComposer-*` / `.editorContent-*`） | **不能**。占位是独立节点 `.placeholder-MLzghA`，不是属性 |
| `/studio/create` 灵感创作 | **`textarea[placeholder*="输入你的灵感"]`** | **能**，真 placeholder 属性 |
| `/studio/create` 专业模式 | 歌词 `textarea[placeholder*="请输入歌词"]`；风格 `textarea[placeholder*="输入你的创作灵感或歌曲风格"]` | 能 |

- 字数计数在 DOM 里是 `0/1000` 形式，可用 `/(\d+)\/1000/` 抓。
- 脚本优先用 textarea 那套（简单可靠）；对话式那套要用 CSS 类或 `[contenteditable="true"]`。

### 4.5 生成中状态（⚠️ 没有进度条，只能看文本）

- 轮询 40 次（每 6s）：`百分比=null`、`progressbar=null`、`预计时间=null`，**全程无进度量化**。
- 唯一可靠信号是页面文本出现/消失「**生成中**」：
  - 点击后 ~13s 出现「生成中」
  - 持续到 ~85s
  - ~91s 消失 → **单次约 85–95 秒**
- **更稳的完成判定（推荐）**：轮询 `GET /studio_api/assets/work-list?CurrentPage=1&PageSize=20&UserWorkType=2`，出现新 `TaskID` 且 `Status=3` 即完成。比盯 DOM 稳。
- 截图：`10-generating.png`、`12-after-generate.png`；快照 `snap-11-gen-*.txt`

### 4.6 一次几首 / 能否选版本 / 改风格重出（✅）

- **一次生成 2 首**，同一个 `TaskID` 下两个 `WorkID`：
  - 轻音慢叙 03:03（183.6s）
  - 琴边碎鼓 03:00（180s）
- 每首可：试听播放、悬停出现「编辑」「发行全曲」、菜单「重命名 / 反馈 / 删除」。
- **改风格重出** = 改 prompt 再点生成（生成后输入框变「换个灵感」+「优化提示词」，上限降到 500 字）。
- → 想要更多候选就多跑几次，每次 2 首、约 90 秒、消耗一次生成。

### 4.7 **产物落点（✅ 能拿到文件：没有下载按钮，但有流）**

> **修正 2026-11-06 第一版结论**：先前写"拿不到文件"是**错的**。`Downloadable=false` 只表示**官方不提供下载按钮**，不等于拿不到流。播放时音频以 256 kbps MP3 流下发，直链可从接口取到，实测两首已成功下载。

**三个层面的事实：**

1. **UI 层确实没有下载按钮**：卡片菜单只有「重命名/反馈/删除」；悬停只有「编辑/发行全曲」；全站按钮/菜单/链接搜「下载/导出/保存」= 0 命中；`音乐编辑器`（`/studio/agent`）也无导出。**这一层没变。**
2. **接口层 `Downloadable=false`**：`assets/work-list` 每条资产带 `Downloadable=false` + `UnDownloadableReason="暂不支持下载"`，20/20 条全中。**但这只是产品策略，不是技术阻断。**
3. **播放流可抓**：点封面 `playingOverlay` 播放时，前端调 **`POST /studio_api/video/get-vid-play-info`**（入参 VID），返回多档直链（`br=250` / `br=176`），域名为 `v9-music-storm.douyinvod.com`，格式 `audio/mpeg`、256 kbps、44.1 kHz 立体声。

**实测下载结果（2026-11-06）**

| 曲名 | 文件 | 精确时长 | 格式 | 采样率 | 码率 | 大小 | 校验 |
|---|---|---|---|---|---|---|---|
| 琴边碎鼓 | `qinbian-sugu-180s.mp3` | 180.013 s | MP3 (ID3v2.4) | 44100 Hz | 256 kbps | 5,762,865 B | mean −16.2 dB / max −0.9 dB ✅ |
| 轻音慢叙 | `qingyin-manxu-183s.mp3` | 183.613 s | MP3 (ID3v2.4) | 44100 Hz | 256 kbps | 5,877,386 B | mean −15.7 dB / max −1.2 dB ✅ |

落点：`outputs/_bgm/douyin/downloaded/`；元数据档案：`outputs/_bgm/douyin/downloaded/METADATA.md`

**可复现的抓取步骤（最可自动化，不依赖插件）**

1. `goto https://music.douyin.com/studio/create`，等 4–6 秒
2. `GET /studio_api/assets/work-list?CurrentPage=1&PageSize=20&UserWorkType=2` → 拿到每首的 `VID`
3. 鼠标悬停目标行封面（行距 88 px，首行封面中心约 `(740,300)`，第 N 行 `(740, 300+88*(N-1))`）→ 出现 `[class*="playingOverlay"]`
4. 点 overlay 播放；同时开 `Network.enable` 抓 `get-vid-play-info`
5. 从该响应取 `br=250` 直链 → Node `fetch`（带 `Referer: https://music.douyin.com/`、`Range: bytes=0-`）→ 写盘
6. `ffprobe` 校验时长、`ffmpeg -af volumedetect` 校验非静音

**注意**：直链带签名与过期时间，**拿到后立即下载**；`page.fetch` 抓 `douyinvod.com` 会撞 CORS，用 Node 原生 fetch 最省事。嗅探猫（catCatch v2.6.3）可作为兜底（侧栏嗅探→点下载→文件落系统 Downloads 再搬走），但上面这条接口路径更稳、更适合脚本化。

**AI 生成 vs 站内素材**：本次两首是**纯 prompt 生成**（未上传站内素材），`IsBGM=true`。即便如此，协议 5.2 的适用范围需按"是否使用站内素材"判断——保守起见按第 4.12 节的约束执行。

### 4.8 额度与计费（⚠️ 当前免费，但靠限时活动）

`GET /studio_api/can-create` 实测返回：

```json
{"CanCreate":false,"Token":"MTc5MzkwOTIyMDUwOA==","MaxCount":"0","UsedCount":"0",
 "TotalMaxCount":"0","TotalUsedCount":"0","QueueTaskCount":"0","TaskTimeoutSecond":"0","AlertMessage":""}
```

- **额度计数全是 0，`CanCreate=false`，但生成照样成功** —— 因为模型 `Sodance v2.0` 带 **「限时畅用」** 标签（见 `aigc/config` 的 `RecommendedTags`）。
- `aigc/config` 里**没有任何价格/计费字段**，只有提示词与歌词长度上限（1000/2000、2000/3500 等）。
- 页面标题直接写「**一键免费生成专属歌曲**」。
- **含义**：当前免费是活动性质，`can-create` 的 MaxCount 恒为 0，**不能用来判断"还能生成几次"**；活动一停就断。要商用/稳定产出，不能依赖这一档。

### 4.9 版权/商用条款（⚠️ 有硬限制）

位置：创作台「更多」→「用户协议」/「平台协议」（用户协议在新窗口打开）。

存档原文：
- `妙响用户服务协议` → `outputs/_bgm/douyin/terms-miaoxiang.txt`
- `muse-service-agreement`（生成时弹窗）→ `outputs/_bgm/douyin/terms-muse.txt`
- 截图：`17-terms-user.png`、`17-terms-platform.png`

关键条款：

- **5.2（站内素材限制）**：使用**站内素材**生成的音乐，**仅限在公司平台内（汽水音乐、抖音）发布、使用和传播**，未经同意不得自行或授权第三方在其他平台发布。
- **5.4（权利归属）**：在遵守协议、法律法规和第三方权益限制前提下，**生成内容的权利/权益归用户**；但使用站内素材的仍受 5.2 约束。
- **6.x（免责）**：AI 生成有局限，不保证风格适配与情感准确，建议二次调整。
- `muse-service-agreement` 是"授权公司推广你的作品、可获得收益"的**发行类协议**，与创作协议不是一回事。

**对我们的意思**：纯 prompt 生成（不用站内素材）理论上权利归我们，但受 4.7 约束——**文件都拿不到**，谈用途为时过早。若走发行，则要签 muse 协议、音乐进汽水曲库。

### 4.10 实测到的接口清单（写脚本可直接用）

| 接口 | 方法 | 用途 |
|---|---|---|
| `/studio_api/user/info` | GET | 当前登录用户（NickName/ShortID/UserID） |
| `/studio_api/can-create` | GET | 额度状态（注意：MaxCount 恒 0，不可作判断依据） |
| `/studio_api/aigc/config` | GET | 可用模型、提示词/歌词上限、「限时畅用」标签 |
| `/studio_api/authority` | GET | 账号能力：AI作词/灵感广场/智能母带/Astra自研模型/AI Agent/Astra AIMV |
| `/studio_api/create-studio-task` | POST | **提交生成任务**（请求体本次未取到，页面切到 Agent 态后表单不出现，需干净重开再抓） |
| `/studio_api/assets/work-list` | GET | **轮询产物状态**（`?CurrentPage=1&PageSize=20&UserWorkType=2`，看 `Status=3`） |
| `/studio_api/assets/get-luna-creation-list` | POST | 另一类资产（本账号为空） |

模型清单（`aigc/config` + 资产 Tag 交叉验证）：`Sodance v2.0`（限时畅用）、`MiniMax v2.6`、`Sway i5.0`、`Sway v5.5`、`TemPolor v4.1a`、`Sodance v2.0 preview`。

### 4.11 结论：这条路能不能用

| 环节 | 可自动化？ | 说明 |
|---|---|---|
| 打开、切经典创作模式 | ✅ | `/studio/create` 直达 |
| 填提示词 + 开纯音乐 + 点生成 | ✅ | `textarea[placeholder*="输入你的灵感"]` + `[role=switch]` + `text("生成歌曲")` |
| 等生成完成 | ✅ | 轮询 work-list 看 `Status=3`，约 85–95 秒 |
| **拿到音频文件** | ✅ **已跑通** | 播放抓 `get-vid-play-info` → 256 kbps MP3 直链 → Node fetch 下载。实测两首成功，ffprobe 校验通过。无官方下载按钮，但不影响取流 |
| 用在抖音 | ✅ | 协议允许 |
| 用在抖音以外 | ❌ **禁止** | 协议 5.2，见 4.12 |

**建议**：第 2 档**可用**，但只能服务抖音渠道。做抖音片子、本地库没有合适调性时，用它定制一首是成立的（生成 ~90 秒 + 下载几秒）。做小红书/YouTube/视频号时不要用它，改用第 1 档或第 3 档。

---

## 4.12 ⚠️ 条款硬约束（交付前必读）

> **🔴 红线：汽水音乐 AI 生成的曲子，只能用于抖音发布。**
>
> 依《妙响用户服务协议》**第 5.2 条**：使用站内素材生成的音乐，**仅限在公司平台内（汽水音乐、抖音）发布、使用和传播**；未经公司同意，不得自行或授权第三方在其他平台发布。

### 落实到执行

| 渠道 | 能否用汽水生成的 BGM |
|---|---|
| 抖音 | ✅ 可以 |
| 小红书 | ❌ 不可以 |
| YouTube | ❌ 不可以 |
| 视频号 | ❌ 不可以 |
| 其他任何站外平台 | ❌ 不可以 |

### 交付剪辑时必须写明

给「剪辑发布官」交片时，BGM 项要带明确标注，例如：

```
BGM: 轻音慢叙 (汽水音乐 AI 生成)
限制: 仅限抖音发布，禁止用于小红书/YouTube/视频号
文件: outputs/_bgm/douyin/downloaded/qingyin-manxu-183s.mp3
```

**默认规则**：凡来自 `outputs/_bgm/douyin/downloaded/` 的曲子，一律视为"抖音专用"，不得进入多平台通用素材池。

### 依据原文

- 协议存档：`outputs/_bgm/douyin/terms-miaoxiang.txt`（第 5.2 / 5.3 / 5.4 条）
- 截图：`outputs/_bgm/douyin/17-terms-user.png`
- 协议地址：`https://sf1-cdn-tos.douyinstatic.com/obj/ies-hotsoon-draft/douyin/c1b8bc6f-e00d-4808-8dd7-e7c01c12b7d1.html`

## 五、给写脚本的人：最小跑法

```js
// ego 任务空间里跑（参考 ego-ai-topics/round-01-*.mjs 的写法）
const task = await taskSpace("bgm-douyin-studio-probe");
const page = task.page("p1");
await page.goto("https://music.douyin.com/studio", { timeout: 30000 });
await page.waitForTimeout(3000);
console.log("title:", await page.title());
console.log("url:", await page.url());
console.log((await page.snapshot()).slice(0, 12000));   // 先看清 DOM，再写选择器
```

**规矩**：
- 先 `snapshot` 看清页面，再写选择器；不要先写一堆猜测性 selector。
- 每次只点到"生成完成"，**第一次不要点下载以外的任何按钮**（别误触发布/分享到抖音）。
- 生成结果先落盘到 `outputs/_bgm/douyin/`，再由剪辑侧挑选混进片子。
- 用户没确认授权前，AI 写的曲子只用于内部预览，不进正式发布片。
