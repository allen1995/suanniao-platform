"""Four-stage lead crawl orchestration (discover -> fetch -> funnel -> score) with SSE events."""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import shlex
import subprocess
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from .models import BusinessProfile, CRAWL_STAGES, EgoConfig, PLATFORM_IDS, utc_now_iso
from .risk import RiskGuard
from .score import score_batch
from .storage import LeadStorage

CollectorFn = Callable[
    [list[str], list[str], int, BusinessProfile, EgoConfig, dict[str, Any]],
    Awaitable[list[dict[str, Any]]] | list[dict[str, Any]],
]


@dataclass
class CrawlRunState:
    """Live state and buffered SSE event history for a crawl run."""

    run_id: str
    profile_id: str
    channels: list[str]
    keywords: list[str]
    max_items: int
    status: str = "running"
    started_at: str = field(default_factory=utc_now_iso)
    finished_at: str = ""
    error: str = ""
    stages: dict[str, dict[str, Any]] = field(default_factory=lambda: {
        stage: {"stage": stage, "status": "pending", "count": 0, "total": 0, "elapsed_ms": 0, "message": ""}
        for stage in CRAWL_STAGES
    })
    funnel: dict[str, int] = field(default_factory=lambda: {
        "discovered": 0,
        "fetched": 0,
        "funneled": 0,
        "scored": 0,
    })
    events: list[dict[str, Any]] = field(default_factory=list)
    subscribers: list[asyncio.Queue[dict[str, Any] | None]] = field(default_factory=list)
    stop_event: asyncio.Event = field(default_factory=asyncio.Event)
    task: asyncio.Task[Any] | None = None

    def to_batch_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "profile_id": self.profile_id,
            "channels": self.channels,
            "keywords": self.keywords,
            "max_items": self.max_items,
            "status": self.status,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "error": self.error,
            "stages": self.stages,
            "funnel": self.funnel,
        }


def _dedupe_key(item: dict[str, Any]) -> str:
    explicit = str(item.get("lead_id") or "").strip()
    if explicit:
        return explicit
    plat = str(item.get("platform") or "").strip()
    author = str(item.get("author") or item.get("author_id") or "").strip()
    comment = str(item.get("comment") or "").strip()
    return hashlib.sha1(f"{plat}|{author}|{comment}".encode("utf-8")).hexdigest()


def _default_subprocess_or_empty(
    channels: list[str],
    keywords: list[str],
    max_items: int,
    profile: BusinessProfile,
    ego: EgoConfig,
    policy: dict[str, Any],
) -> list[dict[str, Any]]:
    """Run optional `EASEL_LEAD_CRAWL_CMD` subprocess and parse JSON lines; otherwise return empty."""
    cmd_tpl = os.environ.get("EASEL_LEAD_CRAWL_CMD", "").strip()
    if not cmd_tpl:
        return []
    args = shlex.split(cmd_tpl)
    env = dict(os.environ)
    env.update({
        "LEAD_PROFILE_ID": profile.profile_id,
        "LEAD_CHANNELS": ",".join(channels),
        "LEAD_KEYWORDS": ",".join(keywords),
        "LEAD_MAX_ITEMS": str(max_items),
        "EGO_PORT": str(ego.port),
        "EGO_ENABLED": "1" if ego.enabled else "0",
        "LEAD_POLICY_TIER": str(policy.get("tier") or "standard"),
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUTF8": "1",
    })
    proc = subprocess.run(
        args,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=max(10, ego.timeout_sec),
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or proc.stdout.strip() or "采集子进程返回非零退出码")
    stdout = proc.stdout.strip()
    if not stdout:
        return []
    if stdout.startswith("["):
        data = json.loads(stdout)
        return [row for row in data if isinstance(row, dict)] if isinstance(data, list) else []
    rows: list[dict[str, Any]] = []
    for line in stdout.splitlines():
        s = line.strip()
        if not s:
            continue
        obj = json.loads(s)
        if isinstance(obj, dict):
            rows.append(obj)
    return rows


