# 翻主题破坏面审计（M13 前置）

> 2026-12-08 审计产出。只读分析，未改任何文件。
> 用途：决定「什么时候可以把默认主题从 03 切成 02」，以及 M13 逐页替换时先修哪些。

## 结论先说

**不能直接切 02。** 不是「局部难看」，是三条 shell 级写死的浅底叠加 02 的 `--text:#e4dfff`，
对比度约 **1.15:1**，侧栏 + 全部主内容页（工作台 / 技能 / 产物 / 账号 / 选题 / 发布 / 设置）
+ 对话页**整体不可读**。

`src/styles/theme.css` 里恰好有这三条对应的 `[data-theme='dark']` 覆盖在「压着」，
删掉它就等于同时撤掉全站的深底。

可行的分两步：
1. 先补 `legacy.css:92`、`legacy.css:219-226`、`legacy.css:364-371` 三条底色
   （或暂留 `theme.css` 的第 59–60 行），全部页面即回到「可读但难看」；
2. 再处理下面 25 条阻断。

注意 `legacy.css:573`（`.message-bubble.user` 的 `color:#303238` 深字）现在是靠白底
侥幸可读，底色一改深会**立即变成阻断**。

## 变量完整性：干净

`legacy.css` 共引用 45 个变量名（去重）。

- **三种来源（legacy 的 `:root` / `base.css` 的 `@layer compat` / `tokens.css`）都找不到定义的：0 个。**
- 只在 `@layer compat` 定义的 7 个：`--bg-elevated`、`--bg-subtle`、`--text-strong`、
  `--ev`、`--sw`、`--layer-color`、`--radius-full`。桥 A 在 `:root` 无条件兜底、
  桥 B 在 `[data-theme=01|02|03]` 下换成纯令牌，所以切 02 后仍有值。
- 只在 `theme.css` 的 `:root[data-theme='dark']` 有定义、删了就没了：**`--danger`**，
  但它被 `var(--danger)` 引用 **0 次**，删除无影响。
- 其余 37 个在 legacy `:root` 与 compat 桥里双份定义。

→ 删 `theme.css` 在变量层面安全。**风险 100% 来自写死色值的规则**，它们过去依赖
`theme.css` 那 30 余条 `[data-theme='dark']` 覆盖来压住。

## 阻断（文字不可读）25 条

