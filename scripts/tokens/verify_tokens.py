# -*- coding: utf-8 -*-
"""校验 tokens.css 与 Stitch 原型逐条相等。

A. 值级：tokens.css 反解析 vs 原型 tailwind.config 原始值，要求 0 差异
B. 完整性：每套必须有 47 个色值、14 个字号角色，每个角色 4 个子变量
C. 无障碍：所有检查过的前景/背景组合 ≥ WCAG 4.5:1
D. 一致性：7 套的变量名集合除文档化的差异外必须相同

退出码非 0 表示有失败项，可直接接进 CI。
"""
from __future__ import annotations

import re
import sys
import pathlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from gen_tokens import (  # noqa: E402
    ORDER, ROLES, SPACE_KEYS, SOURCES, ROOT, OUT, A11Y_MIN,
    contrast, load_source, attr_selector, type_value,
)

css = OUT.read_text(encoding="utf-8")

# ---- 解析 CSS：同名选择器按出现顺序合并（模拟层叠） ----
blocks: dict[str, dict[str, str]] = {}
for m in re.finditer(r'(?m)^(\[data-theme[^\{]*)\s*\{\n(.*?)\n\}', css, re.S):
    sel, body = m.group(1).strip(), m.group(2)
    d = blocks.setdefault(sel, {})
    for line in body.split("\n"):
        line = line.strip()
        if not line or line.startswith(("/*", "*")):
            continue
        mm = re.match(r"(--sn-[\w-]+):\s*(.+);$", line)
        if mm:
            d[mm.group(1)] = mm.group(2).strip()

# ---- 无障碍修正块：单独记录，比对时作为期望值 ----
FIXED: dict[str, dict[str, str]] = {}
for m in re.finditer(
        r'/\* (\[data-theme[^\]]*\](?:\[data-colorway="[\w]+"\])?)：'
        r'(#\w+) → (#\w+)（[\d.]+:1 → ([\d.]+):1） \*/\n'
        r'\1 \{\n\s*--sn-([\w-]+):\s*(#\w+);\n\}', css, re.S):
    sel, new, var = m.group(1), m.group(3), m.group(5)
    FIXED.setdefault(sel, {})[f"--sn-{var}"] = new

fails = 0


def bad(msg):
    global fails
    fails += 1
    print("  FAIL " + msg)


print(f"CSS 主题块：{len(blocks)}")

# ---------------------------------------------------------------- A
print("\n=== A. 色值逐条比对 ===")
NCOLOR = None
for theme, way in ORDER:
    sel = attr_selector(theme, way)
    src = load_source(theme, way)
    colors = src["colors"]
    NCOLOR = NCOLOR or len(colors)
    cssd = blocks.get(sel)
    if cssd is None:
        bad(f"缺块 {sel}")
        continue
    fix = FIXED.get(sel, {})
    diff = []
    for name, hexv in colors.items():
        var = f"--sn-{name}"
        want = fix.get(var, hexv)
        got = cssd.get(var)
        if got is None:
            diff.append((name, want, "<缺失>"))
        elif got.upper() != want.upper():
            diff.append((name, want, got))
    tag = f"（含无障碍修正 {len(fix)}）" if fix else ""
    if diff:
        bad(f"{sel} 差异 {len(diff)} 条")
        for n, a, b in diff:
            print(f"      {n}: 期望 {a} 实际 {b}")
    else:
        print(f"  OK   {sel:46s} {len(colors)} 色{tag}")

# ---------------------------------------------------------------- B
print("\n=== B. 完整性 ===")
for theme, way in ORDER:
    sel = attr_selector(theme, way)
    cssd = blocks.get(sel, {})
    ncolor = sum(1 for v in cssd
                 if v.startswith("--sn-")
                 and not re.match(r"--sn-(radius|t-|ease|z-|space|gutter|margin|"
                                  r"font-|type-|fx-)", v))
    simple = {re.match(r"--sn-type-([\w-]+?)-(size|lh|ls|weight)$", v).group(1)
              for v in cssd if re.match(r"--sn-type-[\w-]+-(lh|ls|weight)$", v)}
    incomplete = sorted(r for r in simple
                        if sum(f"--sn-type-{r}-{s}" in cssd
                               for s in ("size", "lh", "ls", "weight")) != 4)
    if ncolor != NCOLOR:
        bad(f"{sel} 色值 {ncolor}/{NCOLOR}")
    if simple != set(ROLES):
        bad(f"{sel} 字号角色 {len(simple)}/{len(ROLES)}，缺 {sorted(set(ROLES) - simple)}")
    if incomplete:
        bad(f"{sel} 子变量不齐 {incomplete}")
    if ncolor == NCOLOR and simple == set(ROLES) and not incomplete:
        print(f"  OK   {sel:46s} 色 {ncolor}/{NCOLOR}  字号 {len(simple)}/{len(ROLES)}")

# ---------------------------------------------------------------- C
print("\n=== C. 无障碍（WCAG 2.1，≥%.1f:1） ===" % A11Y_MIN)
n_pair = 0
for theme, way in ORDER:
    sel = attr_selector(theme, way)
    cssd = blocks.get(sel, {})
    for bgk in ("background", "surface-container", "surface-container-high",
                "primary", "primary-container", "error",
                "tertiary-container", "secondary-container"):
        fgk = f"on-{bgk}"
        bg = cssd.get(f"--sn-{bgk}")
        fg = cssd.get(f"--sn-{fgk}")
        if not bg or not fg:
            continue
        n_pair += 1
        r = contrast(bg, fg)
        if r < A11Y_MIN:
            bad(f"{sel} {fgk} on {bgk} = {r:.2f}:1")
print(f"  检查 {n_pair} 个组合")

# ---------------------------------------------------------------- D
print("\n=== D. 变量名集合一致性 ===")
sets = {s: set(d) for s, d in blocks.items()}
union = set.union(*sets.values())
for s, d in sets.items():
    extra = d - set.intersection(*sets.values())
    if extra:
        print(f"  {s}: 独有 {sorted(extra)}")
for key in ("--sn-fx-c1", "--sn-fx-c2", "--sn-fx-c3", "--sn-fx-c4"):
    owners = [s for s, d in sets.items() if key in d]
    if owners and not all('"02"' in s for s in owners):
        bad(f"{key} 出现在非 02 主题：{owners}")

# ---------------------------------------------------------------- 全局
print("\n=== 全局令牌 ===")
for v in ("--sn-radius", "--sn-radius-lg", "--sn-radius-xl", "--sn-radius-full",
          "--sn-t-fast", "--sn-t-base", "--sn-t-slow", "--sn-ease",
          "--sn-z-sticky", "--sn-z-overlay", "--sn-z-toast"):
    if f"  {v}:" not in css:
        bad(f"缺 {v}")

print("\n" + ("全部通过" if fails == 0 else f"失败 {fails} 项"))
sys.exit(1 if fails else 0)
