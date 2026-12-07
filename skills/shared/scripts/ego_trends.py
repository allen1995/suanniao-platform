#!/usr/bin/env python3
"""ego_trends.py — 用 ego 浏览器采集国内五渠道热点（AI 关键词口径）。

为什么要这个脚本：`skill-trending-topics` 原来只写了一句「让 agent 用 web_fetch
打公益 API」，没有可执行的采集器。公益 API 会限流/反爬（实测 60s 直接 429），
而 ego 浏览器跑在本地、带真实 UA 与 Node 运行时，能直接打平台自有接口：

    微博    https://weibo.com/ajax/side/hotSearch             Node 直连，约 51 条
    头条    https://www.toutiao.com/hot-event/hot-board/      Node 直连，约 50 条
    B 站    api.bilibili.com/x/web-interface/popular         page.goto + page.fetch
    抖音    www.douyin.com/aweme/v1/web/hot/search/list/     page.goto + page.fetch
    小红书  www.xiaohongshu.com/search_result?keyword=…       page.evaluate 抓 DOM 卡片
    头条搜  so.toutiao.com/search?keyword=…                  DOM 抓取，补搜索维度

实现要点（都是踩过的坑，别改回去）：
1. ego 的命令是 `ego-browser nodejs`，脚本从 **stdin** 喂字节流，rc=0；
   `console.log` 的输出走 **stderr**，stdout 为空 —— 两路都要看。
2. ego 2.2.0 **不把 shell 环境变量带进脚本**（`process.env` 里没有我们自己注入的
   变量），所以时间戳/关键词/渠道开关全部**烤进生成的脚本文本**，不走 env。
3. 脚本不在当前工作目录运行，脚本里任何路径都用绝对路径 + 正斜杠。
4. 一个渠道挂掉只记进 `errors`，其它渠道照常返回（渠道隔离）。

用法：
    ego_trends.py collect --channels weibo,bilibili --keywords AI --out outputs/_sources/x.json
    ego_trends.py check                  # ego-browser 是否可用（打印 JSON）
    ego_trends.py selftest               # 离线自检，不启浏览器不联网
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Iterable, Sequence

MARKER = "@@JSON@@"
TTL = 600  # 秒；同一进程内 10 分钟复用同一份快照，避免 collect_all 挨个调五次跑五遍

#: 支持的渠道。顺序即默认采集顺序。
CHANNELS: tuple[str, ...] = ("weibo", "toutiao", "bilibili", "douyin", "xiaohongshu")

#: 渠道 id → 生成的脚本里的 bucket 名（可多个）。
BUCKETS: dict[str, list[str]] = {
    "toutiao": ["toutiao", "toutiao_search"],
    "weibo": ["weibo"],
    "bilibili": ["bilibili"],
    "douyin": ["douyin"],
    "xiaohongshu": ["xiaohongshu"],
}

#: bucket 名 → 渠道 id（反查表，给上层还原 source 用）。
BUCKET_TO_CHANNEL: dict[str, str] = {
    b: cid for cid, buckets in BUCKETS.items() for b in buckets
}

#: 需要浏览器上下文的渠道（Node 直连拿不到，必须 page.goto 后再 page.fetch/evaluate）。
PAGE_CHANNELS: tuple[str, ...] = ("bilibili", "douyin", "xiaohongshu")

DEFAULT_KEYWORDS = ("AI", "人工智能", "大模型")
DEFAULT_XHS_KW = "AI"

#: 老版本写死的安装路径，仅作最后兜底（新版 ego 已不在这个目录）。
LEGACY_EXE = r"C:\Program Files\Citro Labs\ego lite\Application"
#: ego 自更新后维护的「当前版本」软链目录。
HOME_EXE = Path.home() / ".local" / "share" / "ego" / "active_version_dir" / "ego-browser.exe"

_CACHE: dict[str, Any] = {}


# ---------------------------------------------------------------- exe 解析


def _version_key(path: Path) -> tuple[int, ...]:
    """把 `...\Application\2.2.0\ego-browser.exe` 里的版本段翻成可排序的元组。"""
    nums: list[int] = []
    for part in reversed(path.parts):
        if part.lower().endswith(".exe"):
            continue
        if part.replace(".", "").isdigit():
            nums = [int(x) for x in part.split(".") if x.isdigit()]
        break
    return tuple(nums or [0])


def resolve_exe(explicit: str = "") -> str | None:
    """按固定顺序找 ego-browser，找不到返回 None（不抛异常，方便 check 用）。

    顺序：命令行/环境变量 EGO_BROWSER_EXE → PATH 上的 ego-browser →
    `~/.local/share/ego/active_version_dir/ego-browser.exe` →
    通配旧安装目录取最大版本。
    """
    for cand in (explicit, os.environ.get("EGO_BROWSER_EXE", "")):
        if cand and Path(cand).is_file():
            return str(Path(cand))
    found = shutil.which("ego-browser")
    if found:
        return found
    if HOME_EXE.is_file():
        return str(HOME_EXE)
    legacy = sorted(Path(LEGACY_EXE).glob("*/ego-browser.exe"), key=_version_key)
    if legacy:
        return str(legacy[-1])
    return None


def exe_or_raise(explicit: str = "") -> str:
    exe = resolve_exe(explicit)
    if not exe:
        raise FileNotFoundError(
            "找不到 ego-browser；请设置 EGO_BROWSER_EXE，或把 ego-browser 放进 PATH")
    return exe


# ---------------------------------------------------------------- 脚本生成

#: 生成的采集脚本模板。`__CFG__` 会被替换成烤进去的参数 JSON。
#: 渠道开关用 want() 判断；没开的渠道整块不跑，省时间也省风控。
_SCRIPT_TEMPLATE = r"""// 由 Easel ego_trends.py 生成 —— 国内五渠道采集，ego-browser 内嵌 Node 运行时执行。
// 参数（渠道/关键词/时间戳）全部烤进来：ego 不把 shell 环境变量带进脚本。
const CFG = __CFG__;
const UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/156.0.0.0 Safari/537.36";
const XHS_KW = CFG.xhsKw || "AI";
const TT_KWS = (CFG.keywords && CFG.keywords.length) ? CFG.keywords : ["AI"];

