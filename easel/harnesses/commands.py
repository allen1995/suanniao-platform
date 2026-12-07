"""Resolve native CLIs without a shell or Windows batch argument rewriting."""
from __future__ import annotations

import os
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from .base import HarnessError


@dataclass(frozen=True)
class Launcher:
    """A resolved native launcher: argv plus the environment it needs to start."""

    argv: tuple[str, ...]
    env: dict[str, str] = field(default_factory=dict)


def _windows_opencode_entry(launcher: Path) -> Path:
    failure = HarnessError("opencode 的 Windows npm 启动入口无法识别，请用 "
                           "npm install -g @opencode/cli 重新安装 CLI 并检查 PATH")
    try:
        with launcher.open("rb") as stream:
            content = stream.read(64 * 1024 + 1)
    except OSError:
        raise failure from None
    if len(content) > 64 * 1024:
        raise failure
    pattern = re.compile(
        r'(?:endLocal\s*&\s*goto\s+#_undefined_#\s+2>NUL\s*\|\|\s*'
        r'title\s+%COMSPEC%\s*&\s*)?@?(?:"%_prog%"\s+)?'
        r'"%(?:dp0%|~dp0)[\\/]*node_modules[\\/]+'
        r'(?P<package>@opencode[\\/]+cli|opencode-ai)[\\/]+bin[\\/]+'
        r'(?P<entry>opencode(?:\.exe)?)"\s+%\*\s*$', re.IGNORECASE)
    targets = set()
    for line in content.decode("utf-8-sig", errors="replace").splitlines():
        match = pattern.fullmatch(line.strip())
        if match:
            package = re.sub(r"[\\/]+", "/", match["package"].lower())
            targets.add(launcher.parent / "node_modules" / package / "bin" / match["entry"].lower())
    if len(targets) != 1:
        raise failure
    return targets.pop()


def base_command(name: str) -> list[str]:
    executable = shutil.which(name)
    if not executable:
        raise HarnessError(f"{name} CLI 未安装或不在 PATH，请先安装并在终端登录")
    path = Path(executable)
    if path.suffix.lower() not in (".cmd", ".bat"):
        node = path.parent / ("node.exe" if os.name == "nt" else "node")
        if node.is_file() and os.access(node, os.X_OK):
            with path.open("rb") as entry:
                shebang = entry.readline(128).strip()
            if shebang.startswith(b"#!") and b"node" in shebang.split():
                return [str(node), str(path.resolve())]
        return [executable]
    adjacent_node = path.parent / "node.exe"
    node = str(adjacent_node) if adjacent_node.is_file() else shutil.which("node")
    package = path.parent / "node_modules"
    if name == "codex":
        script = package / "@openai" / "codex" / "bin" / "codex.js"
    else:
        script = _windows_opencode_entry(path)
        if script.suffix.lower() == ".exe":
            if script.is_file():
                return [str(script)]
            raise HarnessError("opencode 的 Windows npm 启动入口不存在，请用 "
                               "npm install -g @opencode/cli 重新安装 CLI 并检查 PATH")
    if node and script.is_file():
        return [node, str(script)]
    raise HarnessError(f"{name} 的 Windows npm 启动入口不存在，请重新安装 CLI")


def acp_command(cwd: Path) -> tuple[str, ...]:
    from .store import read_json
    config = read_json(cwd / "outputs" / "_harness" / "acp.json")
    command = config.get("command")
    if not isinstance(command, list) or not command or len(command) > 32:
        raise HarnessError("通用 ACP 尚未配置，请在 outputs/_harness/acp.json 设置 command 参数数组")
    if any(not isinstance(part, str) or not part or "\0" in part or "\n" in part for part in command):
        raise HarnessError("ACP command 必须是无控制字符的参数数组")
    executable = shutil.which(command[0])
    if not executable or Path(executable).suffix.lower() in (".bat", ".cmd"):
        raise HarnessError("ACP command 必须使用可执行程序，Windows 请使用 node + 脚本而非 .cmd")
    return (executable, *command[1:])


_DSH_SHIM = re.compile(
    r'"(?P<exe>[^"]+?\.exe)"\s+--expose-internals\s+"(?P<cli>[^"]+?\.js)"',
    re.IGNORECASE)
