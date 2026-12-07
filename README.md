<p align="center">
  <strong>简体中文</strong> · <a href="README_EN.md">English</a>
</p>

<h1 align="center">蒜鸟自媒体平台</h1>

<p align="center">
  你的私人、持续进化的社媒运营助手<br>
  从一个想法开始，完成发现、策划、创作、发布与复盘。
</p>

<p align="center">
  <img src="https://img.shields.io/badge/License-Apache_2.0-2EA44F?style=flat-square" alt="License: Apache 2.0">
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.10+">
  <a href="docs/skill-function-mapping.md"><img src="https://img.shields.io/badge/Skills-119-0F9D8A?style=flat-square" alt="119 Skills"></a>
</p>

> **命名说明**：产品对外名称是「蒜鸟自媒体平台」。命令名 `easel`、环境变量 `EASEL_*`、OpenClaw profile `easel`、本地目录 `~/.easel-browser-profiles` 属于**内部标识符**，为了不破坏已有安装与登录态，暂不改动，将在最后一个里程碑统一改名。

## 是什么

蒜鸟自媒体平台是一个面向社交媒体创作者的开源内容工作台。它把 Agent 底座、账号画像、内容技能和真实的媒体工具接在一起，让 Agent 不只回答"应该怎么做"，而是直接把内容做出来并归档，且可实现直接/按需发布。

你可以把它理解成一个会记住你的内容搭档：它了解账号定位、受众、风格、平台限制和历史表现，从热点发现一直陪你做到发布，再把结果带回下一次创作。

平台围绕五个连续工作流展开：**发现**适合账号的热点与机会，**策划**选题、标题、脚本和排期，
**创作**图文、音频与视频内容，**发布**经过检查和平台适配的成品直接到对应平台，再通过**归因**分析表现并把有效经验沉淀回账号画像。

#### 使用提示

> - **推荐使用 Web 前端**：前端提供完整的会话、素材、账号、画像、内容库和发布管理能力，体验和功能比单独使用 CLI 更全面；部分终端专有的显示问题见[已知问题](docs/known-issues.md)。
> - **谨慎自动发布到小红书**：小红书平台可能检测自动化操作，存在验证、限流或账号风控风险；建议使用预览与发布前检查，并由用户确认后手动发布，其他平台正常。

## 为什么用它

- **一个 Agent 贯穿完整链路**：发现热点、评估选题、规划日历、生成文案与视觉、制作视频、发布和归因在同一个工作流中完成。
- **画像驱动，而不是一次性生成**：每个账号有独立的定位、风格、受众、平台、偏好和记忆，输出会越来越贴合真实账号。
- **技能是真执行，不是功能清单**：图片、卡片、配音、字幕、剪辑、短剧和发布技能都配有可运行脚本，成品写入 `outputs/`。
- **一份素材，多种平台形态**：同一主题可以改写成小红书卡片、短视频、知乎长文或短帖，并遵循不同平台的格式和字数要求。
- **项目化保存产物**：内容、素材、中间文件和元数据按项目归档，后续修改、重试和发布不会散落在聊天记录里。
- **真实发布与复盘闭环**：目前支持小红书、抖音、快手、知乎、B 站、微信视频号、微信公众号、推特 X、掘金、今日头条十个平台的登录、适配和发布，并可回收账号数据。

## 五层内容工作流

1. **发现**：聚合热榜、行业新闻、竞品动态和用户讨论，筛选真正适合账号的机会。
2. **策划**：把机会变成选题、标题、脚本和内容矩阵，写入内容日历。
3. **创作**：生成文案、卡片、海报、信息图、音频、视频、短剧和论文解读等可发布素材。
4. **发布**：按平台适配标题、正文、画幅和媒体要求，执行发布前检查并发送到已登录账号。
5. **归因**：读取播放、互动、评论和内容表现，把有效结构和偏好沉淀回账号画像。

## 已经落地的能力

