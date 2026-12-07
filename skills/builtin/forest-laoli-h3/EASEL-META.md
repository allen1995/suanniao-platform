# EASEL-META · forest-laoli-h3

来源与移植说明（Easel 规范：来源信息不写进 SKILL.md frontmatter）。

- **上游**：`forest-laoli-h3` v2.1.1，作者 *H3 Short-Drama Director contributors*，
  来源为本机压缩包 `forest-laoli-h3-main.zip`（含 README / CHANGELOG / references / scripts）。
- **许可**：MIT（上游 LICENSE 随技能保存在本目录 `LICENSE`）。Easel 主仓为 Apache-2.0，
  本技能按 MIT 单独保留版权与许可声明。
- **移植方式**：
  - `references/`（20 篇）、`scripts/h3_lint.py`、`scripts/tests/`（32 个用例）**原样移植**。
  - `SKILL.md` 仅改写 **frontmatter** 为 Easel 三字段（`name` / `description` / `layer`），
    正文 182 行原样保留（Easel 上限 200 行）。原 description 长 535 字符，超出 Easel 的
    80–300 字符硬限制，已压到 300 内（触发词表挪到正文与本文档，未丢信息）。
  - 仅 3 行因 Easel 的路径校验（文档里出现的仓库路径必须真实存在）而改写 —— 上游这几处指向
    已删除文件或官方仓别名：`CHANGELOG.md` 里两处（原 references 目录下的 production-handoff.md、
    原 scripts 目录下的 h3-bridge.js）改成裸文件名 + 「原在 x/ 下」说明；`references/h3-format.md`
    第 3 行把官方技能别名（skills 前缀那个 h3-prompt-writing）改成「官方同名技能目录」+ 裸目录名。
    语义未变，只是不再构成一个指向不存在路径的可解析引用。
- **与 Easel 的衔接**：
  - 机检用 `scripts/h3_lint.py`（纯标准库，无第三方依赖）。
  - 产出的六段式英文提示稿可直接作为云端 ComfyUI 视频渠道（`provider=zealman-h3`）的
    `input_values.prompt`，图槽表对应 `ref_image_0..8`，音频槽对应 `ref_audio_0..2`。
- **维护提醒**：上游升级时按上述「references/scripts 原样、SKILL.md 只改 frontmatter」的方式重做移植，
  不要把 `version`、`agent_created`、`allowed-tools`、`tags` 等字段加回 frontmatter。
