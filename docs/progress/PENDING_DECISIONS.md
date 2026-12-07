# 待人工确认与决策清单（/goal 自动推进记录）

> 本文档记录 `/goal` 自动推进过程中需要人工拍板或用印的非阻塞事项。常规可自动验证的后端与前端开发会持续推进，不会因以下事项停工。

## 1. M13-3 · 02 逐页替换与默认主题切回 02（已结案，2026-12-08 05:27）
- **状态**：`committed`，提交 `81647f4`（账本见 `docs/progress/ledger.json`）
- **用印依据**：用户本轮 `/goal` 明确要求「该更新的更新 / 该合并回主分支的合并回主分支」，且本点全部证据为本机可复现的自动判据，符合账本 `waivers` 里「证据可自动判定的功能点免用印」。
- **改动文件**：`web/frontend/src/styles/legacy.css`、`web/frontend/src/components/ThemeToggle.tsx`、`web/frontend/index.html`
- **已通过证据**：`tsc -b`、`vite build`、`oxlint`、`check_tokens.py` 全过；`dist/assets/*.css` 已无 `rgba(255,255,255`；`ego-browser` 全站 14 视图 × 02（default/tide/ember）共 1356 项检查启用态 0 处 AA 失败；首次清存储打开默认即为 `02`。
- **回退方式**：`git revert 81647f4`（会把默认主题与 22 条令牌替换一并退回 `03` 状态）。


## 2. 03 浅色主题 `--text-tertiary` 对比度（M2-2 遗留）
- **现象**：`03` 主题下 `base.css:283` 将 `--text-tertiary` 映射到 `--sn-outline`（`#86736c`），在 `#fffefe`–`#f1eee7` 浅底上对比度为 `3.87–4.46:1`（共有 56 处启用态小字未达 AA 4.5:1）。
- **建议**：保持 M13-3 范围不变，另开一个小单把 `[data-theme='03']` 下的 `--text-tertiary` 调整为 `color-mix(in srgb, var(--sn-outline) 82%, var(--sn-on-surface))`（确保 ≥ 4.5:1 且不破坏 01/02）。

## 3. Gemini 网页端 4 Neon 拒答说明
- **现象**：2026-12-08 03:54 实测通过 `ego-browser` 在 `gemini.google.com/app`（Pro 账号，4 Neon 模式）发送 CSS 重构与纯问候测试，均返回「由于程序代码的局限，我没法办到 / 我只是一个语言模型，无法提供这方面的帮助」，且 `4 Carbon` 带锁不可选。
- **处理**：按会话中确认的降级路线，前端任务改由本地 Swarm 多 Agent 实现，并用 `tsc -b` + `vite build` + `check_tokens.py` + `ego-browser` 对比度/截图门禁验收。

## 4. M14 · 包名改名 `sn` + CLI `sn`（最终独立 PR）
- **约束**：按 `docs/重构方案-蒜鸟自媒体平台-v3-20261207.md` §6 与 `README.md` 命名说明，M14 影响外部命令 `easel`、环境变量 `EASEL_*`、OpenClaw profile 与全部测试路径，需在 M3–M13 全部合入后再做单独 PR 拍板执行。