| 能力层 | 已实现功能 |
|---|---|
| **发现** | 全网热搜聚合、垂类趋势研究、内容缺口分析、节日与事件日历、平台算法动态、竞品分析、行业资讯、跨平台差异、RSS 聚合、UGC 发现 |
| **策划** | 账号定位分析、受众画像、人设与声音构建、账号诊断、选题矩阵、选题评分、热点结合、系列内容规划、标题与 Hook、文章大纲、分镜脚本、内容日历、跨平台复用、直播策划、营销活动与商单方案 |
| **文字与视觉** | 社媒文案、短视频与中长视频脚本、小红书笔记、长文、小说、去 AI 感改写、风格迁移、论文解读、金句卡、小红书知识卡、海报、信息图、数据图表、思维导图、对比图、电商详情图、Meme、AI 生图、图片增强、去背景与批处理 |
| **音频与视频** | 文字转语音、多角色配音、声音克隆、AI 音乐、降噪、混音、语音转文字、音频可视化、AI 视频、AI 短剧、字幕与翻译、视频剪辑、长视频切片、直播高光、横竖版转换、片头片尾、相册视频、音乐卡点、绿幕换背景、视频转图文与章节目录 |
| **发布与归因** | 发布质量门禁、敏感与版权风险检查、平台搜索优化、发布 Checklist、多平台格式适配；小红书、抖音、快手、知乎、B 站、微信视频号、微信公众号、推特 X、掘金、今日头条登录与发布；内容日历回写、账号数据、评论洞察（掘金走公开 JSON 接口、X 走网页 DOM 采集）、内容复盘、ROI 与画像记忆 |

## 工作台页面

侧栏六个主页面：**工作台（总览）**、**对话**、**技能库**、**内容库**、**账号**、**画像**。
工具区（内容工作台）五个子页面：**热点雷达**、**选题库**、**内容日历**、**发布中心**、**爆款拆解**。
本机另有组件总览页 `/__kit`（12 个原子组件 + 3D 卡 / 3D 字样例），用于视觉核对，不对外开放。

界面截图会随视觉改版一起更新，此处暂不放图；完整能力可在工作台的技能库或[能力地图](docs/skill-function-mapping.md)中查看。

## 成片与素材

成片原件放在项目内 `assets/sn/videos/`，但**不进入 Git**（体积 200 MB 以上）：

```text
assets/sn/videos/
├── manifest.json        # 入库：成片元数据（标题、时长、分辨率、sha256、封面、预览）
├── thumbnails/          # 入库：首帧封面（360 宽 JPG）
├── full/                # 不入库：完整成片
└── preview/             # 不入库：轻量预览
```

`manifest.json` 是成片墙的数据源，字段 `file` / `preview` / `poster` 相对 `assets/sn/videos/`。
`title` 为 `null` 且带 `title_pending` 的条目表示标题待补。

## 快速开始

环境要求：Linux、macOS 或 Windows 10/11、Python 3.10 及以上、Python `venv` 模块和 `git`。安装向导会检查 Node.js 24.16+（24.x）、26.1+（26.x）或 27+（25.x 与 26.0 不兼容）、FFmpeg、Playwright/Chromium；缺少 Node.js 时会按系统给出安装引导。

```bash
git clone https://github.com/allen1995/suanniao-platform.git
cd suanniao-platform
bash setup.sh
```

Windows 原生安装请在 PowerShell 中执行（不需要 WSL）：

```powershell
git clone https://github.com/allen1995/suanniao-platform.git
cd suanniao-platform
Set-ExecutionPolicy -Scope Process Bypass
.\setup.ps1
```

Windows 安装器会优先通过 `winget` 自动安装缺失的 Python 3.10+、Node.js、Git 和 FFmpeg；如果系统没有 `winget`，再使用官方安装器安装并加入 PATH。随后安装器会创建项目内 `.venv`，安装 Python/Node 依赖、前端生产包和 Playwright Chromium，并使用独立的 `easel` OpenClaw profile。安装完成后可运行 `.venv\Scripts\easel.exe doctor` 检查环境。

