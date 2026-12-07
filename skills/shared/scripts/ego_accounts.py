#!/usr/bin/env python3
"""ego_accounts.py — 用**本机 ego 浏览器已登录的账号**读出各平台账号信息。

为什么不导出 cookie：ego 只暴露 `import` / `skill` / `nodejs` 三个命令，没有 cookie 导出面。
所以这里走的是「用登录态读页面」——TaskSpace 打开创作者中心，从 DOM 上读昵称与几个公开数字。

用法
----
    python skills/shared/scripts/ego_accounts.py            # 读全部平台
    python skills/shared/scripts/ego_accounts.py --platform bilibili douyin
    python skills/shared/scripts/ego_accounts.py --no-write  # 只打印，不落盘

输出
----
    outputs/_accounts/accounts.json
    [
      {"platform": "bilibili", "nickname": "…", "followers": 19, "works": 5,
       "url": "...", "fetched_at": "2026-11-27T20:30:00+08:00", "conf": 0.8, "note": ""}
    ]

纪律
----
* 读不到的字段一律 ``null``，**不填 0、不估算**。
* 每个字段带 ``conf``：选择器/正则是启发式的，平台改版会漂移，低分项必须人工核。
* 只读公开主页上已经显示的昵称与数字；**不读手机号、实名、身份证等 PII**。
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timezone, timedelta
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
EGO_EXE_NAMES = ("ego-browser.exe", "ego-browser")

PLATFORMS = {
    "bilibili": {"name": "B站", "url": "https://space.bilibili.com/"},
    "douyin": {"name": "抖音", "url": "https://creator.douyin.com/creator-micro/home"},
    "xiaohongshu": {"name": "小红书", "url": "https://creator.xiaohongshu.com/new/home"},
    "youtube": {"name": "YouTube", "url": "https://studio.youtube.com/"},
    "toutiao": {"name": "头条", "url": "https://mp.toutiao.com/profile_v4/index"},
}


def find_ego() -> Path | None:
    """ego-browser.exe：先查 active_version_dir，再按版本号取最大者。"""
    home = Path(os.environ.get("USERPROFILE") or Path.home())
    active = home / ".local" / "share" / "ego" / "active_version_dir" / "ego-browser.exe"
    if active.is_file():
        return active
    roots = [home / ".local" / "share" / "ego", home / "AppData" / "Local" / "ego"]
    best: tuple[tuple[int, ...], Path] | None = None
    for root in roots:
        if not root.is_dir():
            continue
        for exe in root.rglob("ego-browser.exe"):
            version = tuple(int(p) for p in "".join(ch if ch.isdigit() else " " for ch in exe.parent.name).split())[:4]
            if best is None or version > best[0]:
                best = (version, exe)
    return best[1] if best else None


_JS = r"""
const fs = await import("node:fs/promises");
const P = JSON.parse(await fs.readFile("__PAYLOAD__", "utf8"));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const OUT = { ok: false, items: [], error: null };