const out = { generatedAt: new Date().toISOString(), stamp: CFG.stamp, channels: CFG.channels,
              totals: {}, sources: {}, errors: [] };
const push = (k, row) => { if (!out.sources[k]) out.sources[k] = []; out.sources[k].push(row); };
const brief = (e) => String(e && e.message ? e.message : e).slice(0, 180);
const want = (k) => CFG.channels.indexOf(k) !== -1;

// ---------- 1. 微博热搜（Node 直连） ----------
if (want("weibo")) {
  try {
    const r = await fetch("https://weibo.com/ajax/side/hotSearch", {
      headers: { "user-agent": UA, referer: "https://weibo.com/", accept: "application/json" },
      signal: AbortSignal.timeout(15000),
    });
    const j = await r.json();
    const rt = (j && j.data && j.data.realtime) || [];
    out.totals.weibo = rt.length;
    rt.forEach((w, i) => push("weibo", {
      rank: i + 1,
      title: String(w.word || ""),
      hot: Number(w.num || 0),
      url: "https://s.weibo.com/weibo?q=" + encodeURIComponent("#" + w.word + "#"),
    }));
  } catch (e) { out.errors.push("weibo: " + brief(e)); }
}

// ---------- 2. 头条热榜（Node 直连） ----------
if (want("toutiao")) {
  try {
    const r = await fetch("https://www.toutiao.com/hot-event/hot-board/?origin=toutiao_pc", {
      headers: { "user-agent": UA, referer: "https://www.toutiao.com/",
                 accept: "application/json, text/plain, */*" },
      signal: AbortSignal.timeout(15000),
    });
    const j = await r.json();
    const list = (j && (j.data || j.result)) || [];
    out.totals.toutiao = list.length;
    list.forEach((it, i) => push("toutiao", {
      rank: i + 1,
      title: String(it.Title || it.title || it.word || ""),
      hot: Number(it.HotValue || it.hot_value || 0),
      url: it.Url || (it.ClusterIdStr ? "https://www.toutiao.com/trending/" + it.ClusterIdStr + "/" : ""),
    }));
  } catch (e) { out.errors.push("toutiao: " + brief(e)); }
}