`bash setup.sh` 是可重复运行的引导式安装器，直接执行即可。安装过程中会：

1. 检查 Python、Python `venv`、Node.js 和 Git；FFmpeg 缺失时会尝试通过系统包管理器安装，装不上只会降级提示（视频/音频类技能不可用），不再中断安装。
2. 询问是否创建或复用项目虚拟环境 `.venv/`；默认选择 `Y`。
3. 检查或安装 OpenClaw，并创建独立的 `easel` profile，不覆盖用户已有的 `~/.openclaw/`。
4. 安装 Python、Web、媒体和浏览器发布依赖，构建 React Web 工作台并安装 Chromium。
5. 同步 skills、校验 OpenClaw 配置并启动 gateway。

**模型 API Key 在浏览器里配，安装器不再在终端询问。** 装完运行 `easel web`，首次打开会直接停在「设置 → 模型配置」，填入 Key 保存即可。也可以直接编辑 `.env` 填好 Key，再运行 `easel doctor` 复检。

安装完成后，`easel` 命令安装在项目的 `.venv` 中。先激活虚拟环境再运行（每次新开终端都要先激活）：

```bash
source .venv/bin/activate    # Windows：.venv\Scripts\activate
easel doctor                 # 检查运行环境
easel ping                   # 实际测试 gateway 和 Agent
easel web                    # 启动 Web 工作台
# 或：easel chat              # 启动终端对话
```

> 如果提示 `easel: command not found`，就是虚拟环境没激活。也可以不激活、直接用完整路径运行，例如 `.venv/bin/easel doctor`（Windows：`.venv\Scripts\easel.exe doctor`）。

启动 Web 工作台后访问 `http://localhost:7860`。

如果平台运行在 VSCode Remote SSH 连接的服务器上，需要在 VSCode 的"端口"面板
转发服务器端口 `7860`，再打开面板显示的本地转发地址（本地端口可能不同）。
服务器的 `localhost` 不是你电脑的 `localhost`；不要为了访问而把无认证的工作台暴露到公网。

