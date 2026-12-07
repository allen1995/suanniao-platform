#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本地 BGM 库索引与检索。

库根默认 D:\\data\\cutvedio\\OpenMontage\\bgm（可用 --root 或 env BGM_LIB 覆盖）。
索引缓存在 Easel 项目的 outputs/_bgm/index.json。

用法：
  python skills/shared/scripts/bgm_lib.py index                 # 建/更新索引（秒级，不探测时长）
  python skills/shared/scripts/bgm_lib.py search 悬疑            # 关键词检索（匹配目录名+文件名）
  python skills/shared/scripts/bgm_lib.py search --folder 短剧解说 --limit 20
  python skills/shared/scripts/bgm_lib.py probe --query 短剧解说 --top 10   # 给候选补时长（ffprobe）
  python skills/shared/scripts/bgm_lib.py pick --query 悬疑 --top 5         # 直接给可用的候选路径
"""
import argparse
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

DEFAULT_ROOT = Path(r"D:\data\cutvedio\OpenMontage\bgm")
AUDIO_EXT = {".mp3", ".wav", ".m4a", ".flac", ".ogg", ".aac"}
PROJECT = Path(__file__).resolve().parents[3]
CACHE = PROJECT / "outputs" / "_bgm" / "index.json"


def root_path(args):
    r = args.root or os.getenv("BGM_LIB") or DEFAULT_ROOT
    return Path(r)


def cmd_index(args):
    root = root_path(args)
    if not root.exists():
        print(f"库根不存在：{root}")
        return 1
    items, skipped = [], 0
    for p in root.rglob("*"):
        if not p.is_file() or p.suffix.lower() not in AUDIO_EXT:
            continue
        try:
            st = p.stat()
        except OSError:
            skipped += 1
            continue
        rel = p.relative_to(root)
        items.append({
            "rel": str(rel).replace("\\", "/"),
            "name": p.stem,
            "ext": p.suffix.lower(),
            "bytes": st.st_size,
            "folder": str(rel.parent).replace("\\", "/"),
            "mtime": int(st.st_mtime),
        })
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "root": str(root),
        "built_at": datetime.now().isoformat(timespec="seconds"),
        "count": len(items),
        "items": items,
    }
    CACHE.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    total_gb = sum(i["bytes"] for i in items) / 1024 ** 3
    print(f"索引完成：{len(items)} 个音频，{total_gb:.1f} GB，跳过 {skipped}")
    print(f"缓存：{CACHE}")
    folders = {}
    for i in items:
        folders[i["folder"]] = folders.get(i["folder"], 0) + 1
    for f, n in sorted(folders.items(), key=lambda x: -x[1])[:12]:
        print(f"  {n:>5}  {f or '(根)'}")
    return 0


def load_index():
    if not CACHE.exists():
        print("还没有索引，先跑：bgm_lib.py index")
        sys.exit(2)
    return json.loads(CACHE.read_text(encoding="utf-8"))


def match(items, query, folder):
    out = []
    for it in items:
        if folder and folder not in (it["folder"] + "/" + it["rel"]):
            continue
        if query:
            hay = (it["rel"] + " " + it["name"]).lower()
            if not all(tok.lower() in hay for tok in query.split()):
                continue
        out.append(it)
    out.sort(key=lambda x: (x["bytes"]), reverse=True)
    return out


def cmd_search(args):
    data = load_index()
    hits = match(data["items"], args.query, args.folder)
    print(f"命中 {len(hits)} 个（库 {data['count']} 个）")
    for it in hits[: args.limit]:
        mb = it["bytes"] / 1024 ** 2
        print(f"  {mb:>6.1f} MB  {it['rel']}")
    return 0


def probe_duration(path: Path):
    try:
        r = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=nw=1:nk=1", str(path)],
            capture_output=True, text=True, timeout=20,
        )
        return float(r.stdout.strip())
    except Exception:
        return None


def cmd_probe(args):
    data = load_index()
    hits = match(data["items"], args.query, args.folder)[: args.top]
    root = Path(data["root"])
    rows = []
    for it in hits:
        d = probe_duration(root / it["rel"])
        it["duration"] = round(d, 2) if d else None
        rows.append((it["rel"], it.get("duration"), it["bytes"] / 1024 ** 2))
    CACHE.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    for rel, d, mb in rows:
        print(f"  {('%.2f s' % d) if d else '   ?   ':>8}  {mb:>6.1f} MB  {rel}")
    return 0


def cmd_pick(args):
    data = load_index()
    hits = match(data["items"], args.query, args.folder)[: args.top]
    root = Path(data["root"])
    out = []
    for it in hits:
        p = root / it["rel"]
        d = it.get("duration") or probe_duration(p)
        out.append({"path": str(p), "rel": it["rel"], "duration": round(d, 2) if d else None,
                    "mb": round(it["bytes"] / 1024 ** 2, 1)})
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def main():
    ap = argparse.ArgumentParser(description="本地 BGM 库索引与检索")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("index", help="建/更新索引")
    p.add_argument("--root")
    p.set_defaults(func=cmd_index)

    for name, fn, help_text in [
        ("search", cmd_search, "关键词/目录检索"),
        ("probe", cmd_probe, "给候选补时长"),
        ("pick", cmd_pick, "输出可用候选 JSON"),
    ]:
        p = sub.add_parser(name, help=help_text)
        p.add_argument("--root")
        p.add_argument("--query", default="", help="关键词，空格分隔表示同时命中")
        p.add_argument("--folder", default="", help="只在这类目录里找，如 短剧解说")
        p.add_argument("--limit", type=int, default=30)
        p.add_argument("--top", type=int, default=10)
        p.set_defaults(func=fn)

    args = ap.parse_args()
    sys.exit(args.func(args))


if __name__ == "__main__":
    main()
