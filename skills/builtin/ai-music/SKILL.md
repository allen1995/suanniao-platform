---
name: ai-music
description: "AI 音乐 / BGM 生成：给短视频、社媒内容生成原创背景音乐 / 配乐 / 纯音乐。通过可插拔 provider（阿里 DashScope / Suno 类第三方 API）文生音乐，异步提交→轮询→下载，产物可再裁剪/归一化或加到视频。当用户说“AI 音乐”“AI 配乐”“生成 BGM”“背景音乐”“原创音乐”“AI 作曲”“纯音乐”“给视频配乐”“做首曲子”时使用。与 tts-voiceover 的区别：tts-voiceover 生成人声口播/旁白，ai-music 生成背景音乐/配乐（无人声或带演唱）。"
layer: produce
---

# AI 音乐 / BGM 生成（AI Music）

给短视频、Vlog、社媒内容生成**原创背景音乐 / 配乐 / 纯音乐**。全程通过共享脚本
`skills/shared/scripts/ai_music.py` 封装音乐生成 API（可插拔 provider），
异步提交 → 轮询 → 下载。生成的音乐可再交给 `audio_ops.py` / `video_ops.py`
做裁剪、归一化或加到视频。

**边界**：本 SKILL 只做背景音乐 / 配乐。要**人声口播 / 旁白 / 朗读**用 `tts-voiceover`。

## 来源优先级（2026-11-06 起，先按这个顺序找，别一上手就烧 API）

| 档 | 来源 | 什么时候用 | 怎么做 |
|---|---|---|---|
| **1** | **本地 BGM 库**（免费、离线、已分类） | 默认先用它。有匹配情绪/场景就直接拿 | `skills/shared/scripts/bgm_lib.py`，见下 |
| **2** | **汽水音乐 · AI 写歌**（`music.douyin.com/studio`，网页端） | 本地库没合适调性、要为这条片子定制。**⚠️ 只能用于抖音渠道** | 走 ego 浏览器；能出纯音乐，能下 256kbps MP3。见 `docs/bgm-douyin-studio.md` |
| **3** | **API provider**（dashscope / suno 类） | 需要**跨平台通用** BGM、批量、纯程序化跑 | 本 SKILL 下面的 `ai_music.py generate` |

选档规则：**能第 1 档就别上第 2 档，能第 2 档就别上第 3 档**。第 1 档零成本零等待，第 3 档按次计费。

> **约束（2026-11-06 实测后新增）**：第 2 档汽水音乐生成的曲子**只能用于抖音发布**——协议 5.2 限定站内素材曲仅在汽水/抖音生态内传播。发小红书、YouTube、视频号必须改用第 1 档或第 3 档。

> **补一档（2026-11-06 追加）：自己合成。** 需要"完全原创、零授权风险、零成本"的极简 bed 时，
> 用 numpy 写几段正弦/方波琶音 + 噪声鼓点，按小节铺 90 秒再淡入淡出即可——`cartoon-style` 的
> `sfx-kit.py` 就是这套做法（它是音效合成器，改参数就能出 bed）。产物是 WAV，直接进 `assets/`。
> 适合讲解类、不需要旋律记忆点的片子；不适合需要"好听旋律"的片子。

> **修正（2026-11-06，覆盖早前"无法导出"的旧结论）**：第 2 档**可以拿到音频文件**——
> UI 无下载按钮，但 `POST /studio_api/video/get-vid-play-info` 返回 256 kbps MP3 直链，
> 带 `Referer` 即可下载（两首已 ffprobe 校验）。所以"交付成片 BGM"第 2 档技术上成立，
> **唯一限制是协议 5.2：只能用于抖音/汽水生态**，跨平台分发仍走第 1 或第 3 档。

### 第 1 档：本地库（默认）

库根：`D:\data\cutvedio\OpenMontage\bgm`（可用 env `BGM_LIB` 或 `--root` 覆盖）
规模：**4289 个音频 / 11.5 GB**，`.wav` 3940 / `.mp3` 345 / 少量 m4a·ogg
分五大类：`3.常用BGM`、`推文BGM`、`短剧解说_爆款BGM_2026-09`、`自费购买素材！直播间高品质精选音乐合集`、`高品质宝藏音效合集，视频剪辑必备资源`

