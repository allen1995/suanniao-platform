#!/usr/bin/env python
"""重构进度看板 · 采集器

从仓库真实状态探测 14 个里程碑的证据，生成：
  docs/progress/status.json   机器可读
  docs/progress/board.html    单文件看板（数据内联，双击即可打开）

用法：
  python scripts/progress/collect.py

说明：
- 里程碑清单从 docs/重构方案-蒜鸟自媒体平台-v3-20261207.md §6 解析，不在这里重复维护。
- 每项的完成度 = 验收证据里通过的条数占比。todo / doing / done 三态由证据决定，
  不看 commit message 怎么说 —— commit 写了「M1」但验收项没过，就显示「进行中」。
- 探测是启发式的，只用来回答「这块有没有动过」，最终验收仍以方案里的验收列文字为准。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PLAN = ROOT / "docs" / "重构方案-蒜鸟自媒体平台-v3-20261207.md"
OUT = ROOT / "docs" / "progress"

# 允许出现上游机构名的位置（合规署名 + 内部说明文档）
ATTRIBUTION_OK = {"README.md", "README_EN.md", "NOTICE", "CHANGELOG.md", "LICENSE"}
ATTRIBUTION_DIR_OK = {"docs"}


# ---------------------------------------------------------------- 基础工具
def git(*args: str) -> str:
    # git 不一定在 PATH 里（Windows 上从 IDE/受限终端起脚本时常见）。
    # 先用 PATH，再退到 GIT_EXE 环境变量或常见安装位置，都没有就返回空串，
    # 看板照常出，只是 commit/branch 显示 —。
    exe = shutil.which("git")
    if not exe:
        for cand in (os.environ.get("GIT_EXE"),
                     r"D:\software\Git\cmd\git.exe",
                     r"C:\Program Files\Git\cmd\git.exe"):
            if cand and Path(cand).is_file():
                exe = cand
                break
    if not exe:
        return ""
    try:
        r = subprocess.run(
            [exe, *args], cwd=str(ROOT), capture_output=True, text=True,
            encoding="utf-8", errors="replace",
        )
        return r.stdout.strip() if r.returncode == 0 else ""
    except OSError:
        return ""


def read(rel: str) -> str:
    p = ROOT / rel
    if not p.exists():
        return ""
    try:
        return p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def ev(label: str, value: str, ok: bool, note: str = "") -> dict:
    return {"label": label, "value": value, "ok": ok, "note": note}


def exists_ev(rel: str, label: str) -> dict:
    p = ROOT / rel
    return ev(label, "就位" if p.exists() else "缺失", p.exists(), rel)


def has_text_ev(rel: str, needles: list[str], label: str) -> dict:
    s = read(rel)
    hit = [n for n in needles if n and n in s]
    return ev(label, f"命中 {hit[0]}" if hit else "未命中", bool(hit), rel)


def count_ev(rel_glob: str, label: str, target: int) -> dict:
    n = len(list(ROOT.glob(rel_glob)))
    return ev(label, f"{n}/{target}", n >= target, rel_glob)


# ---------------------------------------------------------------- 解析方案
def parse_plan() -> list[dict]:
    if not PLAN.exists():
        sys.exit(f"找不到方案文档：{PLAN}")
    txt = PLAN.read_text(encoding="utf-8")
    if "## 6. 阶段计划 v3" not in txt:
        sys.exit("方案文档里找不到 §6 阶段计划")
    sec = txt.split("## 6. 阶段计划 v3", 1)[1].split("## 7.", 1)[0]

    out = []
    for line in sec.splitlines():
        line = line.strip()
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) != 4 or not re.fullmatch(r"\*\*M\d+\*\*", cells[0]):
            continue
        try:
            days = float(cells[3].rstrip("dD"))
        except ValueError:
            days = 0.0
        out.append({
            "code": re.sub(r"\*+", "", cells[0]),
            "scope": cells[1].replace("**", ""),
            "accept": cells[2].replace("**", ""),
            "days": days,
        })
    if len(out) != 15:  # M0…M14
        print(f"[警告] 解析出 {len(out)} 个里程碑，预期 15（M0–M14）", file=sys.stderr)
    return out


# ---------------------------------------------------------------- 基线（M0/M1 共用）
def baseline_info() -> dict:
    base = ROOT / "docs" / "refactor-baseline"
    shots = sorted(p.name for p in base.glob("*.png"))
    txt = read("docs/refactor-baseline/pytest-baseline.txt")
    m = None
    for line in txt.splitlines():
        if "passed" in line and "failed" in line:
            m = line.strip("= ")
    counts = {}
    if m:
        for k in ("failed", "passed", "skipped", "error", "errors"):
            mm = re.search(rf"(\d+) {k}", m)
            if mm:
                counts[k.rstrip("s")] = int(mm.group(1))
    return {"shots": shots, "pytest_line": m or "", "counts": counts}


# ---------------------------------------------------------------- 各里程碑探测
def probe_m0() -> list[dict]:
    b = baseline_info()
    c = b["counts"]
    brief = " / ".join(
        f"{c[k]} {v}" for k, v in (("failed", "失败"), ("passed", "通过"), ("skipped", "跳过"), ("error", "错误"))
        if k in c) or "未解析"
    return [
        ev("6 页基线截图", f"{len(b['shots'])}/6", len(b["shots"]) >= 6, "docs/refactor-baseline/*.png"),
        ev("pytest 基线落盘", "就位" if b["pytest_line"] else "缺失", bool(b["pytest_line"]), brief),
        exists_ev("docs/refactor-baseline/README.md", "基线报告 README"),
    ]


def probe_m1() -> list[dict]:
    # 只数「成片」目录。motion/ 下的 mp4 是动效素材库的录制样本与渲染产物，
    # 受 motion/catalog/ 索引管辖，不适用 §8 决策 #4 的成片外置规则。
    # 详见 docs/重构方案…v3 §6 表下「M1 验收口径修订」。
    tracked_mp4 = [x for x in git("ls-files", "assets/sn/videos/*.mp4").splitlines() if x.strip()]
    vroot = ROOT / "assets/sn/videos"
    subdirs = [d for d in ("full", "preview", "thumbnails") if (vroot / d).is_dir()]
    thumbs = len(list((vroot / "thumbnails").glob("*"))) if (vroot / "thumbnails").is_dir() else 0
    ignore = read(".gitignore")

    residues = []
    # 模式串用拼接，避免本文件自身成为命中项（否则检测器会把自己算作残留）
    marks = ("ZJU" + "-REAL", "ZJU" + "_REAL")
    # 只看代码与技能：M1-1 的验收口径就是「skills/ 内无机构名」，docs/ 里引用上游
    # 出处（方案沿革、基线报告）属合规署名，不该把里程碑顶回红。
    for f in git("grep", "-l", "-e", marks[0], "-e", marks[1],
                 "--", "skills", "web", "easel").splitlines():
        f = f.strip()
        if not f:
            continue
        name = Path(f).name
        top = Path(f).parts[0] if len(Path(f).parts) > 1 else ""
        if name in ATTRIBUTION_OK or top in ATTRIBUTION_DIR_OK:
            continue
        residues.append(f)

    return [
        ev("成片原件在 Git 内", f"{len(tracked_mp4)}（目标 0）", not tracked_mp4,
           ", ".join(tracked_mp4[:3]) + (" …" if len(tracked_mp4) > 3 else "") if tracked_mp4 else "assets/sn/videos/ 内无原件；motion/ 的样本不计入"),
        ev("视频资产目录", f"{len(subdirs)}/3 子目录 · {thumbs} 张封面",
           len(subdirs) == 3, "full / preview / thumbnails（原件本地，不进 Git）"),
        ev("mp4 已 gitignore", "有规则" if "assets/sn/videos" in ignore else "缺规则",
           "assets/sn/videos" in ignore, ".gitignore 第 51–54 行"),
        ev("机构名残留（非署名）", f"{len(residues)} 处", not residues,
           ", ".join(residues[:3]) + (" …" if len(residues) > 3 else "") if residues else "仅署名处出现，合规"),
        exists_ev("NOTICE", "NOTICE 文件"),
    ]


def probe_m2() -> list[dict]:
    tokens = read("web/frontend/src/styles/tokens.css")
    # 只数「完整配色块」。文件里 `[data-theme]` 开头的块共 12 个，其中 5 个是
    # 无障碍修正（只重声明几条 on-*），按块头计数会虚报成 12 套。
    # 完整配色块每条都有 ~47 个 --sn- 声明，用这个阈值把它们挑出来。
    full_blocks = 0
    for body in re.split(r"^\[data-theme[^{]*\{", tokens, flags=re.M)[1:]:
        if len(re.findall(r"--sn-[a-z0-9-]+\s*:", body.split("}")[0])) >= 40:
            full_blocks += 1
    comp_dir = ROOT / "web/frontend/src/ui/components"
    ui = sorted(comp_dir.glob("*.tsx")) if comp_dir.is_dir() else []
    pkg = read("web/frontend/package.json")
    # M2 的验收原文还有两条，早先的探测器漏掉了，导致 M2 会被误判成完成：
    # ①「组件 demo 页含 3D 卡与 3D 字样例」②「tilt 在 >24 张时自动关」。
    # ②靠 useTilt 的 TILT_CARD_LIMIT 实现，探它是否仍是 24 且被 motion.ts 采用。
    demo = read("web/frontend/src/ui/KitPage.tsx")
    tilt_lim = re.search(r"TILT_CARD_LIMIT\s*=\s*(\d+)", read("web/frontend/src/ui/useTilt.ts") + read("web/frontend/src/ui/motion.ts"))
    text3d = (ROOT / "web/frontend/src/ui/Text3D.tsx").is_file()
    has_3d_text = text3d and "Text3D" in demo
    has_tilt_demo = re.search(r"\btilt(?:\s|=|>|/)", demo) is not None
    return [
        ev("tokens.css", f"{len(tokens.splitlines())} 行 / {full_blocks} 套配色", full_blocks >= 7,
           "01 + 02×5 配色 + 03；另有 5 个无障碍修正块，不计入"),
        exists_ev("web/frontend/src/styles/base.css", "base.css"),
        ev("原子组件", f"{len(ui)}/12", len(ui) >= 12,
           ", ".join(p.name for p in ui) if ui else "web/frontend/src/ui/components/*.tsx"),
        ev("gsap 依赖", "已装" if '"gsap"' in pkg else "未装", '"gsap"' in pkg, "npm i gsap @gsap/react"),
        exists_ev("web/frontend/src/ui/motion.ts", "motion.ts"),
        exists_ev("scripts/tokens/check_tokens.py", "check_tokens.py"),
        ev("3D 字样例", "有（Text3D + demo 页引用）" if has_3d_text else "缺",
           has_3d_text, "方案 §1.7：A 挤出式 / B Z 轴分层，不做 WebGL"),
        ev("tilt 演示", "demo 页有 tilt 卡" if has_tilt_demo else "缺",
           has_tilt_demo, "Card 的 tilt 能力位需在 demo 页可见"),
        ev("tilt 全局上限", f"{tilt_lim.group(1) if tilt_lim else '未找到'} 张", bool(tilt_lim) and tilt_lim.group(1) == "24",
           "超过即全部自动关，防止一屏几十张卡同时算 transform"),
    ]


def probe_m3() -> list[dict]:
    return [
        has_text_ev("web/frontend/src/components/DashboardPage.tsx", ["账户脉搏", "Pulse", "pulse"], "总览含账户脉搏"),
        ev("首屏 4 个账户指标", "未验证", False, "需真机核对，脚本无法判定"),
    ]


def probe_m4() -> list[dict]:
    return [
        exists_ev("_data/accounts", "账户快照目录 _data/accounts"),
        has_text_ev("web/frontend/src/components/AccountsPage.tsx", ["snapshot", "快照"], "AccountsPage 接快照层"),
    ]


def probe_m5() -> list[dict]:
    return [
        has_text_ev("web/frontend/src/components/IdeasPage.tsx", ["七维", "评分", "score"], "选题页含七维评分"),
    ]


def probe_m6() -> list[dict]:
    return [
        has_text_ev("web/frontend/src/components/PublishPage.tsx", ["检查清单", "红绿灯", "checklist"], "发布中心检查清单"),
    ]


def probe_m7() -> list[dict]:
    # 落盘路径以 easel/integrations/douyin_cli.py 的 DEFAULT_WORKS_DIR 为准：
    # outputs/_data/works/douyin。早先按 _data/works/douyin 探测，路径少一层 outputs，
    # 无论跑没跑过都是红的。
    return [
        exists_ev("easel/integrations/douyin_cli.py", "抖音 CLI 封装模块"),
        exists_ev("tests/test_douyin_cli.py", "抖音 CLI 单测"),
        exists_ev("outputs/_data/works/douyin", "抖音作品落盘目录"),
    ]


def probe_m8() -> list[dict]:
    return [
        exists_ev("easel/lead", "获客后端模块 easel/lead"),
        exists_ev("web/lead.py", "获客路由 web/lead.py"),
        has_text_ev("web/app.py", ["lead"], "路由已挂载到 web/app.py"),
        exists_ev("outputs/_leads", "获客数据目录 outputs/_leads"),
    ]


def probe_m9() -> list[dict]:
    return [
        count_ev("web/frontend/src/components/Leads*.tsx", "获客前端页面", 1),
    ]


def probe_m10() -> list[dict]:
    return [
        exists_ev("easel/snapshots", "统一快照层 easel/snapshots"),
        exists_ev("tests/test_snapshots.py", "快照层单测"),
        exists_ev("outputs/_data/works", "统一作品快照目录"),
    ]


def probe_m11() -> list[dict]:
    # 注意：manifest.json 是 M1 的资产规则产出，不能当作 M11「成片墙」完成的证据。
    # M11 只看前端有没有真的把墙做出来。
    wall = [p.name for p in (ROOT / "web/frontend/src/components").glob("*.tsx")
            if any(k in p.name for k in ("Wall", "Film", "Video", "Reel"))]
    return [
        ev("成片墙组件", "、".join(wall) if wall else "无", bool(wall), "web/frontend/src/components/*Wall|Film|Video*.tsx"),
        has_text_ev("web/frontend/src/components/DashboardPage.tsx", ["最近成片"], "总览页最近成片区"),
    ]


def probe_m12() -> list[dict]:
    return [
        exists_ev("easel/replicate", "一键复刻模块"),
    ]


def probe_m13() -> list[dict]:
    css = ROOT / "web/frontend/src/styles/index.css"
    legacy = ROOT / "web/frontend/src/styles/legacy.css"
    lines = len(read("web/frontend/src/styles/index.css").splitlines())
    return [
        ev("legacy 样式行数", f"{lines} 行" if css.exists() else ("已改名 legacy.css" if legacy.exists() else "已归零"),
           not css.exists(), "M13 目标：index.css 归零"),
        ev("未替换的页面组件", f"{len(list((ROOT / 'web/frontend/src/components').glob('*.tsx')))} 个",
           False, "逐页替换中，脚本只数总量不判完成"),
    ]


def probe_m14() -> list[dict]:
    pkg = read("web/frontend/package.json")
    name = ""
    try:
        name = json.loads(pkg).get("name", "")
    except Exception:
        pass
    return [
        ev("前端包名", name or "未知", name == "sn", "M14 目标：包名改 sn"),
    ]


PROBES = {
    "M0": probe_m0, "M1": probe_m1, "M2": probe_m2, "M3": probe_m3,
    "M4": probe_m4, "M5": probe_m5, "M6": probe_m6, "M7": probe_m7,
    "M8": probe_m8, "M9": probe_m9, "M10": probe_m10, "M11": probe_m11,
    "M12": probe_m12, "M13": probe_m13, "M14": probe_m14,
}


# ---------------------------------------------------------------- M2 五步骤（当前焦点）
def m2_steps() -> list[dict]:
    tokens = read("web/frontend/src/styles/tokens.css")
    pkg = read("web/frontend/package.json")
    ui = list((ROOT / "web/frontend/src/ui").glob("*.tsx")) if (ROOT / "web/frontend/src/ui").exists() else []
    n_theme = len({m for m in re.findall(r"^\[data-theme[^\n{]*", tokens, re.M)})
    # 色值数以第一套（01）为准：无障碍修正块会额外覆盖少量 on-* 值，不能混算
    first_block = re.search(r'(?m)^\[data-theme="01"\]\s*\{\n(.*?)\n\}', tokens, re.S)
    n_color = len(re.findall(r"--sn-(?!fx-)[a-z][\w-]*:\s*#", first_block.group(1))) if first_block else 0
    steps = [
        ("1", "tokens 抽取", ["--sn-background", "--sn-on-surface", "--sn-surface-container-high"],
         f"{len(tokens.splitlines())} 行 · {n_theme} 套配色 · {n_color} 色/套"),
        ("2", "base.css + 接 Tailwind", [], "色板指向 var(--sn-*)，旧 index.css 降级 legacy.css"),
        ("3", "12 个原子组件", [], "标记从 Stitch 页搬进 JSX，不重画"),
        ("4", "motion.ts + gsap", [], "极光 Canvas / 聚光灯卡 / 棱镜球 / 准星场 / 侘寂颗粒"),
        ("5", "check_tokens.py + /__kit", [], "CI 拦裸 hex；全主题全配色试色"),
    ]
    out = []
    for no, name, needles, note in steps:
        if no == "1":
            done = all(n in tokens for n in needles)
        elif no == "2":
            done = (ROOT / "web/frontend/src/styles/base.css").exists()
        elif no == "3":
            done = len(ui) >= 12
        elif no == "4":
            done = (ROOT / "web/frontend/src/ui/motion.ts").exists() and '"gsap"' in pkg
        else:
            done = (ROOT / "scripts/tokens/check_tokens.py").exists()
        out.append({"no": no, "name": name, "done": done, "note": note})
    return out


# ---------------------------------------------------------------- 风险
def risks(ms: list[dict], base: dict, focus_code: str = "") -> list[dict]:
    """未通过项。当前焦点里程碑的已在右侧「焦点」面板逐条列出，这里不重复。"""
    out = []
    for m in ms:
        # 只列「进行中」的未通过项：未开始的里程碑本来就全未通过，列出来只是噪音。
        # 焦点里程碑的已在右侧「焦点」面板逐条展开，这里不重复。
        if m["status"] != "doing" or m["code"] == focus_code:
            continue
        for e in m["evidence"]:
            if not e["ok"]:
                note = e["note"]
                if note and note.count(", ") > 1:
                    note = ", ".join(note.split(", ")[:2]) + " …"
                out.append({"code": m["code"], "text": f"{e['label']} → {e['value']}", "note": note})

    c = base["counts"]
    if c.get("failed") or c.get("error"):
        out.append({
            "code": "M0", "text": f"基线 pytest：{c.get('failed', 0)} 失败 / {c.get('passed', 0)} 通过",
            "note": "重构期间回归判定需对照这份基线，不能直接要求全绿",
        })

    # --no-optional-locks：看板只需要读状态，不需要顺手刷新索引。不加这个，
    # 从脚本里连续调 git status 会留下 0 字节的 .git/index.lock，把后续 git
    # commit 卡在「Another git process seems to be running」。
    dirty = len([x for x in git("--no-optional-locks", "status", "--porcelain").splitlines() if x.strip()])
    if dirty:
        out.append({"code": "仓库", "text": f"工作区 {dirty} 个未提交改动", "note": "推进前先确认改动归属"})
    return out


def focus_block(ms: list[dict] | None = None) -> dict:
    """当前焦点里程碑。

    步骤是否算「完成」以账本为准，不以文件是否存在为准 ——
    文件在但没验收通过（例如 base.css 写完、Tailwind 间距类还失效），
    看板上不能显示成绿勾，否则账本和看板会各说一套。

    焦点不写死 M2：M2 完成后它仍是「焦点」就失去意义了。改为按里程碑状态
    取第一个 doing（没有则第一个 todo），步骤取该里程碑在账本里的点。
    M2 有方案文档里的步骤分解，优先用它；其它里程碑只有账本点。
    """
    led = load_ledger()
    by_id = {p.get("id"): p for p in led.get("points", [])}

    m2_done = bool(ms) and all(m["status"] == "done" for m in ms if m["code"] == "M2")
    if m2_done or not ms:
        # 选下一个要做的里程碑：先 doing，再 todo，按阶段顺序。
        # doing 里优先「账本已入库点最多」的那个：M7/M8/M10 只差真实数据产出，
        # 真正在做的是 M13（4 个点已入库、逐页替换还没完），按顺序取会指错。
        doing = [m for m in ms if m["status"] == "doing"]
        target = max(doing, key=lambda m: len([
            p for p in led.get("points", [])
            if p.get("milestone") == m["code"] and p.get("state") == "committed"
        ]), default=None) or next((m for m in ms if m["status"] == "todo"), None)
        if not target:
            return {"code": "", "name": "全部完成", "steps": []}
        pts = sorted((p for p in led.get("points", []) if p.get("milestone") == target["code"]),
                     key=lambda x: x.get("id", ""))
        steps = [{
            "no": p["id"].split("-", 1)[1],
            "name": p.get("name", ""),
            "done": p.get("state") == "committed",
            "state": p.get("state", "todo"),
            "probe_done": None,
        } for p in pts]
        if not steps:
            steps = [{"no": "—", "name": "该里程碑尚无账本点（按探测器结果推进）",
                      "done": target["status"] == "done", "state": target["status"], "probe_done": None}]
        # 账本点全绿但里程碑仍是 doing 时（M13：4 个点都入库，逐页替换还没完），
        # 焦点区不能就这么显示成全绿。把探针里第一条红原样带上，说明还差什么。
        if target["status"] != "done":
            red = next((e for e in target.get("evidence", []) if not e.get("ok")), None)
            if red:
                steps = [*steps, {
                    "no": "—",
                    "name": f"探针未过：{red['label']} → {red['value']}",
                    "done": False,
                    "state": "probe",
                    "probe_done": False,
                }]
        return {"code": target["code"], "name": target.get("scope", ""), "steps": steps}

    steps = m2_steps()
    mapped = set()
    for s in steps:
        s["probe_done"] = s["done"]
        lp = by_id.get("M2-" + s["no"])
        if lp:
            mapped.add(lp["id"])
            s["state"] = lp.get("state", "")
            s["done"] = s["state"] == "committed"
    # 账本里还有计划文档没列的 M2 点（例如 M2-6 从验收原文反推出来的 3D 字样例）。
    # 不带上它们，焦点区会显示 5/5 而里程碑显示 7/9，同一个面板两个数对不上。
    extra = [p for p in led.get("points", [])
             if p.get("milestone") == "M2" and p.get("id") not in mapped]
    for lp in sorted(extra, key=lambda x: x.get("id", "")):
        steps.append({
            "no": lp["id"].split("-", 1)[1],
            "name": lp.get("name", ""),
            "done": lp.get("state") == "committed",
            "state": lp.get("state", ""),
            "probe_done": None,
        })
    return {"code": "M2", "name": "视觉基建", "steps": steps}


# ---------------------------------------------------------------- 验收账本
LEDGER = ROOT / "docs/progress/ledger.json"


def load_ledger() -> dict:
    if not LEDGER.exists():
        return {"version": 0, "waivers": [], "points": []}
    try:
        d = json.loads(LEDGER.read_text(encoding="utf-8"))
    except Exception as exc:  # 账本坏掉不能拖垮看板
        print(f"[警告] ledger.json 解析失败：{exc}", file=sys.stderr)
        return {"version": 0, "waivers": [], "points": []}
    d.setdefault("points", [])
    d.setdefault("waivers", [])
    return d


# ---------------------------------------------------------------- 汇总
def build() -> dict:
    ms = parse_plan()
    base = baseline_info()
    led = load_ledger()
    pts_by_ms: dict[str, list[dict]] = {}
    for p in led.get("points", []):
        pts_by_ms.setdefault(p.get("milestone", ""), []).append(p)
    for m in ms:
        fn = PROBES.get(m["code"])
        m["evidence"] = fn() if fn else []
        passed = sum(1 for e in m["evidence"] if e["ok"])
        total = len(m["evidence"])
        m["ratio"] = passed / total if total else 0.0
        m["passed"] = passed
        m["total"] = total
        if total and passed == total:
            m["status"] = "done"
        elif passed:
            m["status"] = "doing"
        else:
            m["status"] = "todo"

        # 账本与探测器各管一段：账本记「代码入库并通过验收」，探测器只能看见
        # 「现在机器上有没有那份产物」。两者不一致时不能各说一套，也不能让
        # 账本把状态直接顶成 done——M13 的 4 个点全 committed，但逐页替换本身
        # 没做完。折中：账本全 committed 的里程碑，最低状态抬到 doing，
        # 并在证据里明写运行数据还没产出。
        pts = pts_by_ms.get(m["code"]) or []
        if pts:
            done_pts = sum(1 for p in pts if p.get("state") == "committed")
            all_done = done_pts == len(pts)
            m["ledger"] = {"points": len(pts), "committed": done_pts}
            m["evidence"].append(ev(
                "账本验收", f"{done_pts}/{len(pts)} committed", all_done,
                "docs/progress/ledger.json；本行只反映账本，不代替运行数据探测"))
            m["total"] = len(m["evidence"])
            m["passed"] = sum(1 for e in m["evidence"] if e["ok"])
            m["ratio"] = m["passed"] / m["total"] if m["total"] else 0.0
            if all_done and m["status"] == "todo":
                m["status"] = "doing"

    total_days = sum(m["days"] for m in ms)
    done_days = sum(m["days"] for m in ms if m["status"] == "done")
    doing_days = sum(m["days"] for m in ms if m["status"] == "doing")
    eff = sum(m["days"] * m["ratio"] for m in ms)

    # 方案正文自己写的总估时，用来对照逐项相加是否一致
    stated = 0.0
    mm = re.search(r"总计约\s*([\d.]+)\s*天", PLAN.read_text(encoding="utf-8"))
    if mm:
        stated = float(mm.group(1))

    _fb = focus_block(ms)

    return {
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "branch": git("rev-parse", "--abbrev-ref", "HEAD") or "—",
        "commit": (git("log", "-1", "--pretty=%h %s") or "—"),
        "commits": git("rev-list", "--count", "HEAD") or "?",
        "summary": {
            "total": len(ms),
            "done": sum(1 for m in ms if m["status"] == "done"),
            "doing": sum(1 for m in ms if m["status"] == "doing"),
            "todo": sum(1 for m in ms if m["status"] == "todo"),
            "days_total": total_days,
            "days_plan_stated": stated,
            "days_done": done_days,
            "days_doing": doing_days,
            "days_effective": round(eff, 2),
        },
        "milestones": ms,
        "focus": _fb,
        "ledger": load_ledger(),
        "risks": risks(ms, base, _fb.get("code", "")),
        "frontend": {
            "pages": len(list((ROOT / "web/frontend/src/components").glob("*.tsx"))),
            "page_lines": sum(len(read(f"web/frontend/src/components/{p.name}").splitlines())
                              for p in (ROOT / "web/frontend/src/components").glob("*.tsx")),
            "legacy_css_lines": len(read("web/frontend/src/styles/legacy.css").splitlines()),
            "token_lines": len(read("web/frontend/src/styles/tokens.css").splitlines()),
        },
    }


# ---------------------------------------------------------------- 渲染
HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>蒜鸟 · 重构进度看板</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Space+Grotesk:wght@400;500;700&family=Inter:wght@400;500;600&family=JetBrains+Mono:wght@400;500;700&display=swap" rel="stylesheet">
<style>
:root{
  --bg:#0F0C29; --surface:#0F0C29;
  --c-low:#1b1835; --c:#1f1c39; --c-high:#292644; --c-highest:#343150;
  --on:#e4dfff; --on-var:#bdc8d1; --outline:#87929a; --outline-var:#3e484f;
  --primary:#8ed5ff; --primary-c:#38bdf8; --secondary:#ffb1c4; --tertiary:#d8c3ff;
  --error:#ffb4ab;
  --f-display:"Space Grotesk",system-ui,-apple-system,"Segoe UI",sans-serif;
  --f-body:"Inter",system-ui,-apple-system,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;
  --f-mono:"JetBrains Mono",ui-monospace,SFMono-Regular,Consolas,monospace;
}
*{box-sizing:border-box}
html,body{margin:0;background:var(--bg);color:var(--on);font-family:var(--f-body);
  -webkit-font-smoothing:antialiased}
body{min-height:100vh;position:relative;overflow-x:hidden}
/* 极光底 */
.aurora{position:fixed;inset:0;z-index:0;pointer-events:none;overflow:hidden}
.aurora i{position:absolute;display:block;border-radius:50%;filter:blur(90px);opacity:.42}
.aurora i:nth-child(1){width:820px;height:820px;left:-220px;top:-320px;
  background:radial-gradient(circle,#38bdf8 0%,transparent 68%)}
.aurora i:nth-child(2){width:700px;height:700px;right:-180px;top:-180px;
  background:radial-gradient(circle,#7c3aed 0%,transparent 70%);opacity:.36}
.aurora i:nth-child(3){width:560px;height:560px;left:34%;top:56%;
  background:radial-gradient(circle,#ffb1c4 0%,transparent 72%);opacity:.16}
.wrap{position:relative;z-index:1;max-width:1440px;margin:0 auto;padding:0 40px 72px}

/* 顶栏 */
.bar{display:flex;align-items:center;gap:16px;height:68px;border-bottom:1px solid var(--outline-var);
  position:sticky;top:0;z-index:20;background:rgba(15,12,41,.72);backdrop-filter:blur(18px)}
.mark{width:26px;height:26px;border-radius:9px;flex:none;
  background:linear-gradient(140deg,var(--primary-c),var(--tertiary));
  box-shadow:0 0 18px rgba(56,189,248,.45)}
.brand{font-family:var(--f-display);font-weight:700;font-size:15px;letter-spacing:.2px}
.brand span{color:var(--outline);font-weight:400;margin-left:8px;font-size:13px;letter-spacing:0}
.bar-meta{margin-left:auto;display:flex;align-items:center;gap:18px;font-family:var(--f-mono);
  font-size:11.5px;color:var(--outline);font-variant-numeric:tabular-nums}
.bar-meta b{color:var(--on-var);font-weight:500}
.chip{display:inline-flex;align-items:center;gap:6px;padding:4px 9px;border-radius:7px;
  border:1px solid var(--outline-var);background:rgba(41,38,68,.5);font-size:11px;color:var(--on-var)}
.dot{display:inline-block;width:6px;height:6px;border-radius:50%;flex:none;vertical-align:middle}

/* hero */
.hero{display:grid;grid-template-columns:1.15fr 1fr;gap:0;margin-top:34px;
  border:1px solid var(--outline-var);border-radius:16px;overflow:hidden;
  background:linear-gradient(180deg,rgba(41,38,68,.52),rgba(31,28,57,.38))}
.hero-l{padding:30px 32px 26px;border-right:1px solid var(--outline-var)}
.hero-r{padding:26px 28px;display:flex;flex-direction:column;justify-content:center;gap:14px}
.eyebrow{font-family:var(--f-mono);font-size:11px;letter-spacing:1.6px;text-transform:uppercase;
  color:var(--primary);margin:0 0 14px}
.nums{display:flex;align-items:baseline;gap:14px;flex-wrap:wrap}
.big{font-family:var(--f-display);font-weight:700;font-size:56px;line-height:1;
  letter-spacing:-2px;font-variant-numeric:tabular-nums;
  background:linear-gradient(120deg,#fff,#8ed5ff 55%,#d8c3ff);
  -webkit-background-clip:text;background-clip:text;color:transparent}
.big em{font-style:normal;font-size:22px;color:var(--on-var);-webkit-text-fill-color:var(--on-var);
  letter-spacing:0;margin-left:2px}
.big-sub{font-size:13px;color:var(--on-var);line-height:1.7;max-width:460px}
.big-sub b{color:var(--on);font-weight:600}
/* 加权进度轨 */
.rail{margin-top:22px;display:flex;gap:3px;height:10px}
.rail i{display:block;border-radius:3px;background:var(--c-highest);position:relative;overflow:hidden}
.rail i.done{background:linear-gradient(90deg,var(--primary-c),#7bd0ff)}
.rail i.doing{background:var(--c-highest)}
.rail i.doing::after{content:"";position:absolute;inset:0;border-radius:3px;
  background:linear-gradient(90deg,var(--tertiary),rgba(216,195,255,.35))}
.rail-legend{display:flex;gap:20px;margin-top:12px;font-size:11px;color:var(--outline);
  font-family:var(--f-mono)}
.rail-legend span{display:inline-flex;align-items:center;gap:7px}

/* 待用印横幅 */
.stamp{display:none;align-items:center;gap:14px;margin-top:18px;padding:14px 18px;
  border-radius:13px;border:1px solid rgba(216,195,255,.5);
  background:linear-gradient(90deg,rgba(216,195,255,.14),rgba(216,195,255,.05));
  cursor:pointer;position:relative;overflow:hidden}
.stamp.on{display:flex}
.stamp::before{content:"";position:absolute;left:0;top:0;bottom:0;width:3px;
  background:var(--tertiary);box-shadow:0 0 14px var(--tertiary)}
.stamp-ic{width:30px;height:30px;border-radius:9px;flex:none;display:grid;place-items:center;
  background:rgba(216,195,255,.18);border:1px solid rgba(216,195,255,.45);
  color:var(--tertiary);font-family:var(--f-mono);font-size:15px;font-weight:700}
.stamp-tx{flex:1;min-width:0}
.stamp-tx b{display:block;font-size:13px;color:var(--on);font-weight:600}
.stamp-tx span{display:block;font-size:11.5px;color:var(--on-var);margin-top:3px;line-height:1.55}
.stamp-go{font-family:var(--f-mono);font-size:11px;color:var(--tertiary);white-space:nowrap;
  border:1px solid rgba(216,195,255,.4);border-radius:7px;padding:6px 10px;
  background:rgba(216,195,255,.08)}

.next{margin-top:20px;padding:12px 15px;border-radius:11px;
  border:1px dashed rgba(142,213,255,.32);background:rgba(56,189,248,.07);
  font-size:12px;color:var(--on-var);line-height:1.6}
.next b{color:var(--primary);font-weight:600}
.next small{display:block;color:var(--outline);font-size:11px;margin-top:4px}

.kv{display:flex;justify-content:space-between;align-items:baseline;gap:12px;
  padding:9px 0;border-bottom:1px dashed rgba(62,72,79,.7)}
.kv:last-child{border-bottom:0}
.kv-k{font-size:12px;color:var(--outline)}
.kv-v{font-family:var(--f-mono);font-size:13px;color:var(--on);font-variant-numeric:tabular-nums}

/* 两栏 */
.cols{display:grid;grid-template-columns:minmax(0,1.42fr) minmax(0,1fr);gap:22px;margin-top:22px}
.sec-h{display:flex;align-items:center;gap:10px;margin:0 0 14px}
.sec-h h2{font-family:var(--f-display);font-size:14px;font-weight:600;letter-spacing:.3px;margin:0}
.sec-h .tail{margin-left:auto;font-family:var(--f-mono);font-size:11px;color:var(--outline)}

/* 里程碑卡 */
.ms{border:1px solid var(--outline-var);border-radius:15px;overflow:hidden;
  background:linear-gradient(180deg,rgba(41,38,68,.42),rgba(31,28,57,.3))}
.ms-row{display:grid;grid-template-columns:56px 1fr auto;gap:14px;align-items:center;
  padding:15px 18px;border-bottom:1px solid rgba(62,72,79,.55);cursor:pointer;
  transition:background .18s ease}
.ms-row:last-child{border-bottom:0}
.ms-row:hover{background:rgba(52,49,80,.42)}
.ms-row.open{background:rgba(52,49,80,.55)}
.code{font-family:var(--f-mono);font-size:12px;font-weight:500;color:var(--outline);
  padding:4px 0;text-align:center;border-radius:7px;border:1px solid transparent}
.ms-row.done .code{color:#0F0C29;background:var(--primary-c);border-color:transparent;font-weight:700}
.ms-row.doing .code{color:var(--tertiary);border-color:rgba(216,195,255,.45);
  background:rgba(216,195,255,.08)}
.ms-name{font-size:13.5px;color:var(--on);line-height:1.5}
.ms-name small{display:block;color:var(--outline);font-size:11.5px;margin-top:3px;
  overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:560px}
.ms-row.open .ms-name small{white-space:normal}
.ms-right{display:flex;align-items:center;gap:12px;font-family:var(--f-mono);font-size:11px;
  color:var(--outline);font-variant-numeric:tabular-nums}
.badge{display:inline-flex;align-items:center;gap:6px;padding:3px 8px;border-radius:6px;
  font-family:var(--f-body);font-size:11px;border:1px solid}
.badge.done{color:var(--primary);border-color:rgba(142,213,255,.4);background:rgba(56,189,248,.1)}
.badge.doing{color:var(--tertiary);border-color:rgba(216,195,255,.38);background:rgba(216,195,255,.08)}
.badge.todo{color:var(--outline);border-color:var(--outline-var);background:rgba(62,72,79,.22)}
.ms-det{display:none;padding:4px 18px 18px 88px;border-bottom:1px solid rgba(62,72,79,.55);
  background:rgba(15,12,41,.34)}
.ms-row.open + .ms-det{display:block}
.acc{font-size:12px;color:var(--on-var);line-height:1.7;margin:10px 0 12px}
.acc b{color:var(--outline);font-weight:500;font-family:var(--f-mono);font-size:11px;
  letter-spacing:.6px;margin-right:6px}
.evs{display:flex;flex-direction:column;gap:6px}
.ev-line{display:grid;grid-template-columns:14px 1fr auto;gap:9px;align-items:start;
  font-size:12px;padding:5px 0}
.ev-line .lb{color:var(--on-var)}
.ev-line .vl{font-family:var(--f-mono);font-size:11.5px;color:var(--on);text-align:right;
  font-variant-numeric:tabular-nums;max-width:300px;white-space:nowrap;overflow:hidden;
  text-overflow:ellipsis;justify-self:end}
.ev-line.fail .vl{color:var(--error)}
.ev-line .nt{grid-column:2/-1;color:var(--outline);font-family:var(--f-mono);font-size:10.5px;
  margin-top:2px}

/* 右侧 */
.panel{border:1px solid var(--outline-var);border-radius:15px;padding:20px;
  background:linear-gradient(180deg,rgba(41,38,68,.42),rgba(31,28,57,.3));margin-bottom:20px}
.panel h3{margin:0 0 4px;font-family:var(--f-display);font-size:13.5px;font-weight:600}
.panel .sub{margin:0 0 16px;font-size:11.5px;color:var(--outline);line-height:1.6}
.q{display:grid;grid-template-columns:44px 1fr auto;gap:9px;align-items:center;
  padding:9px 0;border-bottom:1px dashed rgba(62,72,79,.55);cursor:pointer}
.q:last-child{border-bottom:0}
.q .qid{font-family:var(--f-mono);font-size:10.5px;color:var(--outline);letter-spacing:.3px}
.q .qnm{font-size:12px;color:var(--on);line-height:1.4;min-width:0;
  overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.q .qst{font-family:var(--f-body);font-size:10px;padding:2px 7px;border-radius:5px;
  border:1px solid var(--outline-var);color:var(--outline);white-space:nowrap}
.qst.s-stamp{color:var(--tertiary);border-color:rgba(216,195,255,.55);background:rgba(216,195,255,.12)}
.qst.s-review{color:var(--primary);border-color:rgba(142,213,255,.45);background:rgba(56,189,248,.1)}
.qst.s-doing{color:var(--secondary);border-color:rgba(255,177,196,.4);background:rgba(255,177,196,.08)}
.qst.s-committed{color:var(--outline);border-color:rgba(62,72,79,.9);background:rgba(62,72,79,.3)}
.qst.s-rejected{color:var(--error);border-color:rgba(255,180,171,.45);background:rgba(255,180,171,.08)}
.qdet{grid-column:1/-1;display:none;padding:6px 0 2px;border-top:1px dotted rgba(62,72,79,.5);margin-top:6px}
.q.open .qdet{display:block}
.qdet .qev{font-family:var(--f-mono);font-size:10.5px;color:var(--outline);line-height:1.65;
  padding:3px 0}
.qdet .qev b{color:var(--on-var);font-weight:500}
.qdet .qnote{font-size:11px;color:var(--on-var);line-height:1.6;margin-top:6px}

.step{display:grid;grid-template-columns:26px 1fr;gap:11px;padding:11px 0;
  border-bottom:1px dashed rgba(62,72,79,.55)}
.step:last-child{border-bottom:0}
.step-no{width:26px;height:26px;border-radius:8px;display:grid;place-items:center;
  font-family:var(--f-mono);font-size:11px;border:1px solid var(--outline-var);color:var(--outline)}
.step.done .step-no{background:var(--primary-c);border-color:transparent;color:#0F0C29;font-weight:700}
.step.active .step-no{color:var(--tertiary);border-color:rgba(216,195,255,.5);
  background:rgba(216,195,255,.1)}
.step-nm{font-size:12.5px;color:var(--on);line-height:1.4}
.step-nt{font-size:11px;color:var(--outline);margin-top:3px;line-height:1.55}

.risk{display:grid;grid-template-columns:auto 1fr;gap:10px;padding:11px 0;
  border-bottom:1px dashed rgba(62,72,79,.55)}
.risk:last-child{border-bottom:0}
.risk .tag{font-family:var(--f-mono);font-size:10.5px;color:var(--outline);
  border:1px solid var(--outline-var);border-radius:5px;padding:2px 6px;height:fit-content}
.risk-t{font-size:12px;color:var(--on);line-height:1.5}
.risk-n{font-size:10.5px;color:var(--outline);margin-top:3px;line-height:1.55}

.foot{margin-top:26px;padding-top:16px;border-top:1px solid var(--outline-var);
  display:flex;align-items:center;gap:16px;font-size:11px;color:var(--outline);flex-wrap:wrap}
.foot code{font-family:var(--f-mono);background:rgba(41,38,68,.7);border:1px solid var(--outline-var);
  padding:3px 7px;border-radius:6px;color:var(--primary);font-size:11px}
@media(max-width:1100px){
  .hero{grid-template-columns:1fr}.hero-l{border-right:0;border-bottom:1px solid var(--outline-var)}
  .cols{grid-template-columns:1fr}.wrap{padding:0 20px 56px}
}
</style>
</head>
<body>
<div class="aurora"><i></i><i></i><i></i></div>
<div class="wrap">
  <div class="bar">
    <div class="mark"></div>
    <div class="brand">蒜鸟 · 重构进度看板<span>v3 方案 · <span id="tot0">–</span> 个里程碑</span></div>
    <div class="bar-meta">
      <span>采集 <b id="gen"></b></span>
      <span class="chip"><span class="dot" style="background:var(--primary)"></span><b id="br"></b></span>
      <span class="chip" id="cmwrap"><span class="dot" style="background:var(--outline)"></span><span id="cm"></span></span>
    </div>
  </div>

  <div class="stamp" id="stampBar"></div>

  <div class="hero">
    <div class="hero-l">
      <p class="eyebrow">当前进度</p>
      <div class="nums">
        <div class="big"><span id="done">0</span><em>/ <span id="tot1">–</span></em></div>
        <div class="big-sub">个里程碑完成。正在进行：<b id="doingList"></b>。<br>
          已落地 <b id="dd"></b> 天的工作量，全程估时 <b id="dt"></b> 天。</div>
      </div>
      <div class="rail" id="rail"></div>
      <div class="rail-legend">
        <span><span class="dot" style="background:var(--primary-c)"></span>已完成</span>
        <span><span class="dot" style="background:var(--tertiary)"></span>进行中</span>
        <span><span class="dot" style="background:var(--c-highest)"></span>未开始</span>
        <span>段宽 = 估时占比</span>
      </div>
      <div class="next" id="next"></div>
    </div>
    <div class="hero-r" id="kvs"></div>
  </div>

  <div class="cols">
    <div>
      <div class="sec-h">
        <h2>里程碑</h2>
        <span class="tail">点任意一行展开证据</span>
      </div>
      <div class="ms" id="ms"></div>
    </div>
    <div>
      <div class="panel">
        <h3>验收队列 <span id="qCnt" style="font-family:var(--f-mono);font-size:11px;color:var(--tertiary)"></span></h3>
        <p class="sub">六态：待实现 → 实现中 → 待主验 → <b style="color:var(--tertiary)">待你用印</b> → 已入库。点一行看证据。</p>
        <div id="queue"></div>
      </div>
      <div class="panel">
        <h3 id="focusTitle">M2 · 视觉基建</h3>
        <p class="sub" id="focusSub"></p>
        <div id="steps"></div>
      </div>
      <div class="panel">
        <h3>待处理事项</h3>
        <p class="sub">脚本自动从探测结果里挑出的未通过项，按里程碑归属。</p>
        <div id="risks"></div>
      </div>
      <div class="panel">
        <h3>数字怎么来的</h3>
        <p class="sub">看板不读手写清单，每一项都由脚本到仓库里取证。</p>
        <div id="rules"></div>
      </div>
    </div>
  </div>

  <div class="foot">
    <span>数据来自仓库实际状态，不是手写清单。更新：</span>
    <code>python scripts/progress/collect.py</code>
    <span>· 里程碑清单解析自 <code>docs/重构方案-蒜鸟自媒体平台-v3-20261207.md</code> §6</span>
  </div>
</div>

<script>
const DATA = __DATA__;
const $ = (s) => document.querySelector(s);
const el = (t, c, h) => { const n = document.createElement(t); if (c) n.className = c;
  if (h != null) n.innerHTML = h; return n; };
const STATUS_CN = {done:"已完成", doing:"进行中", todo:"未开始"};

$("#gen").textContent = DATA.generated;
$("#br").textContent = DATA.branch;
$("#cm").textContent = DATA.commit.length > 26 ? DATA.commit.slice(0, 26) + "…" : DATA.commit;
$("#cmwrap").title = DATA.commit;
$("#done").textContent = DATA.summary.done;
$("#tot0").textContent = DATA.summary.total;
$("#tot1").textContent = DATA.summary.total;
$("#dd").textContent = DATA.summary.days_done;
$("#dt").textContent = DATA.summary.days_total;
$("#doingList").textContent = DATA.milestones.filter(m => m.status === "doing")
  .map(m => m.code + " " + m.scope.split("：")[0]).join("、") || "无";

// 待用印横幅
const ST_CN = {todo:"待实现", doing:"实现中", review:"待主验", stamp:"待你用印",
  committed:"已入库", rejected:"已打回"};
const pts = (DATA.ledger && DATA.ledger.points) || [];
const stamps = pts.filter(p => p.state === "stamp");
if (stamps.length) {
  $("#stampBar").classList.add("on");
  $("#stampBar").innerHTML =
    '<div class="stamp-ic">' + stamps.length + '</div>' +
    '<div class="stamp-tx"><b>' + stamps.length + ' 个功能点等你用印，确认后我才提交到本地 Git</b>' +
    '<span>' + stamps.map(p => p.id + " " + p.name).join("　·　") +
    '　·　详见右栏「验收队列」</span></div>' +
    '<div class="stamp-go">' + stamps.map(p => p.id).join(" ") + '</div>';
  $("#stampBar").addEventListener("click", () => {
    document.querySelector(".cols").scrollIntoView({behavior: "smooth", block: "start"});
  });
}

// 加权进度轨
const rail = $("#rail");
DATA.milestones.forEach(m => {
  const i = el("i", m.status);
  m.days ? i.style.flex = m.days : i.style.flex = "1";
  i.title = m.code + " · " + m.days + "d · " + STATUS_CN[m.status];
  rail.appendChild(i);
});

// 右侧关键数字
const f = DATA.frontend;
const kvRows = [
  ["里程碑", DATA.summary.done + " 完成 / " + DATA.summary.doing + " 进行 / " + DATA.summary.todo + " 未开始"],
  ["折算工作量", DATA.summary.days_effective + " d / " + DATA.summary.days_total + " d"],
  ["提交数", DATA.commits + " 个 commit"],
  ["前端页面", f.pages + " 个组件 · " + f.page_lines + " 行"],
  ["legacy 样式", f.legacy_css_lines + " 行（M13 归零）"],
  ["tokens.css", f.token_lines + " 行 · 自动生成"],
];
if (DATA.summary.days_plan_stated && DATA.summary.days_plan_stated !== DATA.summary.days_total) {
  kvRows.splice(2, 0, ["方案正文估时", DATA.summary.days_plan_stated + " d（逐项相加 " +
    DATA.summary.days_total + " d）"]);
}
kvRows.forEach(([k, v]) => {
  const r = el("div", "kv");
  r.appendChild(el("span", "kv-k", k));
  r.appendChild(el("span", "kv-v", v));
  $("#kvs").appendChild(r);
});

// 里程碑（默认展开第一个进行中的）
let openIdx = DATA.milestones.findIndex(m => m.status === "doing");
if (openIdx < 0) openIdx = 0;
DATA.milestones.forEach((m, idx) => {
  const row = el("div", "ms-row " + m.status);
  row.appendChild(el("div", "code", m.code));
  row.appendChild(el("div", "ms-name",
    m.scope.split("：")[0] + "<small>" + (m.scope.split("：")[1] || m.accept) + "</small>"));
  const right = el("div", "ms-right");
  right.appendChild(el("span", null, m.passed + "/" + m.total));
  right.appendChild(el("span", "badge " + m.status,
    '<span class="dot" style="background:' +
    (m.status === "done" ? "var(--primary)" : m.status === "doing" ? "var(--tertiary)" : "var(--outline)") +
    '"></span>' + STATUS_CN[m.status]));
  row.appendChild(right);

  const det = el("div", "ms-det");
  det.appendChild(el("div", "acc", '<b>验收</b>' + m.accept + '<br><b>估时</b>' + m.days + ' 天'));
  const evs = el("div", "evs");
  m.evidence.forEach(e => {
    const line = el("div", "ev-line" + (e.ok ? "" : " fail"));
    line.appendChild(el("span", null,
      '<span class="dot" style="background:' + (e.ok ? "var(--primary)" : "var(--error)") + '"></span>'));
    line.appendChild(el("span", "lb", e.label));
    line.appendChild(el("span", "vl", e.value));
    if (e.note) line.appendChild(el("span", "nt", e.note));
    evs.appendChild(line);
  });
  det.appendChild(evs);

  row.addEventListener("click", () => row.classList.toggle("open"));
  $("#ms").appendChild(row);
  $("#ms").appendChild(det);
  if (idx === openIdx) row.classList.add("open");
});

// 验收队列
const ORDER = {stamp:0, review:1, doing:2, rejected:3, todo:4, committed:5};
const sorted = [...pts].sort((a, b) => (ORDER[a.state] ?? 9) - (ORDER[b.state] ?? 9)
  || a.id.localeCompare(b.id));
$("#qCnt").textContent = stamps.length ? stamps.length + " 待用印" : "已清空";
sorted.forEach(p => {
  const row = el("div", "q");
  row.appendChild(el("div", "qid", p.id));
  row.appendChild(el("div", "qnm", p.name));
  row.appendChild(el("div", "qst s-" + p.state, ST_CN[p.state] || p.state));
  const det = el("div", "qdet");
  if (p.scope) det.appendChild(el("div", "qev", "<b>范围</b>　" + p.scope));
  if (p.accept) det.appendChild(el("div", "qev", "<b>验收</b>　" + p.accept));
  (p.evidence || []).forEach(e => {
    det.appendChild(el("div", "qev",
      (e.ok ? "✓ " : "✗ ") + "<b>" + e.cmd + "</b> → " + e.out));
  });
  if (p.commit) det.appendChild(el("div", "qev", "<b>commit</b>　" + p.commit));
  if (p.note) det.appendChild(el("div", "qnote", p.note));
  row.appendChild(det);
  row.addEventListener("click", () => row.classList.toggle("open"));
  $("#queue").appendChild(row);
});

// 下一步
const nextStep = DATA.focus.steps.find(s => !s.done);
if (nextStep) {
  $("#next").innerHTML = "下一步 · " + DATA.focus.code + " 第 " + nextStep.no + " 步：<b>" +
    nextStep.name + "</b><small>" + nextStep.note + "</small>";
}

// 判定口径
[
  ["完成", "验收证据全部通过（例如 M0 的 3 项全过）"],
  ["进行中", "有证据通过但未全过 —— commit 说做完了不算，看证据"],
  ["未开始", "一条证据都没过"],
  ["折算工作量", "Σ(该项估时 × 证据通过率)，只作粗略参考"],
  ["估时差异", "方案正文写 " + DATA.summary.days_plan_stated + " d，逐项相加是 " +
    DATA.summary.days_total + " d"],
  ["探测边界", "启发式，只回答「这块动过没有」，最终验收仍以方案验收列为准"],
].forEach(([k, v]) => {
  const box = el("div", "risk");
  box.appendChild(el("div", "tag", k));
  const t = el("div");
  t.appendChild(el("div", "risk-t", v));
  box.appendChild(t);
  $("#rules").appendChild(box);
});

// M2 步骤
const stepsDone = DATA.focus.steps.filter(s => s.done).length;
$("#focusTitle").textContent = DATA.focus.code + " · " + DATA.focus.name + "　" + stepsDone + "/5";
$("#focusSub").textContent = "所有前端活的唯一前置。" + stepsDone + " 步已完成，" +
  (5 - stepsDone) + " 步未开始。降级顺序：tokens → base/Tailwind → 原子组件 → motion → 门禁。";
DATA.focus.steps.forEach((s, i) => {
  const firstTodo = DATA.focus.steps.findIndex(x => !x.done);
  const cls = s.done ? "done" : (i === firstTodo ? "active" : "");
  const box = el("div", "step " + cls);
  box.appendChild(el("div", "step-no", s.done ? "✓" : s.no));
  const t = el("div");
  const lp = pts.find(x => x.id === DATA.focus.code + "-" + s.no);
  const nm = el("div", "step-nm");
  nm.innerHTML = s.name + (lp ? ' <span class="qst s-' + lp.state + '" style="font-size:9.5px;vertical-align:1px">'
    + (ST_CN[lp.state] || lp.state) + '</span>' : '');
  t.appendChild(nm);
  t.appendChild(el("div", "step-nt", s.note));
  box.appendChild(t);
  $("#steps").appendChild(box);
});

// 风险
if (!DATA.risks.length) {
  $("#risks").appendChild(el("div", "risk-n", "无未通过项。"));
} else {
  DATA.risks.forEach(r => {
    const box = el("div", "risk");
    box.appendChild(el("div", "tag", r.code));
    const t = el("div");
    t.appendChild(el("div", "risk-t", r.text));
    if (r.note) t.appendChild(el("div", "risk-n", r.note));
    box.appendChild(t);
    $("#risks").appendChild(box);
  });
}
</script>
</body>
</html>
"""


def main() -> int:
    data = build()
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "status.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    html = HTML.replace("__DATA__", json.dumps(data, ensure_ascii=False))
    (OUT / "board.html").write_text(html, encoding="utf-8")

    s = data["summary"]
    print(f"采集完成 · {data['generated']}")
    print(f"  commit  {data['commit']}")
    print(f"  里程碑  {s['done']} 完成 / {s['doing']} 进行 / {s['todo']} 未开始")
    print(f"  工作量  {s['days_effective']} d / {s['days_total']} d（按证据通过比例折算）")
    _f = data["focus"]
    print(f"  {_f['code'] or '—':<7} {sum(1 for x in _f['steps'] if x['done'])}/{len(_f['steps'])} 步（焦点）")
    print(f"  待处理  {len(data['risks'])} 项")
    print(f"  → {(OUT / 'board.html').relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
