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

## 5. `test_artifact_checkpoints.py` 的红绿随执行顺序互换（既有缺陷，本轮不修）
- **现象**：该文件 5 条用例在基线就是红的；本轮全量里这 5 条全绿，却换成 `[after-commit]` 变体红；单跑又稳定是那 5 条红。
- **判断**：红绿取决于同目录内前后用例留下的锁文件/损坏清单状态（Windows 锁语义），不是本轮改动引入的逻辑错误。
- **代价**：修它要重做 `skills/shared/scripts/artifact_checkpoints.py` 的锁生命周期，会牵动 video-pipeline 的续跑语义，不适合塞进视觉重构的收尾。
- **处置**：单列待办，等做视频流水线相关里程碑时一并处理。完整数据见 `docs/progress/2026-12-08-验收记录.md`。

## 6. 仍未入库的三项（2026-12-08 判断，留待用户定）
- **`docs/visual-demo/`**：20 个文件 9.9 MB，是本轮视觉演示的截图与 `index.html`。单个 demo 页撑起 10 MB 的仓体不划算，暂留本地；若要给外部看效果，建议压成 3–4 张图再入库。
- **`docs/剪辑知识库.zip`**：与已入库的 `docs/剪辑知识库/` 内容重复，属打包产物，不入库。
- **`GEMINI.md`**：本机 AI 路由规则（生图优先 ego-lite / ego-browser，其次 gflow MCP 等），带本机路径与工具链选择，属机器相关配置而非项目契约，不入库；其中的通用约定已折算进 `AGENTS.md` 的「前端与视觉」章。

