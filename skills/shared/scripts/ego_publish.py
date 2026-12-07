#!/usr/bin/env python3
"""ego_publish.py — 用**本机 ego 浏览器**拟人发布视频（功能 3：ego 发布通道）。

和本项目另外两条发布通道的分工：

* B 站：走官方 API（``skills/.../bilibili`` 相关脚本）。
* 抖音 / 小红书 / 快手 等：走 Playwright（``web_publisher.py`` / ``douyin_publish.py`` /
  ``xhs_publish.py``）。
* **本文件**：复用用户自己那台 **ego 浏览器**（ego-lite，已登录的日常浏览器）里的
  登录态，用 TaskSpace + Page API 把「上传视频 → 标题 → 正文 → 话题 → AIGC 声明 →
  封面 → 定时 → 发布」一步步按人类节奏点完。优点是不用再灌 cookie / 不用另装内核，
  缺点是选择器随平台改版漂移，所以每条选择器都带 ``conf`` 置信度，低分项必须人工校准。

运行方式
--------
Python 侧生成一份临时 ``.mjs``，把「要做什么」写进同目录的 ``payload.json``，然后
``ego-browser nodejs`` 从 **stdin** 读脚本执行（实测可行的三种形式之一）：

1. heredoc：``ego-browser nodejs <<'EOF' ... EOF``
2. 内联：``ego-browser nodejs -e "code"``
3. 重定向：``ego-browser nodejs < file.mjs``  ← **本文件用这个**（Python 直接喂字节流，
   绕开 PowerShell 5.1 管道把 UTF-8 读成 ANSI 的坑）

ego 2.2.0（本机实测 ``~/.local/share/ego/active_version_dir/ego-browser.exe``）的坑
-------------------------------------------------------------------------------
* 位置参数**不是**脚本路径：``nodejs <path>`` 会被当内联代码 eval 并报
  ``SyntaxError: Invalid or unexpected token``（路径里的 ``:`` 不是合法 token）。
* ``console.log(...)`` 走 **stderr**，stdout 是空的 → ``_parse_stdout`` 两路都要看。
* 脚本**不继承 shell 的环境变量**，也**不在 cwd 运行** → 所有输入必须写进 payload JSON
  或写死在脚本里；脚本内一切路径都是**绝对路径 + 正斜杠**（Windows 反斜杠在 JS 字符串
  里是转义符）。
* TaskSpace：``const task = await taskSpace(名称)`` → ``const page = await task.page("p1")``
  （新空间自带 p1）→ 结束 ``await task.finish({ keep: [] })``。
  ``page.evaluate/screenshot/fetch/waitForFunction/waitForSelector/setInputFiles/
  waitForFileChooser/keyboard.*/mouse.*`` 都在（本机逐项实测通过）。

安全边界（默认绝不提交）
------------------------
``dry_run=True``（默认）：打开创作页 → 选视频 → 填标题/正文/话题 → AIGC 声明 →
封面 → 定时 → **停在「发布」按钮之前** → 截图 → 关页面。**绝不点发布**。
只有 ``--exec``（= ``dry_run=False`` 且 ``confirm=True``）才走 submit 步骤；
JS 侧 ``submit`` 一进门就复核 ``P.dry_run``/``P.confirm``，不满足直接抛错。

风控自觉
--------
平台串行、绝不并发；跨平台之间随机停 3~8s；单平台失败只重试 1 次（**live 不重试**，
避免重复投稿）；动作节奏交给 ``human_pace``（``EASEL_PACE_SKIP=1`` 全清零，供自检）。

子命令
------
    platforms  列出支持的平台 / 标题上限 / 是否支持 AIGC 声明 / 是否支持定时
    check      打印 ego 可执行文件路径与是否可用（``--version`` 不支持不算失败）
    plan       打印某平台的步骤流 + 选择器置信度表（离线，不启浏览器）
    publish    拟人发布（默认 dry-run：填到「发布」按钮之前就截图停手）
    selftest   离线自检（不启浏览器、不联网）

退出码
------
    0  成功（status = draft_ready / published）
    1  用法或环境错误（缺参数、媒体不存在、输出目录不合规、找不到 ego-browser…）
    2  执行失败（浏览器跑了但没拿到结果 / 页面结构变了 / live 没捕获到成功信号）
    7  内容安全闸门拦下（content_guard.EXIT_LEAK，见下）

写出去的内容一律先过 ``content_guard.guard_or_die``：``--exec`` 时命中 BLOCK 级
（密钥 / 内网地址 / 代理 IP / 内部路径）会被拦下并退出 7；dry-run 或 ``--allow-unsafe``
只告警不拦。闸门在**启动浏览器之前**执行，绝不"先发出去再说"。
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))
import content_guard  # noqa: E402  出站内容安全闸门（发布前唯一强制检查）
import human_pace  # noqa: E402  人类节奏（按动作语义采样停顿；EASEL_PACE_SKIP=1 跳过）

# ---------------------------------------------------------------- 可调常量

#: ego 可执行文件名（Windows 带 .exe，其它平台不带）。
_EGO_EXE_NAMES = ("ego-browser.exe", "ego-browser")

#: 老版本 ego lite 的安装根；按 ``Application/<版本号>/ego-browser.exe`` 取版本号最大者。
_EGO_APP_DIR = Path(r"C:\Program Files\Citro Labs\ego lite\Application")

#: 拟人化节奏。单位：毫秒 / px 每秒 / 步。
TIMING: dict[str, Any] = {
    "type_delay": [60, 120],          # 逐字输入间隔
    "mouse_speed": [500, 1500],       # 鼠标移动速度 px/s
    "mouse_steps": [8, 20],           # 插值步数区间
    "editor_timeout": 45_000,         # 等创作页就绪
    "upload_timeout": 180_000,        # 等视频上传/解析完成
    "chooser_timeout": 8_000,         # 等 file chooser 弹出
    "text_click_timeout": 2_500,      # 按文案点一次的超时
    "goto_timeout": 60_000,
}

#: 平台之间的随机停顿（秒）。
PLATFORM_PAUSE = (3.0, 8.0)

#: 单平台最大尝试次数（= 1 次失败 + 1 次重试；live 模式强制 1 次）。
MAX_ATTEMPTS = 2

#: 重试前的随机停顿（秒）。
RETRY_PAUSE = (2.0, 5.0)

#: 单次 ego 运行的超时（秒）。
RUN_TIMEOUT_DRY = 600.0
RUN_TIMEOUT_LIVE = 900.0

#: 标题硬上限（字）。抖音/头条 30，小红书 20，B 站 80。
TITLE_MAX = 30

#: 话题数量区间。
TAG_MIN, TAG_MAX = 3, 5

#: 合法的结果状态。
STATUSES = ("draft_ready", "published", "skipped", "failed", "blocked")

#: 节奏采样用的四个动作语义（与 human_pace.HUMAN_PACE_RANGES 的键一一对应）。
PACE_KEYS = ("task_switch", "field_switch", "review", "commit")

#: ``--out-dir`` 默认落在已注册的系统目录 ``outputs/_publish/<platform>``。
DEFAULT_OUT_ROOT = "outputs/_publish"

# 文档里给人工校准用的平台元信息
_PLATFORM_META: dict[str, dict[str, Any]] = {
    "douyin": {
        "name": "抖音",
        "aigc": True,
        "schedule": True,
        "title_max": 30,
        "entry_note": "creator.douyin.com/creator-micro/content/upload，选文件后自动跳 /content/publish",
    },
    "xiaohongshu": {
        "name": "小红书",
        "aigc": True,
        "schedule": True,
        "title_max": 20,
        "entry_note": "creator.xiaohongshu.com/publish/publish，需要先点「上传视频」页签",
    },
    "bilibili": {
        "name": "B 站",
        "aigc": True,
        "schedule": True,
        "title_max": 80,
        "entry_note": "member.bilibili.com/platform/upload/video/frame，投稿页自带标签输入框",
    },
    "toutiao": {
        "name": "头条",
        "aigc": False,
        "schedule": True,
        "title_max": 30,
        "entry_note": "mp.toutiao.com/profile_v4/xigua/upload-video（西瓜/头条视频投稿）",
    },
}

# ---------------------------------------------------------------- 选择器表
#
# 每条 = {"sels": [CSS...], "texts": [文案...], "basis": "依据", "conf": 0~1}
#   sels  → 走 page.evaluate(document.querySelectorAll) 精确取可见节点
#   texts → 走 ego 的 text= 动作层（CSS 表达不了的文案匹配）
# conf 是「第一次跑就命中的主观概率」，低于 0.4 的必须人工校准（见 plan 子命令输出）。
SELECTORS: dict[str, dict[str, dict[str, Any]]] = {
    "douyin": {
        "upload_url": {
            "url": "https://creator.douyin.com/creator-micro/content/upload",
            "basis": "抖音创作服务平台「发布视频」入口",
            "conf": 0.85,
        },
        "editor_ready": {
            "sels": [
                "input[placeholder*='作品标题']",
                "input.semi-input",
                "div[data-placeholder*='作品简介']",
                ".editor-kit-container",
            ],
            "basis": "实测 2026-11：上传完成后出现 input.semi-input（placeholder「填写作品标题…」）"
                     "与 [data-placeholder=添加作品简介] 的编辑器",
            "conf": 0.9,
        },
        "file_input": {
            "sels": [
                "input[type='file'][accept*='video']",
                "input[type='file'][accept*='.mp4']",
                "input[type='file']",
            ],
            "basis": "实测：accept 以 video/x-flv,video/mp4… 开头；但这个 input **要点了上传入口才进 DOM**",
            "conf": 0.95,
        },
        "upload_area": {
            "sels": ["[class*='upload']", "div[class*='drag']"],
            "texts": ["上传视频", "点击上传", "重新上传"],
            "basis": "实测：先点「上传视频」才出现 file input（刚进页面 DOM 里根本没有）",
            "conf": 0.9,
        },
        "upload_progress": {
            "sels": ["[class*='progress']", "[class*='uploading']"],
            "basis": "上传/转码进度条，用于判断「还没传完」",
            "conf": 0.4,
        },
        "title": {
            "sels": [
                "input[placeholder*='作品标题']",
                "input.semi-input",
                "[class*='title'] input",
            ],
            "basis": "实测：input.semi-input，placeholder「填写作品标题，为作品获得更多流量」",
            "conf": 0.95,
        },
        "body": {
            "sels": [
                "div[data-placeholder*='作品简介']",
                ".editor-kit-container.editor",
                "div[contenteditable='true']",
                ".zone-container",
            ],
            "basis": "实测：data-placeholder=「添加作品简介」的 contenteditable（editor-kit）",
            "conf": 0.9,
        },
        "tags_input": {
            "sels": [],
            "basis": "抖音没有独立话题输入框：描述框里打 #话题 会弹联想，回车成链",
            "conf": 0.35,
        },
        "aigc": {
            # 故意不放通用 input[type=checkbox]：会点到「允许下载」等别的开关
            "sels": ["[class*='aigc']", "[class*='AIGC']"],
            "texts": ["内容由AI生成", "内容由 AI 生成", "AI生成", "作品由AI生成"],
            "basis": "发布页「内容由AI生成」勾选项，位置随版本变化，靠文案匹配",
            "conf": 0.2,
        },
        "cover_open": {
            "sels": ["[class*='cover']"],
            "texts": ["选择封面", "编辑封面", "设置封面"],
            "basis": "封面设置入口",
            "conf": 0.35,
        },
        "cover_pick": {
            "sels": ["[class*='recommend'] img", "img[class*='cover']"],
            "texts": ["推荐封面", "智能推荐", "自动截取", "第一帧"],
            "basis": "推荐/智能封面候选",
            "conf": 0.2,
        },
        "cover_confirm": {
            "sels": [],
            "texts": ["确定", "确认", "完成", "保存"],
            "basis": "封面弹窗确认（只点弹窗内按钮，dry_run 下无副作用）",
            "conf": 0.2,
        },
        "schedule_toggle": {
            "sels": ["[class*='schedule']"],
            "texts": ["定时发布"],
            "basis": "定时发布单选",
            "conf": 0.4,
        },
        "schedule_input": {
            "sels": [
                "input[type='datetime-local']",
                "[class*='picker'] input",
                "input[placeholder*='日期']",
                "input[placeholder*='时间']",
            ],
            "basis": "时间选择输入框（组件版本差异大）",
            "conf": 0.3,
        },
        "publish_button": {
            "sels": ["button[class*='button-'][class*='primary']", "button[class*='publish']"],
            "texts": ["发布", "立即发布"],
            "basis": "实测：底部 fixed 的「发布」按钮（class 带 primary + fixed，哈希会变，靠文案兜）"
                     " —— dry_run 只检测存在，绝不点击",
            "conf": 0.95,
        },
    },
    "xiaohongshu": {
        "upload_url": {
            "url": "https://creator.xiaohongshu.com/publish/publish",
            "basis": "小红书创作服务平台发布页",
            "conf": 0.8,
        },
        "entry_tab": {
            "sels": [],
            "texts": [],
            "basis": "实测 2026-11：.upload-input 在图文/视频两个页签下都在 DOM 里，"
                     "直接 setInputFiles 就会切到视频流程，不需要先点页签",
            "conf": 0.9,
        },
        "editor_ready": {
            "sels": ["input.d-text", "div.ProseMirror", "input.upload-input"],
            "basis": "实测：选文件后出现标题 input.d-text + tiptap 正文区；上传前只有 .upload-input",
            "conf": 0.9,
        },
        "file_input": {
            "sels": ["input.upload-input", "input[type='file'][accept*='.mp4']", "input[type='file']"],
            "basis": "实测：隐藏的 input.upload-input（accept 是扩展名列表，不含 'video' 字样）",
            "conf": 0.95,
        },
        "upload_area": {
            "sels": ["[class*='upload']", "[class*='drag']"],
            "texts": ["上传视频", "拖拽视频到此处或点击上传"],
            "basis": "兜底点击上传区（file input 命中时不走这里）",
            "conf": 0.5,
        },
        "upload_progress": {
            "sels": ["[class*='progress']", "[class*='uploading']"],
            "basis": "上传进度",
            "conf": 0.4,
        },
        "title": {
            "sels": [
                "input.d-text",
                "input[placeholder*='标题']",
                "[class*='title'] input",
            ],
            "basis": "实测：input.d-text，placeholder「填写标题会有更多赞哦」（20 字上限）",
            "conf": 0.95,
        },
        "body": {
            "sels": [
                "div.ProseMirror",
                "div.tiptap.ProseMirror",
                "div[contenteditable='true']",
            ],
            "basis": "实测：tiptap/ProseMirror 富文本区（不是 Quill）",
            "conf": 0.9,
        },
        "tags_input": {
            "sels": [],
            "basis": "话题写在正文里：#话题 + 空格生成话题链（正文区即输入目标）",
            "conf": 0.6,
        },
        "aigc": {
            "sels": ["[class*='aigc']", "[class*='AIGC']"],
            "texts": ["内容由AI生成", "笔记含AI生成内容", "AI生成内容", "内容由 AI 生成"],
            "basis": "「笔记含 AI 生成内容」声明开关（藏在「更多」里，未实测命中）",
            "conf": 0.2,
        },
        "cover_open": {
            "sels": [],
            "texts": [],
            "basis": "实测平台默认截第一帧当封面且够用；这里**故意不点**——"
                     "「一键生成」会走平台 AI 封面（耗时且不可预期），要换封面让人在 Studio 里点",
            "conf": 0.9,
        },
        "cover_pick": {
            "sels": ["[class*='cover'] img", "img[class*='cover']"],
            "texts": ["推荐封面", "智能推荐", "自动截取"],
            "basis": "推荐封面候选",
            "conf": 0.25,
        },
        "cover_confirm": {
            "sels": [],
            "texts": ["确定", "确认", "完成"],
            "basis": "封面弹窗确认",
            "conf": 0.25,
        },
        "schedule_toggle": {
            "sels": ["[class*='schedule']"],
            "texts": ["定时发布"],
            "basis": "定时发布开关",
            "conf": 0.35,
        },
        "schedule_input": {
            "sels": ["input[type='datetime-local']", "[class*='picker'] input", "input[placeholder*='选择日期']"],
            "basis": "定时时间输入",
            "conf": 0.3,
        },
        "publish_button": {
            "sels": ["[class*='btn-wrapper']", "button[class*='publish']", "button[class*='primary']"],
            "texts": ["发布笔记", "发布"],
            "basis": "实测右上「发布笔记」（class btn-wrapper 包一层）—— dry_run 只检测",
            "conf": 0.9,
        },
    },
    "bilibili": {
        "upload_url": {
            "url": "https://member.bilibili.com/platform/upload/video/frame",
            "basis": "B 站创作中心「投稿视频」页",
            "conf": 0.8,
        },
        "editor_ready": {
            "sels": ["input[placeholder*='标题']", "input[type='file']", "[class*='upload']"],
            "basis": "标题框 / 文件输入 / 上传区任一可见",
            "conf": 0.55,
        },
        "file_input": {
            "sels": ["input[type='file']", ".bcc-upload-wrapper input[type='file']", "input[accept*='video']"],
            "basis": "投稿页隐藏 file input",
            "conf": 0.75,
        },
        "upload_area": {
            "sels": ["[class*='upload']", ".bcc-upload"],
            "texts": ["上传视频", "点击上传", "添加视频"],
            "basis": "兜底点击上传区",
            "conf": 0.45,
        },
        "upload_progress": {
            "sels": ["[class*='progress']", "[class*='uploading']", ".bcc-progress"],
            "basis": "上传进度条（B 站上传完还会「转码中」）",
            "conf": 0.45,
        },
        "title": {
            "sels": [
                "input[placeholder*='标题']",
                ".video-title-container input",
                "input.input-val",
                "[class*='title'] input",
            ],
            "basis": "稿件标题输入框（限 80 字）",
            "conf": 0.55,
        },
        "body": {
            "sels": [
                "div[class*='ql-editor']",
                "[class*='desc'] [contenteditable='true']",
                "textarea[placeholder*='简介']",
            ],
            "basis": "「简介」富文本/文本域",
            "conf": 0.45,
        },
        "tags_input": {
            "sels": [
                "input[placeholder*='标签']",
                "input[placeholder*='回车']",
                "[class*='tag'] input",
            ],
            "basis": "B 站有独立标签输入框：「按回车键Enter创建标签」",
            "conf": 0.5,
        },
        "aigc": {
            "sels": ["[class*='aigc']"],
            "texts": ["内容由AI生成", "AI生成内容", "由AI生成"],
            "basis": "更多设置里的 AI 生成声明（各版本位置不同）",
            "conf": 0.2,
        },
        "cover_open": {
            "sels": ["[class*='cover']"],
            "texts": ["更换封面", "上传封面", "设置封面"],
            "basis": "封面入口",
            "conf": 0.35,
        },
        "cover_pick": {
            "sels": ["[class*='recommend'] img", "img[class*='cover']"],
            "texts": ["推荐封面", "智能推荐", "自动截取"],
            "basis": "推荐封面候选",
            "conf": 0.2,
        },
        "cover_confirm": {
            "sels": [],
            "texts": ["确定", "完成"],
            "basis": "封面弹窗确认",
            "conf": 0.2,
        },
        "schedule_toggle": {
            "sels": ["[class*='timing']", "[class*='schedule']"],
            "texts": ["定时发布", "定时"],
            "basis": "定时发布勾选",
            "conf": 0.4,
        },
        "schedule_input": {
            "sels": ["input[type='datetime-local']", "[class*='picker'] input", "input[placeholder*='日期']"],
            "basis": "定时时间输入",
            "conf": 0.3,
        },
        "publish_button": {
            "sels": ["[class*='submit-add']", "button[class*='submit']", "button[class*='primary']"],
            "texts": ["立即投稿", "发布", "投稿"],
            "basis": "「立即投稿」按钮 —— dry_run 只检测",
            "conf": 0.5,
        },
    },
    "toutiao": {
        "upload_url": {
            "url": "https://mp.toutiao.com/profile_v4/xigua/upload-video",
            "basis": "头条号后台「视频投稿」页（与西瓜共用）",
            "conf": 0.7,
        },
        "editor_ready": {
            "sels": ["textarea[placeholder*='标题']", "input[placeholder*='标题']", "input[type='file']"],
            "basis": "标题框 / 文件输入任一可见",
            "conf": 0.5,
        },
        "file_input": {
            "sels": ["input[type='file']", "input[accept*='video']"],
            "basis": "隐藏 file input",
            "conf": 0.7,
        },
        "upload_area": {
            "sels": ["[class*='upload']"],
            "texts": ["上传视频", "点击上传"],
            "basis": "兜底点击上传区",
            "conf": 0.4,
        },
        "upload_progress": {
            "sels": ["[class*='progress']", "[class*='uploading']"],
            "basis": "上传/转码进度",
            "conf": 0.4,
        },
        "title": {
            "sels": [
                "textarea[placeholder*='标题']",
                "input[placeholder*='标题']",
                "[class*='title'] input",
                "[class*='title'] textarea",
            ],
            "basis": "标题输入（头条是 textarea 的版本居多）",
            "conf": 0.4,
        },
        "body": {
            "sels": [
                "div[contenteditable='true']",
                "textarea[placeholder*='简介']",
                "textarea[placeholder*='描述']",
            ],
            "basis": "简介/描述输入",
            "conf": 0.4,
        },
        "tags_input": {
            "sels": ["input[placeholder*='标签']", "[class*='tag'] input"],
            "basis": "标签输入框（回车成标签）",
            "conf": 0.35,
        },
        "aigc": {
            "sels": [],
            "texts": [],
            "basis": "头条本阶段没有独立 AIGC 勾选项，按无此选项处理（只记 warning）",
            "conf": 0.0,
        },
        "cover_open": {
            "sels": ["[class*='cover']"],
            "texts": ["更换封面", "设置封面", "选择封面"],
            "basis": "封面入口",
            "conf": 0.3,
        },
        "cover_pick": {
            "sels": ["[class*='recommend'] img", "img[class*='cover']"],
            "texts": ["推荐封面", "自动截取"],
            "basis": "推荐封面",
            "conf": 0.2,
        },
        "cover_confirm": {
            "sels": [],
            "texts": ["确定", "完成"],
            "basis": "封面弹窗确认",
            "conf": 0.2,
        },
        "schedule_toggle": {
            "sels": ["[class*='timing']", "[class*='schedule']"],
            "texts": ["定时发布"],
            "basis": "定时发布",
            "conf": 0.4,
        },
        "schedule_input": {
            "sels": ["input[type='datetime-local']", "[class*='picker'] input", "input[placeholder*='日期']"],
            "basis": "定时时间输入",
            "conf": 0.3,
        },
        "publish_button": {
            "sels": ["button[class*='publish']", "button[class*='submit']", "button[class*='primary']"],
            "texts": ["发布", "立即发布", "发表"],
            "basis": "「发布」按钮 —— dry_run 只检测",
            "conf": 0.45,
        },
    },
}


class PublishError(RuntimeError):
    """ego 调用层 / 参数层 / 环境层的错误（CLI 把它当退出码 1）。"""


# ---------------------------------------------------------------- 配置与环境


def _configure_stdio() -> None:
    """让日志在 Windows GBK 终端和重定向文件里都能输出中文 / emoji。

    照 ``login_state.configure_stdio`` 的做法自己写一份（不 import 它：那个模块还会
    去读登录态文件，发布脚本不需要这些副作用）。
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if not reconfigure:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (OSError, ValueError):
            pass


