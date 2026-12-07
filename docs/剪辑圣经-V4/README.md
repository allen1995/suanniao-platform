# 蒜鸟说（Suanniao IP）视频剪辑与动态编排生产套件 · V4.0

本压缩包沉淀了「蒜鸟说」在工具实测、电商轻科普、AI 教程与 3D 展示视频实战中打磨出的全套剪辑方法论、导演技能包与可复用渲染模板。你可以直接导入到 Claude Code、Codex、Cursor、WorkBuddy、Antigravity 或 OpenDesign / OpenMotion 等任意支持 Skill 或 HTML+GSAP 的本地环境中使用。

## 目录结构

| 路径 | 说明 |
|---|---|
| `01_核心方法论_蒜鸟IP视频剪辑与编排圣经.md` | 完整方法论总纲：四层架构、五大舞台版式轮换、录屏零裁切铁律、V3.0 运镜/转场/类型学调度、配色排版与 L4 声控 IP 包装 |
| `02_分镜与导演自检清单.md` | 开拍前分镜镜头表模板、10s/60s 标准配比示范、以及交付前“六大做坏方式”红灯自检表 |
| `skills/huashu-art-motion/` | 已更新并验证的完整 Agent Skill 文件夹（含 `SKILL.md` 及 4 份深度参考手册，可直接挂载到任意 Agent） |
| `templates/opendesign_html_gsap/` | OpenDesign（HTML + CSS + GSAP + Puppeteer Core + Chromium + FFmpeg）零裁切多版式渲染模板与素材预处理脚本 |

## 快速上手（3 步在其他环境复用）

1. **挂载技能包**：将 `skills/huashu-art-motion/` 复制到目标 Agent 的技能目录（如 `.claude/skills/`、`.codex/skills/` 或 WorkBuddy 技能库），Agent 在写分镜或生成动画时会自动遵守多版式轮换与录屏零裁切铁律。
2. **用规范写分镜**：先按 `02_分镜与导演自检清单.md` 锁定统一色板（如 `snow` 晨雾灰或 `paper` 暖米纸本），为每句口播分配 `M1–M5` 舞台版式与对应转场。
3. **跑通本地渲染**：在 `templates/opendesign_html_gsap/` 目录下安装依赖（`npm install puppeteer-core gsap`），用 `extract_assets.sh` 预处理实拍视频、GIF 帧与配音 RMS 包络，再执行 `node render.mjs` 即可输出浏览器与手机全兼容的 MP4 成片。
