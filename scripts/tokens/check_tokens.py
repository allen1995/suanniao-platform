# -*- coding: utf-8 -*-
"""CI 卡口：禁止组件里出现裸色值，只允许引用 `--sn-*` 设计令牌。

扫描 web/frontend/src 下的 .tsx / .ts / .css，命中十六进制色值或
rgb()/rgba()/hsl()/hsla()/oklch()/lab()/lch()/color() 即失败（退出码 1），
供 CI 拦住新增硬编码色。color-mix() 是合法的令牌调和写法，故意不检测。

用法：
    python scripts/tokens/check_tokens.py              # 检查
    python scripts/tokens/check_tokens.py --list-scope # 打印实际扫描范围与排除规则

逐行豁免：该行出现 `token-ok`（任意注释语法均可）即跳过，并在汇总里统计。

基线（BASELINE）：一批还没迁完、但必须先纳入 CI 的旧文件，按「文件 + 期望命中数」
钉住 —— 命中数等于登记值算已知债务（不影响退出码）；高于登记值就是**新增违规**
（退出码 1）；低于登记值只给「可收紧基线」提示。绝不做整文件放行。

两个已知陷阱（本仓库踩过）：
1. 检测器不能把自己算成命中 —— 本文件在 scripts/ 下，不在扫描根内；
   搜索用的模式串写在正则里也不会被自己扫到。故不在此仓库放夹具文件，
   临时违规文件只用于人工验收，跑完即删。
2. 注释里的色值不算违规 —— 见 strip_comments()，是启发式判断，不是完整词法分析。
"""
from __future__ import annotations

import argparse
import fnmatch
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]          # .../Easel
SRC_ROOT = REPO_ROOT / "web" / "frontend" / "src"
SUFFIXES = (".tsx", ".ts", ".css")

# 命中模式：十六进制（8/6/4/3 位，长优先 + 后向断言防止从 #12345678 里截半截）
# 与 rgb()/rgba()/hsl()/hsla()。CSS 函数名大小写不敏感。
RE_HEX = re.compile(
    r"#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{4}|[0-9a-fA-F]{3})(?![0-9a-fA-F])"
)
RE_FN = re.compile(
    r"\b(?:rgb|rgba|hsl|hsla|oklch|lab|lch|color(?!-mix))\(", re.IGNORECASE
)
# `color(?!-mix)` 的负向前瞻是必须的，不许"优化"掉：
# color-mix() 全是合法的令牌按比例调和写法（`color-mix(in srgb, var(--sn-primary) 34%, transparent)`，
# 现有 33 处），把 color( 无差别匹配会立刻把整个仓库判红。
# 同时 color-mix() 参数里的百分比/透明度不属于色值，不检测。
RE_HITS = (RE_HEX, RE_FN)

# ---------------------------------------------------------------- 整文件排除
# 每一项都必须写清理由；--list-scope 会把这张表原样打出来供审查。
EXCLUDED = [
    ("styles/tokens.css", "自动生成，本身就是色值表（1053 行）；检查它会自相矛盾"),
    ("styles/legacy.css", "旧样式（102 KB），正按 M13 逐页淘汰，不在新规约范围内"),
    ("styles/theme.css", "迁移前的旧变量表（--primary-bg 这套旧命名），与 legacy.css 同批淘汰；"
                         "和 tokens.css 一样本身就是色值源头"),
    ("styles/_preview/**", "设计自检页，故意展示色板"),
    ("ui/components/_kit/**", "组件试色页"),
    ("ui/_demo/**", "动效演示页（demo.css / main.tsx 故意堆色值）"),
    ("ui/motion.css", "动效层样式：keyframes 需静态渐变 + var(--sn-fx-*, #fallback) 数值兜底，"
                      "CSS 变量在 canvas/降级路径里解析不了"),
    ("ui/motion.ts", "canvas 渲染层：颜色要参与数值插值，Canvas API 不接受 CSS 变量，必须用 hex/数值兜底"),
    ("main.tsx", "入口文件的 console.log('%c…') 浏览器 DevTools 样式串，不参与页面渲染"),
]