def _strip_env_value(value: str) -> str:
    """去掉 .env 值两端成对的引号（照 ai_image.strip_env_value 的精简版）。"""
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
        return value[1:-1]
    return value


def _load_env(start: Path | None = None) -> Path | None:
    """从 ``start``（默认 cwd）逐级向上找最近的 ``.env`` 并注入 ``os.environ``。

    只补缺（已有的环境变量优先），解析从宽：注释/空行/非 ``KEY=value`` 行直接跳过，
    不抛错。返回命中的 .env 路径，没找到返回 None。

    为什么不 import ``ai_image.load_env_file``：那个模块导入时会读 ``.env``、
    解析 provider、打印提示，做副作用，不适合被发布脚本当工具函数用。
    """
    here = (Path(start) if start else Path.cwd()).resolve()
    for directory in (here, *here.parents):
        env_file = directory / ".env"
        if not env_file.is_file():
            continue
        try:
            lines = env_file.read_text(encoding="utf-8-sig").splitlines()
        except OSError:
            return None
        for raw_line in lines:
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[len("export "):].strip()
            if "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            if key and key not in os.environ:
                os.environ[key] = _strip_env_value(value)
        return env_file
    return None


def _version_key(path: Path) -> tuple[int, ...]:
    """把 ``Application/0.6.2.5/ego-browser.exe`` 的目录名转成可比元组。"""
    nums = re.findall(r"\d+", path.parent.name)
    return tuple(int(n) for n in nums) if nums else (0,)


def _ego_exe() -> str:
    """定位 ego-browser 可执行文件（按优先级，全找不到抛 PublishError）。

    顺序：``EGO_BROWSER_EXE`` 环境变量 → PATH 上的 ``ego-browser`` →
    ``~/.local/share/ego/active_version_dir/ego-browser.exe`` →
    ``C:\\Program Files\\Citro Labs\\ego lite\\Application\\<版本>\\ego-browser.exe``
    （多个版本取版本号最大者）。

    注意：旧实现在这里写死 ``...\\Application\\0.6.2.5\\ego-browser.exe``，
    那个路径在新版 ego 上已经不存在了；现在 ego 把当前版本解到
    ``~/.local/share/ego/active_version_dir`` 并把命令挂到 PATH 上。
    """
    tried: list[str] = []

    configured = os.environ.get("EGO_BROWSER_EXE", "").strip()
    if configured:
        candidate = Path(configured).expanduser()
        if candidate.is_file():
            return str(candidate)
        tried.append(f"EGO_BROWSER_EXE={configured}（不存在）")

    found = shutil.which("ego-browser")
    if found:
        return found
    tried.append("PATH 上的 ego-browser")

    active_dir = Path.home() / ".local" / "share" / "ego" / "active_version_dir"
    for name in _EGO_EXE_NAMES:
        home_exe = active_dir / name
        if home_exe.is_file():
            return str(home_exe)
    tried.append(str(active_dir / _EGO_EXE_NAMES[0]))

    try:
        legacy = [p for name in _EGO_EXE_NAMES for p in _EGO_APP_DIR.glob(f"*/{name}")]
        legacy.sort(key=_version_key, reverse=True)
    except OSError:
        legacy = []
    if legacy:
        return str(legacy[0])
    tried.append(str(_EGO_APP_DIR / "*" / _EGO_EXE_NAMES[0]))

    raise PublishError(
        "找不到 ego-browser 可执行文件。请先安装 ego 浏览器（ego lite，作者 Citro Labs），"
        "装好后 ``ego-browser`` 会挂在 PATH 上；也可以把 EGO_BROWSER_EXE 指向 ego-browser.exe。"
        "已尝试：" + "、".join(tried)
    )