_DSH_SHIM_PREFIX = re.compile(r"%~?dp0%?", re.IGNORECASE)


def _expand_shim_path(raw: str, base: Path) -> Path:
    """Expand a batch shim's `%~dp0` prefix into an absolute path."""
    prefix = str(base.resolve()).rstrip("\\/") + "\\"
    expanded = _DSH_SHIM_PREFIX.sub(lambda _match: prefix, raw)
    return Path(expanded.replace("\\", os.sep).replace("/", os.sep)).resolve()


def _dsh_shim_entry(launcher: Path) -> Launcher:
    """Rebuild the real command a `dsh.cmd` shim would run.

    CreateProcess cannot launch a batch file, and going through cmd.exe would
    re-parse the task argument. The shipped shim is a fixed Electron invocation,
    so read it back and start that command directly, as `openclaw_cmd` does for
    OpenClaw's shim.
    """
    failure = HarnessError(
        "dsh 的 Windows 启动入口无法识别，请安装 DeepSeek Harness 并让 dsh 进入 PATH，"
        "或用 EASEL_DSH_CLI 指向 resources/runtime/cli/bin/dsh.cmd")
    try:
        content = launcher.read_bytes()
    except OSError:
        raise failure from None
    if len(content) > 64 * 1024:
        raise failure
    argv: tuple[str, ...] | None = None
    env: dict[str, str] = {}
    for line in content.decode("utf-8-sig", errors="replace").splitlines():
        if re.search(r"ELECTRON_RUN_AS_NODE\s*=\s*1", line, re.IGNORECASE):
            env["ELECTRON_RUN_AS_NODE"] = "1"
        match = _DSH_SHIM.search(line)
        if match:
            executable = _expand_shim_path(match["exe"], launcher.parent)
            script = _expand_shim_path(match["cli"], launcher.parent)
            argv = (str(executable), "--expose-internals", str(script))
    if argv is None:
        raise failure
    return Launcher(argv, env)


def _dsh_candidates() -> list[Path]:
    """Every place a `dsh` launcher may live, nearest intent first."""
    candidates: list[Path] = []
    override = os.environ.get("EASEL_DSH_CLI", "").strip()
    if override:
        # 显式指定就是唯一答案：指错了要报「没装」，不能悄悄回退到别的 dsh。
        target = Path(override).expanduser()
        return [target] if target.is_file() else []
    # 本地 Electron 形态 shim：npm 的 `dsh.cmd` 是 `node ...\lib\bin.js` 形态，
    # 解析不出 `--expose-internals`，所以放在 PATH 结果之前。
    local_shim = Path(__file__).resolve().parents[2] / "tools" / "dsh-electron.cmd"
    if local_shim.is_file():
        candidates.append(local_shim)
    for name in ("dsh", "dsh.cmd", "dsh.exe", "dsh.bat"):
        found = shutil.which(name)
        if found:
            candidates.append(Path(found))
    if os.name == "nt":
        # The desktop build ships its launcher inside the install tree rather
        # than on PATH; only the documented layout is probed.
        for root in (os.environ.get("LOCALAPPDATA"), os.environ.get("ProgramFiles"),
                     os.environ.get("ProgramW6432"), os.environ.get("ProgramFiles(x86)")):
            if not root:
                continue
            for base in (Path(root) / "Programs" / "DeepSeek Harness",
                         Path(root) / "DeepSeek Harness"):
                candidates.append(base / "resources" / "runtime" / "cli" / "bin" / "dsh.cmd")
    unique: list[Path] = []
    for candidate in candidates:
        if candidate not in unique and candidate.is_file():
            unique.append(candidate)
    return unique


def dsh_launcher() -> Launcher:
    """Resolve the DSH launcher; DSH keeps its own credentials and profiles."""
    candidates = _dsh_candidates()
    if candidates:
        launcher = candidates[0]
        if launcher.suffix.lower() in (".cmd", ".bat"):
            return _dsh_shim_entry(launcher)
        return Launcher((str(launcher),))
    raise HarnessError(
        "未找到 dsh 启动器。请安装 DeepSeek Harness 并把 dsh 加入 PATH，"
        "或启动 Web 前在环境中用 EASEL_DSH_CLI 指定启动脚本")


def dsh_command() -> list[str]:
    return list(dsh_launcher().argv)