`短剧解说_爆款BGM_2026-09` 已经按情绪分好子目录，**短剧/解说类优先从这里挑**：
`01_悬疑压迫`（Suspense_Tension）、`03_虐心情感`（Sad_Emotional_Piano / Lonely_Cello）、
`05_轻喜反差`（Quirky_Comedy_Mystery）、`06_动作追击`（Action_Trailer_Percussion / Dark_Action_Pulse）、
`07_都市悬念`（Urban_Tension_Pulse）、`08_古装宅斗`（Palace_Intrigue）

```bash
# 建索引（秒级，只读文件名/大小，不探测时长）
python skills/shared/scripts/bgm_lib.py index

# 按目录或关键词找
python skills/shared/scripts/bgm_lib.py search --folder 短剧解说 --limit 10
python skills/shared/scripts/bgm_lib.py search --query 悬疑

# 给候选补时长（ffprobe，按需，别一次探几千个）
python skills/shared/scripts/bgm_lib.py probe --folder 都市悬念 --top 5

# 直接拿可用候选（JSON：path / duration / mb）
python skills/shared/scripts/bgm_lib.py pick --folder 短剧解说 --query 都市 --top 3
```

索引缓存在 `outputs/_bgm/index.json`。**注意**：`高品质宝藏音效合集` 里是**音效**不是 BGM（脚步、门锁、破碎、拳击…），要给画面配点音时从那里挑，别当背景乐。

### 第 2 档：汽水音乐 AI 写歌（网页端，需 ego）

`https://music.douyin.com/studio`（汽水音乐 · AI 写歌/MV）。页面有 `创建新作品`、`经典创作模式`、`音乐编辑器`、`资产`、`对话记录`，底部输入框「输入你的想法，支持创作音乐、MV视频」。
**它只能网页操作、要登录态，所以必须走 ego 浏览器**；具体可复现步骤与实测记录见 `docs/bgm-douyin-studio.md`。

> **已实测（2026-11-06，含一次修正）**：生成能全自动（`/studio/create` + `textarea[placeholder*="输入你的灵感"]` + 打开纯音乐开关 + 轮询 `assets/work-list` 看 `Status=3`，一次 2 首、约 90 秒）。
> **下载也能跑通**：UI 确实没有下载按钮（`Downloadable=false`），但播放时前端调 `POST /studio_api/video/get-vid-play-info` 返回 256 kbps MP3 直链，Node `fetch` 带 `Referer` 即可拉取。实测两首已下载、`ffprobe` 校验 44.1 kHz / 256 kbps / 时长误差 <0.02 s、`volumedetect` 非静音。
> **⚠️ 但只能用于抖音**（协议 5.2：站内素材曲仅限汽水/抖音生态内传播）。发其他平台改用第 1 / 第 3 档。详见 `docs/bgm-douyin-studio.md` 4.7 与 4.12。

### 第 3 档：API provider

见下方「配置」与「执行步骤」。

## 输入

| 字段 | 必填 | 说明 |
|------|------|------|
| prompt | 是 | 风格 / 情绪 / 乐器描述（如“轻快 lo-fi，钢琴+鼓点，vlog 片头”） |
| provider | 否 | `dashscope` 或 `suno-compatible`，也可用 env `MUSIC_PROVIDER` |
| lyrics | 否 | 歌词（提供后走带演唱模式，不再是纯音乐） |
| duration | 否 | 时长（秒），部分 provider 支持 |
| instrumental | 否 | 纯音乐（无人声 BGM） |
| output | 否 | 默认 `outputs/主题名/{name}.mp3` |

## 输出

- 音乐音频文件（mp3，放入 `outputs/主题名/`）
- 打印实际提交的 provider / model、任务轮询过程、最终输出路径

## 配置（需设的环境变量）

> **配置检查路径铁律**：先 `cd` 到运行时说明给出的 Easel 项目根，确认当前目录有 `.env` 和 `skills/shared/scripts/`，再运行注册表、`check` 或生成命令。不得改用 workspace 的共享脚本副本，也不得以 `env` / `printenv` 没显示变量为由判断未配置。

