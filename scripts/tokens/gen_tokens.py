# -*- coding: utf-8 -*-
"""从 Stitch 原型生成设计令牌 tokens.css。

用法：
    python scripts/tokens/gen_tokens.py            # 生成
    python scripts/tokens/verify_tokens.py         # 校验

数据流：docs/stitch-design/v3/*.html 内联的 tailwind.config
        -> 解析 -> web/frontend/src/styles/tokens.css

不做任何主观改色。唯一的人工输入是 ROLE_ALIAS（主题缺某个字号角色时的回退）
和 A11Y（无障碍修正规则），两者都会在生成的 CSS 里逐条注明。
"""
from __future__ import annotations

import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
PROTOS = ROOT / "docs/stitch-design/v3"
OUT = ROOT / "web/frontend/src/styles/tokens.css"

# 7 套唯一令牌（02 的三个页面共用一套，取账户页为基准）
SOURCES = {
    ("01", None): "01-acid-酸性金属.html",
    ("02", "aurora"): "02-aurora-极光蓝紫.html",
    ("02", "tide"): "02-tide-青碧深海.html",
    ("02", "ember"): "02-ember-琥珀落日.html",
    ("02", "silver"): "02-silver-铅灰月光.html",
    ("02", "moss"): "02-moss-苔原极光.html",
    ("03", None): "03-wabi-东方侘寂.html",
}
ORDER = [("01", None), ("02", "aurora"), ("02", "tide"), ("02", "ember"),
         ("02", "silver"), ("02", "moss"), ("03", None)]

LABEL = {
    ("01", None): "01 酸性金属",
    ("03", None): "03 东方侘寂",
}
COLORWAY_CN = {"aurora": "极光蓝紫", "tide": "青碧深海", "ember": "琥珀落日",
               "silver": "铅灰月光", "moss": "苔原极光"}

ROLES = ["display-lg", "display-lg-mobile", "headline-lg", "headline-lg-mobile",
         "headline-md", "headline-sm", "body-lg", "body-md", "body-sm",
         "label-lg", "label-md", "label-sm", "metric-lg", "metric-md"]

# 主题缺某字号角色时的回退来源（人工判断，仅此一处）
ROLE_ALIAS = {
    "02": {"display-lg": "headline-lg", "display-lg-mobile": "headline-lg-mobile",
           "label-lg": "label-md"},
    "03": {"display-lg-mobile": "headline-lg", "headline-lg-mobile": "headline-lg",
           "label-sm": "label-md"},
    "01": {"metric-lg": "headline-lg", "metric-md": "headline-sm"},
}

SPACE_KEYS = ["space-xs", "space-sm", "space-md", "space-lg", "space-xl",
              "gutter", "margin"]

A11Y_MIN = 4.5
# 会承载文字、且前景名规则为 on-<容器名> 的容器色
A11Y_PAIRS_CHECKED = ["primary-container", "secondary-container",
                      "tertiary-container", "error-container"]


# ---------------------------------------------------------------- JS 对象解析
TOK = re.compile(r"""
    \s*(?:
      (?P<str>"(?:\\.|[^"\\])*")
    | (?P<num>-?\d+(?:\.\d+)?)
    | (?P<punc>[{}\[\],:])
    | (?P<word>[A-Za-z_$][\w$-]*)
    )""", re.X)


def _tokenize(s):
    i, out = 0, []
    while i < len(s):
        m = TOK.match(s, i)
        if not m:
            if s[i:].strip() == "":
                break
            raise ValueError(f"parse fail at {i}: {s[i:i + 40]!r}")
        out.append((m.lastgroup, m.group(m.lastgroup)))
        i = m.end()
    return out


class _P:
    def __init__(self, toks):
        self.t, self.i = toks, 0

    def peek(self):
        return self.t[self.i] if self.i < len(self.t) else (None, None)

    def take(self, val=None):
        k, v = self.t[self.i]
        if val is not None and v != val:
            raise ValueError(f"expect {val!r} got {v!r}")
        self.i += 1
        return v

    def value(self):
        k, v = self.peek()
        if v == "{":
            return self.obj()
        if v == "[":
            return self.arr()
        self.i += 1
        if k == "str":
            return v[1:-1]
        if k == "num":
            return float(v)
        return v

    def obj(self):
        self.take("{")
        d = {}
        while self.peek()[1] != "}":
            k = self.value()
            self.take(":")
            d[k] = self.value()
            if self.peek()[1] == ",":
                self.take(",")
        self.take("}")
        return d

    def arr(self):
        self.take("[")
        a = []
        while self.peek()[1] != "]":
            a.append(self.value())
            if self.peek()[1] == ",":
                self.take(",")
        self.take("]")
        return a


def parse_block(text):
    """把 JS 对象字面量（无引号 key 也行）解析成 dict。"""
    return _P(_tokenize(text)).value()


# ---------------------------------------------------------------- 抽取
def _sub_block(cfg, name):
    i = cfg.find(f'"{name}"')
    if i < 0:
        return None
    j = cfg.find("{", i)
    depth = 0
    for k in range(j, len(cfg)):
        if cfg[k] == "{":
            depth += 1
        elif cfg[k] == "}":
            depth -= 1
            if depth == 0:
                return cfg[j:k + 1]
    return None


