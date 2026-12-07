"""Bundled ego-browser collector for 热点雷达 (same v1 stdout contract as builtin.py).

为什么单独一个脚本、而不是走 worker：DSH/ego 要起一个 Chromium 进程树，而采集 worker 外面套着
Job Object —— 内存上限 512 MB、CPU 上限 30 秒（见 process_limits.py）。ego 一开就爆。
所以 `runner.collect()` 对这个脚本走「父进程内直接跑」的分支，只保留超时与输出大小约束。

数据来自 skills/shared/scripts/ego_trends.py：用它驱动本机已登录的 ego 浏览器，
采集国内五渠道热榜，再按 AI 关键词过滤 + 打分排序。注意它需要用户本机 ego 处于可用状态。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from easel.trends.protocol import CollectorError, utc_now, validate_payload, web_url  # noqa: E402

#: 五渠道里最稳的三个做默认（小红书/抖音的 DOM 抓取偶发超时，会拖长整次采集）
DEFAULT_CHANNELS = ("weibo", "toutiao", "bilibili")
DEFAULT_KEYWORDS = ("AI", "人工智能", "大模型", "智能体")
DEFAULT_TIMEOUT = 90
DEFAULT_LIMIT = 40


def _skill_scripts() -> Path:
    return Path(__file__).resolve().parents[2] / "skills" / "shared" / "scripts"


def _parse(argv: list[str]) -> dict:
    """极简参数解析（不引 argparse 以保持输出干净；只认下面这几个开关）。"""
    options = {"channels": list(DEFAULT_CHANNELS), "keywords": list(DEFAULT_KEYWORDS),
               "timeout": DEFAULT_TIMEOUT, "limit": DEFAULT_LIMIT, "include_non_ai": False}
    index = 0
    while index < len(argv):
        flag = argv[index]
        value = argv[index + 1] if index + 1 < len(argv) else ""
        if flag == "--channels" and value:
            options["channels"] = [c.strip() for c in value.split(",") if c.strip()]
        elif flag == "--keywords" and value:
            options["keywords"] = [k.strip() for k in value.split(",") if k.strip()]
        elif flag == "--timeout" and value.isdigit():
            options["timeout"] = max(10, min(115, int(value)))
        elif flag == "--limit" and value.isdigit():
            options["limit"] = max(1, min(200, int(value)))
        elif flag == "--include-non-ai":
            options["include_non_ai"] = True
        else:
            raise SystemExit(f"unknown argument: {flag}")
        index += 2 if (value and not flag == "--include-non-ai") else 1
    return options


def _heat_text(value: object) -> tuple[float | None, str]:
    """把 ego 渠道的 raw_heat 变成 (数值, 人类可读)。"""
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None, ""
    if number <= 0:
        return None, ""
    if number >= 10000:
        return number, f"{number / 10000:.1f}万"
    return number, str(int(number))


def _safe_url(value: object) -> str | None:
    """热点链接：只做合法性校验，**不截断**。

    踩过的坑：早先按 800 字符截断 URL，头条那串带 `?log_pb={...}` 的长链接被切掉尾巴，
    协议层的 web_url 判非法，整次采集直接 invalid_response —— 一个链接废掉整轮数据。
    现在：http(s) 就原样留下，其它（空、javascript:…）丢链接保条目。
    """
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        return web_url(raw, optional=True) or None
    except CollectorError:
        return None


def collect(options: dict) -> dict:
    scripts = _skill_scripts()
    if not (scripts / "ego_trends.py").is_file():
        raise RuntimeError("skills/shared/scripts/ego_trends.py 不存在，ego 采集不可用")
    sys.path.insert(0, str(scripts))
    import ego_trends  # noqa: E402  同仓库技能脚本
    import trend_sources as ts  # noqa: E402  AI 判定与行协议

    payload = ego_trends.collect(channels=list(options["channels"]),
                                 keywords=list(options["keywords"]),
                                 timeout=int(options["timeout"]),
                                 use_cache=True)
    rows: list[dict] = []
    for bucket, items in (payload.get("sources") or {}).items():
        for item in items or []:
            title = str((item or {}).get("title") or "").strip()
            if not title:
                continue
            match = ts.match_ai(title)
            if not (options["include_non_ai"] or match["is_ai"]):
                continue
            number, text = _heat_text((item or {}).get("hot"))
            rows.append({
                "title": title[:300],
                "url": _safe_url((item or {}).get("url")),
                "heat": {"value": number, "text": text, "unit": ""},
                "_channel": bucket,
                "_kw": ",".join(match["strong"] + match["entity"]),
            })
    if not rows:
        errors = payload.get("errors") or []
        detail = "; ".join(str(e)[:80] for e in errors[:3])
        raise RuntimeError(f"ego 采集没有命中 AI 关键词的条目{('：' + detail) if detail else ''}")

    rows.sort(key=lambda row: row["heat"]["value"] or 0, reverse=True)
    rows = rows[: int(options["limit"])]
    return {"version": 1, "fetched_at": utc_now(),
            "items": [{"title": row["title"], "url": row["url"] or None,
                       "heat": row["heat"], "id": None} for row in rows]}


def main() -> int:
    try:
        options = _parse(sys.argv[1:])
        payload = collect(options)
        # id=None 让协议层按 url/title 派生稳定 id（我们自己不需要编）
        for item in payload["items"]:
            item.pop("id", None)
        payload = validate_payload(payload)
        print(json.dumps(payload, ensure_ascii=False))
        return 0
    except SystemExit as exc:  # 参数错误
        print(str(exc), file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001 —— stderr 只给人看，不是 API 响应
        print(f"ego collector failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