# 存量债务基线：(文件, 期望命中数, 理由)。这些文件照旧被扫描，只是把当前命中数钉住。
# 约定：修掉几处就把 expected 改小（脚本会提示「可收紧基线」）；全部清零后整条删除。
# 绝不放行整文件 —— 在这些文件里新增裸色值仍会失败。
BASELINE = [
    ("components/BrushEntry.tsx", 7, "内联 SVG logo 的渐变 stopColor/fill/stroke，待换成 SVG 令牌"),
    ("components/AccountsPage.tsx", 2, "账号页硬编码 #2563eb 状态徽章，待改 tokens"),
    ("components/ErrorBoundary.tsx", 2, "错误兜底内联样式 var(--text, #17191c) 的字面量 fallback"),
    ("components/OnboardingWizard.tsx", 1, "引导页进度点 '#fff'，待改令牌"),
    ("components/OutputsPage.tsx", 1, "产物预览 iframe 底色 '#fff'，待改令牌"),
    ("components/SettingsPanel.tsx", 3, "告警条 var(--*-bg, #…) 的字面量 fallback"),
]


def matches(rel: str, pattern: str) -> bool:
    """`**` 后缀按目录前缀匹配，其余交给 fnmatch。"""
    if pattern.endswith("/**"):
        base = pattern[:-3]
        return rel == base or rel.startswith(base + "/")
    return fnmatch.fnmatchcase(rel, pattern)


def excluded_reason(rel: str) -> str | None:
    for pattern, reason in EXCLUDED:
        if matches(rel, pattern):
            return reason
    return None


def baseline_entry(rel: str) -> tuple[int, str] | None:
    """精确文件匹配；BASELINE 里不许写目录通配（否则又变回整目录放行）。"""
    for path, expected, reason in BASELINE:
        if rel == path:
            return expected, reason
    return None


def strip_comments(line: str, block: bool, ext: str) -> tuple[str, bool]:
    """返回（参与检测的代码部分，行尾是否仍处于块注释中）。

    启发式，不写词法分析器：
    - `/* … */` 跨行块注释按状态机跳过；
    - .ts/.tsx 的 `//` 行注释截断，`:` 之后视为 URL 协议头不截断；
    - .ts/.tsx 行首 `#` 视为注释（合法 JS 不存在 `#` 开头语句）；
      .css 里 `#` 是选择器/色值，绝不按注释处理。
    """
    if line.lstrip().startswith("#") and ext != ".css":
        return "", block

    out: list[str] = []
    i, n = 0, len(line)
    if block:
        end = line.find("*/")
        if end < 0:
            return "", True
        i, block = end + 2, False
    while i < n:
        two = line[i:i + 2]
        if two == "/*":
            end = line.find("*/", i + 2)
            if end < 0:
                return "".join(out), True
            i = end + 2
            continue
        if two == "//" and ext != ".css":
            if i == 0 or line[i - 1] != ":":     # 'http://' 不算注释开头
                break
        out.append(line[i])
        i += 1
    return "".join(out), block


def find_hits(path: Path) -> tuple[list[tuple[int, list[str], str]], int]:
    """返回（[(行号, 命中片段, 代码缩略)], 该文件被 token-ok 豁免的行数）。"""
    ext = path.suffix
    text = path.read_text(encoding="utf-8", errors="replace")
    block = False
    hits: list[tuple[int, list[str], str]] = []
    exempt = 0
    for lineno, raw in enumerate(text.splitlines(), 1):
        code, block = strip_comments(raw, block, ext)
        if not code.strip():
            continue
        if "token-ok" in raw.lower():
            exempt += 1
            continue
        found = [m.group(0) for r in RE_HITS for m in r.finditer(code)]
        if not found:
            continue
        snippet = " ".join(code.strip().split())
        if len(snippet) > 120:
            snippet = snippet[:117] + "…"
        hits.append((lineno, found, snippet))
    return hits, exempt


def survey():
    """返回（全部候选文件，整文件排除说明，待扫文件 [(path, rel, 基线条目|None)]）。"""
    if not SRC_ROOT.is_dir():
        print(f"扫描根不存在：{SRC_ROOT}", file=sys.stderr)
        sys.exit(2)
    all_files = sorted(
        p for p in SRC_ROOT.rglob("*") if p.is_file() and p.suffix in SUFFIXES
    )
    excluded: list[str] = []
    todo: list[tuple[Path, str, tuple[int, str] | None]] = []
    for p in all_files:
        rel = p.relative_to(SRC_ROOT).as_posix()
        reason = excluded_reason(rel)
        if reason:
            excluded.append(f"  - src/{rel}  ← {reason}")
            continue
        todo.append((p, rel, baseline_entry(rel)))
    return all_files, excluded, todo