def _js_path(p: Path | str) -> str:
    """JS 侧用的绝对路径（正斜杠，Windows 反斜杠在 JS 字符串里是转义）。"""
    return Path(p).resolve().as_posix()


def _resolve_out_dir(platform: str, value: str | None, *, create: bool = False) -> Path:
    """校验并返回输出目录（绝对路径）；不合规抛 PublishError。

    默认 ``outputs/_publish/<platform>``（``_publish`` 已在
    ``output_paths.SYSTEM_DIRS`` 注册，属于系统目录）。相对路径按项目根落地，
    中文目录名照常放行——校验交给 ``output_paths`` 这一处真相源。
    """
    try:
        import output_paths  # 延迟导入：模块导入时不碰磁盘布局，测试可独立加载
    except Exception as exc:  # pragma: no cover - 同仓库内恒可导入
        raise PublishError(f"缺少 output_paths.py，无法校验输出目录：{exc}") from exc

    raw = value or f"{DEFAULT_OUT_ROOT}/{platform}"
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = output_paths.PROJECT_ROOT / path
    try:
        out = output_paths.validate_output_path(path, allow_system=True)
    except output_paths.OutputPathError as exc:
        raise PublishError(f"--out-dir 不合规：{exc}") from exc
    if create:
        out.mkdir(parents=True, exist_ok=True)
        (out / "out").mkdir(parents=True, exist_ok=True)
    return out


# ---------------------------------------------------------------- 文案派生

#: 截断标题时可用的「完整词」边界
_BOUNDARY = "，。！？；：、,.!?;:|/\\·—－–()（）【】[]{}《》<>\"'“”‘’ \t\n"

#: 话题里不要的虚词
_STOPWORDS = {
    "我们", "你们", "他们", "她们", "这个", "那个", "这些", "那些", "一个", "一种",
    "可以", "就是", "因为", "所以", "但是", "而且", "以及", "还有", "如果", "已经",
    "现在", "什么", "怎么", "如何", "自己", "真的", "其实", "然后", "这样", "那样",
    "没有", "不是", "需要", "一直", "很多", "更多", "第一", "第二",
    "的", "了", "是", "在", "和", "与", "就", "都", "也", "很", "把", "被", "让",
}


def clip_title(text: str, limit: int = TITLE_MAX) -> str:
    """按字数截断标题：优先在最后一个完整词/标点处断开，退化成「…」。"""
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    if not t:
        return ""
    if len(t) <= limit:
        return t
    head = t[:limit]
    cut = -1
    for i, ch in enumerate(head):
        if ch in _BOUNDARY:
            cut = i
    floor = max(4, int(limit * 0.4))
    if cut >= floor:
        out = head[:cut].strip()
        while out and out[-1] in _BOUNDARY:
            out = out[:-1]
        if len(out) >= floor:
            return out
    out = t[: limit - 1].rstrip()
    return (out + "…") if out else t[:limit]


def _dedupe_key(text: str) -> str:
    return re.sub(r"[\s，。！？；：、,.!?;:·—－–()（）【】\[\]{}\"'“”‘’]+", "", text or "")


def build_body(scenes: list[dict] | None, *, drop_hook_dupe: bool = True) -> str:
    """把各 scene 的 narration 拼成正文：去重、一句一行。"""
    lines: list[str] = []
    seen: set[str] = set()
    for sc in scenes or []:
        n = re.sub(r"\s+", " ", str(sc.get("narration") or "")).strip()
        if not n:
            continue
        key = _dedupe_key(n)
        if len(key) < 2 or key in seen:
            continue
        seen.add(key)
        lines.append(n)
    return "\n".join(lines)


def _clean_tag(word: str) -> str:
    w = str(word or "").strip()
    w = w.lstrip("#＃").strip()
    w = re.sub(r"[^\w\u4e00-\u9fff]+", "", w)
    return w.strip("_")


def pick_tags(script: dict, *, smin: int = TAG_MIN, smax: int = TAG_MAX) -> list[str]:
    """从 scene.emphasis + topic.title 抽 3~5 个话题词，带 # 前缀。

    emphasis 是人工标的高亮词，最可信（2~10 字）；
    标题切出来的片段要更短才像话题（2~8 字），疑问式片段直接丢掉；
    都不够再退到 topic.angle / summary。
    """
    script = script or {}
    scenes = script.get("scenes") or []
    topic = script.get("topic") or {}

    pool: list[str] = []
    _INTERROGATIVE = re.compile(r"^(谁|什么|怎么|为什么|如何|哪个|哪里|多少)")

    def push(word: str, lo: int = 2, hi: int = 10) -> None:
        w = _clean_tag(word)
        if not (lo <= len(w) <= hi):
            return
        if w in _STOPWORDS:
            return
        if _INTERROGATIVE.match(w):
            return
        if re.fullmatch(r"[\d.]+", w):
            return
        if w in pool:
            return
        pool.append(w)

    # 1) 分镜里人工标的重点词优先
    for sc in scenes:
        for w in sc.get("emphasis") or []:
            push(w, 2, 10)

    # 2) 标题按标点/空格切词（话题要短，2~8 字）
    title = str(topic.get("title") or "")
    for seg in re.split(r"[\s，。！？；：、,.!?;:|/·—－–()（）【】\[\]\"'“”‘’]+", title):
        seg = seg.strip()
        if 2 <= len(seg) <= 8:
            push(seg, 2, 8)
        elif len(seg) > 8:
            head = re.split(r"[的与和是在对了把被让就也都]", seg)[0]
            if 2 <= len(head) <= 8:
                push(head, 2, 8)

    # 3) 兜底：切入角度 / 摘要里的词
    for extra in (topic.get("angle"), topic.get("summary")):
        if not extra:
            continue
        for seg in re.split(r"[\s，。！？；：、,.!?;:|/·—－–()（）【】\[\]\"'“”‘’]+", str(extra)):
            seg = seg.strip()
            push(seg, 2, 6)

    tags = pool[:smax]
    if len(tags) < smin:
        # 找不到足够关键词就少给，不硬造（平台自己也会补推荐话题）
        tags = pool[:smin]
    return [f"#{t}" for t in tags]


def build_copy(script: dict, *, title_limit: int = TITLE_MAX) -> dict:
    """从 script 派生发布文案。可单独测，不碰浏览器。

    返回：
        {
          "title": str,            # ≤ title_limit 字，优先 topic.title
          "body": str,             # 各 scene narration 去重后一行一句
          "tags": list[str],       # 3~5 个，带 #
          "tag_line": str,         # "#a #b #c"
          "aigc_declare": bool,    # meta.aigc_declare，缺省 True
          "lengths": {...}
        }
    """
    script = script or {}
    topic = script.get("topic") or {}
    meta = script.get("meta") or {}
    scenes = script.get("scenes") or []

    raw_title = str(topic.get("title") or "").strip()
    if len(raw_title) < 2:
        # 没有选题标题就退到第一句口播
        for sc in scenes:
            cand = str(sc.get("narration") or "").strip()
            if len(cand) >= 2:
                raw_title = cand
                break
    title = clip_title(raw_title, title_limit)

    body = build_body(scenes)
    tags = pick_tags(script)
    tag_line = " ".join(tags)
    aigc = meta.get("aigc_declare", True)
    if aigc is None:
        aigc = True

    return {
        "title": title,
        "body": body,
        "tags": tags,
        "tag_line": tag_line,
        "aigc_declare": bool(aigc),
        "lengths": {"title": len(title), "body": len(body), "tags": len(tags)},
    }


def _parse_tag_line(raw: str | None, *, smax: int = TAG_MAX) -> list[str]:
    """把 ``"#a #b,c"`` 这类手写话题串拆成规整的 ``["#a", "#b", "#c"]``。"""
    out: list[str] = []
    for piece in re.split(r"[\s,，、;；|]+", str(raw or "")):
        w = _clean_tag(piece)
        if len(w) < 1:
            continue
        if f"#{w}" in out:
            continue
        out.append(f"#{w}")
        if len(out) >= smax:
            break
    return out


def _mk_copy(title: str | None, desc: str | None, tags_raw: str | None, platform: str) -> dict:
    """CLI 入口用：把 --title/--desc/--tags 整理成和 ``build_copy`` 同形状的 copy。"""
    meta = _PLATFORM_META.get(platform, {})
    limit = int(meta.get("title_max") or TITLE_MAX)
    title_text = clip_title(title or "", limit)
    body = str(desc or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    tags = _parse_tag_line(tags_raw)
    if not tags:
        # 没手写话题就从标题/正文里抽，平台自己还会补推荐话题
        tags = pick_tags({"topic": {"title": title_text, "summary": body}})
    if not tags and title_text:
        tags = [f"#{_clean_tag(title_text[:8])}"] if _clean_tag(title_text[:8]) else []
    return {
        "title": title_text,
        "body": body,
        "tags": tags,
        "tag_line": " ".join(tags),
        "aigc_declare": bool(meta.get("aigc", True)),
        "lengths": {"title": len(title_text), "body": len(body), "tags": len(tags)},
    }


# ---------------------------------------------------------------- 节奏采样


def _sample_pace(content_length: int = 0) -> dict[str, int]:
    """按动作语义采样四个停顿（毫秒），塞进 payload 交给 JS 侧 sleep。

    ``EASEL_PACE_SKIP=1``（测试/自检）时全部为 0——JS 侧 ``paceSleep`` 见 0 直接返回。
    review 按内容长度加权（内容越长「看」得越久），与 human_pace 的分档一致。
    """
    if os.environ.get("EASEL_PACE_SKIP") == "1":
        return {k: 0 for k in PACE_KEYS}
    return {
        "task_switch": human_pace.sample_ms("task-switch"),
        "field_switch": human_pace.sample_ms("field-switch"),
        "review": human_pace.sample_ms("review", max(0, int(content_length))),
        "commit": human_pace.sample_ms("commit"),
    }


# ---------------------------------------------------------------- ego 调用层


@dataclass
class _Run:
    """一次平台发布的上下文（平台函数内部用）。"""

    run_id: str
    run_dir: Path
    copy: dict
    video_path: Path
    dry_run: bool = True
    confirm: bool = False
    schedule_at: str | None = None
    on_log: Callable | None = None
    page_label: str = "p1"
    space_name: str | None = None
    pace: dict = field(default_factory=lambda: {k: 0 for k in PACE_KEYS})

    @property
    def live(self) -> bool:
        """只有 ``dry_run=False`` **且** ``confirm=True`` 才算真发布。"""
        return (not self.dry_run) and bool(self.confirm)


def _emit(on_log: Callable | None, message: str, platform: str = "") -> None:
    """兼容 on_log(message) 与 on_log(message, platform) 两种回调。"""
    if on_log is None:
        return
    try:
        on_log(f"[{platform}] {message}" if platform else message)
    except TypeError:
        try:
            on_log(message, platform)
        except Exception:
            pass
    except Exception:
        pass


def _sleep(seconds: float) -> None:
    time.sleep(seconds)


def _parse_stdout(stdout: str) -> dict | None:
    """取 stdout/stderr 里最后一段能解析的 JSON（ego 的 console.log 走 stderr）。"""
    for line in reversed((stdout or "").splitlines()):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            data = json.loads(line)
        except Exception:
            continue
        if isinstance(data, dict) and ("status" in data or "platform" in data):
            return data
    return None


def _run_ego(mjs_path: Path, work_dir: Path, timeout: float = RUN_TIMEOUT_DRY) -> tuple[int, str, str]:
    """真正启动 ego-browser。返回 (returncode, stdout, stderr)。

    调用形式：``ego-browser nodejs < script.mjs``（把 UTF-8 字节流从 stdin 喂进去）。
    位置参数 ``nodejs <path>`` 不可用——ego 会把它当内联代码 eval，路径里的 ``:``
    直接 ``SyntaxError``；``-e`` 形式则受命令行长度限制。
    """
    exe = _ego_exe()
    try:
        with open(mjs_path, "rb") as stdin:
            proc = subprocess.run(
                [exe, "nodejs"],
                cwd=str(work_dir),
                stdin=stdin,
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
            )
    except subprocess.TimeoutExpired as e:
        raise PublishError(f"ego 运行超时（{timeout}s）：{mjs_path.name}") from e
    except OSError as e:
        raise PublishError(f"启动 ego-browser 失败：{e}") from e
    return proc.returncode, proc.stdout or "", proc.stderr or ""


def _normalize_schedule(schedule_at: str | None) -> str | None:
    """把常见时间写法归一成平台输入框吃得住的形式：``YYYY-MM-DD HH:MM``。

    认得 ``2026-11-05 21:30`` / ``2026-11-05T21:30`` / ``2026/11/5`` 三种；
    只给日期时补 ``00:00``。
    """
    if not schedule_at:
        return None
    s = str(schedule_at).strip().replace("T", " ").replace("/", "-")
    m = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})(?:[ ](\d{1,2}):(\d{2}))?", s)
    if not m:
        raise PublishError(f"schedule_at 无法解析：{schedule_at}（要 YYYY-MM-DD HH:MM）")
    y, mo, d = m.group(1), int(m.group(2)), int(m.group(3))
    hh, mi = (m.group(4), m.group(5)) if m.group(4) else ("0", "00")
    return f"{y}-{mo:02d}-{d:02d} {int(hh):02d}:{mi}"