在项目根 `.env` 或环境变量中设置（脚本自动向上查找 `.env`）。用户自己填 key。

**通用**

```bash
MUSIC_PROVIDER=dashscope        # 或 suno-compatible；也可用 --provider 覆盖
```

**provider = dashscope**（阿里云 DashScope / 百炼）

```bash
DASHSCOPE_API_KEY=...           # 必填（别名 DASHSCOPE_KEY / ALIYUN_API_KEY）
DASHSCOPE_MUSIC_MODEL=audio-generation  # 可选（兼容旧名 DASHSCOPE_MODEL）
DASHSCOPE_BASE_URL=https://dashscope.aliyuncs.com/api/v1   # 可选
```

**provider = suno-compatible**（Suno 类第三方 API 网关）

```bash
MUSIC_API_KEY=...               # 必填
MUSIC_BASE_URL=https://api.example.com/v1   # 必填，你的 API 根地址
MUSIC_MODEL=music-1             # 可选，按服务商模型名调整
```

## 执行步骤

先跑 `python skills/shared/scripts/model_registry.py configured --group music --env-file .env`。只有一个可用时直接显式传 `--provider`；多个可用且用户没点名时，先列出选项询问，不按 `MUSIC_PROVIDER` 擅自选择。

脚本路径（相对项目根）：`skills/shared/scripts/ai_music.py`。每个子命令支持 `-h`。

### 1. 先自检配置 check（不发请求）

```bash
python skills/shared/scripts/ai_music.py check --provider dashscope
```

缺 key 会明确列出缺哪个 env（含别名提示）。配置齐了再往下。

### 2. 生成音乐 generate

```bash
# 纯音乐 BGM（dashscope）
python skills/shared/scripts/ai_music.py generate --provider dashscope \
  --prompt "轻快的 lo-fi 嘻哈，钢琴 + 柔和鼓点，适合 vlog 片头" \
  --duration 30 --instrumental \
  -o outputs/主题名/vlog-bgm.mp3

# 带演唱（suno-compatible，给了歌词）
python skills/shared/scripts/ai_music.py generate --provider suno-compatible \
  --prompt "温暖的民谣，吉他弹唱" \
  --lyrics "$(cat lyrics.txt)" \
  -o outputs/主题名/song.mp3
```

`--poll-interval`（轮询间隔，默认 5s）、`--timeout`（超时，默认 300s）可按需调。

### 3. 后处理（可选，复用已有共享脚本，不在本 SKILL 重造）

```bash
# ① 裁剪到片头需要的长度
python skills/shared/scripts/audio_ops.py trim outputs/主题名/vlog-bgm.mp3 \
  -o outputs/主题名/bgm-8s.mp3 --duration 8

# ② 归一化到社媒响度（-14 LUFS）
python skills/shared/scripts/audio_ops.py normalize outputs/主题名/vlog-bgm.mp3 \
  -o outputs/主题名/bgm-norm.mp3

# ③ 把 BGM 加到视频（可调原声/BGM 音量比，自动循环并截断）
python skills/shared/scripts/video_ops.py bgm -i clip.mp4 -o clip_bgm.mp4 \
  --music outputs/主题名/vlog-bgm.mp3 --voice-volume 1.0 --music-volume 0.3
```

## 规则

1. **先 check 再 generate** — 缺 key 时 check 给出清晰中文提示，不浪费一次失败请求。
2. **绝不覆盖原始素材** — 只写新文件到 `outputs/主题名/`。
3. **不重造能力** — 裁剪 / 归一化 / 加视频 BGM 复用 `audio_ops.py` / `video_ops.py`。
4. **provider 可插拔** — 换服务商只改 `--provider` + env，SKILL 流程不变。
5. **与 tts-voiceover 分工** — 背景音乐/配乐找 ai-music，人声配音找 tts-voiceover。
   两者可组合：音频文件内的人声+BGM 用 `audio_mix.py mix`；给视频加 BGM/旁白才用 `video_ops.py bgm`（旁白短于视频时加 `--music-loop-off`）。