def main() -> int:
    ap = argparse.ArgumentParser(description="裸色值 CI 卡口（只允许 --sn-* 令牌）")
    ap.add_argument("--list-scope", action="store_true",
                    help="打印实际扫描的文件清单、排除规则与基线条目")
    args = ap.parse_args()

    all_files, excluded, todo = survey()

    if args.list_scope:
        n_base = sum(1 for _, _, b in todo if b)
        print(f"扫描根      : {SRC_ROOT}")
        print(f"扩展名      : {' '.join(SUFFIXES)}")
        print(f"候选文件    : {len(all_files)}  实际扫描: {len(todo)}  "
              f"整文件排除: {len(all_files) - len(todo)}")
        print(f"其中基线条目: {n_base} 个文件（钉住命中数，超出即失败；不是整文件放行）")

        print("\n整文件排除（代码里逐条写明理由）：")
        print("\n".join(excluded) if excluded else "  （无）")

        print("\n基线条目（文件 / 期望命中数 / 理由）：")
        for path, expected, reason in BASELINE:
            print(f"  - src/{path}  期望 {expected} 处  ← {reason}")

        print("\n实际扫描的文件：")
        for _p, rel, base in todo:
            tag = f"  [基线 {base[0]} 处]" if base else ""
            print(f"  src/{rel}{tag}")
        print(f"\n合计 {len(todo)} 个文件")
        return 0

    details: list[str] = []
    over: list[str] = []
    stale: list[str] = []
    new_files: set[str] = set()
    new_total = base_files = base_total = exempt_total = 0

    for p, rel, base in todo:
        hits, exempt = find_hits(p)
        exempt_total += exempt
        full = f"src/{rel}"
        expected = base[0] if base else 0
        actual = sum(len(f) for _ln, f, _s in hits)   # 按命中片段计数（同一行两色算 2 处）

        # 逐文件推导，不上累加计数器：保证「总命中 = 基线性债务 + 新增」恒成立，
        # 同一批命中不会在两个桶里各算一次。
        file_new = max(0, actual - expected)
        file_base = min(actual, expected)
        new_total += file_new
        base_total += file_base
        if file_base:
            base_files += 1
        if actual < expected:
            stale.append(f"! 可收紧基线：{full} 现有 {actual} 处，基线记 {expected} 处")
        if not hits or file_new == 0:
            continue

        new_files.add(full)
        if expected:
            over.append(f"! {full} 比基线多 {file_new} 处（基线 {expected} → 实际 {actual}）")
        # 明细按行号顺序标 [基线]/[新增]：前 expected 个命中算基线，其余算新增。
        # 局限：若新增命中落在旧命中之前，标记会张冠李戴（总数与退出码不受影响）；
        # 一行内跨过基线与新增分界的标 [新旧混合]。
        cum = 0
        for ln, found, snip in hits:
            before, cum = cum, cum + len(found)
            b = max(0, min(cum, expected) - before)
            tag = "[基线]" if b == len(found) else "[新增]" if b == 0 else "[新旧混合]"
            details.append(f"{full}:{ln}: {' '.join(found)}  ← {snip}  {tag}")

    if details:
        print("\n".join(details))
        if over:
            print()
            print("\n".join(over))
        print(
            f"\n✗ 新增裸色值 {new_total} 处（另有基线性债务 {base_total} 处未计入），"
            f"涉及 {len(new_files)} 个文件；共扫描 {len(todo)} 个文件，豁免 {exempt_total} 处"
        )
        print(f"  核对：总命中 {new_total + base_total} = 基线性债务 {base_total} + 新增 {new_total}")
        print("  改法：换成 var(--sn-*)。确认此处必须写死，就在该行加 token-ok 注释。")
    else:
        print(f"✓ 未发现新增裸色值：扫描 {len(todo)} 个文件；"
              f"基线性债务 {base_total} 处（{base_files} 个文件，已登记）；"
              f"豁免 {exempt_total} 处")

    if stale:
        print("\n".join(stale))
    return 1 if new_total else 0


if __name__ == "__main__":
    sys.exit(main())