def _build_payload(r: _Run, platform: str, flow: list[dict], copy: dict) -> dict:
    """拼 JS 侧 payload（JS 只认这个 dict，不读环境变量、不读 cwd）。"""
    spec = SELECTORS[platform]
    out_dir = r.run_dir / "out"
    shot = out_dir / f"publish-{platform}.png"
    payload = {
        "platform": platform,
        "space": r.space_name or f"ego-publish-{platform}-{r.run_id}",
        "page_label": r.page_label,
        "url": spec["upload_url"]["url"],
        "flow": flow,
        "selectors": {k: v for k, v in spec.items() if k != "upload_url"},
        "copy": copy,
        "video_path": _js_path(r.video_path),
        "screenshot": _js_path(shot),
        "screenshot_rel": f"out/publish-{platform}.png",
        "screenshot_full": _js_path(out_dir / f"publish-{platform}-full.png"),
        "result": _js_path(out_dir / f"publish-{platform}.result.json"),
        "dry_run": bool(r.dry_run),
        "confirm": bool(r.confirm),
        "schedule_at": r.schedule_at,
        "pace": {k: int(r.pace.get(k, 0)) for k in PACE_KEYS},
        "timing": dict(TIMING),
    }
    return payload


def _result(
    platform: str,
    status: str,
    *,
    url: str | None = None,
    screenshot: str | None = None,
    message: str = "",
    warnings: list[str] | None = None,
) -> dict:
    if status not in STATUSES:
        status = "failed"
    return {
        "platform": platform,
        "status": status,
        "url": url,
        "screenshot": screenshot,
        "message": message,
        "warnings": list(warnings or []),
    }


def _flow_for(platform: str, copy: dict, *, live: bool = False) -> list[dict]:
    """某平台的步骤流。``live=False`` 时最后一步是 ``stop``（只探测发布按钮 + 截图）。"""
    if platform not in SELECTORS:
        raise PublishError(f"平台 {platform} 还没实现发布流程")
    flow: list[dict] = [{"step": "goto"}]
    if platform == "douyin":
        # 实测：抖音刚进上传页时 DOM 里**没有** file input，必须先点「上传视频」才出现。
        # optional=True：真出现系统文件选择器时 upload 里还有 chooser 兜底。
        flow.append({"step": "click", "field": "upload_area", "label": "打开上传入口", "optional": True})
    # 小红书：不再先点「上传视频」页签。实测 .upload-input 在两个页签下都在 DOM 里，
    # 直接 setInputFiles 就会切到视频流程；而「上传视频」文案在页面上有三处（页签/按钮/圆钮），
    # 按文案点会撞上多匹配 —— 少点一次，少一个失败点。
    flow.append({"step": "upload"})
    flow.append({"step": "title", "field": "title", "value": copy.get("title", "")})
    flow.append({"step": "body", "field": "body", "value": copy.get("body", "")})
    flow.append({"step": "tags", "tags": list(copy.get("tags") or [])})
    if _PLATFORM_META.get(platform, {}).get("aigc"):
        # 头条没有独立 AIGC 勾选项，整步不下发
        flow.append({"step": "aigc"})
    flow.append({"step": "cover"})
    flow.append({"step": "schedule"})
    flow.append({"step": "stop"})
    if live:
        flow.append({"step": "submit"})
    return flow


def _drive(r: _Run, platform: str, flow: list[dict], copy: dict) -> dict:
    """写临时 .mjs → 跑 ego → 解析结果。dry_run 下绝不点发布。"""
    out_dir = r.run_dir / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    result_path = out_dir / f"publish-{platform}.result.json"
    shot_rel = f"out/publish-{platform}.png"
    if result_path.exists():
        try:
            result_path.unlink()  # 别把上一轮的结论当这一轮的
        except OSError:
            pass

    payload = _build_payload(r, platform, flow, copy)
    tmp_dir = Path(tempfile.mkdtemp(prefix=f"ego-{platform}-", dir=str(out_dir)))
    mjs_path = tmp_dir / "run.mjs"
    payload_path = tmp_dir / "payload.json"
    try:
        payload_path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        script = (
            _RUNTIME_JS.replace("__PAYLOAD__", _js_path(payload_path))
            .replace("__RESULT__", _js_path(result_path))
        )
        mjs_path.write_bytes(script.encode("utf-8"))

        timeout = RUN_TIMEOUT_LIVE if r.live else RUN_TIMEOUT_DRY
        code, stdout, stderr = _run_ego(mjs_path, r.run_dir, timeout)

        data = None
        if result_path.exists():
            try:
                data = json.loads(result_path.read_text(encoding="utf-8"))
            except Exception:
                data = None
        if data is None:
            # ego 的 nodejs 把 console.log 写到 stderr（实测），两边都要看
            data = _parse_stdout(stdout) or _parse_stdout(stderr)

        if data is None:
            tail = (stderr or stdout or "").strip().splitlines()
            detail = " / ".join(tail[-3:])[:400]
            # 留一份脚本，方便人工复现
            try:
                (out_dir / f"publish-{platform}.debug.mjs").write_bytes(script.encode("utf-8"))
            except OSError:
                pass
            return _result(
                platform,
                "failed",
                screenshot=None,
                message=f"ego 未返回结果（exit={code}）：{detail or '无输出'}；"
                        f"脚本已存 out/publish-{platform}.debug.mjs",
            )

        status = str(data.get("status") or "failed").strip()
        if status not in STATUSES:
            status = "failed"
        warnings = [str(w) for w in (data.get("warnings") or [])]

        url = data.get("url") or None
        shot_exists = (r.run_dir / shot_rel).exists()
        screenshot = shot_rel if (status != "failed" or shot_exists) else None
        if not shot_exists:
            warnings.append(f"截图没落盘：{shot_rel}")

        if status == "published":
            message = f"已发布：{url}" if url else "已发布（未取到作品链接）"
        elif status == "draft_ready":
            miss = len(warnings)
            message = (
                f"已填到发布按钮之前（未提交），截图 {shot_rel}"
                + (f"；{miss} 条 warning 需人工核对" if miss else "")
            )
        elif status == "blocked":
            message = (
                "浏览器把控制权交回给你了（弹窗/权限请求/扫码等），流程已停手。"
                f"去 ego 窗口处理完再重跑：{str(data.get('error') or '')[:300]}"
            )
        elif status == "skipped":
            message = str(data.get("error") or "跳过")
        else:
            err = str(data.get("error") or "").strip()
            message = err[:400] or f"失败（exit={code}）"

        return _result(platform, status, url=url, screenshot=screenshot,
                       message=message, warnings=warnings)
    except PublishError as e:
        return _result(platform, "failed", message=str(e))
    except Exception as e:  # 兜底，别让一层异常炸掉整条链
        return _result(platform, "failed", message=f"{type(e).__name__}: {e}")
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


# ---------------------------------------------------------------- 平台实现


def _preflight(r: _Run, platform: str) -> tuple[bool, str]:
    """发布前的最小校验：视频在、平台已实现。返回 (ok, message)。"""
    if not r.video_path.exists():
        return False, f"成片不存在：{r.video_path}"
    try:
        size = r.video_path.stat().st_size
    except OSError as e:
        return False, f"读不到成片大小：{e}"
    if size < 1024:
        return False, f"成片太小（{size} 字节），像是渲染失败"
    if platform not in SELECTORS:
        return False, f"平台 {platform} 还没实现发布流程"
    return True, ""


def _publish_douyin(r: _Run) -> dict:
    """抖音：上传页选文件 → 自动跳发布页填标题/描述/话题 → AIGC 声明 → 封面 → 定时。"""
    plat = "douyin"
    copy = dict(r.copy, title=clip_title(r.copy.get("title", ""), _PLATFORM_META[plat]["title_max"]))
    return _drive(r, plat, _flow_for(plat, copy, live=r.live), copy)


def _publish_xiaohongshu(r: _Run) -> dict:
    """小红书：先进发布页切「上传视频」页签 → 选文件 → 标题(20 字)/正文/话题 → 声明。"""
    plat = "xiaohongshu"
    copy = dict(r.copy, title=clip_title(r.copy.get("title", ""), _PLATFORM_META[plat]["title_max"]))
    return _drive(r, plat, _flow_for(plat, copy, live=r.live), copy)


def _publish_bilibili(r: _Run) -> dict:
    """B 站：投稿页选文件 → 标题(80)/简介 → 独立标签输入框 → 封面 → 定时。"""
    plat = "bilibili"
    copy = dict(r.copy, title=clip_title(r.copy.get("title", ""), _PLATFORM_META[plat]["title_max"]))
    return _drive(r, plat, _flow_for(plat, copy, live=r.live), copy)


def _publish_toutiao(r: _Run) -> dict:
    """头条：视频投稿页选文件 → 标题/简介 → 标签 → 封面 → 定时（无 AIGC 选项）。"""
    plat = "toutiao"
    copy = dict(r.copy, title=clip_title(r.copy.get("title", ""), _PLATFORM_META[plat]["title_max"]))
    return _drive(r, plat, _flow_for(plat, copy, live=r.live), copy)


_PUBLISHERS: dict[str, Callable[[_Run], dict]] = {
    "douyin": _publish_douyin,
    "xiaohongshu": _publish_xiaohongshu,
    "bilibili": _publish_bilibili,
    "toutiao": _publish_toutiao,
}


def _unsupported(platform: str) -> dict:
    """未实现平台：明确 skipped，不启动浏览器。"""
    return _result(
        platform,
        "skipped",
        message=f"平台 {platform} 还没有发布实现（本期只做 douyin/xiaohongshu/bilibili/toutiao）",
    )


def _publish_with_retry(r: _Run, platform: str, fn: Callable[[_Run], dict]) -> dict:
    """单平台最多两次（1 次 + 1 次重试）。

    **live 模式只跑一次**：第一次可能已经点出去了、只是没抓到成功信号，
    重试就会重复投稿——这种情况留截图给人看，比自动重发安全。

    **blocked 不重试**：浏览器把控制权交给用户了（权限弹窗、扫码、系统弹框），
    重试只会再弹一次。这时候唯一正确的动作是停下、告诉人去处理。
    """
    attempts = MAX_ATTEMPTS if not r.live else 1
    last: dict | None = None
    for attempt in range(attempts):
        _emit(r.on_log, f"{platform} 第 {attempt + 1}/{attempts} 次尝试", platform)
        res = fn(r)
        if res["status"] in ("draft_ready", "published", "skipped", "blocked"):
            return res
        last = res
        if attempt < attempts - 1:
            wait = round(random.uniform(*RETRY_PAUSE), 1)
            _emit(r.on_log, f"{platform} 失败，{wait}s 后重试一次：{res['message'][:120]}", platform)
            _sleep(wait)
    assert last is not None
    if attempts > 1:
        last["message"] = f"重试 1 次仍失败：{last['message']}"
    return last


# ---------------------------------------------------------------- 对外接口


def publish(
    run_id: str,
    run_dir: Path,
    script: dict,
    video_path: Path,
    platforms: list[str],
    *,
    dry_run: bool = True,
    confirm: bool = False,
    schedule_at: str | None = None,
    on_log=None,
) -> list[dict]:
    """按平台串行发布（默认只填到「发布」按钮之前）。

    参数
    ----
    run_id : 跑批 id，用来命名 ego TaskSpace（同名可续跑）
    run_dir : 跑批目录；截图与结果写到 run_dir/out/
    script : script.json 内容，文案由 build_copy 派生
    video_path : 成片路径
    platforms : 平台列表，串行处理，平台之间随机停 3~8s
    dry_run : 默认 True，只填表单 + 截图 + 关页面
    confirm : 必须为 True 且 dry_run=False 才会真的提交
    schedule_at : 定时发布时间，YYYY-MM-DD HH:MM
    on_log : 日志回调，兼容 on_log(msg) / on_log(msg, platform)

    返回
    ----
    [{"platform", "status", "url", "screenshot", "message", "warnings"}]
    status ∈ draft_ready / published / skipped / failed
    """
    run_dir = Path(run_dir)
    video_path = Path(video_path)
    script = script or {}
    plats = [str(p) for p in (platforms or [])]
    if not plats:
        _emit(on_log, "没有要发布的平台，直接返回", "")
        return []

    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "out").mkdir(parents=True, exist_ok=True)

    copy = build_copy(script)
    sched = _normalize_schedule(schedule_at)
    live = (not dry_run) and bool(confirm)

    r = _Run(
        run_id=run_id,
        run_dir=run_dir,
        copy=copy,
        video_path=video_path,
        dry_run=bool(dry_run),
        confirm=bool(confirm),
        schedule_at=sched,
        on_log=on_log,
        pace=_sample_pace(len(copy.get("title", "")) + len(copy.get("body", ""))),
    )

    _emit(
        on_log,
        f"发布开始：{len(plats)} 个平台，模式={'提交(confirm)' if live else 'dry_run(不提交)'}",
        "",
    )
    if not dry_run and not confirm:
        _emit(on_log, "dry_run=False 但没给 confirm=True，按不提交处理", "")

    results: list[dict] = []
    for i, plat in enumerate(plats):
        # 串行 + 平台之间随机停顿；不启浏览器的分支不用停
        launches = bool(dry_run or live) and plat in _PUBLISHERS
        if i > 0 and launches and results and results[-1]["status"] != "skipped":
            wait = round(random.uniform(*PLATFORM_PAUSE), 1)
            _emit(on_log, f"风控停顿 {wait}s 再进下一个平台", plat)
            _sleep(wait)

        if plat not in _PUBLISHERS:
            results.append(_unsupported(plat))
            _emit(on_log, f"{plat} 未实现，跳过", plat)
            continue

        if not dry_run and not confirm:
            results.append(
                _result(
                    plat,
                    "skipped",
                    message="dry_run=False 但 confirm=False：不做任何提交动作",
                )
            )
            _emit(on_log, f"{plat} 未确认，跳过提交", plat)
            continue

        ok, why = _preflight(r, plat)
        if not ok:
            results.append(_result(plat, "failed", message=why))
            _emit(on_log, f"{plat} 前置检查未过：{why}", plat)
            continue

        res = _publish_with_retry(r, plat, _PUBLISHERS[plat])
        results.append(res)
        _emit(on_log, f"{plat} → {res['status']}：{res['message'][:160]}", plat)

    draft = sum(1 for x in results if x["status"] == "draft_ready")
    done = sum(1 for x in results if x["status"] == "published")
    bad = sum(1 for x in results if x["status"] == "failed")
    _emit(on_log, f"发布收尾：draft_ready={draft} published={done} failed={bad}", "")
    return results


