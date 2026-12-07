---
name: skill-trending-topics
description: >-
  抓取微博、抖音、知乎、头条、B站实时热搜，筛选与创作者赛道相关的热点，输出二创选题建议。
  当用户说"今天有什么热搜""热点""最近大家在聊什么""追热点""蹭热点""二创选题""热搜榜"时使用。
  和 skill-news-intelligence 的区别：本 SKILL 抓分钟级实时热搜榜做快速二创选题；
  news-intelligence 做日级深度行业资讯聚合，不抓热搜榜。
layer: discover
---

# 热点发现

> 抓取多平台实时热搜数据，筛选与创作者赛道相关的热点，输出可操作的二创选题。

## 输入

用户 prompt 中提供以下信息（全部可选）：

- **平台**：微博 / 抖音 / 知乎 / 头条 / B站（默认：微博 + 抖音）
- **赛道/领域**：如"科技数码"、"美妆"、"职场"（有 Profile 时自动提取）
- **目的**：浏览热搜 / 找二创选题 / 追热点写内容

## 输出

```markdown
# 热点速报
日期: {date}
平台: {platforms}

## 🔥 全平台热搜 Top 10
| # | 平台 | 话题 | 热度 | 与你的相关度 |

## 🎯 推荐二创选题（3-5 个）
### 选题 1: {标题}
- 热点来源: {平台 + 原话题}
- 二创角度: {怎么切}
- 建议格式: {图文/短视频/thread}
- 时效性: {需要多快发}

## 📊 趋势洞察
{跨平台重合话题、上升趋势、可预判的后续热点}
```

## 执行步骤

1. **抓取热搜数据** — 三条路，优先级从上到下：

### A. 编程式数据源（首选，可复核、可扩展）

`skills/shared/scripts/trend_sources.py` 是一个**数据源注册表**：每个源一条 JSON，注册在
`outputs/_sources/sources.json`，跑完统一归一化（`source/title/url/raw_heat/pub/author/kw/is_ai/extra`）、
AI 判定、打分、跨源去重。三种 `kind`：

| kind | 干什么 | 登录态 |
|------|--------|--------|
| `ego` | **用本机 ego 浏览器采国内五渠道**（微博/头条/B站/抖音/小红书），Node 直连拿 JSON、页面 DOM 拿搜索卡片 | 用户自己的 ego profile |
| `http` | 任意 JSON API（如 60s 公益源），`items_path` + 四个 key 映射 | 不需要 |
| `file` | 本地 json / jsonl / csv 落盘清单 | 不需要 |

```bash
# 看现有源（含上次结果：ok / 条数 / 错误）
python skills/shared/scripts/trend_sources.py list

# 跑一遍：AI 关键词命中 + 打分排序（默认只留 AI 选题）
python skills/shared/scripts/trend_sources.py collect --ids ego-cn --keywords "AI,大模型,智能体" --limit 20

# 单源冒烟，先看它到底吐什么
python skills/shared/scripts/trend_sources.py test --id ego-cn --limit 5 --urls
```

**加一个自定义数据源**（这就是「自定义」的入口，不用改代码）：

```bash
# 自己的 JSON API：给地址 + 条目路径 + 字段映射
python skills/shared/scripts/trend_sources.py add --id my-ai-news --kind http --label "我的AI情报站" --url "https://example.com/api/hot" --items-path data.list --title-key title --url-key url --heat-key hot --author-key author

# 本地落盘清单（爬虫/人工整理都算）
python skills/shared/scripts/trend_sources.py add --id my-csv --kind file --label "人工选题池" --path "D:/data/topics.csv" --format csv --title-key 标题

# 再加一个 ego 源（换关键词/换渠道）
python skills/shared/scripts/trend_sources.py add --id ego-ai --kind ego --label "AI 关键词" --channels weibo,douyin,xiaohongshu --keywords "AI,智能体" --xhs-kw AI
```

