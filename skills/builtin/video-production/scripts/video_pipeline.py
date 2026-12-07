#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""视频产线 · Easel 薄壳（只转发，不做业务逻辑）

把宿主（Easel）与视频产线 SDK（独立接口）焊在一起的最小转发器：
- 调用 SDK 的 pipeline/run.py（唯一入口，契约见 SDK 的 INTERFACE.md）
- 运行态统一放 <base>/<时间戳>/（默认 <工作区>/outputs/视频产线）
- 退出码透传：0 完成 ｜ 2 门失败 ｜ 3 待作答/待审批 ｜ 1 异常
- 每个命令末行打印 `STATE: ...`（agent 用这一行判断下一步）

红线：本文件不复制任何 SDK 逻辑；SDK 升级不需要改这里。
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass

# SDK 的子进程（门聚合、转录、渲染）会继承这里的 env。Windows 控制台默认 GBK，
# 子进程往 stdout 写 UTF-8 中文会被宿主按 GBK 解码成 U+FFFD，SDK 的 log() 再打印就直接
# UnicodeEncodeError 崩掉（实测：门报告里带一个替换字符就炸）。统一钉成 UTF-8。
os.environ.setdefault("PYTHONUTF8", "1")
os.environ.setdefault("PYTHONIOENCODING", "utf-8")

STATE = {0: "done", 2: "gate-failed", 3: "awaiting-answer", 1: "error"}
DEFAULT_GATES = Path(__file__).resolve().parent.parent / "vendor" / "video-pipeline-sdk" / "gates" / "default-gates.json"
#: 第二台合成引擎（openfilm：影片即网页）。与 Remotion 并列，同样吐 workdir/out/final.mp4。
OPENFILM = Path(__file__).resolve().parent / "openfilm_compose.py"
ENGINES = ("remotion", "openfilm")


def now_iso():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def find_sdk(args) -> Path:
    cands = []
    if args.sdk:
        cands.append(args.sdk)
    if os.environ.get("VIDEO_PIPELINE_SDK"):
        cands.append(os.environ["VIDEO_PIPELINE_SDK"])
    # 内置 SDK（随 Easel 进仓，默认自包含）：本脚本在 .../video-production/scripts/，
    # SDK 在 .../video-production/vendor/video-pipeline-sdk/。作 --sdk/env 之后的首选。
    cands.append(str(Path(__file__).resolve().parent.parent / "vendor" / "video-pipeline-sdk"))
    cands += [
        str(Path.cwd() / "video-pipeline-sdk"),
        str(Path.home() / "video-pipeline-sdk"),
        str(Path.home() / "video-pipeline" / "video-pipeline-sdk"),
    ]
    for c in cands:
        if c and (Path(c) / "pipeline" / "run.py").is_file():
            return Path(c)
    print("找不到视频产线 SDK。请设环境变量 VIDEO_PIPELINE_SDK 或用 --sdk 指定。", file=sys.stderr)
    print("试过：" + " ｜ ".join(map(str, cands)), file=sys.stderr)
    sys.exit(1)


def _workspace_root() -> Path:
    """agent 实际读写的 workspace。

    不能写死：OpenClaw 的默认布局变过（2026.6.x 是 ~/.openclaw/workspace-easel，2026.9.x 起是
    ~/.openclaw-easel/workspace）。写死其一，在另一个版本上产物就落进 agent 不读的目录，而
    mkdir 照样成功、这里照样报路径 —— 用户只会发现「内容库里没有」（issue #19 的技能层版本）。
    优先走 Easel 的统一解析器；本文件也会被同步进 workspace 单独跑，那时 import 不到，
    退化成「两套布局里挑一个已经有东西的」，再不行才按新布局。
    """
    if os.environ.get("EASEL_AGENT_RUNTIME", "").strip().lower() in (
            "codex", "opencode", "acp", "dsh"):
        root = Path(os.environ.get("EASEL_ROOT") or Path.cwd()).resolve()
        if (root / "easel").is_dir() and (root / "skills" / "builtin").is_dir():
            return root
    override = os.environ.get("EASEL_OPENCLAW_WORKSPACE")
    if override:
        return Path(override)
    for root in (Path(__file__).resolve().parents[4], Path.cwd()):
        if (root / "easel" / "openclaw_workspace.py").is_file():
            try:
                sys.path.insert(0, str(root))
                from easel.openclaw_workspace import workspace_dir
                return workspace_dir()
            except Exception:  # noqa: BLE001 — 解析器不可用就退化，别把产线拖死
                break
    for cand in (Path.home() / ".openclaw-easel" / "workspace",
                 Path.home() / ".openclaw" / "workspace-easel"):
        if (cand / "skills").is_dir():
            return cand
    return Path.home() / ".openclaw-easel" / "workspace"