def selector_table(platform: str | None = None) -> list[dict]:
    """把 SELECTORS 摊平成表格行，方便人工校准与文档生成。"""
    rows: list[dict] = []
    plats = [platform] if platform else list(SELECTORS)
    for plat in plats:
        for name, spec in SELECTORS.get(plat, {}).items():
            rows.append({
                "platform": plat,
                "field": name,
                "sels": list(spec.get("sels") or []),
                "texts": list(spec.get("texts") or []),
                "url": spec.get("url"),
                "conf": spec.get("conf"),
                "basis": spec.get("basis", ""),
                "needs_calibration": (spec.get("conf") or 0) < 0.4,
            })
    return rows


def low_confidence(threshold: float = 0.4) -> list[dict]:
    """置信度低、必须人工核对的字段。"""
    return [row for row in selector_table() if (row["conf"] or 0) < threshold]


# ---------------------------------------------------------------- CLI 子命令


def cmd_platforms(_args) -> int:
    """列出支持的平台与推荐上限（离线）。"""
    print(f"{'平台':<12}{'名称':<8}{'标题上限':<10}{'AIGC 声明':<12}{'定时':<6}入口")
    for plat, meta in _PLATFORM_META.items():
        url = SELECTORS.get(plat, {}).get("upload_url", {}).get("url", "")
        aigc = "支持" if meta["aigc"] else "无此选项"
        sched = "支持" if meta["schedule"] else "不支持"
        print(f"{plat:<12}{meta['name']:<8}{meta['title_max']:<10}{aigc:<12}{sched:<6}{url}")
    print()
    print(f"标题硬上限 TITLE_MAX={TITLE_MAX}；话题数量 {TAG_MIN}~{TAG_MAX} 个；"
          f"默认输出目录 {DEFAULT_OUT_ROOT}/<platform>")
    print()
    print("通道分工：抖音/小红书 = ego（已实机校准）；"
          "**B站请走 biliup**（skill-bilibili-upload，能读回对账），ego 的 bilibili 仅作兜底；"
          "头条 ego 流程在但未校准。")
    return 0


def cmd_check(_args) -> int:
    """打印 ego 可执行文件路径与可用性（``--version`` 不支持不算失败）。"""
    _load_env()
    try:
        exe = _ego_exe()
    except PublishError as exc:
        print(f"❌ {exc}", file=sys.stderr)
        return 1

    print(f"ego-browser: {exe}")
    print(f"存在: {'是' if Path(exe).is_file() else '否'}")
    version = ""
    try:
        proc = subprocess.run([exe, "--version"], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=20)
        version = ((proc.stdout or "") + (proc.stderr or "")).strip().splitlines()
        version = version[0] if version else ""
    except (OSError, subprocess.SubprocessError):
        version = ""
    if version:
        print(f"版本: {version}")
    else:
        # 老/新版本 ego 未必实现 --version；这里只说明拿不到，不当失败
        print("版本: 未知（该 ego 版本不支持 --version，不影响使用）")
    print("nodejs 子命令: 以脚本 stdin 方式调用（ego-browser nodejs < file.mjs）")
    print("✅ ego 通道可用" + ("" if os.environ.get("EGO_BROWSER_EXE") else
                                "（自动探测；可用 EGO_BROWSER_EXE 覆盖）"))
    return 0


def cmd_plan(args) -> int:
    """离线打印步骤流 + 选择器置信度表（不启浏览器、不联网）。"""
    platform = args.platform
    if platform not in SELECTORS:
        print(f"❌ 未知平台：{platform}（可选 {', '.join(SELECTORS)}）", file=sys.stderr)
        return 1
    meta = _PLATFORM_META.get(platform, {})
    copy = _mk_copy(args.title or "示例标题", args.desc or "", args.tags, platform)

    print(f"平台: {platform}（{meta.get('name', '')}）")
    print(f"入口: {SELECTORS[platform]['upload_url']['url']}")
    print(f"说明: {meta.get('entry_note', '')}")
    print(f"标题上限: {meta.get('title_max')}｜AIGC 声明: "
          f"{'支持' if meta.get('aigc') else '无此选项'}｜定时: "
          f"{'支持' if meta.get('schedule') else '不支持'}")
    print()
    print("步骤流（dry_run 停在 stop：只探测「发布」按钮 + 截图，绝不点击）:")
    for i, step in enumerate(_flow_for(platform, copy, live=False), start=1):
        extra = ""
        if step.get("field"):
            extra = f"  field={step['field']}"
        if step.get("value"):
            extra += f"  value={str(step['value'])[:40]!r}"
        if step.get("tags"):
            extra += f"  tags={' '.join(step['tags'])[:60]}"
        print(f"  {i:2d}. {step['step']}{extra}")
    print(f"  ..  live（--exec）时在末尾追加: submit")
    print()
    print("选择器置信度表（< 0.4 必须人工校准）:")
    print(f"  {'字段':<16}{'conf':<7}{'状态':<14}{'命中方式'}")
    for row in selector_table(platform):
        conf = row["conf"] or 0
        flag = "需校准" if row["needs_calibration"] else "可用"
        how = f"css:{len(row['sels'])} / text:{len(row['texts'])}"
        print(f"  {row['field']:<16}{conf:<7.2f}{flag:<14}{how}")
    low = [row["field"] for row in selector_table(platform) if row["needs_calibration"]]
    print()
    print(f"低置信字段 {len(low)} 个：{', '.join(low) if low else '无'}")
    print("提示：以上全是离线推算，真实命中率以首次 publish 的 warnings / 截图为准。")
    return 0


def _summary(payload: dict) -> str:
    """stdout 最后一行 JSON 摘要（平台无关的固定形状）。"""
    return json.dumps(payload, ensure_ascii=False)


def cmd_publish(args) -> int:
    """拟人发布：默认 dry-run 填到「发布」按钮之前；``--exec`` 才真点。"""
    t0 = time.time()
    platform = args.platform
    started: dict[str, Any] = {
        "platform": platform,
        "status": "failed",
        "screenshot": None,
        "result": None,
        "warnings": [],
        "elapsed": 0.0,
    }

    _load_env()

    if platform not in _PUBLISHERS:
        print(f"❌ 未知平台：{platform}（可选 {', '.join(_PUBLISHERS)}）", file=sys.stderr)
        started["status"] = "skipped"
        started["warnings"].append(f"未实现平台 {platform}")
        print(_summary(started))
        return 1

    media = Path(str(args.media)).expanduser()
    if not media.is_absolute():
        media = Path.cwd() / media
    if not media.exists():
        print(f"❌ 媒体文件不存在：{args.media}", file=sys.stderr)
        started["warnings"].append("媒体文件不存在")
        print(_summary(started))
        return 1

    try:
        sched = _normalize_schedule(args.schedule_at)
    except PublishError as exc:
        print(f"❌ {exc}", file=sys.stderr)
        started["warnings"].append(str(exc))
        print(_summary(started))
        return 1

    copy = _mk_copy(args.title, args.desc, args.tags, platform)

    # ── 内容安全闸门：必须在启动浏览器之前 ──
    try:
        content_guard.guard_or_die(
            [copy["title"], copy["body"], *copy["tags"]],
            exec_mode=bool(args.exec),
            allow_unsafe=bool(args.allow_unsafe),
        )
    except SystemExit as exc:  # 命中 BLOCK 级：透传 content_guard.EXIT_LEAK(7)
        code = exc.code if isinstance(exc.code, int) else content_guard.EXIT_LEAK
        started["status"] = "failed"
        started["warnings"].append("内容安全闸门拦下（疑似密钥/内部地址/内部路径）")
        print(_summary(started))
        return code

    try:
        out_dir = _resolve_out_dir(platform, args.out_dir, create=True)
        exe = _ego_exe()
    except PublishError as exc:
        print(f"❌ {exc}", file=sys.stderr)
        started["warnings"].append(str(exc))
        print(_summary(started))
        return 1

    run_id = time.strftime("%Y%m%d-%H%M%S")
    r = _Run(
        run_id=run_id,
        run_dir=out_dir,
        copy=copy,
        video_path=media.resolve(),
        dry_run=not bool(args.exec),
        confirm=bool(args.exec),
        schedule_at=sched,
        page_label="p1",
        space_name=args.space_name,
        pace=_sample_pace(len(copy["title"]) + len(copy["body"])),
    )

    mode = "提交（会真的点发布）" if r.live else "dry-run（填到发布按钮之前就停手）"
    print(f"ego: {exe}")
    print(f"平台: {platform}（{_PLATFORM_META[platform]['name']}）｜模式: {mode}")
    print(f"媒体: {media.resolve()}")
    print(f"标题({len(copy['title'])}/{_PLATFORM_META[platform]['title_max']}): {copy['title']}")
    if copy["body"]:
        print(f"正文({len(copy['body'])} 字): {copy['body'].splitlines()[0][:60]}")
    print(f"话题: {copy['tag_line'] or '（无）'}｜AIGC 声明: "
          f"{'开' if copy['aigc_declare'] else '关'}")
    print(f"定时: {sched or '立即'}")
    print(f"输出目录: {out_dir}（截图在 out/ 下）")
    if r.pace.get("review"):
        print(f"节奏: 进入编辑器 {r.pace['task_switch']}ms / 字段切换 {r.pace['field_switch']}ms"
              f" / 复核 {r.pace['review']}ms / 提交 {r.pace['commit']}ms")
    if not r.live:
        print("提示: 这是 dry-run，只会填表 + 截图；确认真要点发布请加 --exec")

    ok, why = _preflight(r, platform)
    if not ok:
        print(f"❌ 前置检查未过：{why}", file=sys.stderr)
        started["warnings"].append(why)
        started["elapsed"] = round(time.time() - t0, 1)
        print(_summary(started))
        return 2

    try:
        res = _publish_with_retry(r, platform, _PUBLISHERS[platform])
    except PublishError as exc:
        print(f"❌ {exc}", file=sys.stderr)
        started["warnings"].append(str(exc))
        started["elapsed"] = round(time.time() - t0, 1)
        print(_summary(started))
        return 1

    result_file = out_dir / "out" / f"publish-{platform}.result.json"
    started.update({
        "status": res["status"],
        "screenshot": str(out_dir / res["screenshot"]) if res.get("screenshot") else None,
        "result": str(result_file) if result_file.exists() else None,
        "warnings": res.get("warnings") or [],
        "url": res.get("url"),
        "message": res.get("message", ""),
    })
    started["elapsed"] = round(time.time() - t0, 1)

    print(f"结果: {res['status']}｜{res.get('message', '')}")
    for w in started["warnings"][:12]:
        print(f"  ⚠️ {w}")
    if started["screenshot"]:
        print(f"截图: {started['screenshot']}")
    print(_summary(started))
    if res["status"] in ("draft_ready", "published"):
        return 0
    # 3 = 等人处理（弹窗/扫码把控制权交回用户了），不是失败，重跑就行
    return 3 if res["status"] == "blocked" else 2


def cmd_selftest(_args) -> int:
    """离线自检：不启浏览器、不联网，``EASEL_PACE_SKIP=1`` 下必须 exit 0。"""
    return _selftest()