`--header 'Referer: https://x/'` 可重复加请求头；内置源（`ego-cn`、`60s`）只可 `enable --off` 禁用，不可删。
单源失败只进 `errors`，不影响其它源（渠道隔离）。

### A2. 主备（同组降级，代码强制，不靠自觉）

每个源有 **`group`（槽位）+ `role`（primary / backup）+ `priority`（组内小的先试）**。
同一个 group 互为备份：**主源拿到 ≥ `--min-rows` 行就收工，连备源的请求都不发**；
主源报错 / 0 条 / 不够数，才按 priority 依次试备源。

开箱就是三级主备：`cn-hot` 组 = `ego-cn`（primary 10）→ `xxapi-hot`（backup 20）→ `60s`（backup 30）。
主源是本机 ego（五渠道最全）；第一备源是 xxapi 的微博镜像（跟 60s 不同基建，实测 51 条带链接）；
二级备源 60s 覆盖渠道最多但常年被限流（429）。

### A3. Web「热点雷达」里的 ego 源（已内置，点一下就采）

工作台 → 热点雷达 → 数据源 里现在有第 7 个内置源 **「ego 浏览器 · AI 热点」**（id `ego-ai`）：
它跑的就是本机 ego（三渠道 + AI 关键词过滤），采集结果直接变成一列热点卡片，可一键收藏进选题库。

- **怎么用**：热点雷达页上方的来源 chip 里点它 → 触发采集（约 20–40 秒，会短暂占用 ego 浏览器）。
- **预算差异（重要）**：普通内置源 20 秒预算、5 分钟刷新；`ego-ai` 是 120 秒预算、15 分钟刷新。
  它**不走采集 worker** 的 Job Object（512MB / 30s CPU 上限会把浏览器直接判死），而是在后端父进程里
  直接跑 —— 这条豁免只对随包发布的 `easel/trends/ego_source.py` 生效，用户自建脚本永远进 worker。
- **数据源弹窗其实支持三种接入方式**：RSS / Atom 订阅、HTTP 接口、Python 脚本（下拉里能切，
  默认停在 RSS，所以看着像只能加订阅）；ego 属于内置源，不必自己写脚本。
- 采集口径：`--channels weibo,toutiao,bilibili --keywords AI,人工智能,大模型,智能体 --limit 40`。
  想要别的口径，改 `easel/trends/sources.py` 里 `BUILTIN_SPECS["ego-ai"]["args"]`。

```bash
# 后端「刷新」实际走的同一条路（排障用；跑一次就是真采）
python <ROOT>/easel/trends/ego_source.py --channels weibo,bilibili --keywords AI --limit 5 --timeout 60
```

```bash
# 看降级链（表下单行打印「组 X：主源(role,prio) → 备源(role,prio)」）
python skills/shared/scripts/trend_sources.py list

# 提高门槛：主源不足 5 行才动备源
python skills/shared/scripts/trend_sources.py collect --min-rows 5 --limit 20

# 想全量对比（不做降级，所有启用源都跑 + 合并去重）
python skills/shared/scripts/trend_sources.py collect --no-fallback

# 自定义一个主备组：坏主源（HTTP）+ 好备源（本地清单）
python skills/shared/scripts/trend_sources.py add --id my-primary --kind http --group my-hot --role primary --priority 10 --url "https://example.com/api/hot" --items-path data --title-key title
python skills/shared/scripts/trend_sources.py add --id my-backup --kind file --group my-hot --role backup --priority 20 --path "D:/data/topics.json" --title-key title
```

结果里两处能看出「这次是谁给的」：

- `groups: {"cn-hot": {"used": "ego-cn", "tried": ["ego-cn"], "fallback": false, "rows": 239}}`
  —— `used` 是让这组达标的源，`tried` 是**真的执行过**的源（没降级就没有备源），`fallback: true` 表示靠备源救回来的
