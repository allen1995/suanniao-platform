"""One workspace identity shared by all native harness adapters."""
from __future__ import annotations

import os
import sys
from pathlib import Path

from .base import HarnessError, RunRequest


def workspace_documents(root: Path) -> list[Path]:
    source = root / "agents" / "workspace"
    if not source.is_dir():
        source = Path(__file__).resolve().parents[2] / "agents" / "workspace"
    documents = sorted(source.glob("*.md"),
                       key=lambda document: (document.name != "SOUL.md",
                                             document.name != "AGENTS.md", document.name))
    if not documents or not (source / "AGENTS.md").is_file():
        raise HarnessError("缺少 agents/workspace/AGENTS.md，请检查蒜鸟自媒体平台安装")
    return documents


def python_hint(root: Path) -> str:
    """Name an interpreter that exists; never advertise a missing `.venv`."""
    venv = root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if venv.is_file():
        return f"Python 使用项目虚拟环境 {venv}。"
    return (f"本项目没有 .venv，Python 直接使用 {sys.executable}（已装依赖的解释器）；"
            "不要引用不存在的 .venv 路径，也不要为此新建虚拟环境。")


def harness_instructions(request: RunRequest) -> str:
    root = request.cwd.resolve()
    runtime = request.env.get("EASEL_AGENT_RUNTIME", "当前所选引擎")
    documents = "\n\n".join(
        f"## 共享工作区：{document.name}\n\n{document.read_text(encoding='utf-8')}"
        for document in workspace_documents(root))
    return (
        documents + "\n\n## 运行时项目根与执行引擎\n\n"
        f"当前执行引擎：{runtime}；权限范围：{request.sandbox}。"
        "引擎与模型供应商分开选择；只使用当前引擎真实提供的工具，不冒充其它引擎。"
        f"项目根绝对路径：{root}；先切换到该目录再运行项目脚本。"
        f"技能库：{root / 'skills' / 'builtin'}；共享脚本：{root / 'skills' / 'shared' / 'scripts'}。"
        "每个 SKILL.md 是流程规范，不要求使用原生 /skill 命令；先读取对应技能再执行。"
        f"{python_hint(root)}产物保存到 {root / 'outputs'}。"
        f"账号画像位于 {root / 'profiles'}；直接使用该实际路径，"
        "easel-profiles/ 仅在另有工作区链接时可用，不是项目根中的必需目录。"
        "遵循用户选择的画像和每轮技能提醒。配置检查只使用项目 .env 的脱敏结果，不回显凭证。"
        "公开发布、修改账号状态和其它不可逆操作必须先取得明确同意。"
        "不要泄露凭证、私有配置或内部地址。额外工具权限必须由用户确认，不得绕过权限限制。"
    )