class CrawlManager:
    """Coordinates async crawl runs, subprocess hooks, persistence, and SSE broadcasting."""

    def __init__(
        self,
        storage: LeadStorage,
        risk: RiskGuard,
        collector: CollectorFn | None = None,
    ) -> None:
        self.storage = storage
        self.risk = risk
        self.collector: CollectorFn = collector or _default_subprocess_or_empty
        self._runs: dict[str, CrawlRunState] = {}

    def _emit(self, run: CrawlRunState, event_name: str, payload: dict[str, Any]) -> None:
        evt = {"event": event_name, "data": payload}
        run.events.append(evt)
        for q in list(run.subscribers):
            q.put_nowait(evt)

    def _finish_subscribers(self, run: CrawlRunState) -> None:
        for q in list(run.subscribers):
            q.put_nowait(None)

    def get_run(self, profile_id: str, run_id: str | None = None) -> CrawlRunState | dict[str, Any] | None:
        if run_id and run_id in self._runs:
            run = self._runs[run_id]
            if run.profile_id == profile_id:
                return run
        if run_id is None:
            matching = [r for r in self._runs.values() if r.profile_id == profile_id]
            if matching:
                matching.sort(key=lambda r: r.started_at, reverse=True)
                return matching[0]
            batches = self.storage.list_batch_runs(profile_id, limit=1)
            return batches[0] if batches else None
        return self.storage.read_batch_run(profile_id, run_id)

    async def start_run(
        self,
        profile_id: str,
        channels: list[str] | None = None,
        keywords: list[str] | None = None,
        max_items: int | None = None,
    ) -> CrawlRunState:
        """Start an async 4-stage crawl run and return its initial state immediately."""
        profile = self.storage.read_profile(profile_id)
        channel_cfg = self.storage.read_channels(profile_id)
        policy = self.risk.get_active_policy(profile_id)
        per_run_cap = int(policy["config"]["per_run_cap"])

        chosen_channels = [c for c in (channels or channel_cfg.enabled_channels) if c in PLATFORM_IDS]
        if not chosen_channels:
            raise ValueError("请至少选择一个有效渠道")

        chosen_keywords = [k.strip() for k in (keywords or profile.keywords) if str(k).strip()]
        if not chosen_keywords and profile.what.strip():
            chosen_keywords = [profile.what.strip()[:24]]

        effective_max = min(max(1, int(max_items or per_run_cap)), per_run_cap)
        run_id = f"run-{uuid.uuid4().hex[:10]}"
        run = CrawlRunState(
            run_id=run_id,
            profile_id=profile_id,
            channels=chosen_channels,
            keywords=chosen_keywords,
            max_items=effective_max,
        )
        self._runs[run_id] = run
        self.storage.write_batch_run(profile_id, run_id, run.to_batch_dict())
        run.task = asyncio.create_task(self._execute_run(run))
        return run

    async def stop_run(self, profile_id: str, run_id: str) -> dict[str, Any]:
        run = self._runs.get(run_id)
        if run is None or run.profile_id != profile_id:
            batch = self.storage.read_batch_run(profile_id, run_id)
            if batch is None:
                raise KeyError(f"采集批次不存在: {run_id}")
            return batch
        run.stop_event.set()
        if run.task is not None and not run.task.done():
            await asyncio.sleep(0)
        return run.to_batch_dict()

    async def _execute_run(self, run: CrawlRunState) -> None:
        profile = self.storage.read_profile(run.profile_id)
        ego = self.storage.read_ego(run.profile_id)
        policy = self.risk.get_active_policy(run.profile_id)

        try:
            # Stage 1: discover
            t0 = time.monotonic()
            run.stages["discover"]["status"] = "running"
            self._emit(run, "stage", {"run_id": run.run_id, **run.stages["discover"], "funnel": run.funnel})

            allowed_channels: list[str] = []
            channel_caps: dict[str, int] = {}
            skipped_reasons: list[str] = []
            for ch in run.channels:
                allowed, reason = self.risk.check_crawl_quota(run.profile_id, ch, run.max_items)
                if allowed > 0:
                    allowed_channels.append(ch)
                    channel_caps[ch] = allowed
                elif reason:
                    skipped_reasons.append(reason)

            discovered_count = len(allowed_channels) * max(1, len(run.keywords))
            run.funnel["discovered"] = discovered_count
            run.stages["discover"].update({
                "status": "done",
                "count": discovered_count,
                "total": len(run.channels),
                "elapsed_ms": int((time.monotonic() - t0) * 1000),
                "message": "; ".join(skipped_reasons) if skipped_reasons else f"已锁定 {len(allowed_channels)} 个可用渠道",
            })
            self._emit(run, "stage", {"run_id": run.run_id, **run.stages["discover"], "funnel": run.funnel})
            self.storage.write_batch_run(run.profile_id, run.run_id, run.to_batch_dict())

            if run.stop_event.is_set():
                raise asyncio.CancelledError()

            # Stage 2: fetch
            t1 = time.monotonic()
            run.stages["fetch"]["status"] = "running"
            self._emit(run, "stage", {"run_id": run.run_id, **run.stages["fetch"], "funnel": run.funnel})

            fetched_items: list[dict[str, Any]] = []
            if allowed_channels:
                if asyncio.iscoroutinefunction(self.collector):
                    raw_result = await self.collector(
                        allowed_channels, run.keywords, run.max_items, profile, ego, policy
                    )
                else:
                    raw_result = await asyncio.to_thread(
                        self.collector, allowed_channels, run.keywords, run.max_items, profile, ego, policy
                    )
                per_plat_count: dict[str, int] = {}
                for row in raw_result or []:
                    if not isinstance(row, dict):
                        continue
                    plat = str(row.get("platform") or allowed_channels[0]).strip()
                    if plat not in channel_caps:
                        continue
                    if per_plat_count.get(plat, 0) >= channel_caps[plat]:
                        continue
                    if len(fetched_items) >= run.max_items:
                        break
                    item = dict(row)
                    item["platform"] = plat
                    item["run_id"] = run.run_id
                    fetched_items.append(item)
                    per_plat_count[plat] = per_plat_count.get(plat, 0) + 1
                for plat, cnt in per_plat_count.items():
                    self.risk.record_crawl(run.profile_id, plat, cnt)

            self.storage.write_raw_run(run.profile_id, run.run_id, fetched_items)
            run.funnel["fetched"] = len(fetched_items)
            run.stages["fetch"].update({
                "status": "done",
                "count": len(fetched_items),
                "total": run.max_items,
                "elapsed_ms": int((time.monotonic() - t1) * 1000),
                "message": (
                    f"抓取完成 {len(fetched_items)} 条原始评论"
                    if fetched_items
                    else "本轮实采 0 条（可配置 EASEL_LEAD_CRAWL_CMD 或开启本地 EGO 浏览器）"
                ),
            })
            self._emit(run, "stage", {"run_id": run.run_id, **run.stages["fetch"], "funnel": run.funnel})
            self.storage.write_batch_run(run.profile_id, run.run_id, run.to_batch_dict())

            if run.stop_event.is_set():
                raise asyncio.CancelledError()

            # Stage 3: funnel (dedup + substantive comment filter)
            t2 = time.monotonic()
            run.stages["funnel"]["status"] = "running"
            self._emit(run, "stage", {"run_id": run.run_id, **run.stages["funnel"], "funnel": run.funnel})

            seen: set[str] = set()
            funneled: list[dict[str, Any]] = []
            for row in fetched_items:
                comment_txt = str(row.get("comment") or "").strip()
                if len(comment_txt) < 2:
                    continue
                key = _dedupe_key(row)
                if key in seen:
                    continue
                seen.add(key)
                funneled.append(row)

            run.funnel["funneled"] = len(funneled)
            run.stages["funnel"].update({
                "status": "done",
                "count": len(funneled),
                "total": len(fetched_items),
                "elapsed_ms": int((time.monotonic() - t2) * 1000),
                "message": f"去重漏斗保留 {len(funneled)} 条有效线索",
            })
            self._emit(run, "stage", {"run_id": run.run_id, **run.stages["funnel"], "funnel": run.funnel})

            if run.stop_event.is_set():
                raise asyncio.CancelledError()

            # Stage 4: score
            t3 = time.monotonic()
            run.stages["score"]["status"] = "running"
            self._emit(run, "stage", {"run_id": run.run_id, **run.stages["score"], "funnel": run.funnel})

            scored = score_batch(funneled, profile, run_id=run.run_id)
            self.storage.write_scored_run(run.profile_id, run.run_id, scored)

            run.funnel["scored"] = len(scored)
            run.stages["score"].update({
                "status": "done",
                "count": len(scored),
                "total": len(funneled),
                "elapsed_ms": int((time.monotonic() - t3) * 1000),
                "message": f"五维打分完成，共 {len(scored)} 条",
            })
            run.status = "completed"
            run.finished_at = utc_now_iso()
            self.storage.write_batch_run(run.profile_id, run.run_id, run.to_batch_dict())
            self._emit(run, "stage", {"run_id": run.run_id, **run.stages["score"], "funnel": run.funnel})
            self._emit(run, "done", run.to_batch_dict())
        except asyncio.CancelledError:
            run.status = "stopped"
            run.finished_at = utc_now_iso()
            self.storage.write_batch_run(run.profile_id, run.run_id, run.to_batch_dict())
            self._emit(run, "stopped", run.to_batch_dict())
        except Exception as exc:
            run.status = "failed"
            run.error = str(exc)[:300]
            run.finished_at = utc_now_iso()
            self.storage.write_batch_run(run.profile_id, run.run_id, run.to_batch_dict())
            self._emit(run, "error", {"run_id": run.run_id, "error": run.error})
        finally:
            self._finish_subscribers(run)

    async def subscribe(self, profile_id: str, run_id: str | None = None):
        """Yield SSE event dictionaries for a live or completed crawl run."""
        run_or_batch = self.get_run(profile_id, run_id)
        if run_or_batch is None:
            yield {"event": "error", "data": json.dumps({"error": "未找到采集批次"}, ensure_ascii=False)}
            return

        if isinstance(run_or_batch, dict):
            stages = run_or_batch.get("stages") or {}
            funnel = run_or_batch.get("funnel") or {}
            for stage_name in CRAWL_STAGES:
                st = stages.get(stage_name)
                if isinstance(st, dict):
                    yield {
                        "event": "stage",
                        "data": json.dumps({"run_id": run_or_batch.get("run_id"), **st, "funnel": funnel}, ensure_ascii=False),
                    }
            yield {"event": "done", "data": json.dumps(run_or_batch, ensure_ascii=False)}
            return

        run = run_or_batch
        q: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        run.subscribers.append(q)
        try:
            sent_idx = 0
            for evt in list(run.events):
                yield {"event": evt["event"], "data": json.dumps(evt["data"], ensure_ascii=False)}
                sent_idx += 1
            if run.status in ("completed", "stopped", "failed"):
                return
            while True:
                item = await q.get()
                if item is None:
                    break
                # Skip events already yielded during initial replay if appended concurrently
                if sent_idx < len(run.events) and item in run.events[:sent_idx]:
                    continue
                yield {"event": item["event"], "data": json.dumps(item["data"], ensure_ascii=False)}
        finally:
            if q in run.subscribers:
                run.subscribers.remove(q)
