# Changelog

All notable changes to 蒜鸟自媒体平台 (Suanniao Media Platform) are documented in this file.

本项目源自 [ZJU-REAL/Easel](https://github.com/ZJU-REAL/Easel)（Apache-2.0）。
0.3.0 及之前的上游变更记录不在本仓库，请查看上游仓库的 CHANGELOG；本文件从更名后的改动记起。

## [Unreleased]

### Changed

- 品牌更名为「蒜鸟自媒体平台」：Web 界面文案、页面标题、favicon、侧栏与 hero 字标；新增品牌图标 `web/static/sn-icon-transparent.png`。
- 移除上游机构标识图、旧品牌图与项目主页素材（`assets/readme/`、`web/static/showcase/`、`web/static/main.html`、`assets/icon*.png`、`web/static/easel-icon*.png`）。
- 成片原件移至 `assets/sn/videos/` 并移出 Git；新增 `manifest.json`（标题、时长、分辨率、sha256、封面、预览）与首帧封面作为入库元数据。
- 重写 `README.md` / `README_EN.md`；更新 `NOTICE` 的上游归属与改动声明。

### Fixed

- 去掉 9 个源文件的 UTF-8 BOM（`web/app.py`、`motion/tools/inventory.py`、`skills/shared/scripts/{ego_accounts,model_registry,voice_clone}.py` 等），修复由此导致的模块导入失败。

### Kept（暂不改动）

- 命令名 `easel`、环境变量 `EASEL_*`、OpenClaw profile `easel`、本地目录 `~/.easel-browser-profiles`、localStorage 键与 postMessage 类型：改名会破坏已有安装与登录态，统一在最后一个里程碑处理。
- 两个上游机构专用技能 `real-lab-paper-promotion`、`real-lab-paper2video-v1` 暂保留原目录名与原描述，待后续里程碑决定改名或移除。