// ---------- 3. 浏览器上下文（B站/抖音/小红书/头条搜索共用） ----------
const NEED_PAGE = ["bilibili", "douyin", "xiaohongshu"].some(want)
  || (want("toutiao") && TT_KWS.length > 0);
let page = null;
let task = null;
if (NEED_PAGE) {
  try {
    task = await taskSpace("easel-cn-" + CFG.stamp);
    page = task.page("p1");
    out.spaceId = task.spaceId;
  } catch (e) { out.errors.push("taskSpace: " + brief(e)); }
}

// ---------- 3a. B 站热门 50 ----------
if (page && want("bilibili")) {
  try {
    await page.goto("https://www.bilibili.com/").catch(() => {});
    await page.waitForTimeout(1500);
    const r = await page.fetch("https://api.bilibili.com/x/web-interface/popular?ps=50&pn=1", { timeout: 12000 });
    const j = JSON.parse(r.body);
    const list = (j && j.data && j.data.list) || [];
    out.totals.bilibili = list.length;
    list.forEach((v, i) => push("bilibili", {
      rank: i + 1,
      title: String(v.title || ""),
      hot: Number((v.stat && v.stat.view) || 0),
      like: Number((v.stat && v.stat.like) || 0),
      author: (v.owner && v.owner.name) || "",
      url: v.bvid ? "https://www.bilibili.com/video/" + v.bvid : "",
      desc: String(v.desc || "").slice(0, 150),
      tname: v.tname || "",
    }));
  } catch (e) { out.errors.push("bilibili: " + brief(e)); }
}

// ---------- 3b. 抖音热榜 ----------
if (page && want("douyin")) {
  try {
    await page.goto("https://www.douyin.com/hot").catch(() => {});
    await page.waitForTimeout(2800);
    const r = await page.fetch(
      "https://www.douyin.com/aweme/v1/web/hot/search/list/?device_platform=webapp&aid=6383&channel=channel_pc_web",
      { timeout: 12000 });
    const j = JSON.parse(r.body);
    const list = (j && j.data && j.data.word_list) || [];
    out.totals.douyin = list.length;
    list.forEach((w, i) => push("douyin", {
      rank: w.position || i + 1,
      title: String(w.word || ""),
      hot: Number(w.hot_value || 0),
      url: "https://www.douyin.com/search/" + encodeURIComponent(w.word || ""),
    }));
  } catch (e) { out.errors.push("douyin: " + brief(e)); }
}

// ---------- 3c. 小红书搜索（DOM 卡片） ----------
if (page && want("xiaohongshu")) {
  try {
    await page.goto("https://www.xiaohongshu.com/search_result?keyword=" + encodeURIComponent(XHS_KW) + "&type=51");
    await page.waitForTimeout(3200);
    const dom = await page.evaluate(() => {
      const cards = [...document.querySelectorAll("section.note-item, .note-item")];
      return {
        count: cards.length,
        items: cards.slice(0, 30).map((c) => ({
          title: ((c.querySelector(".title span, .note-title") || {}).textContent || "").trim(),
          author: ((c.querySelector(".author .name, .name") || {}).textContent || "").trim(),
          like: ((c.querySelector(".like-wrapper .count, .count") || {}).textContent || "").trim(),
          href: (c.querySelector("a[href*='/search_result/'], a[href*='/explore/']") || {}).href || "",
        })),
      };
    });
    out.totals.xiaohongshu = dom.count;
    dom.items.forEach((it, i) => {
      if (!it.title) return;
      push("xiaohongshu", {
        rank: i + 1,
        title: it.title,
        author: it.author,
        hot: Number(String(it.like).replace(/[^\d.]/g, "")) || 0,
        url: it.href,
      });
    });
  } catch (e) { out.errors.push("xiaohongshu: " + brief(e)); }
}