def _selftest() -> int:
    """自检实现（被 CLI 的 selftest 子命令和 pytest 共用同一套断言）。"""
    os.environ.setdefault("EASEL_PACE_SKIP", "1")

    # 1) 四个平台的选择器表必须齐全（缺一条就等于该平台不可用）
    required = ("upload_url", "editor_ready", "file_input", "title", "body", "publish_button")
    for plat in ("douyin", "xiaohongshu", "bilibili", "toutiao"):
        assert plat in SELECTORS, f"缺平台 {plat}"
        spec = SELECTORS[plat]
        for key in required:
            assert key in spec, f"{plat} 缺选择器字段 {key}"
        assert str(spec["upload_url"].get("url", "")).startswith("http"), f"{plat} 上传页 URL 不合法"
        assert spec["editor_ready"].get("sels"), f"{plat} editor_ready 没有 CSS 候选"
        assert spec["file_input"].get("sels"), f"{plat} file_input 没有 CSS 候选"
        assert spec["title"].get("sels"), f"{plat} title 没有 CSS 候选"
        assert spec["body"].get("sels"), f"{plat} body 没有 CSS 候选"
        pb = spec["publish_button"]
        assert pb.get("sels") or pb.get("texts"), f"{plat} publish_button 既没 CSS 也没文案"
        assert plat in _PUBLISHERS, f"{plat} 没注册 publisher"
        assert plat in _PLATFORM_META, f"{plat} 缺平台元信息"

    # 2) 标题截断
    assert clip_title("短标题", 30) == "短标题"
    assert clip_title("", 30) == ""
    assert clip_title("a" * 30, 30) == "a" * 30, "刚好等于上限时不该截"
    long_title = "这是一段很长的标题，用来验证截断逻辑是否在标点处断开而不是硬切字"
    clipped = clip_title(long_title, 20)
    assert clipped and len(clipped) <= 20, f"截断后超长：{clipped!r}"
    assert clipped != long_title
    hard = clip_title("abcdefghijklmnopqrstuvwxyz", 10)
    assert len(hard) == 10 and hard.endswith("…"), f"无标点时应硬切并加省略号：{hard!r}"
    assert clip_title("  多余   空白  ", 30) == "多余 空白", "连续空白要压成一个空格"

    # 3) 话题数量区间
    script = {
        "topic": {"title": "新手做饭三十天，我终于不再炸厨房", "summary": "厨房新手的第一口锅",
                  "angle": "踩坑记录"},
        "scenes": [
            {"narration": "第一次煎蛋把锅烧糊了。", "emphasis": ["煎蛋", "烧糊"]},
            {"narration": "后来学会控温。", "emphasis": ["控温", "厨房新手"]},
        ],
    }
    tags = pick_tags(script)
    assert TAG_MIN <= len(tags) <= TAG_MAX, f"话题数量应 {TAG_MIN}~{TAG_MAX}，实际 {tags}"
    assert all(t.startswith("#") for t in tags), f"话题必须带 #：{tags}"
    assert all(len(t) > 1 for t in tags), f"话题不能是空壳：{tags}"

    # 4) 定时时间三种写法
    assert _normalize_schedule(None) is None
    assert _normalize_schedule("2026-11-05 21:30") == "2026-11-05 21:30"
    assert _normalize_schedule("2026-11-05T21:30") == "2026-11-05 21:30"
    assert _normalize_schedule("2026/11/5") == "2026-11-05 00:00"
    assert _normalize_schedule("2026-1-5 9:07") == "2026-01-05 09:07"
    try:
        _normalize_schedule("明天下午")
    except PublishError:
        pass
    else:  # pragma: no cover
        raise AssertionError("非法时间写法应抛 PublishError")

    # 5) payload 形状 + 节奏 + dry_run 门
    copy = _mk_copy("自检标题 #自检 话题", "自检正文第一行\n第二行", "#自检 #通道", "douyin")
    assert copy["tags"] == ["#自检", "#通道"], f"手写话题解析不对：{copy['tags']}"
    assert copy["title"] == "自检标题 #自检 话题"
    run_tmp = Path(tempfile.gettempdir()) / "easel-ego-selftest"
    video = run_tmp / "fake.mp4"
    r = _Run(run_id="selftest", run_dir=run_tmp, copy=copy, video_path=video,
             dry_run=True, confirm=False, pace=_sample_pace(len(copy["body"])))
    flow = _flow_for("douyin", copy, live=False)
    assert [s["step"] for s in flow][0] == "goto" and flow[-1]["step"] == "stop"
    assert "submit" not in [s["step"] for s in flow], "dry_run 的流程里不该有 submit"
    assert "submit" in [s["step"] for s in _flow_for("douyin", copy, live=True)], \
        "live 的流程里必须有 submit"
    assert "aigc" not in [s["step"] for s in _flow_for("toutiao", copy, live=False)], \
        "头条没有 AIGC 选项，不该下发 aigc 步"
    assert "aigc" in [s["step"] for s in _flow_for("douyin", copy, live=False)]

    payload = _build_payload(r, "douyin", flow, copy)
    for key in ("platform", "space", "page_label", "url", "flow", "selectors", "copy",
                "video_path", "screenshot", "screenshot_rel", "result", "dry_run",
                "confirm", "schedule_at", "pace", "timing"):
        assert key in payload, f"payload 缺字段 {key}"
    assert payload["dry_run"] is True and payload["confirm"] is False
    assert payload["page_label"] == "p1"
    assert payload["space"].startswith("ego-publish-douyin-")
    assert "\\" not in payload["video_path"], "JS 侧路径必须是正斜杠"
    assert payload["pace"].keys() >= {"task_switch", "review", "commit"}
    assert all(v == 0 for v in payload["pace"].values()), "EASEL_PACE_SKIP=1 时节奏必须全 0"
    assert payload["pace"] == {k: 0 for k in PACE_KEYS}

    # 6) _Run.live 门 + JS 侧 submit 复核
    assert _Run("a", run_tmp, copy, video, dry_run=True, confirm=True).live is False, \
        "dry_run=True 时哪怕 confirm 也不许提交"
    assert _Run("a", run_tmp, copy, video, dry_run=False, confirm=False).live is False, \
        "confirm=False 时哪怕 dry_run=False 也不许提交"
    assert _Run("a", run_tmp, copy, video, dry_run=False, confirm=True).live is True
    assert "submit 被调用但 dry_run/confirm 不允许提交" in _RUNTIME_JS, \
        "JS 侧 submit 必须在入口复核 dry_run/confirm"
    assert "if (P.dry_run) {" in _RUNTIME_JS, "JS 侧应以 P.dry_run 判定草稿就绪"

    # 7) JS 运行时不得依赖环境变量 / cwd（ego 2.2.0 不继承 shell env）
    assert "process.env" not in _RUNTIME_JS, "运行时脚本不许读 process.env"
    assert "fs.readFile(\"__PAYLOAD__\"" in _RUNTIME_JS, "payload 必须从绝对路径读"
    assert "__PAYLOAD__" in _RUNTIME_JS and "__RESULT__" in _RUNTIME_JS
    assert "taskSpace(" in _RUNTIME_JS and "task.finish(" in _RUNTIME_JS
    assert 'task.page(' in _RUNTIME_JS, "ego 2.2.0 用 task.page('p1') 拿页面"

    # 8) 输出目录默认值与校验（中文 / 相对路径都要能落地）
    default_dir = _resolve_out_dir("douyin", None)
    assert default_dir.name == "douyin" and default_dir.parent.name == "_publish", \
        f"默认输出目录不对：{default_dir}"
    zh = _resolve_out_dir("douyin", f"{DEFAULT_OUT_ROOT}/中文主题")
    assert zh.is_absolute() and "中文主题" in zh.parts, f"中文目录没落地：{zh}"
    for bad in ("outputs/裸目录", "D:/tmp/外部目录"):
        try:
            _resolve_out_dir("douyin", bad)
        except PublishError:
            pass
        else:  # pragma: no cover
            raise AssertionError(f"不合规输出目录应被拒：{bad}")

    # 9) ego 可执行文件探测（找不到不算自检失败，只提示）
    try:
        exe = _ego_exe()
        exe_note = f"ego={exe}"
    except PublishError:
        exe_note = "ego 未安装（publish 会报环境错误；不影响自检）"

    # 10) 「控制权被收回」必须是 blocked，且不许重试（实测：抖音上传页弹位置授权就会这样）
    assert "blocked" in STATUSES, "STATUSES 要包含 blocked"
    assert 'OUT.status = "blocked"' in _RUNTIME_JS, "运行时要把用户接管识别成 blocked"
    assert "Browser.setPermission" in _RUNTIME_JS, "进站前应先 deny 权限弹窗"
    assert "if (!OUT.blocked)" in _RUNTIME_JS, "blocked 时不许 finish 空间（会关掉人家手上的页面）"
    calls = {"n": 0}

    def _blocked_run(_r):  # noqa: ANN001
        calls["n"] += 1
        return _result("douyin", "blocked", message="用户接管")

    fake = _Run(run_id="selftest", run_dir=Path(tempfile.gettempdir()), copy={},
                video_path=Path("x.mp4"), dry_run=True, confirm=False)
    got = _publish_with_retry(fake, "douyin", _blocked_run)
    assert got["status"] == "blocked" and calls["n"] == 1, f"blocked 不该重试（跑了 {calls['n']} 次）"

    print("✅ selftest 通过："
          "4 平台选择器表齐全 + 文案派生（截断/话题/正文）+ 定时归一化 + payload 形状 "
          "+ dry_run/confirm 双门（Python 与 JS 两侧）+ 运行时无 process.env "
          "+ 用户接管识别为 blocked 且不重试 + 输出目录校验 + 节奏采样；" + exe_note)
    return 0


