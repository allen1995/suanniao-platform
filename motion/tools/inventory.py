#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""扫 _source/paths.txt（GitHub tree 全量路径）→ catalog/inventory.json
一条 = 一个"可抓单元"：
  - ui2v-motions：01_动效库/<group>/<pack>/ 整个包算一条（包内 index.html / *.motion.json 作入口）
  - 其他 skill：每个 .html 算一条
  - web_animation：每个 .html 算一条
只做静态判定，不联网。"""
import json
import pathlib
import collections

ROOT = pathlib.Path(__file__).resolve().parent.parent
PATHS = ROOT / "_source" / "paths.txt"
OUT = ROOT / "catalog" / "inventory.json"

COMMIT = "3d17ba3eb0b0ea631b593bc646b01b83c8d861e4"

lines = [x.strip() for x in PATHS.read_text(encoding="utf-8").splitlines() if x.strip()]
items = []
seen = set()


def add(key, rec):
    if key in seen:
        return
    seen.add(key)
    items.append(rec)


# ---------- ui2v-motions：一包一条 ----------
u2_prefix = "skills/ui2v-motions/01_动效库/"
packs = collections.defaultdict(list)
for p in lines:
    if p.startswith(u2_prefix):
        seg = p.split("/")
        # skills / ui2v-motions / 01_动效库 / <group> / <pack> / <file>
        if len(seg) >= 6:
            packs["/".join(seg[:5])].append(p)

for pack, files in packs.items():
    names = [f.rsplit("/", 1)[-1] for f in files]
    entry = None
    for cand in ("index.html", "composition.html"):
        if cand in names:
            entry = pack + "/" + cand
            break
    if entry is None:
        htmls = [f for f in files if f.endswith(".html")]
        entry = htmls[0] if htmls else None
    add(
        pack,
        {
            "key": pack,
            "skill": "ui2v-motions",
            "group": pack.split("/")[4],
            "name": pack.split("/")[-1],
            "path": pack + "/",
            "kind": "pack",
            "entry": entry,
            "has_index_html": "index.html" in names,
            "has_meta": "_meta.json" in names or "registry-item.json" in names,
            "motion_json": [f for f in files if f.endswith(".motion.json")][:1],
            "file_count": len(files),
            "is_demo": entry is not None,
            "status": "todo",
        },
    )

# ---------- 其他 skill + web_animation：一 html 一条 ----------
SKIP_SKILLS = {"ui2v-motions"}
for p in lines:
    if not p.lower().endswith((".html", ".htm")):
        continue
    seg = p.split("/")
    skill = seg[1] if seg[0] == "skills" and len(seg) > 2 else seg[0]
    if skill in SKIP_SKILLS:
        continue
    low = p.lower()
    kind = "demo"
    if "/output" in low or "/outputs" in low or "/examples" in low or "/assets" in low:
        is_demo = True
    else:
        is_demo = True
    size = None
    add(
        p,
        {
            "key": p,
            "skill": skill,
            "path": p,
            "name": p.rsplit("/", 1)[-1],
            "kind": kind,
            "entry": p,
            "is_demo": is_demo,
            "status": "todo",
        },
    )

items.sort(key=lambda r: (r["skill"], r.get("group", ""), r["name"]))
by_skill = collections.Counter(r["skill"] for r in items)
demo = [r for r in items if r.get("is_demo")]

payload = {
    "schema": "inventory/1",
    "repo": "Unclecheng-li/AI_Animation",
    "commit": COMMIT,
    "source_paths_total": len(lines),
    "units_total": len(items),
    "units_demo": len(demo),
    "by_skill": dict(by_skill.most_common()),
    "items": items,
}
OUT.parent.mkdir(parents=True, exist_ok=True)
OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps({k: v for k, v in payload.items() if k != "items"}, ensure_ascii=False, indent=2))