// ---------- 3d. 头条搜索（DOM，补搜索维度） ----------
if (page && want("toutiao")) {
  for (const kw of TT_KWS) {
    try {
      await page.goto("https://so.toutiao.com/search?dvpf=pc&source=input&keyword=" + encodeURIComponent(kw));
      await page.waitForTimeout(2600);
      const rows = await page.evaluate(() => {
        const cards = [...document.querySelectorAll(".cs-card, .result-content > div")];
        const got = [];
        const seen = new Set();
        for (const c of cards) {
          const txt = (c.innerText || "").replace(/\s+/g, " ").trim();
          if (!txt || txt.length < 12) continue;
          const line = txt.split(" ").filter((s) => s.length > 6)[0] || "";
          const title = line.slice(0, 70);
          if (!title || seen.has(title)) continue;
          seen.add(title);
          let real = "";
          const a = c.querySelector('a[href*="search/jump"]');
          if (a) {
            try {
              const u = new URL(a.href);
              const q = u.searchParams.get("url") || u.searchParams.get("u") || "";
              if (q && /^https?:/.test(q)) real = decodeURIComponent(q);
            } catch (e) { /* 单个链接解析失败无所谓 */ }
          }
          got.push({ title, ctx: txt.slice(0, 110), url: real });
          if (got.length >= 14) break;
        }
        return got;
      });
      for (const r of rows) {
        if (/头条热榜|换一换/.test(r.ctx)) continue;
        push("toutiao_search", {
          rank: 0,
          title: r.title,
          ctx: r.ctx,
          kw: kw,
          hot: 0,
          url: r.url || "https://so.toutiao.com/search?keyword=" + encodeURIComponent(kw),
        });
      }
    } catch (e) { out.errors.push("ttSearch[" + kw + "]: " + brief(e)); }
  }
}

try {
  if (task) await task.finish({ keep: [] });
} catch (e) { /* 收尾失败不影响已采到的数据 */ }