- 每一行 `extra.via = "cn-hot:ego-cn:primary"`，可以逐行追溯来源

典型实测：主源指向不通的地址 → `used` 变备源、`fallback: true`、`errors` 里留着主源的真实报错，
备源数据照常返回——**坏一个源不耽误出选题**。

### B. 直接用 ego 采集器（要原始五渠道数据时）

```bash
python skills/shared/scripts/ego_trends.py collect --channels weibo,toutiao,bilibili,douyin,xiaohongshu --keywords "AI,大模型" --pretty
python skills/shared/scripts/ego_trends.py check
```

产出 `{sources:{weibo:[...],bilibili:[...]}, totals, errors}`，带 600 秒进程内缓存（`--no-cache` 关）。
ego 的 Node 运行时能直连微博/头条 JSON 接口、在页面里调 B站/抖音接口、抓小红书搜索卡片，
比服务器 IP 打公益 API 稳（公益源经常 429）。

### C. web_fetch 公益 API（前两条都不可用时兜底）

🚫 **绝对不要 web_fetch 平台官网**（weibo.com / zhihu.com / douyin.com）**或 tophub.today** —— 它们对服务器 IP 反爬，返回登录页 / 验证码 / 403，不是数据。也不要用未在此列出的第三方接口（vvhan / tenapi 等未验证，勿用）。

**主源 60s（v2，路径必须带 `/v2/`）** base `https://60s.viki.moe`：
- 微博 `https://60s.viki.moe/v2/weibo` ｜ 抖音 `https://60s.viki.moe/v2/douyin`
- 知乎 `https://60s.viki.moe/v2/zhihu` ｜ 头条 `https://60s.viki.moe/v2/toutiao`
- 小红书 `https://60s.viki.moe/v2/rednote` ｜ 百度 `https://60s.viki.moe/v2/baidu/hot`
- 返回 `{"code":200,"data":[{"title","hot","url"},...]}`（部分端点为嵌套 `data.data`，解析时都判断一下）。

**备源 xxapi（主源某端点失败时用，尤其 B站）** base `https://v2.xxapi.cn`：
- 微博 `/api/weibohot` ｜ 抖音 `/api/douyinhot` ｜ B站 `/api/bilibilihot` ｜ 百度 `/api/baiduhot`

降级顺序：A（本地注册源）→ B（ego 直采）→ C（60s → xxapi）→ 若全部失败，如实告知并请用户粘贴热搜截图/文字。**完整清单与注意事项见 `shared/hotlist-apis.md`（可选，上面的 URL 已够用）**。

2. **解析数据** — A/B 两条路已经返回归一化好的字段（`title/url/raw_heat/is_ai/kw`），直接用；走 C 则自己提取标题和热度，按热度排序。
3. **赛道匹配** — 如有 Profile 或用户指定了赛道，过滤出与赛道相关的话题，标注相关度（高/中/低）。无赛道信息时展示全量 Top 10。
4. **二创分析** — 从相关话题中挑选 3-5 个有二创价值的选题：
   - 有争议性或讨论空间
   - 与创作者定位匹配
   - 时效性窗口足够（不是已经过气的）
   - 能产出差异化内容（不是简单搬运）
5. **趋势洞察** — 分析跨平台重合的话题（同时上微博和抖音热搜的说明是大事件）、上升趋势、可预判的后续热点。
6. **输出** — 按输出格式交付。

## Profile 感知

- **有 Profile 时**：
  - 读取 `identity.md` 获取赛道和定位，自动过滤相关热点
  - 读取 `style.md` 匹配二创建议的内容形式
  - 读取 `platforms.md` 优先抓取创作者活跃平台的热搜
  - 读取 `audience.md` 判断哪些热点对目标受众有吸引力
- **无 Profile 时**：
  - 展示全平台 Top 10，不做赛道过滤
  - 二创建议给出通用角度
  - 附注"指定赛道或提供 Profile 可获得更精准的热点筛选"