| 类别 | 行号 | 选择器 | 说明 |
|---|---|---|---|
| 浅色实底/大面渐变 | 92 | `.sidebar` | 浅灰渐变 `#f1f1f3→#fafafb`；`--text` 压浅底约 1.15:1 |
| 同上 | 219–226 | `.main-content, .page-host` | 三层浅色 radial + `#fff`，整个主区变白 |
| 同上 | 364–371 | `.chat-page` | 同上，聊天页通体白 |
| backdrop+浅半透明 | 401 | `.composer` | `rgba(255,255,255,.88)` + blur，输入文字不可见 |
| 浅半透明 | 488 | `.suggestion-card` | `rgba(255,255,255,.76)`，推荐卡片白块 |
| 浅渐变 | 471 | `.brush-chip-pipe` | `#eaf3fd→#fbede4` 配浅紫 `--accent-end` 字 |
| 浅底派生 | 527 | `.question-card__option--selected` | `color-mix(accent 10%, #fff)` ≈ 白 |
| 浅底派生 | 561 | `.question-card__multi` | `color-mix(accent 12%, #fff)` + 浅紫字 |
| 白字压浅底 | 656 | `.send-btn` | `background: var(--text)` + `color:#fff` |
| 同上 | 453 | `.brush-tab.on` | 同上 |
| 同上 | 267 | `.chip.active` | `#fff` 压在浅色 `--accent-gradient` 上 |
| 同上 | 515 | `.question-card__chip` | `#fff` on `--accent-start`(#8ed5ff) |
| 同上 | 544 | `.question-card__custom button` | 同上 |
| 同上 | 554 | `.question-card__submit` | 同上 |
| 同上 | 1157 | `.media-cell .media-check` | `#fff` on 浅紫 `--accent-end` |
| 深字 | 573 | `.message-bubble.user` | `color:#303238`；底为半透明渐变 |
| 深字 | 548 | `.question-card__error` | `#c0392b` 压深卡片 |
| 深字 | 1287 | `.settings-overlay .pill.ok` | `#15803d` on 深色 `--green-soft` |
| 深字 | 1289 | `.pill.warn` | `#b45309` |
| 深字 | 1293 | `.pill.fail` | `#b91c1c` |
| 深字 | 1308 | `.tag.main` | `#2c4a8f` on 深 `--accent-soft` |
| 深字 | 1321 | `.env-error` | `#b91c1c` |
| 白字压浅底 | 1349 | `.btn-fill` | `#fff` on `--accent-end` |
| 深字 | 1420 | `.save-note` | `#15803d` |
| 深字 | 1421 | `.save-note.err` | `#b91c1c` |

## 明显（白块/错色块）10 条

| 类别 | 行号 | 选择器 | 说明 |
|---|---|---|---|
| 浅半透明 | 472 | `.brush-item-pipe` | 65% 浅渐变铺在深面板上 |
| 浅实底 | 633 | `.thinking-block` | `rgba(220,234,251,.38)` 浅蓝块 |
| 白胶囊 | 1019 | `.ana-plats .chip` | `rgba(255,255,255,.72)` + `#777b86` |
| 同上 | 1023 | `.ana-plats .chip:hover` | 浅蓝悬停底 |
| 同上 | 1024–1027 | `.ana-plats .chip.active` | `rgba(220,234,251,.78)` + `#4d5f99` |
| 深字 | 1337 | `.card[data-state=busy] .tile` | `#b45309` 小图标 |
| 深字 | 1338 | `.card[data-state=fail] .tile` | `#c02626` |
| 硬编码色块 | 1350 | `.btn-fill:hover` | `#35498f` 与 `--accent-end` 冲突 |
| 浅实底 | 1353 | `.prog .bar` | `#e9eaec` 亮灰进度槽 |
| 浅实底 | 1358 | `.env-meter` | `#e9eaec` |

## 轻微（阴影/蒙层/装饰看不见）16 条

| 行号 | 选择器 | 说明 |
|---|---|---|
| 1251 | `.settings-overlay` | `rgba(23,25,28,.38)` 深底上分离感弱 |
| 317 | `.overlay` | `rgba(24,24,48,.42)` |
| 330 | `.drawer-overlay` | 同上 |
| 914 | `.trend-manager::backdrop` | `rgba(23,25,28,.35)` |
| 1252 | `.settings-panel` | 面板底 = `--bg` = 画布色，只剩余阴影 |
| 1297 / 1441 | `.board` / `.local-agents` | `rgba(23,25,28,.05)` |
| 1332 | `.st-env .card:hover` | 同上 |
| 241 / 243 | `.btn-primary` | `rgba(23,25,28,.16/.2)` |
| 118 | `.sidebar-logo-icon` | `rgba(51,66,148,.1)` |
| 390 | `.chat-hero-brand img` | drop-shadow `rgba(51,66,148,.12)` |
| 419, 421 | `.brush-btn svg` | drop-shadow `rgba(31,52,110,.3/.36)` |
| 575 | `.message-bubble.user` | `rgba(23,25,28,.055)` |
| 621–628 | `.live-pulse` | `rgba(63,86,168,.34)` 波纹 |
| 1276 / 1292 | `.tab .cdot` / `.pill.off .dot` | `#c3c4c8` 在深底上反而抢眼 |
| 1369 / 1398 | `.mock:focus` / `.settings-select:focus-visible` | `#9db3d8` 可接受，阴影无效 |

## 刻意保留、不算问题

`821 .qr-img`（二维码需白底）、`837/840 iframe`（HTML 预览需白底）、
`1074 .gcard-kind`、`1233 .gcard-del`、`704 .skill-card-alert`、`819 .account-avatar-fallback`。

## 按页面汇总

| 页面 | 阻断 | 明显 | 轻微 |
|---|---|---|---|
| 对话页 | 13 | 2 | 4 |
| 设置（含环境安装） | 8 | 5 | 6 |
| Sidebar | 1 | 0 | 1 |
| 主内容区（工作台/技能/产物） | 1 | 3 | 1 |
| 选题页（热点/选题/日历） | 1 | 0 | 0 |
| 发布页 | 1 | 0 | 0 |
| 内容库 | 0 | 0 | 0 |
| 账号页 | 0 | 0 | 0 |
| 全局浮层（overlay/drawer/dialog） | 0 | 0 | 4 |
| **合计** | **25** | **10** | **16** |

## 排期结论

默认主题先维持 `03`（浅色纸感，与迁移前观感接近），待上表 25 条阻断清零后，
再把 `ThemeToggle.tsx` 里的 `DEFAULT_THEME` 常量从 `'03'` 改为 `'02'`——只需改这一行。
