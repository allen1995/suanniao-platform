# 成片默认风格（硬规则）

> 2026-11-06 用户明确要求：**剪辑默认就用 OpenFilm 里的高级 MG 动画 + 卡通风格**，不要每次回到默认排版。
> 本文件是唯一标准；与任何旧习惯冲突时以本文件为准。

## 一、硬门：三件必备

1. **必须是 OpenFilm 工程**：`film.html` + `pages/*.html`，每页 `window.film.frame(t)` 是 t 的纯函数。
   **禁止**把「图片 + ffmpeg 拼接」当主交付方式（那是旧版，已弃用，留档在 `publish/_legacy-cardv1/`）。
2. **必须用内建技能**（`npx -y openfilm@latest skills` 可列出）：
   - `cartoon-style`（本地）：奶油纸 + 粗墨线 + 圆角贴纸卡 + 六色 + squash 落地 + 68 个合成音效——**正文骨架默认用它**
   - `motion-graphics`（官方）：高级 MG 语言——**钩子页 / 数字对比页 / 收尾页默认用它**
   两者共享同一套 tokens，不引入第七个颜色、不新增字号层级。
3. **字幕不画在页面里**：一律由 `assets/*.vtt` 驱动，页面里出现字幕文字视为不合格。

## 二、一命令起手式

新片不要手搓，跑这个：

```powershell
powershell -File D:\data\autosocial\Easel\tools\new-film.ps1 -Topic "A2-短剧避坑" -Name "a2-film"
```

它会：建 OpenFilm 工程 → 铺 cartoon 运行时（`ms-lib.js` / `ms-tokens.css` / `sfx-kit.py`）→ 生成 68 个合成音效 → 写一份待填的 `BUILD-SPEC.md`。

## 三、交付前检查表（缺一条不许交）

```powershell
npx -y openfilm@latest look                      # 必须出现 ✓ 12 frames drawn twice
npx -y openfilm@latest look pages/p01.html 1.4   # 单页全尺寸看版式
npx -y openfilm@latest render
ffmpeg -i <成片> -af ebur128=peak=true -f null - # 响度与真峰值
```

- [ ] `look` 的 12 帧两次绘制一致，无 `clips overlap`、无 `text cut off by its box`、无 `every frame looks the same`
- [ ] 页面数与页面表一致，页面边界落在 vtt 的 cue 上，时长合计 = 音频时长
- [ ] 竖版 1080×1920 时页面根元素带 `class="ms-portrait"`
- [ ] 整体 −16 LUFS、真峰值 ≤ −1.5 dBTP；有人声处 BGM 低于口播 10–15 LU
- [ ] BGM 从 `assets/` 后混（不在 `film.html` 里挂 bgm clip，否则底片带一层、后混再叠一层）
- [ ] 页面里没有任何字幕文字
- [ ] 数字类素材全部来自源文档原文，逐条核过

## 四、允许破例的唯一情形

用户明确指定「这次不用 OpenFilm」或「这次要纯口播/纯录屏」时，才可以不用本流程；
破例要在该项目 `README.md` 第一行写明**破例原因与批准人**，否则按不合格交付。
