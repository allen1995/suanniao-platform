# Changelog

All notable changes to 蒜鸟自媒体平台 (Suanniao Media Platform) are documented in this file.

本项目源自 [ZJU-REAL/Easel](https://github.com/ZJU-REAL/Easel)（Apache-2.0）。
0.3.0 及之前的上游变更记录不在本仓库，请查看上游仓库的 CHANGELOG；本文件从更名后的改动记起。

## [Unreleased]

### Added

- **视觉系统公共层**：`web/frontend/src/styles/tokens.css` 引入 `--sn-*` 令牌体系（底/面/字/强调/语义色/字体/形状/动效八组，含 `01`/`02`/`03` 三套主题与 `tide`/`ember`/`silver`/`moss` 四种 colorway），面色值只允许出现在该文件。
- **Tailwind v4 接入**：`@tailwindcss/vite` 进入构建链，旧 104 KB 样式降级为 `styles/legacy.css`，并接上 45 条令牌兼容桥，逐步替换。
- **12 个原子组件**：`web/frontend/src/ui/components/`（Button/Card/Badge/Field/Select/Table/Modal/Tabs/Toast/EmptyState/Stat/Skeleton），只认 `variant`/`size`/`tone`；`Card` 带 `tilt`、`depth` 能力位。
- **动效层**：`web/frontend/src/lib/motion.ts` 提供 15 个 GSAP hooks（`gsap` + `@gsap/react`），统一 `useGSAP` 清理与 `prefers-reduced-motion` 降级；3D 字与 3D 卡样例页同步落地。
- **组件总览页 `/__kit`**：本机可视化核对 12 个组件与 3D 样例。
- **令牌门禁** `scripts/tokens/check_tokens.py`：扫描 `src/**/*.tsx` 的裸色值，登记 16 处基线债务，只许减不许增。
- **获客后端**：`easel/lead/`（crawl/ego/risk/score/reply/queue_db 等 9 个模块）+ `web/lead.py` 暴露 `/api/leads/*`；数据落 `outputs/_leads/<profile>/`。
- **抖音开放数据**：`easel/integrations/douyin_cli.py` 封装 `douyin-open-cli`，拉取作品清单与赞/评/转/藏四项互动，带错误分类。
- **统一快照层**：`easel/snapshots/` 统一账户与作品 schema，支持三级去重合并，`src` 字段标记数据来源（CLI / Playwright）。
- **多 Agent 开发协议**：`docs/dev-team/PROTOCOL.md`、验收账本 `docs/progress/ledger.json` 与进度看板 `docs/progress/board.html`。

### Changed

- 品牌更名为「蒜鸟自媒体平台」：Web 界面文案、页面标题、favicon、侧栏与 hero 字标；新增品牌图标 `web/static/sn-icon-transparent.png`。
- 移除上游机构标识图、旧品牌图与项目主页素材（`assets/readme/`、`web/static/showcase/`、`web/static/main.html`、`assets/icon*.png`、`web/static/easel-icon*.png`）。
- 成片原件移至 `assets/sn/videos/` 并移出 Git；新增 `manifest.json`（标题、时长、分辨率、sha256、封面、预览）与首帧封面作为入库元数据。
- 重写 `README.md` / `README_EN.md`；更新 `NOTICE` 的上游归属与改动声明。
- 主题从 `light` / `dark` 两态改为 `01` / `02` / `03` 三套，默认主题切回方案定稿的 `02`；`theme.css` 退役，外壳背景改由令牌驱动。
- `web/frontend/src/styles/index.css` 拆分并改名：令牌 → `tokens.css`，reset 与排版 → `base.css`，旧样式 → `legacy.css`。

### Fixed

- 去掉 9 个源文件的 UTF-8 BOM（`web/app.py`、`motion/tools/inventory.py`、`skills/shared/scripts/{ego_accounts,model_registry,voice_clone}.py` 等），修复由此导致的模块导入失败。
- 前端测试 `harnessSettings` / `questionCards` 仍按旧路径读 `styles/index.css`，样式分层改名后改为读 `styles/legacy.css`（142/142 恢复通过）。
- `03` 主题下侧栏 11px 分区标签对比度 4.05 → 4.94，达到 WCAG AA。
- 清理 `real-lab-paper-promotion` 技能内被当作模板的上游机构名前缀（归属声明保留在 NOTICE/README）。

### Kept（暂不改动）

- 命令名 `easel`、环境变量 `EASEL_*`、OpenClaw profile `easel`、本地目录 `~/.easel-browser-profiles`、localStorage 键与 postMessage 类型：改名会破坏已有安装与登录态，统一在最后一个里程碑处理。
- 两个上游机构专用技能 `real-lab-paper-promotion`、`real-lab-paper2video-v1` 暂保留原目录名，描述已中性化。