console.log("@@JSON@@" + JSON.stringify(out));
"""


def _as_list(value: Any) -> list[str]:
    """把 "a,b" / ["a","b"] / None 统一成去空的字符串列表。"""
    if value is None:
        return []
    if isinstance(value, str):
        parts: Iterable[str] = value.split(",")
    else:
        parts = value
    return [str(p).strip() for p in parts if str(p).strip()]


def build_script(
    channels: Sequence[str] | None = None,
    keywords: Sequence[str] | str | None = None,
    xhs_kw: str = "",
    stamp: str = "",
) -> str:
    """生成要喂给 `ego-browser nodejs` 的 .mjs 文本（参数已烤进去）。"""
    chans = _as_list(channels) or list(CHANNELS)
    kws = _as_list(keywords) or list(DEFAULT_KEYWORDS)
    cfg = {
        "channels": chans,
        "keywords": kws,
        "xhsKw": (xhs_kw or "").strip() or kws[0] or DEFAULT_XHS_KW,
        "stamp": stamp or time.strftime("%Y%m%d-%H%M%S"),
    }
    return _SCRIPT_TEMPLATE.replace("__CFG__", json.dumps(cfg, ensure_ascii=False))


def parse_payload(blob: str) -> dict:
    """从 ego 的 stdout+stderr 混合输出里抠出 `@@JSON@@` 之后的 JSON。"""
    idx = str(blob or "").rfind(MARKER)
    if idx < 0:
        tail = " ".join(str(blob or "")[-500:].split())
        raise RuntimeError(f"ego 采集没有输出结果标记 {MARKER}；末尾输出：{tail or '(空)'}")
    rest = blob[idx + len(MARKER):]
    start = rest.find("{")
    if start < 0:
        raise RuntimeError("ego 输出标记后没有 JSON 对象")
    payload, _end = json.JSONDecoder().raw_decode(rest[start:])
    if not isinstance(payload, dict):
        raise RuntimeError("ego 输出标记后的 JSON 不是对象")
    return payload


def run_script(script_text: str, timeout: int = 300, exe: str = "") -> tuple[dict, float, int]:
    """把脚本写成临时 .mjs，用 **stdin 字节流** 喂给 `ego-browser nodejs`。

    返回 (payload, 耗时秒, 返回码)。stderr 才是 console.log 的落点，两路都拼。
    """
    binary = exe_or_raise(exe)
    tmp = Path(tempfile.mkdtemp(prefix="easel-ego-")) / f"cn-channels-{int(time.time())}.mjs"
    tmp.write_bytes(script_text.encode("utf-8"))
    t0 = time.time()
    try:
        proc = subprocess.run(
            [binary, "nodejs"],
            input=tmp.read_bytes(),
            capture_output=True,
            timeout=max(5, int(timeout or 300)),
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"ego 采集超时（{timeout}s）") from exc
    finally:
        try:
            tmp.unlink(missing_ok=True)
            tmp.parent.rmdir()
        except OSError:
            pass
    elapsed = round(time.time() - t0, 1)
    blob = (proc.stdout or b"").decode("utf-8", "replace") + "\n" + \
           (proc.stderr or b"").decode("utf-8", "replace")
    payload = parse_payload(blob)
    return payload, elapsed, proc.returncode


def snapshot(
    channels: Sequence[str] | None = None,
    keywords: Sequence[str] | str | None = None,
    xhs_kw: str = "",
    timeout: int = 300,
    *,
    use_cache: bool = True,
    exe: str = "",
) -> dict:
    """跑一次采集，返回 ego 的原始 payload。带进程内 TTL 缓存。"""
    chans = _as_list(channels) or list(CHANNELS)
    kws = _as_list(keywords) or list(DEFAULT_KEYWORDS)
    key = "|".join([",".join(chans), ",".join(kws), xhs_kw or "", exe or ""])
    now = time.time()
    hit = _CACHE.get(key)
    if use_cache and hit and now - hit.get("at", 0) < TTL:
        cached = dict(hit["data"])
        cached["_cached"] = True
        return cached

    payload, elapsed, rc = run_script(
        build_script(chans, kws, xhs_kw), timeout=timeout, exe=exe)
    payload["_elapsed"] = elapsed
    payload["_returncode"] = rc
    payload["_cached"] = False
    _CACHE[key] = {"at": time.time(), "data": payload}
    return payload


# ---------------------------------------------------------------- 结果整形


def dedupe_rows(rows: Sequence[dict]) -> list[dict]:
    """标题去重：去掉所有空白后小写比对（热榜与搜索经常撞同一条）。"""
    seen: set[str] = set()
    uniq: list[dict] = []
    for row in rows:
        title = str((row or {}).get("title") or "").strip()
        if not title:
            continue
        key = "".join(title.split()).lower()
        if key in seen:
            continue
        seen.add(key)
        uniq.append(row)
    return uniq


def collect(
    channels: Sequence[str] | str | None = None,
    keywords: Sequence[str] | str | None = None,
    xhs_kw: str = "",
    timeout: int = 300,
    *,
    use_cache: bool = True,
    exe: str = "",
) -> dict:
    """采集并整形。任何渠道失败只进 `errors`，不影响其它渠道。

    返回结构（对上层的稳定契约）：
        generatedAt  采集时间 ISO8601
        totals       渠道 → 条数（去重后）
        sources      渠道 → 条目列表
        errors       渠道级错误字符串
        _elapsed     子进程耗时（秒）
        _returncode  ego 返回码
    """
    wanted = _as_list(channels) or list(CHANNELS)
    errors: list[str] = []
    unknown = [c for c in wanted if c not in CHANNELS]
    for c in unknown:
        errors.append(f"{c}: 未知渠道（可选 {', '.join(CHANNELS)}）")
    wanted = [c for c in wanted if c in CHANNELS]

    raw = snapshot(wanted, keywords, xhs_kw, timeout, use_cache=use_cache, exe=exe)
    src = raw.get("sources") or {}
    totals: dict[str, int] = {}
    out_sources: dict[str, list[dict]] = {}

    for cid in wanted:
        items: list[dict] = []
        try:
            for bucket in BUCKETS.get(cid, [cid]):
                for row in src.get(bucket) or []:
                    if isinstance(row, dict):
                        items.append(row)
        except Exception as e:  # noqa: BLE001 —— 渠道隔离
            errors.append(f"{cid}: {type(e).__name__}: {e}"[:300])
        out_sources[cid] = dedupe_rows(items)
        totals[cid] = len(out_sources[cid])

    for err in raw.get("errors") or []:
        errors.append(str(err)[:300])
    # ego 自己报的错不一定带渠道前缀，补齐来源时间点便于排查
    return {
        "generatedAt": raw.get("generatedAt") or time.strftime("%Y-%m-%dT%H:%M:%S"),
        "totals": totals,
        "sources": out_sources,
        "errors": errors,
        "_elapsed": raw.get("_elapsed"),
        "_returncode": raw.get("_returncode"),
        "_cached": bool(raw.get("_cached")),
        "_spaceId": raw.get("spaceId") or "",
    }


def collect_channel(channel: str, **opts: Any) -> list[dict]:
    """只取一个渠道（trend_sources 的 ego kind 也走这条）。"""
    payload = collect(channels=[channel], **opts)
    return payload.get("sources", {}).get(channel, []) or []


# ---------------------------------------------------------------- 输出


def _resolve_out(path: str) -> Path:
    """`--out` 路径整形。落在 outputs/ 下的必须过统一路径规约（_sources 是系统目录）。"""
    target = Path(str(path)).expanduser()
    try:
        from output_paths import OUTPUTS_DIR, validate_output_path
    except Exception:  # noqa: BLE001 —— 脱离 Easel 仓库时按普通路径处理
        return target
    probe = target if target.is_absolute() else (Path.cwd() / target)
    try:
        probe.resolve().relative_to(Path(OUTPUTS_DIR).resolve())
    except ValueError:
        return target  # 不在 outputs/ 下，不归 path 规约管
    return Path(validate_output_path(target, allow_system=True, create_parent=True))


def write_json(payload: Any, path: str) -> Path:
    """写 UTF-8 无 BOM 的 JSON 文件。"""
    target = _resolve_out(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return target


# ---------------------------------------------------------------- 子命令


def cmd_collect(a: argparse.Namespace) -> int:
    try:
        payload = collect(
            channels=a.channels,
            keywords=a.keywords,
            xhs_kw=a.xhs_kw,
            timeout=a.timeout,
            use_cache=not a.no_cache,
            exe=a.exe,
        )
    except Exception as e:  # noqa: BLE001 —— 失败也要有结构化输出
        print(json.dumps({"generatedAt": time.strftime("%Y-%m-%dT%H:%M:%S"),
                          "totals": {}, "sources": {}, "errors": [f"{type(e).__name__}: {e}"[:300]],
                          "_elapsed": None, "_returncode": None}, ensure_ascii=False,
                         indent=2 if a.pretty else None))
        return 1
    text = json.dumps(payload, ensure_ascii=False, indent=2 if a.pretty else None)
    if a.out:
        try:
            path = write_json(payload, a.out)
        except Exception as e:  # noqa: BLE001 —— 路径规约拦下时给干净报错，别甩 traceback
            print(text)
            print(f"ERROR: 写文件失败：{type(e).__name__}: {e}", file=sys.stderr)
            return 2
        print(text)
        print(f"已写入 {path}", file=sys.stderr)
    else:
        print(text)
    return 0


def cmd_check(a: argparse.Namespace) -> int:
    exe = resolve_exe(a.exe)
    info: dict[str, Any] = {"exe": exe or "", "usable": bool(exe)}
    if exe:
        try:
            proc = subprocess.run([exe, "--version"], capture_output=True,
                                  timeout=30)
            blob = ((proc.stdout or b"") + (proc.stderr or b"")).decode("utf-8", "replace")
            lines = [ln.strip() for ln in blob.splitlines() if ln.strip()]
            info["version"] = lines[0] if lines else ""
            info["runtime"] = lines[1] if len(lines) > 1 else ""
            info["edition"] = lines[2] if len(lines) > 2 else ""
        except Exception as e:  # noqa: BLE001
            info["usable"] = False
            info["error"] = f"{type(e).__name__}: {e}"[:200]
    info["channels"] = list(CHANNELS)
    print(json.dumps(info, ensure_ascii=False))
    return 0 if info["usable"] else 1


def cmd_selftest(_a: argparse.Namespace) -> int:
    print("ego_trends 自检（离线，不启浏览器不联网）...", file=sys.stderr)

    # 1) 脚本生成：参数必须烤进文本，且不能再依赖 process.env
    script = build_script(["weibo", "bilibili"], "AI,大模型", "Agent")
    assert "__CFG__" not in script
    assert "process.env" not in script, "参数必须烤进脚本，不能走环境变量"
    assert '"AI"' in script and '"大模型"' in script, script[:400]
    cfg = json.loads(script.split("const CFG = ", 1)[1].split(";\n", 1)[0])
    assert cfg["channels"] == ["weibo", "bilibili"]
    assert cfg["xhsKw"] == "Agent"
    assert cfg["keywords"] == ["AI", "大模型"]
    # 没开的渠道整块不跑（省时间也省风控）
    assert 'want("douyin")' in script and 'want("weibo")' in script

    # 2) 结果标记解析：console.log 落在 stderr，末尾带 \r\n，前面还有噪声
    blob = 'node output noise\r\n@@JSON@@{"totals":{"weibo":2},"sources":{"weibo":[{"title":"a"}]},"errors":[]}\r\n'
    payload = parse_payload(blob)
    assert payload["totals"]["weibo"] == 2
    # stdout / stderr 两路都要能解析
    assert parse_payload("@@JSON@@{}") == {}

    # 3) 标题去重：去空白 + 小写
    rows = [{"title": "AI 大战"}, {"title": " ai大战 "}, {"title": "AI 大战"}, {"title": ""}]
    assert [r["title"] for r in dedupe_rows(rows)] == ["AI 大战"]

    # 4) exe 解析不抛异常
    got = resolve_exe("")
    assert got is None or isinstance(got, str)

    # 5) 渠道常量自洽
    assert set(BUCKET_TO_CHANNEL.values()) == set(CHANNELS)
    assert set(BUCKETS) == set(CHANNELS)

    print("✅ ego_trends 自检通过")
    return 0


def _utf8_stdio() -> None:
    """Windows 控制台默认 GBK，JSON 里的中文/emoji 会直接抛 UnicodeEncodeError。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError):
            pass