安装器会统一安装 Web、媒体处理和浏览器发布所需的 Python 依赖：

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -e .
python3 -m playwright install chromium
# 手动安装时仍需提前安装 ffmpeg
```

## 配置说明

最小配置只需要在项目根目录 `.env` 中提供一个可用的 LLM：

```bash
ANTHROPIC_API_KEY=你的_API_Key
CLAUDE_MODEL=anthropic/claude-sonnet-4-6
```

也可以使用 OpenAI 或 OpenAI-compatible 服务：

```bash
OPENAI_API_KEY=你的_API_Key
OPENAI_BASE_URL=https://api.openai.com/v1
OPENAI_MODEL=gpt-4o
```

如果聊天 API 不提供向量模型，请单独配置 Embedding API；否则 OpenClaw 会默认请求 `text-embedding-3-small`，可能得到"模型不可用"。不配置独立向量 API 时，平台会显式使用关键词记忆检索，不会反复请求聊天端点的 embedding 模型：

```dotenv
EASEL_EMBEDDING_API_KEY=你的向量_API_Key
EASEL_EMBEDDING_BASE_URL=https://your-embedding-provider.example/v1
EASEL_EMBEDDING_MODEL=你的向量模型名
```

修改向量 provider 或模型后，使用对应 profile 重建一次索引：

```bash
openclaw --profile easel memory index --force
```

或者使用其他 Anthropic-compatible 服务：

```bash
EASEL_LLM_API_KEY=你的_API_Key
EASEL_LLM_BASE_URL=https://你的服务地址/v1
CLAUDE_MODEL=你的模型名
```

安装器会把这些标准配置同步到 OpenClaw。OpenClaw 支持但平台没有预设环境变量映射的其他 provider，
可以按 OpenClaw 自身的 provider/auth 配置方式配置；平台不会覆盖这些自定义配置。

在 Web 设置的聊天通道中，自定义供应商可勾选"该模型会思考"，保存后会写入模型的
`reasoning: true`。OpenAI 兼容协议还可选择思考格式（OpenAI、DeepSeek 等），需与上游
接口实际支持的格式一致；原生 Anthropic 协议使用其自身的思考格式，无需另选。
新增行默认关闭，避免对非推理模型发送不支持的参数；已有声明会回显。取消勾选会写入
`reasoning: false`，仅移除该模型的思考相关兼容项，不影响工具等其它能力声明。

`.env.example` 还列出了视频、音乐、语音等可选模型配置。只需要配置实际使用的能力，也可以在 Web
工作台的"技能库"中填写；没有配置的媒体 Skill 不会影响聊天、策划和文本创作。常见可选项包括：

| 能力 | 配置入口 | 额外依赖 |
|---|---|---|
| AI 视频 | `VIDEO_PROVIDER` 及对应服务的 Key、URL、模型 | 相应视频生成服务 |
| AI 音乐 | `MUSIC_PROVIDER` 及对应服务配置 | 相应音乐生成服务 |
| 云端配音 | `VOICE_PROVIDER` 及对应服务配置 | 相应语音生成服务 |
| 图片与音视频处理 | 无额外模型时也可使用本地工具 | FFmpeg |
| 浏览器发布 | 在 Web"账号"页面登录目标平台 | Playwright Chromium、有效平台账号 |

## 使用

发布中心提供"自动发布 / 人工审核发布"两条可选路径，默认保留原有自动发布流程。人工路径采用"AI 排版 → 人工审核 → 复制/导出 → 官方发布页亲自提交"，修改稿件或素材后需重新审核，导出和排期不等于已发布；公众号支持富文本复制和 HTML 预览。页面切换不更改全局发布权限；如需在 Web 后端禁用自动提交，可配置 `EASEL_PUBLISH_MODE=manual`。配置边界、登录状态和导出说明见[人工发布工作流](docs/manual-publishing.md)。

常用入口：

| 命令 | 作用 |
|---|---|
| `easel web [--port 7860]` | 启动 Web 工作台 |
| `easel chat` | 在终端开启多轮对话并选择账号画像 |
| `easel skill <name> -i "..." [-p <画像>]` | 直接运行指定 Skill；输入也可以是文件路径 |
| `easel doctor` | 检查 Python、Node.js、OpenClaw 和关键配置 |
| `easel ping` | 检查 gateway 与 Agent 连通性 |
| `easel gateway start\|stop\|restart\|status\|logs` | 管理 OpenClaw gateway |

所有技能都通过 Agent 执行。Agent 会读取对应 `SKILL.md`，调用脚本和工具，并把产物保存到 `outputs/`。

```bash
easel skill quality-gate -i "帮我检查这条小红书文案"
easel skill social-content -i "写一条介绍空间智能的微博"
easel skill quality-gate -i "这是一段待发布文案" -p 科技数码达人
```

Web 工作台提供同样的能力，并额外管理会话、素材、账号、画像、内容库和发布状态。拖入对话框的素材会作为结构化附件传给 Agent，用户消息只显示实际输入的文字。

## 账号画像

一个画像对应 `profiles/<名字>/` 目录，包含六个维度：定位、风格、受众、平台、偏好与红线、长期记忆。

```bash
cp -r profiles/_template "profiles/我的账号"
```

在 Web 的"画像"页面可以直接创建和编辑；同一画像可以跨多个已登录平台使用。

## 项目结构

```text
suanniao-platform/
├── easel/                    Python CLI：chat / web / skill / doctor / ping（包名待改名）
│   ├── lead/                 获客后端：采集、风控、打分、回复、队列
│   ├── snapshots/            账户与作品统一快照、三级去重合并
│   └── integrations/         抖音开放 CLI 薄封装
├── web/                      FastAPI 后端与 React 工作台
│   ├── lead.py               获客路由 /api/leads/*
│   └── frontend/src/
│       ├── styles/           tokens.css（令牌）/ base.css（reset）/ legacy.css（旧样式待搬空）
│       ├── ui/               12 个原子组件与 /__kit 总览页
│       └── lib/motion.ts     GSAP 动效统一出口（15 个 hooks）
├── skills/builtin/           发现、策划、制作、发布、归因技能（119 个）
├── skills/shared/            跨技能脚本与参考资料
├── assets/sn/                品牌素材与成片（视频原件不入库，见 manifest.json）
├── motion/                   动效参考库：可查、可看、可搬的镜头零件卡片
├── profiles/                 账号画像（每个画像一个目录）
├── outputs/                  内容项目与最终产物；获客数据在 outputs/_leads/
├── agents/                   共享 Agent 工作区、底座配置与同步脚本
└── docs/                     能力规范、能力地图、开发协议（docs/dev-team）与进度账本（docs/progress）
```

平台使用独立的 `easel` OpenClaw profile，不会覆盖你本机已有的 OpenClaw 配置。Web 默认运行在 `7860`；gateway 端口由 OpenClaw 决定（非默认 profile 会分配哈希端口，如 `easel` → `37289`，不是 `18789`），平台会自动解析，无需手配。

## 文档

- [热点数据源接入：Python 脚本 / HTTP 服务 / RSS 订阅](docs/trend-collectors.md)
- [渠道平台接入指南](docs/channel-platforms.md)
- [能力地图](docs/skill-function-mapping.md)
- [SKILL 接口规范](docs/SKILL-SPEC.md)
- [提示词与架构分层](docs/prompt-stack.md)
- [上下文预算诊断](docs/context-budget-diagnostics.md)
- [已知问题](docs/known-issues.md)
- [完整致谢](docs/ACKNOWLEDGMENTS.md)

## 开发计划

进度以 [`docs/progress/ledger.json`](docs/progress/ledger.json) 为唯一账本（六态见 [`docs/dev-team/PROTOCOL.md`](docs/dev-team/PROTOCOL.md)），本节只做概览。

- [x] **视觉基建**（M2，2026-12-08）—— `--sn-*` 令牌体系与 Tailwind v4、12 个原子组件、GSAP 动效层、`/__kit` 总览页、裸色值门禁。
- [x] **抖音开放数据接入**（M7，2026-12-08）—— 作品清单与赞/评/转/藏四项互动，错误分类。
- [x] **获客后端并入**（M8，2026-12-08）—— `easel/lead/` + `/api/leads/*`，数据落 `outputs/_leads/`。
- [x] **统一快照与去重**（M10，2026-12-08）—— 账户/作品同一张表，三级去重，`src` 标来源。
- [ ] **视觉整体换新收尾**（M13）—— 三主题切换器与默认主题切回 `02` 已就位，剩余逐页把 `legacy.css` 搬空。
- [ ] **总览页重排**（M3）—— 成片墙放总览页。
- [ ] **账户工作台**（M4）—— 多账号统一视图。
- [ ] **选题工作台**（M5）—— 列表 + 详情、七维评分、批量化。
- [ ] **发布中心改造**（M6）—— 检查清单红绿灯、失败分类、批量。
- [ ] **获客前端 4 页**（M9）—— 采集 → 打分 → 队列 → 回复全流程。
- [ ] **成片墙**（M11）—— manifest + 首帧封面 + hover 预览 + 全屏播放。
- [ ] **一键复刻爆款**（M12）—— 从对标内容到可发布稿件。
- [ ] **内部标识符统一改名**（M14）—— 包名 `easel` → `sn`、环境变量与本地目录（最后执行）。

## 许可证

[Apache 2.0](LICENSE)。本项目是 [ZJU-REAL/Easel](https://github.com/ZJU-REAL/Easel) 的衍生作品，
上游归属与改动声明见 [NOTICE](NOTICE)。

---

# 本仓库说明

> 本仓库是在上游 Easel 之上做的**个人生产化改造**，并已更名为「蒜鸟自媒体平台」。
> 代码来源与许可证（Apache-2.0）保留；仓库历史从零开始，不携带上游提交历史。
> 下面只记录"改了什么、为什么改、哪些坑已经踩过"。

## 一、改造总览（按层）

| 层 | 改了什么 | 关键文件 |
|---|---|---|
| **品牌** | 对外更名为「蒜鸟自媒体平台」，替换图标与界面文案，移除上游机构标识与旧品牌图 | `web/static/sn-icon-transparent.png`、`web/frontend/src/components/Sidebar.tsx`、`web/frontend/index.html` |
| **Agent 底座** | 接入 DeepSeek Harness 作为可运行 runtime：新增 DSH 适配器（headless `--json` 事件流解析、退出码即结论、无交互授权通道），并解决 Windows 启动器识别问题（只认 Electron 形态 shim，npm 形态 `dsh.cmd` 解析失败） | `easel/harnesses/dsh.py`、`easel/harnesses/{commands,store,workspace}.py`、`tools/dsh-electron.example.cmd` |
| **登录态通道** | 新增 ego 浏览器通道：用本机已登录的日常浏览器做**拟人发布**与**账号身份读取**，不需要再灌 cookie；账号页新增"从 ego 拉取账号信息" | `skills/shared/scripts/ego_publish.py`、`ego_accounts.py`、`ego_trends.py`、`web/app.py`（`/api/accounts/ego`） |
| **配音体系** | 音色库 + 声音克隆 + 多语配音 + 配音选角参考；时长用 `ffmpeg atempo` 对齐（TTS 的 `--speed` 卡不住时长，同文本实测可差 6 秒） | `skills/shared/scripts/voice_clone.py`、`voice_library.py`、`multivoice.py`、`tts.py`、`skills/shared/references/voice-casting.md` |
| **发布链** | B站/抖音/小红书/头条/跨平台五条通道打通，ego 作为兜底；环境检测新增**发布链逐通道检查**（缺哪个报哪个，不合并成一句"发布不可用"） | `easel/commands/doctor.py`、`skills/builtin/skill-*upload*`、`skills/shared/scripts/{bili_login,douyin_publish,xhs_publish}.py` |
| **素材与模型** | 模型注册表、AutoDL/ComfyUI/Zealman H3 接入、BGM 库、OpenFilm 合成 | `skills/shared/scripts/{model_registry,autodl_art,zealman_h3,bgm_lib,openfilm_compose}.py` |
| **方法论沉淀** | 9 篇实战文档：系列视觉锁、静止帧判定（PSNR 判据）、预检清单、栅格与版式、配色、封面做法、镜头剧本任务书、发布单固定步骤、团队工作流 | `docs/*.md` |
| **动效库** | 把开源动效仓抓成"能查、能看、能搬"的卡片，供 OpenFilm / HyperFrames / Resolve 当镜头零件 | `motion/`（README / SCHEMA / TAXONOMY / catalog） |
| **视觉系统** | 令牌与样式分层：`--sn-*` 令牌 + Tailwind v4 + `legacy.css` 降级兼容桥；三主题（`01`/`02`/`03`）× 四 colorway（`tide`/`ember`/`silver`/`moss`），默认 `02` | `web/frontend/src/styles/{tokens,base,legacy}.css`、`scripts/tokens/check_tokens.py` |
| **组件与动效层** | 12 个只认语义 props 的原子组件（`Card` 带 `tilt`/`depth`）；GSAP 动效统一出口 15 个 hooks，带回 `prefers-reduced-motion` 降级；3D 卡与 3D 字全部 CSS 实现，不用 WebGL | `web/frontend/src/ui/components/`、`web/frontend/src/lib/motion.ts`、`web/frontend/src/ui/Text3D.tsx` |
| **获客系统** | 采集 → 风控 → 五维打分 → 队列 → 回复草稿，并入本项目而非独立技能；数据落 `outputs/_leads/<profile>/` | `easel/lead/`、`web/lead.py` |
| **数据接入** | 抖音开放 CLI 拉作品与四项互动（无播放量/粉丝数，字段边界见方案 §0.5）；账户与作品统一快照、三级去重、`src` 标记来源 | `easel/integrations/douyin_cli.py`、`easel/snapshots/` |

**所有产物（`outputs/`）、登录态（`cookies.json`）、密钥（`.env`）、账号 profile、成片原件均不入库。**

## 二、视频特效：两条路线，按这个顺序走

### 首选：现成的 Motion 模板

**新人直接套，体感最好。**

- 博主的 Motion 模板是现成的成套动效，插进 OpenFilm 就能出效果，**不用自己写关键帧**。
- 第一次做特效，**从模板开始**：先把手感做出来（节奏、缓动、入场方式），再谈定制。
- 代价是"模板味"——同一套模板用久了，观众一眼能看出是哪个包；这是**第二步**才需要解决的问题，不是第一步。

### 其次：open motion

**也能用，但会踩坑，想做出"自己的特效"要时间积累。**

- open motion 的自由度比模板高，代价是所有东西都要自己调：时间轴、缓动、图层关系、渲染确定性。
- 常见坑：预览和渲染结果不一致、动画非确定性（同一时间点每次渲染画面不同）、导出后字体/资源缺失。
- 判断标准只有一个：**同一时间点渲两次，画面要一模一样**；不一致就是没做确定性改造。

### 一条硬规矩（两条路线都适用）

做动态图形时**先 `look` 再 `render`**：`look` 出联系表、声音清单、混音电平与确定性检查，改到满意再渲一次。**没跑过 `look` 就直接 render，算流程违规**——省下的那点时间，后面要用几倍返工来还。

## 三、本地使用注意

1. **不要提交** `.env`、`cookies.json`、`credentials/`、`outputs/`、`profiles/*/`、`assets/sn/videos/` 下的视频原件——`.gitignore` 已经挡掉，别用 `-f` 强推。
2. 本机启动器 `tools/dsh-electron.cmd` 里有**本机绝对路径**，不入库；仓库里只放 `tools/dsh-electron.example.cmd` 模板，用时复制改名并填自己的路径。
3. 文档里出现的绝对路径（如 `D:\data\...`）是**写文档时的现场记录**，换机器要按自己的目录改。
4. 密钥只走环境变量，不进代码：`AUTO_ART_API_KEY`、`AUTODL_IMAGE_TOKEN`、`TTS_API_KEY`、`YOUTUBE_API_KEY` 等。

## 四、上游能力与许可

上游 Easel 的完整能力（119 个技能、十种社媒平台、OpenClaw/DSH/Codex 多底座）见本文上半部分与 [docs/skill-function-mapping.md](docs/skill-function-mapping.md)。
本项目遵循 **Apache-2.0**，保留原始版权与许可证；改造部分同样以 Apache-2.0 发布。

## 五、开源协议合规（Apache-2.0）

- **LICENSE** 随仓库发布，未修改（Apache-2.0 全文）。
- **NOTICE** 声明本项目是 Easel 的**衍生作品**、写明上游地址与作者归属、并记录"已修改"（对应 Apache-2.0 §4(b) 的改动声明要求）。上游当时未分发 NOTICE，此文件由本仓库维护者添加。
- **上游归属以文字形式保留**（NOTICE 与本节）。上游的机构标识图、项目主页链接与贡献者表不再随本仓库分发：Apache-2.0 不授予商标权，把上游标识用在新品牌下并不合适。
- **改动与新增文件**同样以 Apache-2.0 发布。
- 第三方组件/素材：各自保留原有许可；本仓库不重新许可它们。