def load_source(theme, way):
    name = SOURCES[(theme, way)]
    s = (PROTOS / name).read_text(encoding="utf-8")
    m = re.search(r'<script id="tailwind-config">(.*?)</script>', s, re.S)
    if not m:
        raise RuntimeError(f"{name} 里没有 tailwind config")
    cfg = m.group(1)
    data = {}
    for k in ("colors", "spacing", "fontFamily", "fontSize", "borderRadius"):
        b = _sub_block(cfg, k)
        data[k] = parse_block(b) if b else {}

    hm = re.search(r"<html([^>]*)>", s, re.S)
    attrs = dict(re.findall(r'([\w-]+)="([^"]*)"', hm.group(1))) if hm else {}
    data["_attr"] = attrs
    data["_file"] = name
    return data


# ---------------------------------------------------------------- 颜色工具
def _lum(hexv):
    h = hexv.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    ch = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * f(ch[0]) + 0.7152 * f(ch[1]) + 0.0722 * f(ch[2])


def contrast(a, b):
    la, lb = _lum(a), _lum(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


# ---------------------------------------------------------------- 生成
def attr_selector(theme, way):
    if way in (None, "aurora"):
        return f'[data-theme="{theme}"]'
    return f'[data-theme="{theme}"][data-colorway="{way}"]'


def type_value(theme, fs, role):
    src = role
    if role not in fs:
        alt = ROLE_ALIAS.get(theme, {}).get(role)
        if not alt or alt not in fs:
            return None
        src = alt
    v = fs[src]
    meta = v[1] if len(v) > 1 else {}
    return (v[0], meta.get("lineHeight"), meta.get("letterSpacing"),
            meta.get("fontWeight"), src)


def emit(k, v):
    if k == "":
        return ""
    s = k.strip()
    if s.startswith(("/*", "*")):
        return "  " + s
    return f"  {k}: {v};"


def build():
    src = {k: load_source(*k) for k in ORDER}
    lines = []
    A = lines.append

    A("/* =====================================================================")
    A(" * 蒜鸟自媒体平台 · 设计令牌（自动生成，勿手改）")
    A(" *")
    A(" * 来源：docs/stitch-design/v3/ 的 13 个 Stitch 原型，内联 tailwind.config")
    A(" * 生成：python scripts/tokens/gen_tokens.py")
    A(" * 主题：01 酸性金属 / 02 弥散光影（默认 aurora + 4 套配色）/ 03 东方侘寂")
    A(" *")
    A(" * 命名沿用原型里的 Material 3 语义名（background / on-surface /")
    A(" * surface-container-high …），加 sn- 前缀避免与旧样式冲突。")
    A(" *")
    A(" * 特效层参数（motion.ts 使用）：")
    A(" *   --sn-fx-bg     ：画布底色，取自原型 <html data-fx-bg>")
    A(" *   --sn-fx-accent ：单色主题（01/03）光源色，按 primary-container 派生；")
    A(" *                    01 的 primary-container #caf300 与原型的 data-fx-accent 一致")
    A(" *   --sn-fx-c1..c4 ：仅 02 弥散光影定义，极光四色，取自原型 data-fx-cols")
    A(" *")
    A(" * 主题切换：<html data-theme=\"02\" data-colorway=\"tide\">;")
    A(" * 02 的 aurora 挂在 [data-theme=\"02\"] 上作为默认档，未设 colorway 也有效。")
    A(" * ===================================================================== */")
    A("")

    radius = src[ORDER[0]]["borderRadius"]
    A("/* ---------- 半径：13 页完全一致 ---------- */")
    A(":root {")
    A(f"  --sn-radius: {radius['DEFAULT']};")
    for k in ("lg", "xl", "full"):
        if k in radius:
            A(f"  --sn-radius-{k}: {radius[k]};")
    A("")
    A("  /* 动效时长：组件与 motion.ts 共用 */")
    A("  --sn-t-fast: 140ms;")
    A("  --sn-t-base: 240ms;")
    A("  --sn-t-slow: 420ms;")
    A("  --sn-ease: cubic-bezier(0.22, 1, 0.36, 1);")
    A("")
    A("  /* 层级 */")
    A("  --sn-z-canvas: 0;")
    A("  --sn-z-sticky: 100;")
    A("  --sn-z-overlay: 900;")
    A("  --sn-z-toast: 1000;")
    A("}")
    A("")

    for theme, way in ORDER:
        d = src[(theme, way)]
        colors, spacing = d["colors"], d["spacing"]
        fonts, fs, attrs = d["fontFamily"], d["fontSize"], d["_attr"]

        sel = attr_selector(theme, way)
        if way is None:
            label = LABEL[(theme, None)]
        else:
            label = f"{theme} 弥散光影 · {COLORWAY_CN[way]}" + ("（默认档）" if way == "aurora" else "")

        A("/* =====================================================================")
        A(f" * {label}")
        A(f" * 源：{d['_file']}")
        A(" * ===================================================================== */")

        defs = [("color-scheme", "light" if theme == "03" else "dark"), ("", "")]

        defs.append(("/* 色板 */", ""))
        for k in sorted(colors):
            defs.append((f"--sn-{k}", colors[k]))

        defs.append(("", ""))
        defs.append(("/* 特效层参数（见文件头说明） */", ""))
        if attrs.get("data-fx-bg"):
            defs.append(("--sn-fx-bg", attrs["data-fx-bg"]))
        cols = attrs.get("data-fx-cols", "")
        if cols:
            for i, c in enumerate(cols.split(","), 1):
                defs.append((f"--sn-fx-c{i}", c.strip()))
        if "primary-container" in colors:
            defs.append(("--sn-fx-accent", colors["primary-container"]))

        defs.append(("", ""))
        defs.append(("/* 间距 */", ""))
        for k in SPACE_KEYS:
            if k in spacing:
                defs.append((f"--sn-{k}", spacing[k]))

        defs.append(("", ""))
        defs.append(("/* 字体栈 */", ""))
        disp = fonts.get("headline-lg") or fonts.get("display-lg") or ["sans-serif"]
        bod = fonts.get("body-md") or ["sans-serif"]
        mono = fonts.get("label-md") or fonts.get("metric-md") or ["monospace"]
        defs.append(("--sn-font-display", ", ".join(disp)))
        defs.append(("--sn-font-body", ", ".join(bod)))
        defs.append(("--sn-font-mono", ", ".join(mono)))

        defs.append(("", ""))
        defs.append(("/* 字号：size / line-height / tracking / weight */", ""))
        for role in ROLES:
            v = type_value(theme, fs, role)
            if not v:
                continue
            size, lh, ls, w, from_role = v
            if from_role != role:
                defs.append((f"/* {role} ← 该主题未定义，回退 {from_role} */", ""))
            defs.append((f"--sn-type-{role}-size", size))
            defs.append((f"--sn-type-{role}-lh", lh or "1.4"))
            defs.append((f"--sn-type-{role}-ls", ls or "normal"))
            defs.append((f"--sn-type-{role}-weight", w or "400"))

        A(f"{sel} {{")
        A("\n".join(emit(k, v) for k, v in defs))
        A("}")
        A("")

    # 无障碍修正
    fixes = []
    for theme, way in ORDER:
        colors = src[(theme, way)]["colors"]
        for pair in A11Y_PAIRS_CHECKED:
            bgk, fgk = pair, f"on-{pair}"
            if bgk not in colors or fgk not in colors:
                continue
            r = contrast(colors[bgk], colors[fgk])
            if r >= A11Y_MIN:
                continue
            cand = max(("#ffffff", "#000000"),
                       key=lambda c: contrast(colors[bgk], c))
            fixes.append((attr_selector(theme, way), fgk, colors[fgk], cand,
                          r, contrast(colors[bgk], cand)))

    if fixes:
        A("/* =====================================================================")
        A(" * 无障碍修正（自动生成）")
        A(" *")
        A(" * 02 弥散光影的四套配色由 Stitch 的 COLOR_SCHEME 变体生成，")
        A(" * tertiary-container 换了色相但 on-tertiary-container 没跟着重算，")
        A(" * 导致该容器上的文字对比度低于 WCAG 2.1 的 4.5:1（最低 1.75:1）。")
        A(" * 规则：仅替换未达标的组合，取黑/白中对比更高的一方；")
        A(" *     已达标的组合（含默认 aurora）保持原型原值不动。")
        A(" * 删除本块可完全回到原型原样。")
        A(" * ===================================================================== */")
        for sel, var, old, new, r0, r1 in fixes:
            A("")
            A(f"/* {sel}：{old} → {new}（{r0:.2f}:1 → {r1:.2f}:1） */")
            A(f"{sel} {{")
            A(f"  --sn-{var}: {new};")
            A("}")

    A("")
    A("/* 备注")
    A(" * 1. 02 的三个页面在 surface/background 上存在 #0F0C29 与 #120f2c 的生成噪音，")
    A(" *    已统一取账户页的 #0F0C29，其余 44 个色值三页一致。")
    A(" * 2. display-lg / label-lg / metric-* 等角色并非每个主题都定义，缺的按 ROLE_ALIAS")
    A(" *    回退，输出中已逐条注明来源，没有凭空新增数值。")
    A(" * 3. 03 东方侘寂是浅色主题（color-scheme: light），01/02 为深色。")
    A(" */")

    return "\n".join(lines), src, fixes


def main():
    css, src, fixes = build()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(css, encoding="utf-8")
    ncolor = len(src[("02", "aurora")]["colors"])
    print(f"写入 {OUT.relative_to(ROOT)}")
    print(f"  主题 {len(ORDER)} 套  色值/套 {ncolor}  字号角色 {len(ROLES)}"
          f"  无障碍修正 {len(fixes)} 处")
    print(f"  行数 {css.count(chr(10)) + 1}  字节 {len(css.encode('utf-8'))}")


if __name__ == "__main__":
    sys.exit(main())