def main(argv: Sequence[str] | None = None) -> int:
    _utf8_stdio()
    ap = argparse.ArgumentParser(
        prog="ego_trends.py",
        description="用 ego 浏览器采集国内五渠道热点（微博/头条/B站/抖音/小红书）")
    sub = ap.add_subparsers(dest="cmd", metavar="{collect,check,selftest}")

    p = sub.add_parser("collect", help="采集并输出 JSON")
    p.add_argument("--channels", default=",".join(CHANNELS),
                   help="渠道，逗号分隔（默认 weibo,toutiao,bilibili,douyin,xiaohongshu）")
    p.add_argument("--keywords", default=",".join(DEFAULT_KEYWORDS),
                   help="AI 关键词，逗号分隔，用于头条搜索维度（默认 AI,人工智能,大模型）")
    p.add_argument("--xhs-kw", default="", help="小红书搜索关键词（默认取第一个 --keywords）")
    p.add_argument("--timeout", type=int, default=300, help="整次采集超时秒数（默认 300）")
    p.add_argument("--out", default="", help="另存 JSON 的路径（UTF-8 无 BOM）；不传只打印")
    p.add_argument("--no-cache", action="store_true", help="跳过进程内 TTL 缓存（默认 600 秒）")
    p.add_argument("--exe", default="", help="ego-browser 可执行文件路径（默认自动解析）")
    p.add_argument("--pretty", action="store_true", help="缩进输出（便于人读）")
    p.set_defaults(func=cmd_collect)

    c = sub.add_parser("check", help="检查 ego-browser 是否可用（打印 JSON）")
    c.add_argument("--exe", default="", help="ego-browser 可执行文件路径（默认自动解析）")
    c.set_defaults(func=cmd_check)

    sub.add_parser("selftest", help="离线自检（不启浏览器不联网）").set_defaults(func=cmd_selftest)

    a = ap.parse_args(argv)
    if not getattr(a, "func", None):
        ap.print_help()
        return 1
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main())