def main(argv: list[str] | None = None) -> int:
    """CLI 入口。没给子命令时打印帮助并返回 1（用法错误）。"""
    _configure_stdio()
    ap = argparse.ArgumentParser(
        description="用本机 ego 浏览器拟人发布视频（默认 dry-run，--exec 才真发）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = ap.add_subparsers(dest="cmd")

    sub.add_parser("platforms", help="列出支持的平台 / 标题上限 / AIGC 声明 / 定时").set_defaults(
        func=cmd_platforms)
    sub.add_parser("check", help="打印 ego 可执行文件路径与可用性").set_defaults(func=cmd_check)

    p = sub.add_parser("plan", help="打印步骤流 + 选择器置信度表（离线，不启浏览器）")
    p.add_argument("--platform", required=True, choices=list(SELECTORS))
    p.add_argument("--title", help="示例标题（只用于渲染步骤里的取值，不发布）")
    p.add_argument("--desc", help="示例正文")
    p.add_argument("--tags", help="示例话题（如 '#AI #教程'）")
    p.set_defaults(func=cmd_plan)

    p = sub.add_parser("publish", help="拟人发布（默认 dry-run：填到发布按钮之前就停手）")
    p.add_argument("--platform", required=True, choices=list(SELECTORS))
    p.add_argument("--media", required=True, help="视频文件路径（绝对路径最稳）")
    p.add_argument("--title", help="标题（按平台上限自动截断）")
    p.add_argument("--desc", help="正文/简介（可多行）")
    p.add_argument("--tags", help="话题（如 '#AI #教程'，不填则从标题正文里抽 3~5 个）")
    p.add_argument("--schedule-at", help='定时发布时间 "YYYY-MM-DD HH:MM"（也认 T 分隔和 /）')
    p.add_argument("--out-dir", help=f"输出目录（默认 {DEFAULT_OUT_ROOT}/<platform>）")
    p.add_argument("--space-name", help="ego TaskSpace 名称（默认 ego-publish-<platform>-<run_id>）")
    p.add_argument("--exec", action="store_true", help="真正点「发布」（默认 dry-run 不提交）")
    p.add_argument("--allow-unsafe", action="store_true",
                   help="放行内容安全闸门（检出内部设置泄露也照发，谨慎）")
    p.set_defaults(func=cmd_publish)

    sub.add_parser("selftest", help="离线自检（不启浏览器、不联网）").set_defaults(func=cmd_selftest)

    args = ap.parse_args(argv)
    if not getattr(args, "func", None):
        ap.print_help()
        return 1
    try:
        return args.func(args)
    except PublishError as exc:
        print(f"❌ {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("已中断", file=sys.stderr)
        return 2


# ---------------------------------------------------------------- 浏览器侧脚本
#
# 说明：ego 只暴露 TaskSpace / Page / mouse / keyboard 这一小套 API，不是 Playwright。
# 页面侧的可见性判断、文案匹配、坐标读取全部走 page.evaluate（回调不能捕获 Node 变量，
# 所以每个回调都是自包含的）。占位符 __PAYLOAD__ / __RESULT__ 由 Python 侧替换。
# 脚本里**不许出现 process.env**：ego 2.2.0 不继承 shell 环境变量，也未必在用户的 cwd
# 里跑，所以一切输入都来自 payload JSON 的绝对路径。
_RUNTIME_JS = r"""
// ============================================================
// ego_publish runtime —— 由 skills/shared/scripts/ego_publish.py 生成，勿手改
// dry_run：填到「发布」按钮之前 → 截图 → 关页面；绝不点发布
// ============================================================
const fs = await import("node:fs/promises");
const P = JSON.parse(await fs.readFile("__PAYLOAD__", "utf8"));

const OUT = {
  ok: false,
  platform: P.platform,
  status: "failed",
  url: null,
  screenshot: null,
  screenshot_rel: P.screenshot_rel,
  warnings: [],
  steps: [],
  matched: {},
  publish_button_found: false,
  submitted: false,
  cover_opened: false,
  control_lost: false,
  // 填表证据：dry-run 靠它判「真的填进去了」而不是「流程跑完了」
  evidence: { uploaded: false, title: false, body: false, tags: false },
  elapsed: 0,
  error: null,
};
const t0 = Date.now();
const note = (m) => { OUT.steps.push(String(m).slice(0, 200)); };
// 「用户接管」可能从任何一个被 try 包住的动作里冒出来（截图、输入、点击都会）。
// 只要它出现在任何一条告警里，就记成 control_lost：后面绝不允许再报 draft_ready。
const TAKEOVER_RE = /user now controls|permission prompt|takeOverTaskSpace|handOff|EGO_TASK_SPACE_USER/i;
const warn = (m) => {
  const s = String(m);
  if (TAKEOVER_RE.test(s)) OUT.control_lost = true;
  OUT.warnings.push(s.slice(0, 300));
};
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const rnd = (a, b) => a + Math.random() * (b - a);
const rndInt = (a, b) => Math.floor(rnd(a, b + 1));

// 只用 getBoundingClientRect + 视口做坐标，绝不读 screenX/screenY/outerWidth。
let MOUSE = { x: rndInt(240, 620), y: rndInt(220, 460) };

const S = P.selectors || {};
const T = P.timing || {};
// 人类节奏：Python 侧 human_pace 采样好塞进来；0 表示跳过（EASEL_PACE_SKIP=1）
const PACE = Object.assign({ task_switch: 0, field_switch: 0, review: 0, commit: 0 }, P.pace || {});

async function paceSleep(key) {
  const ms = Number(PACE[key] || 0);
  if (ms > 0) await sleep(ms);
}

function selectorOf(hit) {
  return "css=" + hit.sel + " >> nth=" + hit.nth;
}

// 取第一个「有可见节点」的选择器；返回 { sel, nth }
async function pick(page, sels) {
  for (const sel of sels || []) {
    let r = null;
    try {
      r = await page.evaluate((s) => {
        let nodes = [];
        try { nodes = Array.prototype.slice.call(document.querySelectorAll(s)); } catch (e) { return null; }
        const vis = [];
        for (let i = 0; i < nodes.length; i++) {
          const el = nodes[i];
          const st = window.getComputedStyle(el);
          const rc = el.getBoundingClientRect();
          if (st.display === "none" || st.visibility === "hidden") continue;
          if (rc.width <= 4 || rc.height <= 4) continue;
          vis.push(i);
        }
        return { total: nodes.length, visible: vis };
      }, sel);
    } catch (e) { r = null; }
    if (r && r.visible && r.visible.length) {
      return { sel: sel, nth: r.visible[0], count: r.visible.length };
    }
  }
  return null;
}

async function boxOf(page, hit) {
  try {
    return await page.evaluate((cfg) => {
      try {
        const el = document.querySelectorAll(cfg.sel)[cfg.nth];
        if (!el) return null;
        const rc = el.getBoundingClientRect();
        return { x: rc.x, y: rc.y, w: rc.width, h: rc.height, vw: window.innerWidth, vh: window.innerHeight };
      } catch (e) { return null; }
    }, { sel: hit.sel, nth: hit.nth });
  } catch (e) { return null; }
}

// 逐段插值移动鼠标并限速（ego 的 mouse.move 一大段只发 1 个 mousemove）
async function humanMove(page, x, y) {
  const dx = x - MOUSE.x;
  const dy = y - MOUSE.y;
  const dist = Math.sqrt(dx * dx + dy * dy);
  if (!isFinite(dist) || dist < 3) return;
  const lo = (T.mouse_steps || [8, 20])[0];
  const hi = (T.mouse_steps || [8, 20])[1];
  const steps = Math.min(hi, Math.max(lo, Math.round(dist / 40)));
  const speed = rnd((T.mouse_speed || [500, 1500])[0], (T.mouse_speed || [500, 1500])[1]);
  for (let i = 1; i <= steps; i++) {
    const t = i / steps;
    try { await page.mouse.move(MOUSE.x + dx * t, MOUSE.y + dy * t); } catch (e) { return; }
    await sleep((dist / steps / speed) * 1000);
  }
  MOUSE = { x: x, y: y };
}

async function humanClick(page, hit, label) {
  const box = await boxOf(page, hit);
  if (box) {
    const x = box.x + box.w * rnd(0.25, 0.75);
    const y = box.y + box.h * rnd(0.25, 0.75);
    const cx = Math.max(2, Math.min(Math.max(2, box.vw - 2), x));
    const cy = Math.max(2, Math.min(Math.max(2, box.vh - 2), y));
    await humanMove(page, cx, cy);
  }
  await page.click(selectorOf(hit), { label: label || "click" });
}

async function readText(page, hit) {
  try {
    return await page.evaluate((cfg) => {
      try {
        const el = document.querySelectorAll(cfg.sel)[cfg.nth];
        if (!el) return "";
        if (typeof el.value === "string" && el.value) return el.value;
        return el.innerText || el.textContent || "";
      } catch (e) { return ""; }
    }, { sel: hit.sel, nth: hit.nth });
  } catch (e) { return ""; }
}

const TYPE_DELAY = () => rndInt((T.type_delay || [60, 120])[0], (T.type_delay || [60, 120])[1]);

// 逐字输入；中文被编辑器吞掉时回退原生粘贴
async function typeInto(page, value, name) {
  const text = String(value == null ? "" : value);
  if (!text) return false;
  try {
    await page.keyboard.type(text, { delay: TYPE_DELAY() });
  } catch (e) {
    warn(name + " keyboard.type 失败：" + String(e).slice(0, 120));
  }
  return true;
}

// 按文案点一次（CSS 表达不了的按钮走 ego 的 text= 动作层）
async function clickByText(page, texts, label) {
  for (const t of texts || []) {
    try {
      await page.click("text=" + t, { timeout: T.text_click_timeout || 2500, label: label || "click" });
      return "text=" + t;
    } catch (e) { /* 下一个文案 */ }
  }
  return null;
}

// 严格文案匹配的按钮探测（发布按钮只在 dry_run 里「看」，不点）
async function findButtonByText(page, texts) {
  try {
    return await page.evaluate((list) => {
      const clean = (s) => String(s || "").replace(/\s+/g, "");
      const wants = (list || []).map(clean);
      const nodes = Array.prototype.slice.call(
        document.querySelectorAll("button, [role='button'], a, [class*='btn'], [class*='button']")
      );
      for (const el of nodes) {
        const t = clean(el.innerText || el.textContent || "");
        if (!t || t.length > 10) continue;
        if (wants.indexOf(t) < 0) continue;
        const st = window.getComputedStyle(el);
        const rc = el.getBoundingClientRect();
        if (st.display === "none" || st.visibility === "hidden") continue;
        if (rc.width <= 8 || rc.height <= 8) continue;
        return { text: t, x: rc.x, y: rc.y, w: rc.width, h: rc.height, vw: window.innerWidth, vh: window.innerHeight };
      }
      return null;
    }, texts || []);
  } catch (e) { return null; }
}

async function fillField(page, name, field, value) {
  const spec = field || {};
  const hit = await pick(page, spec.sels || []);
  if (!hit) {
    const byText = await clickByText(page, spec.texts, "focus " + name);
    if (!byText) {
      warn("字段 " + name + " 没匹配到任何选择器（依据：" + (spec.basis || "未标注") + "）");
      return false;
    }
    OUT.matched[name] = byText;
    await sleep(rndInt(150, 350));
    await typeInto(page, value, name);
    OUT.evidence[name] = true;
    return true;
  }
  OUT.matched[name] = selectorOf(hit);
  // 优先用 focus 拿焦点：实测小红书正文区（tiptap ProseMirror）中心点被 <xhs-publish-btn>
  // 浮层压着，按坐标点会 timeout「intercepts pointer events」。focus 不需要命中坐标。
  let focused = false;
  try {
    await page.focus(selectorOf(hit));
    focused = true;
  } catch (e) {
    /* 有些控件不吃 focus，落到下面的坐标兜底 */
  }
  if (!focused) {
    const box = await boxOf(page, hit);
    if (box) {
      // 兜底也只点左上角内缩 14px：浮层一般压在右下，别往中间撞
      const x = Math.max(2, Math.min(box.x + 14, box.x + Math.max(2, box.w - 4)));
      const y = Math.max(2, Math.min(box.y + 14, box.y + Math.max(2, box.h - 4)));
      await humanMove(page, x, y);
      try {
        await page.mouse.click(x, y, { label: "focus " + name });
      } catch (e) {
        warn("字段 " + name + " 坐标点击失败：" + String(e).slice(0, 120));
      }
    } else {
      await humanClick(page, hit, "focus " + name);
    }
  }
  await sleep(rndInt(150, 350));
  await typeInto(page, value, name);
  const got = (await readText(page, hit)) || "";
  const need = Math.min(2, String(value || "").replace(/\s/g, "").length);
  if (got.replace(/\s/g, "").length < need && need > 0) {
    try {
      await page.keyboard.press("ControlOrMeta+a");
      await page.keyboard.paste(String(value == null ? "" : value));
      warn("字段 " + name + " 回读为空，已改用原生粘贴兜底（逐字输入被编辑器吞掉）");
    } catch (e) {
      warn("字段 " + name + " 粘贴兜底也失败：" + String(e).slice(0, 120));
    }
  }
  await sleep(rndInt(200, 520));
  OUT.evidence[name] = true;
  return true;
}

async function addTags(page, tags) {
  const list = tags || [];
  if (!list.length) { note("没有话题词，跳过"); return false; }
  const hit = await pick(page, (S.tags_input || {}).sels || []);
  if (hit) {
    OUT.matched.tags_input = selectorOf(hit);
    await humanClick(page, hit, "focus 标签");
    await sleep(rndInt(150, 350));
  } else if ((S.tags_input || {}).sels && (S.tags_input || {}).sels.length) {
    warn("平台有独立标签框但没匹配到，改为写进正文");
  }
  for (const tag of list) {
    try {
      await page.keyboard.type(String(tag), { delay: TYPE_DELAY() });
      await sleep(rndInt(120, 260));
      await page.keyboard.press("Space");
      await sleep(rndInt(300, 700));
      OUT.evidence.tags = true;
    } catch (e) {
      warn("话题 " + tag + " 输入失败：" + String(e).slice(0, 100));
      break;
    }
  }
  note("话题：" + list.join(" "));
  return true;
}

async function waitUploadDone(page) {
  const ready = (S.title || {}).sels || [];
  const progress = (S.upload_progress || {}).sels || [];
  const budget = T.upload_timeout || 180000;
  try {
    const verdict = await page.waitForFunction((cfg) => {
      const vis = (s) => {
        let nodes = [];
        try { nodes = Array.prototype.slice.call(document.querySelectorAll(s)); } catch (e) { return false; }
        for (const el of nodes) {
          const st = window.getComputedStyle(el);
          const rc = el.getBoundingClientRect();
          if (st.display === "none" || st.visibility === "hidden") continue;
          if (rc.width > 4 && rc.height > 4) return true;
        }
        return false;
      };
      const txt = document.body ? (document.body.innerText || "") : "";
      if (/上传失败|解析失败|预检未通过|请重新上传|视频格式不支持/.test(txt)) return "fail";
      // 就绪优先：页面里常年挂着跟上传无关的 [class*=progress] 元素（实测小红书就是这样），
      // 先看编辑器出没出来，再谈「还在传」。
      if (cfg.ready.some(vis)) return true;
      if (/上传中|解析中|转码中|处理中|正在上传/.test(txt)) return false;
      if (cfg.progress.some(vis)) return false;
      return false;
    }, { ready: ready, progress: progress }, { timeout: budget, polling: 500 });
    if (verdict === "fail") {
      warn("页面提示上传失败/格式不支持（截图里核对），仍按当前状态继续填表");
    } else {
      note("视频上传/解析完成");
    }
  } catch (e) {
    warn("未等到上传完成信号（" + budget + "ms 超时），按当前状态继续，截图里核对");
  }
}

async function checkLoginWall(page) {
  const url = await page.url();
  const info = await page.evaluate(() => {
    const txt = document.body ? (document.body.innerText || "").slice(0, 4000) : "";
    return { hits: /扫码登录|手机号登录|登录后继续|请先登录|验证码登录/.test(txt) };
  });
  if (/login|passport|sso/i.test(url) || info.hits) {
    throw new Error("创作页要求登录（url=" + url + "），先在 ego 里登录该平台再重跑");
  }
}

const HANDLERS = {
  async goto(item) {
    await page.goto(P.url, { waitUntil: "domcontentloaded", timeout: T.goto_timeout || 60000 });
    note("打开 " + P.url);
    // 进站只等「能开始干活」的信号：文件输入框或上传区。
    // 别拿 title/editor 这类「上传后才出现」的选择器等进站（实测小红书必然白等 45s）。
    const probe = [...((S.file_input || {}).sels || []), ...((S.upload_area || {}).sels || [])];
    if (probe.length) {
      try {
        await page.waitForFunction((list) => {
          const vis = (s) => {
            let nodes = [];
            try { nodes = Array.prototype.slice.call(document.querySelectorAll(s)); } catch (e) { return false; }
            for (const el of nodes) {
              const st = window.getComputedStyle(el);
              const rc = el.getBoundingClientRect();
              if (st.display === "none" || st.visibility === "hidden") continue;
              if (rc.width > 4 && rc.height > 4) return true;
            }
            return false;
          };
          return list.some(vis);
        }, probe, { timeout: T.editor_timeout || 45000, polling: 250 });
        note("编辑器可见");
      } catch (e) {
        warn("等待编辑器可见超时（" + (T.editor_timeout || 45000) + "ms），继续按选择器尝试");
      }
    }
    await checkLoginWall(page);
    // 进入编辑器后的人类停顿（切任务）
    await paceSleep("task_switch");
    await humanMove(page, rndInt(360, 780), rndInt(260, 520));
  },

  async click(item) {
    const field = S[item.field] || {};
    const hit = await pick(page, field.sels || []);
    if (hit) {
      OUT.matched[item.field] = selectorOf(hit);
      await humanClick(page, hit, item.label || item.field);
      await sleep(rndInt(500, 1000));
      return true;
    }
    const byText = await clickByText(page, field.texts, item.label || item.field);
    if (byText) {
      OUT.matched[item.field] = byText;
      await sleep(rndInt(500, 1000));
      return true;
    }
    if (!item.optional) warn("步骤 " + item.field + " 没找到可点元素");
    return false;
  },

  async upload(item) {
    const field = S.file_input || {};
    let ok = false;
    for (const sel of field.sels || []) {
      try {
        await page.setInputFiles(sel, [P.video_path]);
        OUT.matched.file_input = "css=" + sel;
        note("选择视频：" + sel);
        ok = true;
        break;
      } catch (e) {
        warn("setInputFiles 失败 " + sel + "：" + String(e).slice(0, 140));
      }
    }
    if (!ok) {
      // 兜底：先挂 chooser 等待，再点上传区（顺序不能反）
      try {
        const chooserPromise = page.waitForFileChooser({ timeout: T.chooser_timeout || 8000 });
        // 立刻挂一个 catch：ego 的 nodejs 遇到 unhandled rejection 会直接 exit 1，
        // 而这里到 await 之间还隔着 clickByText 的多次尝试，超时 rejection 会先到。
        chooserPromise.catch(() => {});
        const opened = await clickByText(page, (S.upload_area || {}).texts, "打开上传");
        if (opened) {
          const chooser = await chooserPromise;
          await chooser.setFiles([P.video_path]);
          OUT.matched.file_input = "chooser:" + opened;
          note("通过 file chooser 选择视频");
          ok = true;
        } else {
          await chooserPromise.catch(() => {});
        }
      } catch (e) {
        warn("file chooser 兜底失败：" + String(e).slice(0, 140));
      }
    }
    if (!ok) throw new Error("没有找到视频文件输入框：file_input 选择器全部未命中");
    OUT.evidence.uploaded = true;
    await waitUploadDone(page);
  },

  async title(item) {
    await paceSleep("field_switch");
    await fillField(page, item.field || "title", S.title || {}, item.value || P.copy.title);
  },

  async body(item) {
    await paceSleep("field_switch");
    await fillField(page, item.field || "body", S.body || {}, item.value || P.copy.body);
  },

  async tags(item) {
    await addTags(page, item.tags || P.copy.tags || []);
  },

  async aigc(item) {
    if (!P.copy.aigc_declare) { note("meta.aigc_declare=false，跳过 AIGC 声明"); return false; }
    const field = S.aigc || {};
    const hit = await pick(page, field.sels || []);
    let matched = null;
    if (hit) {
      OUT.matched.aigc = selectorOf(hit);
      await humanClick(page, hit, "勾选AIGC声明");
      matched = OUT.matched.aigc;
    } else {
      matched = await clickByText(page, field.texts, "勾选AIGC声明");
      if (matched) OUT.matched.aigc = matched;
    }
    if (!matched) {
      // 找不到选项只记 warning，不报错（各平台/各版本入口不一样）
      warn("没有找到「内容由AI生成」勾选项（aigc 选择器未命中，忽略）");
      return false;
    }
    const state = await page.evaluate((s) => {
      try {
        const el = document.querySelector(s);
        if (!el) return null;
        if (typeof el.checked === "boolean") return el.checked;
        return el.getAttribute("aria-checked");
      } catch (e) { return null; }
    }, (field.sels || ["input"])[0]);
    note("AIGC 声明已点：" + matched + "，回读状态=" + JSON.stringify(state));
    return true;
  },

  async cover(item) {
    const opened = await clickByText(page, (S.cover_open || {}).texts, "打开封面设置");
    if (!opened) {
      const hit = await pick(page, (S.cover_open || {}).sels || []);
      if (!hit) {
        warn("未找到封面设置入口，沿用平台默认首帧封面");
        return false;
      }
      OUT.matched.cover_open = selectorOf(hit);
      await humanClick(page, hit, "打开封面设置");
    } else {
      OUT.matched.cover_open = opened;
    }
    OUT.cover_opened = true;
    await sleep(rndInt(700, 1400));

    const picked = await clickByText(page, (S.cover_pick || {}).texts, "选推荐封面");
    if (!picked) {
      const img = await pick(page, (S.cover_pick || {}).sels || []);
      if (img) {
        OUT.matched.cover_pick = selectorOf(img);
        await humanClick(page, img, "选推荐封面");
      } else {
        warn("没找到「推荐/智能封面」，保持默认封面");
      }
    } else {
      OUT.matched.cover_pick = picked;
    }
    await sleep(rndInt(400, 900));

    const done = await clickByText(page, (S.cover_confirm || {}).texts, "确认封面");
    if (!done) warn("没找到封面确认按钮，可能弹窗还开着（看截图）");
    else OUT.matched.cover_confirm = done;
    await sleep(rndInt(400, 900));
    return true;
  },

  async schedule(item) {
    if (!P.schedule_at) { note("未指定 schedule_at，按立即发布准备"); return false; }
    const toggle = await clickByText(page, (S.schedule_toggle || {}).texts, "切到定时发布");
    if (!toggle) {
      const hit = await pick(page, (S.schedule_toggle || {}).sels || []);
      if (!hit) { warn("没找到定时发布开关，schedule_at 被忽略"); return false; }
      OUT.matched.schedule_toggle = selectorOf(hit);
      await humanClick(page, hit, "切到定时发布");
    } else {
      OUT.matched.schedule_toggle = toggle;
    }
    await sleep(rndInt(700, 1400));

    const hit = await pick(page, (S.schedule_input || {}).sels || []);
    if (!hit) { warn("没找到定时时间输入框"); return false; }
    OUT.matched.schedule_input = selectorOf(hit);
    await humanClick(page, hit, "填定时时间");
    try { await page.keyboard.press("ControlOrMeta+a"); } catch (e) {}
    await typeInto(page, P.schedule_at, "schedule");
    await sleep(rndInt(400, 900));
    note("已填定时时间 " + P.schedule_at);
    return true;
  },

  // dry_run 的终点：探测发布按钮 + 截图，绝不点击
  async stop(item) {
    const hit = await pick(page, (S.publish_button || {}).sels || []);
    let found = Boolean(hit);
    if (hit) OUT.matched.publish_button = selectorOf(hit);
    if (!found) {
      const byText = await findButtonByText(page, (S.publish_button || {}).texts || []);
      if (byText) {
        found = true;
        OUT.matched.publish_button = "text:" + byText.text;
        note("文案匹配到发布按钮：" + byText.text + "（只探测，不点）");
      }
    }
    OUT.publish_button_found = found;
    if (!found) warn("没找到「发布」按钮：可能还在转码，或选择器要校准");

    // 让按钮进视口只为截图好看：只滚轮移动，不点击
    const box = hit ? await boxOf(page, hit) : null;
    if (box && box.y + box.h > box.vh) {
      const delta = Math.round(box.y - box.vh + box.h + 140);
      if (delta > 0) {
        try { await page.mouse.wheel(0, Math.min(delta, 900), { label: "滚到发布按钮" }); } catch (e) {}
      }
    }
    // 截图前的人类停顿：先「复核」再「抬手」
    await paceSleep("review");
    await paceSleep("commit");
    await sleep(rndInt(500, 1000));
    try {
      await page.screenshot({ path: P.screenshot });
      OUT.screenshot = P.screenshot_rel;
    } catch (e) {
      warn("截图失败：" + String(e).slice(0, 160));
    }
    try {
      await page.screenshot({ path: P.screenshot_full, fullPage: true });
    } catch (e) {
      warn("整页截图失败（非致命）：" + String(e).slice(0, 120));
    }
    note("已停在「发布」按钮之前（dry_run 不提交）");
    return true;
  },

  // 只有 dry_run=False 且 confirm=True 才会走到这里
  async submit(item) {
    if (P.dry_run || !P.confirm) throw new Error("submit 被调用但 dry_run/confirm 不允许提交");
    let hit = await pick(page, (S.publish_button || {}).sels || []);
    let label = "点击发布";
    // 点下去之前：复核 + 反应时间
    await paceSleep("review");
    await paceSleep("commit");
    if (hit) {
      OUT.matched.publish_button = selectorOf(hit);
      await humanClick(page, hit, label);
    } else {
      const byText = await findButtonByText(page, (S.publish_button || {}).texts || []);
      if (!byText) throw new Error("未找到发布按钮，拒绝盲目点击（live 模式中止）");
      const cx = Math.max(2, Math.min(Math.max(2, byText.vw - 2), byText.x + byText.w / 2));
      const cy = Math.max(2, Math.min(Math.max(2, byText.vh - 2), byText.y + byText.h / 2));
      await humanMove(page, cx, cy);
      await page.mouse.click(cx, cy, { label: "点击发布" });
      OUT.matched.publish_button = "text:" + byText.text;
    }
    OUT.submitted = true;
    await sleep(rndInt(4000, 7000));

    const url = await page.url();
    OUT.url = url;
    const txt = await page.evaluate(() => (document.body && document.body.innerText ? document.body.innerText.slice(0, 3000) : ""));
    const okText = /发布成功|提交成功|投稿成功|发布完成|审核中|已发布|已提交/.test(txt);
    const okUrl = /(content|publish|upload)\/(manage|success|result)/.test(url);
    if (okText || okUrl) {
      OUT.status = "published";
      OUT.ok = true;
      note("提交成功：" + url);
    } else {
      OUT.status = "failed";
      OUT.error = "点击发布后没有捕获到成功信号：url=" + url + "，页面文案=" + String(txt).slice(0, 160);
    }
    return true;
  },
};

// ---------------------------------------------------------------- 主流程
let page = null;
const task = await taskSpace(P.space);

// 权限弹窗会直接把控制权抢走（实测：抖音上传页弹「位置信息」授权，整个 TaskSpace 被判为用户接管）。
// 我们根本不需要这些权限，所以在进站之前先把它们钉成 denied。
// 实测要点：`task.cdp("Browser.setPermission")` 报 `wasn't found`（TaskSpace 层不放行 Browser 域），
// `page.cdp(...)` 同一个方法能过、返回 {}，所以必须走 page。
async function denyPrompts() {
  const names = ["geolocation", "notifications", "clipboard-read", "midi", "sensors"];
  let origin = null;
  try { origin = new URL(P.url).origin; } catch (e) { origin = null; }
  for (const name of names) {
    const args = { permission: { name: name }, setting: "denied" };
    if (origin) args.origin = origin;
    try {
      await page.cdp("Browser.setPermission", args);
    } catch (e) {
      try { await task.cdp("Browser.setPermission", args); } catch (e2) { /* 两个都不行就靠后面的 blocked 兜 */ }
    }
  }
}

try {
  if (!P.dry_run && !P.confirm) throw new Error("dry_run=False 且 confirm=False：拒绝启动提交流程");

  // ego 2.2.0 用 task.page(label) 取页面（新空间自带 p1）；旧版只有 pages()/newPage()
  try {
    if (typeof task.page === "function") page = await task.page(P.page_label || "p1");
  } catch (e) {
    warn("task.page(" + (P.page_label || "p1") + ") 失败：" + String(e).slice(0, 160));
  }
  if (!page && typeof task.pages === "function") {
    const pages = await task.pages();
    page = pages.length ? pages[0] : await task.newPage();
  }
  if (!page) throw new Error("TaskSpace 里拿不到页面（ego 版本不兼容）");
  note("TaskSpace=" + P.space + " Page=" + page.label);
  await denyPrompts();

  for (const item of P.flow || []) {
    const fn = HANDLERS[item.step];
    if (!fn) { warn("未知步骤：" + String(item.step)); continue; }
    if (OUT.control_lost) throw new Error("user now controls this task space（上一步已被弹窗抢走控制权）");
    await fn(item);
  }
  if (OUT.control_lost) throw new Error("user now controls this task space（流程中控制权被抢走）");

  if (P.dry_run) {
    // dry-run 的验收标准不是「跑完了」，而是「真的把东西填进去了」——
    // 一条没上传、标题没填的流程不许报 draft_ready（那会骗人以为只差点一下）。
    const missing = [];
    if (!OUT.evidence.uploaded) missing.push("视频没上传成功");
    if (!OUT.evidence.title) missing.push("标题没填上");
    if (missing.length) {
      OUT.status = "failed";
      OUT.ok = false;
      OUT.error = "dry-run 没走到位（" + missing.join("、") + "）：看 warnings 里的选择器校准线索";
    } else {
      OUT.status = "draft_ready";
      OUT.ok = true;
    }
  } else if (OUT.status !== "published") {
    OUT.status = "failed";
    if (!OUT.error) OUT.error = "流程跑完但没有走到提交成功";
  }
} catch (e) {
  const msg = String(e && e.message ? e.message : e).slice(0, 600);
  OUT.error = msg;
  // 「用户接管 / 浏览器弹窗」不是我们的失败：重试只会再弹一次，必须交回给人
  if (/user now controls|permission prompt|takeOverTaskSpace|handOff|EGO_TASK_SPACE_USER|task space is inactive/i.test(msg)) {
    OUT.status = "blocked";
    OUT.blocked = true;
    OUT.ok = false;
    note("控制权被收回，流程停手（去 ego 窗口处理弹窗）");
  } else {
    OUT.status = "failed";
    OUT.ok = false;
  }
  warn("异常：" + msg);
} finally {
  OUT.elapsed = Math.round((Date.now() - t0) / 100) / 10;
  try {
    await fs.writeFile("__RESULT__", JSON.stringify(OUT), "utf8");
  } catch (e) {
    // 写结果失败就把结论打到 stderr
  }
  // blocked 时空间已经归用户了，finish 只会报错，而且会关掉人家手上的页面——别动它
  if (!OUT.blocked) {
    try {
      await task.finish({ keep: [] });
    } catch (e) {
      // 空间可能已被别处关掉
    }
  }
}

console.log(JSON.stringify({
  platform: OUT.platform,
  status: OUT.status,
  screenshot: OUT.screenshot,
  publish_button_found: OUT.publish_button_found,
  submitted: OUT.submitted,
  warnings: OUT.warnings.length,
  error: OUT.error,
  elapsed: OUT.elapsed,
}));
"""


__all__ = [
    "publish",
    "build_copy",
    "build_body",
    "clip_title",
    "pick_tags",
    "selector_table",
    "low_confidence",
    "SELECTORS",
    "TIMING",
    "TITLE_MAX",
    "PublishError",
    "DEFAULT_OUT_ROOT",
]


if __name__ == "__main__":
    sys.exit(main())