const task = await taskSpace(P.space);
const page = await task.page("p1");
try {
  for (const item of P.platforms) {
    const row = { platform: item.key, url: item.url, nickname: null, followers: null,
                  following: null, likes: null, plays: null, works: null, conf: 0, note: "" };
    try {
      await page.goto(item.url, { waitUntil: "domcontentloaded", timeout: 45000 });
      await sleep(item.wait_ms || 2500);
      const data = await page.evaluate(() => {
        const body = (document.body && document.body.innerText) || "";
        const text = body.replace(/\s+/g, " ").slice(0, 4000);
        const pick = (re) => { const m = text.match(re); return m ? String(m[1]) : null; };
        // 两种排版都存在：数字在前（「12 关注数」）和标签在前（「粉丝数 257」）。
        // 两边都取，冲突就判歧义，不许挑一个当答案。
        const pair = (label) => {
          const after = new RegExp(label + "(?:数)?\\s*[：:]?\\s*([0-9]+(?:\\.[0-9]+)?\\s*万?)");
          const before = new RegExp("([0-9]+(?:\\.[0-9]+)?\\s*万?)\\s*(?:" + label + ")(?:数)?");
          const a = text.match(after), b = text.match(before);
          const va = a && a[1] ? a[1].trim() : null;
          const vb = b && b[1] ? b[1].trim() : null;
          // 优先「标签在前」；两种解读不一致时把差异留在 note 里，不悄悄挑一个。
          return { value: va || vb, alt: (va && vb && va !== vb) ? ("标签在前 " + va + " / 数字在前 " + vb) : null };
        };
        // 「粉丝指数」不是粉丝数，明确排除
        const followers = pair("粉丝(?!指数)");
        const following = pair("关注");
        const likes = (() => {
          const a = text.match(/(?:获赞与收藏|获赞数|获赞)\s*[：:]?\s*([0-9.]+(?:\s*万)?)/);
          const b = text.match(/([0-9.]+(?:\s*万)?)\s*(?:获赞与收藏|获赞数|获赞)/);
          const va = a ? a[1].trim() : null, vb = b ? b[1].trim() : null;
          if (va && vb && va !== vb) return { value: null, conflict: va + "≠" + vb };
          return { value: va || vb, conflict: null };
        })();
        const works = pair("作品|投稿|笔记|视频");

        const title = document.title || "";
        const firstSeg = title.split(/[-–|·]/)[0].trim();
        let nickname = null;
        // 抖音：昵称紧挨着「抖音号：」；小红书：紧挨着「发布笔记」；B站：紧挨着「更换头像」
        const dy = text.match(/(\S{1,24})\s*抖音号[：:]\s*([0-9]+)/);
        const xhs = text.match(/创作服务平台\s+(\S{1,24})\s+发布笔记/);
        const header = text.match(/更换头像\s+(\S{1,24})/);
        if (dy) { nickname = dy[1]; }
        else if (xhs) { nickname = xhs[1]; }
        else if (header) { nickname = header[1]; }
        else if (firstSeg) {
          const cand = firstSeg.replace(/(的个人空间|个人主页|的创作中心|创作中心|的主页)$/,"").trim();
          nickname = cand || null;
        }
        const GENERIC = /(创作者中心|创作服务平台|创作者工作室|创作中心|创作平台|后台|主页|中心)$/;
        const PLATFORM_NAMES = /^(抖音|小红书|YouTube|哔哩哔哩|B站|今日头条|头条|头条号|创作者中心)$/;
        if (nickname && (GENERIC.test(nickname) || PLATFORM_NAMES.test(nickname))) nickname = null;

        // 有「抖音号/小红书账号/更换头像」= 这个 ego profile 确实登录了该平台
        const loggedInEgo = /抖音号[：:]\s*[0-9]+/.test(text)
          || /小红书账号[：:]/.test(text)
          || /更换头像/.test(text)
          || /退出登录|切换账号/.test(text);
        const allZero = [followers.value, following.value, likes.value]
          .every((v) => v && /^0(\.0+)?\s*万?$/.test(v.trim()));
        return {
          title, nickname,
          followers: allZero ? null : followers.value,
          following: allZero ? null : following.value,
          likes: allZero ? null : likes.value,
          works: works.value,
          alts: [followers.alt, following.alt, likes.alt].filter(Boolean),
          allZero, loggedInEgo,
          sample: text.slice(0, 200),
        };
      });
      row.title = data.title;
      row.logged_in_ego = !!data.loggedInEgo;
      if (data.nickname) { row.nickname = data.nickname.trim(); row.conf += 0.3; }
      if (data.followers) { row.followers_raw = data.followers; row.conf += 0.3; }
      if (data.works) { row.works_raw = data.works; row.conf += 0.15; }
      if (data.likes) { row.likes_raw = data.likes; row.conf += 0.1; }
      if (data.following) { row.following_raw = data.following; }
      if (data.alts && data.alts.length) {
        row.note = "同一读数有两种解读（" + data.alts.join("；") + "），已按标签在前取值，请人工核一次";
        row.conf = Math.min(row.conf, 0.3);
      }
      if (data.allZero) { row.note = row.note || "三个计数全是 0，疑似未登录占位，已按 null 记录"; row.conf = Math.min(row.conf, 0.2); }
      if (!row.nickname && !row.followers_raw) { row.note = row.note || "页面上没读到昵称/粉丝，可能未登录或已改版"; }
      row.sample = data.sample;
    } catch (e) {
      row.note = "打开失败：" + String(e).slice(0, 120);
    }
    OUT.items.push(row);
  }
  OUT.ok = true;
} catch (e) {
  OUT.error = String(e).slice(0, 300);
} finally {
  try { await task.finish({ keep: [] }); } catch (e) { /* 关不掉不致命 */ }
}
console.log("EGO_RESULT:" + JSON.stringify(OUT));
"""


def _num(raw: str | None) -> int | None:
    """把 "19" / "1.2万" 这类页面读数转成整数；解析不了就返回 None，不估算。"""
    if not raw:
        return None
    text = str(raw).replace(" ", "").replace(",", "")
    try:
        if "万" in text:
            return int(float(text.replace("万", "")) * 10000)
        return int(float(text))
    except ValueError:
        return None


def run_ego(platforms: list[str], exe: Path, wait_ms: int = 2500) -> dict:
    payload = {
        "space": "easel-accounts",
        "platforms": [
            {"key": key, "url": PLATFORMS[key]["url"], "wait_ms": wait_ms}
            for key in platforms if key in PLATFORMS
        ],
    }
    with tempfile.TemporaryDirectory(prefix="easel-ego-accounts-") as tmp:
        payload_path = Path(tmp) / "payload.json"
        script_path = Path(tmp) / "script.mjs"
        payload_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        script_path.write_text(_JS.replace("__PAYLOAD__", payload_path.as_posix()), encoding="utf-8")
        # ego 的 console.log 走 stderr，且脚本不继承环境变量，所以 stdout/stderr 都要看。
        done = subprocess.run([str(exe), "nodejs"], input=script_path.read_bytes(),
                              capture_output=True, timeout=240)
    text = (done.stdout or b"").decode("utf-8", "replace") + (done.stderr or b"").decode("utf-8", "replace")
    marker = "EGO_RESULT:"
    start = text.rfind(marker)
    if start < 0:
        raise RuntimeError(f"ego 没有返回可解析的结果：{text[-400:]}")
    body = text[start + len(marker):].strip()
    end = body.rfind("}")
    try:
        return json.loads(body[: end + 1] if end >= 0 else body)
    except json.JSONDecodeError as error:
        raise RuntimeError(f"结果不是合法 JSON（{error}）：{body[-400:]}") from None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="用 ego 浏览器读取各平台账号信息")
    parser.add_argument("--platform", nargs="*", default=None,
                        help=f"只读指定平台：{', '.join(PLATFORMS)}")
    parser.add_argument("--wait-ms", type=int, default=2500, help="每页打开后等待渲染的毫秒数")
    parser.add_argument("--no-write", action="store_true", help="只打印，不写 outputs/_accounts/accounts.json")
    args = parser.parse_args(argv)

    exe = find_ego()
    if exe is None:
        print("找不到 ego-browser.exe：请安装 ego lite，或把 ego-browser 放到 PATH", file=sys.stderr)
        return 2

    keys = args.platform or list(PLATFORMS)
    unknown = [k for k in keys if k not in PLATFORMS]
    if unknown:
        print(f"未知平台：{', '.join(unknown)}", file=sys.stderr)
        return 2

    try:
        payload = run_ego(keys, exe, args.wait_ms)
    except (RuntimeError, subprocess.TimeoutExpired, OSError) as error:
        print(f"ego 读取失败：{error}", file=sys.stderr)
        return 1

    if not payload.get("ok"):
        print(f"ego 内部错误：{payload.get('error')}", file=sys.stderr)
        return 1

    now = datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")
    rows = []
    for item in payload.get("items", []):
        cfg = PLATFORMS.get(item["platform"], {})
        rows.append({
            "platform": item["platform"],
            "name": cfg.get("name", item["platform"]),
            "nickname": item.get("nickname") or None,
            "followers": _num(item.get("followers_raw")),
            "following": _num(item.get("following_raw")),
            "likes": _num(item.get("likes_raw")),
            "plays": _num(item.get("plays_raw")),
            "works": _num(item.get("works_raw")),
            "ego_logged_in": bool(item.get("logged_in_ego")),
            "url": item.get("url"),
            "title": item.get("title"),
            "fetched_at": now,
            "conf": round(float(item.get("conf") or 0), 2),
            "note": item.get("note") or ("" if item.get("conf") else "未读到可识别字段（未登录或页面已改版）"),
        })

    out_path = PROJECT_ROOT / "outputs" / "_accounts" / "accounts.json"
    if not args.no_write:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"已写入 {out_path}", file=sys.stderr)

    print(json.dumps(rows, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