def find_base(args) -> Path:
    base = Path(args.base) if args.base else _workspace_root() / "outputs" / "视频产线"
    base.mkdir(parents=True, exist_ok=True)
    return base


def resolve_run(args, base: Path) -> Path:
    if getattr(args, "run_dir", None):
        rd = Path(args.run_dir)
        if (rd / "run-state.json").is_file():
            return rd
        print(f"run-dir 无运行态：{rd}", file=sys.stderr)
        sys.exit(1)
    cur = base / "current.txt"
    if cur.is_file():
        rd = Path(cur.read_text(encoding="utf-8").strip())
        if (rd / "run-state.json").is_file():
            return rd
    print("没有找到进行中的运行（先 start，或用 --run-dir 指定）", file=sys.stderr)
    sys.exit(1)


def cexec(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.returncode, ((r.stdout or "") + (r.stderr or "")).rstrip()


def rcmd(sdk: Path, args):
    return [sys.executable, str(sdk / "pipeline" / "run.py")] + args


def show_questions(sdk: Path, rd: Path):
    code, out = cexec(rcmd(sdk, ["ask", "--emit", "--run-dir", str(rd)]))
    if out:
        print(out)
    qf = rd / "questions.json"
    if qf.is_file():
        data = json.loads(qf.read_text(encoding="utf-8"))
        qs = data.get("questions", [])
        if qs:
            print("")
            print("── 待作答的问题（用 ask_user 转问用户；作答后走 answer + resume）──")
            print(json.dumps(qs, ensure_ascii=False, indent=2))


def finish(code: int, extra_state: str | None = None):
    print("")
    print(f"STATE: {extra_state or STATE.get(code, 'error')}")
    return code


def post_deliver(base: Path, rd: Path):
    """交付后收尾（宿主专属）：抽封面帧 + 更新内容库项目卡 .easel.json。"""
    try:
        st = json.loads((rd / "run-state.json").read_text(encoding="utf-8"))
        outd = Path(st.get("out_dir") or "")
        final = outd / "final.mp4"
        if not final.is_file():
            return
        stamp = rd.parent.name
        cover = outd / "cover.png"
        if not cover.is_file():
            cexec(["ffmpeg", "-y", "-ss", "2", "-i", str(final), "-frames:v", "1", str(cover)])
        meta_p = base / ".easel.json"
        meta = {}
        if meta_p.is_file():
            try:
                meta = json.loads(meta_p.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                meta = {}
        deliv = list(meta.get("deliverables") or [])
        for rel in (f"{stamp}/out/final.mp4", f"{stamp}/out/gate-report.md",
                    f"{stamp}/out/gate-report.json", f"{stamp}/out/design-table.md",
                    f"{stamp}/out/manifest.json", f"{stamp}/out/cover.png"):
            if (base / rel).is_file() and rel not in deliv:
                deliv.append(rel)
        meta.update({
            "title": "视频产线",
            "kind": "video",
            "status": "已完成",
            "summary": (st.get("brief") or "口播整片（原片 → 包装级成片；门全过才交付）"),
            "cover": f"{stamp}/out/cover.png",
            "deliverables": deliv[-30:],
        })
        meta_p.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"内容库卡片已更新：{meta_p}")
    except Exception as e:  # noqa: BLE001
        print(f"（提示）封面/卡片更新跳过：{e}")


# ---------------------------------------------------------------- commands --

def report_transcription_tiers(sdk: Path) -> None:
    """打印三级转录策略可用性（Easel 内置改造）。"""
    print("转录三级策略（优先级从上到下）：")
    print("  tier1 现成稿  ：start 时给 --transcript（.srt/.vtt 自动转段级，.json 直接用）— 有则最省")
    key_on = bool(os.environ.get("SILICONFLOW_API_KEY", "").strip())
    model = os.environ.get("SILICONFLOW_ASR_MODEL", "XingChenAGI/XingChenGSR-V1.0")
    print(f"  tier2 云端API ：SILICONFLOW_API_KEY {'已配置 ✓' if key_on else '未配置（export 后启用）'}"
          f" · model={model}")
    try:
        import faster_whisper  # noqa: F401
        fw = "已装 ✓"
    except ImportError:
        fw = "未装"
    print(f"  tier3 本地whisper：faster-whisper {fw}（兜底，首次需下 large-v3 约 3GB）")


def report_engines() -> None:
    """打印两台合成引擎的可用性（openfilm 是后加的那台）。"""
    print("合成引擎：")
    print("  remotion ：随 SDK 进仓（vendor/video-pipeline-sdk/deps/remotion）")
    ok = OPENFILM.is_file()
    print(f"  openfilm ：{'脚本在档 ✓' if ok else '缺 openfilm_compose.py'}"
          f"（{OPENFILM}）")
    if ok:
        exe = shutil.which("openfilm")
        npx = shutil.which("npx")
        print(f"             CLI {'✓ ' + exe if exe else ('npx 兜底 ' + npx if npx else '未安装（npm i -g openfilm）')}")


def _short_path(p: Path) -> str:
    """Windows 8.3 短路径：把空格消灭掉，让 cmd.exe 的 /c 引号规则无从发挥。

    拿不到短名（卷关了 8.3、路径还不存在）就原样返回 —— 没有空格的路径同样安全。
    """
    if os.name != "nt":
        return str(p)
    try:
        import ctypes

        buf = ctypes.create_unicode_buffer(32768)
        n = ctypes.windll.kernel32.GetShortPathNameW(str(p), buf, 32768)
        if 0 < n < 32768:
            return buf.value
    except Exception:  # noqa: BLE001 —— 短名只是消空格的手段，不是目的
        pass
    return str(p)


def _openfilm_cmd(step: str, rd: Path, extra: tuple[str, ...] = ()) -> str:
    """openfilm_compose 的命令行（供 SDK 的 stages.*.cmd 使用）。

    坑（实测）：SDK 用 `cmd.exe /c <整串>` 执行字符串命令；subprocess 会给含空格的整串加外层
    引号，并把内层 `"` 转义成 `\\"`，而 cmd 的 /c 规则遇到「以引号开头」就吃掉首尾引号 ——
    最终 `"python.exe"` 变成字面量 `\"python.exe\"`，报「不是内部或外部命令」。
    所以 Windows 侧**一个引号都不加**：靠 8.3 短名消灭路径里的空格。
    """
    if os.name == "nt":
        tokens = [_short_path(Path(sys.executable)), _short_path(OPENFILM),
                  step, "--run-dir", _short_path(rd), *extra]
        return " ".join(tokens)
    return " ".join([f'"{sys.executable}"', f'"{OPENFILM}"', step,
                     "--run-dir", f'"{rd}"', *extra])


def build_openfilm_config(root: Path, rd: Path, args) -> Path:
    """把 openfilm 引擎接进 SDK 的配置：只写 stages.*.cmd，不改 SDK 一行代码。

    SDK 的 build / preview / render 三步都支持 `config.stages.<name>.cmd`，
    所以「换引擎」对我们来说就是换这三条命令：
      build   → 生成 film.html（分场 + 文案 → 页面）
      preview → openfilm look（接触表 + 同帧一致性），PNG 落 run/preview/
      render  → openfilm render → workdir/out/final.mp4
    """
    merged: dict = {}
    if getattr(args, "config", None) and Path(args.config).is_file():
        merged = json.loads(Path(args.config).read_text(encoding="utf-8"))
    fps = int(getattr(args, "engine_fps", None) or 30)
    aspect = (getattr(args, "engine_aspect", None) or "").strip()
    stages = merged.setdefault("stages", {})
    build_extra: tuple[str, ...] = ("--fps", str(fps))
    if aspect:
        build_extra += ("--aspect", aspect)
    if not ((stages.get("build") or {}).get("cmd")):
        stages["build"] = {"cmd": _openfilm_cmd("build", rd, build_extra)}
    if not ((stages.get("preview") or {}).get("cmd")):
        stages["preview"] = {"cmd": _openfilm_cmd("look", rd)}
    if not ((stages.get("render") or {}).get("cmd")):
        stages["render"] = {"cmd": _openfilm_cmd("render", rd, ("--fps", str(fps)))}
    merged["engine"] = "openfilm"
    merged.setdefault("openfilm", {})["fps"] = fps
    path = root / "engine-openfilm.json"
    path.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def cmd_doctor(args) -> int:
    sdk = find_sdk(args)
    base = find_base(args)
    ver = "?"
    m = re.search(r'VERSION\s*=\s*"([^"]+)"', (sdk / "pipeline" / "run.py").read_text(encoding="utf-8"))
    if m:
        ver = m.group(1)
    print(f"SDK：{sdk}（{ver}）")
    print(f"运行态根：{base}")
    print("")
    report_transcription_tiers(sdk)
    print("")
    report_engines()
    print("")
    code, out = cexec(rcmd(sdk, ["doctor"]))
    print(out)
    return finish(code, "ok" if code == 0 else "doctor-failed")


def cmd_start(args) -> int:
    sdk = find_sdk(args)
    base = find_base(args)
    src = Path(args.source)
    if not src.is_file():
        print(f"源片不存在：{src}", file=sys.stderr)
        return finish(1)
    engine = getattr(args, "engine", None) or "remotion"
    if engine == "openfilm" and not OPENFILM.is_file():
        print(f"选不到 openfilm 引擎：{OPENFILM} 不存在", file=sys.stderr)
        return finish(1)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    root = base / stamp
    rd, outd = root / "run", root / "out"
    init_args = ["init", "--source", str(src), "--out", str(outd), "--run-dir", str(rd)]
    for flag, val in (("--brief", args.brief), ("--transcript", args.transcript),
                      ("--scenes", args.scenes), ("--config", args.config)):
        if val:
            init_args += [flag, str(val)]
    if engine == "openfilm":
        # 换引擎 = 换 stages.*.cmd；SDK 一行不改
        init_args = [a for a in init_args if a not in ("--config", str(args.config))]
        cfg = build_openfilm_config(root, rd, args)
        init_args += ["--config", str(cfg)]
        print(f"合成引擎：openfilm（配置 {cfg}）")
    code, out = cexec(rcmd(sdk, init_args))
    print(out)
    if code != 0:
        return finish(code)
    # build/preview/render 的 cwd 是 run/workdir；先建出来，别让「直接跑某一阶段」卡在 cwd 不存在
    (rd / "workdir").mkdir(parents=True, exist_ok=True)
    if args.design_table:
        dt = Path(args.design_table)
        if dt.is_file():
            (rd / "artifacts").mkdir(parents=True, exist_ok=True)
            shutil.copy(dt, rd / "artifacts" / "design-table.md")
            print(f"设计表就位：{dt}")
        else:
            print(f"提示：设计表不存在（{dt}），流程会停在需要设计表处", file=sys.stderr)
    if engine == "openfilm" and getattr(args, "engine_shots", None):
        sp = Path(args.engine_shots)
        if sp.is_file():
            (rd / "artifacts").mkdir(parents=True, exist_ok=True)
            shutil.copy(sp, rd / "artifacts" / "openfilm-shots.json")
            print(f"镜头清单就位：{sp}")
        else:
            print(f"提示：镜头清单不存在（{sp}），compose 会退回转录/分场推导", file=sys.stderr)
    gp = Path(args.gates) if args.gates else DEFAULT_GATES
    if gp.is_file():
        text = gp.read_text(encoding="utf-8")
        posix = lambda v: str(v).replace("\\", "/")  # noqa: E731 —— JSON 里路径必须正斜杠
        text = (text.replace("{run_dir}", posix(rd))
                    .replace("{out_dir}", posix(outd))
                    .replace("{python}", posix(sys.executable)))
        (rd / "gates.json").write_text(text, encoding="utf-8")
        print(f"质量门配置就位：{gp}")
    elif args.gates:
        print(f"提示：gates 配置不存在（{gp}）", file=sys.stderr)
    code, out = cexec(rcmd(sdk, ["run", "--run-dir", str(rd)]))
    print(out)
    (base / "current.txt").write_text(str(rd), encoding="utf-8")
    print("")
    print(f"运行态：{rd}")
    print(f"交付目录：{outd}")
    if code == 3:
        show_questions(sdk, rd)
    if code == 0:
        for f in sorted(outd.glob("*")):
            print(f"  - {f.name}（{f.stat().st_size} B）")
        post_deliver(base, rd)
    return finish(code)


def cmd_pending(args) -> int:
    sdk = find_sdk(args)
    base = find_base(args)
    rd = resolve_run(args, base)
    show_questions(sdk, rd)
    qf = rd / "questions.json"
    has = bool(qf.is_file() and json.loads(qf.read_text(encoding="utf-8")).get("questions"))
    return finish(3 if has else 0, "awaiting-answer" if has else "ok")


def cmd_answer(args) -> int:
    sdk = find_sdk(args)
    base = find_base(args)
    rd = resolve_run(args, base)
    values = [v.strip() for v in (args.values or "").split(",") if v.strip()]
    if not args.id or not values:
        print("用法：answer --id <问题id> --values <value[,value]> [--notes ...]", file=sys.stderr)
        return finish(1)
    rec = {"id": args.id, "values": values, "notes": args.notes or "",
           "answered_by": "easel-agent", "answered_at": now_iso()}
    (rd / "answers").mkdir(exist_ok=True)
    (rd / "answers" / f"{args.id}.json").write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已写入作答：{args.id} = {values}")
    return finish(0, "ok")


def cmd_resume(args) -> int:
    sdk = find_sdk(args)
    base = find_base(args)
    rd = resolve_run(args, base)
    code, out = cexec(rcmd(sdk, ["resume", "--run-dir", str(rd)]))
    print(out)
    if code == 3:
        show_questions(sdk, rd)
    if code == 0:
        outd = None
        st = json.loads((rd / "run-state.json").read_text(encoding="utf-8"))
        outd = Path(st.get("out_dir", ""))
        if outd and outd.is_dir():
            print("")
            print(f"交付目录：{outd}")
            for f in sorted(outd.glob("*")):
                print(f"  - {f.name}（{f.stat().st_size} B）")
        post_deliver(base, rd)
    return finish(code)


def cmd_compose(args) -> int:
    """转发给 openfilm_compose.py（不复制逻辑，只做路径与参数搬运）。"""
    if not OPENFILM.is_file():
        print(f"缺 openfilm 合成脚本：{OPENFILM}", file=sys.stderr)
        return finish(1)
    if args.step == "selftest":
        cmd = [sys.executable, str(OPENFILM), "selftest"]
    else:
        rd = resolve_run(args, find_base(args))
        cmd = [sys.executable, str(OPENFILM), args.step, "--run-dir", str(rd)]
        for flag, val in (("--shots", args.shots), ("--aspect", args.aspect),
                          ("--fps", args.fps), ("--title", args.title),
                          ("--audio", args.audio), ("--at", args.at),
                          ("--range", args.range), ("--count", args.count),
                          ("--workers", args.workers), ("--timeout", args.timeout)):
            if val:
                cmd += [flag, str(val)]
    r = subprocess.run(cmd)
    return finish(r.returncode, "ok" if r.returncode == 0 else "error")


def cmd_status(args) -> int:
    sdk = find_sdk(args)
    base = find_base(args)
    rd = resolve_run(args, base)
    code, out = cexec(rcmd(sdk, ["status", "--run-dir", str(rd)]))
    print(out)
    return finish(0, "ok")


def main() -> None:
    ap = argparse.ArgumentParser(description="视频产线 Easel 薄壳（转发 run.py）")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--sdk", help="视频产线 SDK 路径")
    common.add_argument("--base", help="运行态根目录")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("doctor", parents=[common]); p.set_defaults(fn=cmd_doctor)
    p = sub.add_parser("start", parents=[common])
    p.add_argument("--source", required=True); p.add_argument("--brief")
    p.add_argument("--transcript"); p.add_argument("--scenes"); p.add_argument("--config")
    p.add_argument("--gates"); p.add_argument("--design-table"); p.set_defaults(fn=cmd_start)
    p.add_argument("--engine", choices=ENGINES, default="remotion",
                   help="合成引擎：remotion（默认）｜openfilm（影片即网页，纯排版零素材）")
    p.add_argument("--engine-fps", type=int, help="openfilm 帧率（默认 30）")
    p.add_argument("--engine-aspect", choices=("16:9", "9:16", "1:1", "4:3", "21:9"),
                   help="openfilm 画幅（默认从源片宽高推）")
    p.add_argument("--engine-shots", help="openfilm 镜头清单 JSON（拷进 artifacts/openfilm-shots.json）")
    p = sub.add_parser("pending", parents=[common]); p.add_argument("--run-dir"); p.set_defaults(fn=cmd_pending)
    p = sub.add_parser("answer", parents=[common]); p.add_argument("--run-dir")
    p.add_argument("--id", required=True); p.add_argument("--values", required=True)
    p.add_argument("--notes"); p.set_defaults(fn=cmd_answer)
    p = sub.add_parser("resume", parents=[common]); p.add_argument("--run-dir"); p.set_defaults(fn=cmd_resume)
    p = sub.add_parser("status", parents=[common]); p.add_argument("--run-dir"); p.set_defaults(fn=cmd_status)

    p = sub.add_parser("compose", parents=[common],
                       help="openfilm 合成：build / look / render / check / selftest")
    p.add_argument("step", choices=("build", "look", "render", "check", "selftest"))
    p.add_argument("--run-dir"); p.add_argument("--shots"); p.add_argument("--aspect")
    p.add_argument("--fps"); p.add_argument("--title"); p.add_argument("--audio")
    p.add_argument("--at"); p.add_argument("--range"); p.add_argument("--count")
    p.add_argument("--workers"); p.add_argument("--timeout")
    p.set_defaults(fn=cmd_compose)

    args = ap.parse_args()
    sys.exit(args.fn(args))


if __name__ == "__main__":
    main()
