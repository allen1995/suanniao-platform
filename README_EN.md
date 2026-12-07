<p align="center">
  <a href="README.md">简体中文</a> · <strong>English</strong>
</p>

<h1 align="center">Suanniao Media Platform</h1>

<p align="center">
  Your personal, continuously evolving social media content assistant.<br>
  Start with an idea, then discover, plan, create, publish, and learn.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/License-Apache_2.0-2EA44F?style=flat-square" alt="License: Apache 2.0">
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.10+">
  <a href="docs/skill-function-mapping.md"><img src="https://img.shields.io/badge/Skills-119-0F9D8A?style=flat-square" alt="119 Skills"></a>
</p>

> **Naming note**: the product is branded **Suanniao Media Platform** (蒜鸟自媒体平台). Internal
> identifiers — the `easel` command, `EASEL_*` environment variables, the `easel` OpenClaw profile and
> `~/.easel-browser-profiles` — are kept for now so existing installs and logged-in sessions keep
> working; they are renamed in the final milestone.

## What it is

An open-source content workbench for social media creators. It wires an agent runtime, account
personas, content skills and real media tools together, so the agent does not just answer "what you
should do" — it produces the content, archives it, and can publish it directly or on demand.

It works as a content partner that remembers: account positioning, audience, style, platform limits
and past performance, from trend discovery all the way to publishing, then feeding results back into
the next round of creation.

## Five-layer workflow

1. **Discover** — aggregate rankings, industry news, competitor moves and user discussion; keep only what fits the account.
2. **Plan** — turn opportunities into topics, titles, scripts and a content matrix; write them into the calendar.
3. **Create** — generate copy, cards, posters, infographics, audio, video, short dramas and paper explainers.
4. **Publish** — adapt title, body, aspect ratio and media per platform, run pre-flight checks, send to logged-in accounts.
5. **Attribute** — read views, engagement and comments; feed effective structures and preferences back into the persona.

## Capabilities

119 built-in skills across discovery, planning, text & visuals, audio & video, publishing and
attribution. Ten platforms are supported for login, adaptation and publishing: Xiaohongshu, Douyin,
Kuaishou, Zhihu, Bilibili, WeChat Channels, WeChat Official Accounts, X, Juejin and Toutiao.

Beyond the skills, the platform itself ships:

- **Design system** — `--sn-*` tokens in one file, three themes (`01`/`02`/`03`) × four colorways,
  Tailwind v4 on top of a `legacy.css` compatibility layer, and a token gate that fails the build on
  new bare colour values.
- **Component and motion layer** — 12 atomic components driven only by `variant`/`size`/`tone`
  (`Card` carries `tilt`/`depth`), plus a single GSAP entry point (`lib/motion.ts`) that honours
  `prefers-reduced-motion`. 3D cards and 3D type are pure CSS — no WebGL.
- **Lead engine** — crawl → risk screen → five-dimension score → queue → reply draft, served under
  `/api/leads/*`, data in `outputs/_leads/<profile>/`.
- **Data ingestion** — Douyin open CLI for works and four engagement metrics, with a shared snapshot
  layer that dedupes at three levels and tags every field with its source.

See the [capability map](docs/skill-function-mapping.md) for the full list.

## Quick start

Requirements: Linux, macOS or Windows 10/11, Python 3.10+, the Python `venv` module and `git`.
The installer also checks Node.js (24.16+ / 26.1+ / 27+), FFmpeg and Playwright/Chromium.

```bash
git clone https://github.com/allen1995/suanniao-platform.git
cd suanniao-platform
bash setup.sh
```

Native Windows install (PowerShell, no WSL needed):

```powershell
git clone https://github.com/allen1995/suanniao-platform.git
cd suanniao-platform
Set-ExecutionPolicy -Scope Process Bypass
.\setup.ps1
```

Then activate the virtual environment and start the workbench:

```bash
source .venv/bin/activate    # Windows: .venv\Scripts\activate
easel doctor                 # check the environment
easel web                    # start the web workbench at http://localhost:7860
```

Model API keys are configured in the browser (Settings → Model configuration), not in the terminal.
The Chinese [README](README.md) covers configuration, commands, personas and project structure in
full detail.

## Media assets

Finished videos live in `assets/sn/videos/` but are **not tracked by Git** (200 MB+). Only
`manifest.json` (metadata) and `thumbnails/` (first-frame posters) are committed; `full/` and
`preview/` stay local. The manifest is the data source for the video wall.

## License

[Apache 2.0](LICENSE). This project is a derivative of [ZJU-REAL/Easel](https://github.com/ZJU-REAL/Easel);
upstream attribution and the statement of changes are in [NOTICE](NOTICE).
