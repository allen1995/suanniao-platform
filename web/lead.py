"""FastAPI APIRouter for `/api/leads/*` (M8 lead-hunting backend)."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field, StrictBool
from sse_starlette.sse import EventSourceResponse

from easel.lead import (
    ConfirmationRequiredError,
    LeadService,
    RiskLimitError,
)
from easel.lead.models import PolicyTierName, QueueStatus, ToneName

PROJECT_ROOT = Path(__file__).resolve().parents[1]
LEADS_ROOT = PROJECT_ROOT / "outputs" / "_leads"

_SERVICES: dict[str, LeadService] = {}

router = APIRouter(prefix="/api/leads", tags=["leads"])


def leads_root_path() -> Path:
    """Resolve the active leads storage root (respecting `EASEL_LEADS_DIR`)."""
    env_dir = os.environ.get("EASEL_LEADS_DIR", "").strip()
    return Path(env_dir) if env_dir else LEADS_ROOT


def get_service() -> LeadService:
    """Return a cached `LeadService` keyed by resolved storage root."""
    root = leads_root_path().resolve()
    key = str(root)
    svc = _SERVICES.get(key)
    if svc is None:
        svc = LeadService(root)
        _SERVICES[key] = svc
    return svc


# ---- Request Schemas ----

class ProfileSwitchRequest(BaseModel):
    profile_id: str = Field(..., min_length=1, max_length=64)


class BusinessProfileUpdateRequest(BaseModel):
    profile_id: str | None = Field(default=None, max_length=64)
    name: str | None = Field(default=None, max_length=120)
    what: str | None = Field(default=None, max_length=1000)
    who: str | None = Field(default=None, max_length=1000)
    ticket_size: str | None = Field(default=None, max_length=200)
    region: str | None = Field(default=None, max_length=200)
    excluded_customers: list[str] | None = None
    keywords: list[str] | None = None
    pain_points: list[str] | None = None
    tone_default: ToneName | None = None
    extra: dict[str, Any] | None = None
    activate: StrictBool = True


class EgoConfigUpdateRequest(BaseModel):
    enabled: StrictBool | None = None
    port: int | None = Field(default=None, ge=1024, le=65535)
    timeout_sec: int | None = Field(default=None, ge=5, le=600)
    concurrency: int | None = Field(default=None, ge=1, le=10)
    headless: StrictBool | None = None
    use_playwright_fallback: StrictBool | None = None


class ChannelPolicyUpdateRequest(BaseModel):
    enabled_channels: list[str] | None = None
    policy_tier: PolicyTierName | None = None


class CrawlRunRequest(BaseModel):
    channels: list[str] | None = None
    keywords: list[str] | None = None
    max_items: int | None = Field(default=None, ge=1, le=500)


class CrawlStopRequest(BaseModel):
    run_id: str = Field(..., min_length=1, max_length=80)


class ScoreRequest(BaseModel):
    run_id: str | None = Field(default=None, max_length=80)
    items: list[dict[str, Any]] | None = None


class QueueAddRequest(BaseModel):
    lead_id: str = Field(..., min_length=1, max_length=120)
    tone: ToneName | None = None
    draft: str | None = Field(default=None, max_length=2000)
    confirm: StrictBool = False
    yes: StrictBool = False
    lead: dict[str, Any] | None = None


class QueueUpdateRequest(BaseModel):
    tone: ToneName | None = None
    draft: str | None = Field(default=None, max_length=2000)
    status: Literal["pending", "approved"] | None = None


class QueueReplyRequest(BaseModel):
    confirm: StrictBool = False
    yes: StrictBool = False
    draft: str | None = Field(default=None, max_length=2000)
    tone: ToneName | None = None


def _map_error(exc: Exception) -> HTTPException:
    if isinstance(exc, ConfirmationRequiredError):
        return HTTPException(status_code=400, detail=str(exc))
    if isinstance(exc, RiskLimitError):
        return HTTPException(status_code=429, detail=str(exc))
    if isinstance(exc, KeyError):
        return HTTPException(status_code=404, detail=exc.args[0] if exc.args else str(exc))
    if isinstance(exc, ValueError):
        return HTTPException(status_code=400, detail=str(exc))
    return HTTPException(status_code=500, detail=str(exc))


# ---- Endpoints ----

@router.get("/profiles")
async def api_leads_profiles():
    try:
        return get_service().list_profiles()
    except Exception as exc:
        raise _map_error(exc)


@router.post("/profiles/switch")
async def api_leads_profiles_switch(req: ProfileSwitchRequest):
    try:
        return get_service().switch_profile(req.profile_id)
    except Exception as exc:
        raise _map_error(exc)


@router.get("/profile")
async def api_leads_profile_get(profile: str | None = None):
    try:
        return get_service().get_profile(profile)
    except Exception as exc:
        raise _map_error(exc)


@router.put("/profile")
async def api_leads_profile_put(req: BusinessProfileUpdateRequest, profile: str | None = None):
    try:
        payload = req.model_dump(exclude_none=True, exclude={"activate"})
        return get_service().save_profile(payload, profile_id=profile, activate=(req.activate is True))
    except Exception as exc:
        raise _map_error(exc)


@router.get("/ego")
async def api_leads_ego_get(profile: str | None = None):
    try:
        return get_service().get_ego(profile)
    except Exception as exc:
        raise _map_error(exc)


@router.put("/ego")
async def api_leads_ego_put(req: EgoConfigUpdateRequest, profile: str | None = None):
    try:
        payload = req.model_dump(exclude_none=True)
        return get_service().save_ego(payload, profile_id=profile)
    except Exception as exc:
        raise _map_error(exc)


@router.get("/channels")
async def api_leads_channels_get(profile: str | None = None):
    try:
        return get_service().get_channels_and_policy(profile)
    except Exception as exc:
        raise _map_error(exc)


@router.put("/channels")
async def api_leads_channels_put(req: ChannelPolicyUpdateRequest, profile: str | None = None):
    try:
        return get_service().save_channels_and_policy(
            enabled_channels=req.enabled_channels,
            policy_tier=req.policy_tier,
            profile_id=profile,
        )
    except Exception as exc:
        raise _map_error(exc)


@router.post("/crawl/run")
async def api_leads_crawl_run(req: CrawlRunRequest | None = None, profile: str | None = None):
    try:
        svc = get_service()
        pid = svc.resolve_profile_id(profile)
        body = req or CrawlRunRequest()
        run = await svc.crawl.start_run(
            pid,
            channels=body.channels,
            keywords=body.keywords,
            max_items=body.max_items,
        )
        return run.to_batch_dict()
    except Exception as exc:
        raise _map_error(exc)


@router.post("/crawl/stop")
async def api_leads_crawl_stop(req: CrawlStopRequest, profile: str | None = None):
    try:
        svc = get_service()
        pid = svc.resolve_profile_id(profile)
        return await svc.crawl.stop_run(pid, req.run_id)
    except Exception as exc:
        raise _map_error(exc)


@router.get("/crawl/stream")
async def api_leads_crawl_stream(run_id: str | None = None, profile: str | None = None):
    try:
        svc = get_service()
        pid = svc.resolve_profile_id(profile)
    except Exception as exc:
        raise _map_error(exc)

    return EventSourceResponse(
        svc.crawl.subscribe(pid, run_id=run_id),
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
            "Content-Encoding": "identity",
        },
    )


@router.get("/runs")
async def api_leads_runs(
    profile: str | None = None,
    run_id: str | None = None,
    limit: int = Query(default=20, ge=1, le=200),
):
    try:
        svc = get_service()
        pid = svc.resolve_profile_id(profile)
        if run_id:
            run_obj = svc.crawl.get_run(pid, run_id)
            if run_obj is None:
                raise KeyError(f"采集批次不存在: {run_id}")
            batch = run_obj if isinstance(run_obj, dict) else run_obj.to_batch_dict()
            scored = svc.storage.read_scored_run(pid, run_id)
            return {
                "profile_id": pid,
                "run": batch,
                "scored_count": len(scored),
                "items": [it.model_dump() for it in scored],
            }
        runs = svc.storage.list_batch_runs(pid, limit=limit)
        return {"profile_id": pid, "total": len(runs), "runs": runs}
    except Exception as exc:
        raise _map_error(exc)


@router.post("/score")
async def api_leads_score(req: ScoreRequest, profile: str | None = None):
    try:
        return get_service().score_leads(
            profile_id=profile,
            run_id=req.run_id,
            items=req.items,
        )
    except Exception as exc:
        raise _map_error(exc)


@router.get("/items")
async def api_leads_items(
    profile: str | None = None,
    platform: str | None = None,
    min_score: int = Query(default=0, ge=0, le=100),
    tier: str | None = None,
    q: str | None = None,
    run_id: str | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
):
    try:
        return get_service().list_leads(
            profile_id=profile,
            platform=platform,
            min_score=min_score,
            tier=tier,
            q=q,
            run_id=run_id,
            page=page,
            page_size=page_size,
        )
    except Exception as exc:
        raise _map_error(exc)


@router.get("/items/{lead_id}")
async def api_leads_item_detail(lead_id: str, profile: str | None = None):
    try:
        return get_service().get_lead_detail(lead_id, profile_id=profile).model_dump()
    except Exception as exc:
        raise _map_error(exc)


@router.get("/queue")
async def api_leads_queue_list(
    profile: str | None = None,
    status: QueueStatus | None = None,
    platform: str | None = None,
):
    try:
        return get_service().list_queue(profile_id=profile, status=status, platform=platform)
    except Exception as exc:
        raise _map_error(exc)


@router.post("/queue")
async def api_leads_queue_add(
    req: QueueAddRequest,
    profile: str | None = None,
    confirm: bool = False,
):
    try:
        confirmed = (req.confirm is True) or (req.yes is True) or (confirm is True)
        item = get_service().add_to_queue(
            lead_id=req.lead_id,
            profile_id=profile,
            tone=req.tone,
            draft=req.draft,
            confirm=confirmed,
            lead_payload=req.lead,
        )
        return {"ok": True, "item": item.model_dump()}
    except Exception as exc:
        raise _map_error(exc)


@router.put("/queue/{item_id}")
async def api_leads_queue_update(
    item_id: str,
    req: QueueUpdateRequest,
    profile: str | None = None,
):
    try:
        item = get_service().update_queue_item(
            item_id=item_id,
            profile_id=profile,
            tone=req.tone,
            draft=req.draft,
            status=req.status,
        )
        return {"ok": True, "item": item.model_dump()}
    except Exception as exc:
        raise _map_error(exc)


@router.post("/queue/{item_id}/reply")
async def api_leads_queue_reply(
    item_id: str,
    req: QueueReplyRequest,
    profile: str | None = None,
    confirm: bool = False,
):
    try:
        confirmed = (req.confirm is True) or (req.yes is True) or (confirm is True)
        return get_service().send_queue_reply(
            item_id=item_id,
            profile_id=profile,
            confirm=confirmed,
            draft=req.draft,
            tone=req.tone,
        )
    except Exception as exc:
        raise _map_error(exc)


@router.delete("/queue/{item_id}")
async def api_leads_queue_delete(item_id: str, profile: str | None = None):
    try:
        deleted = get_service().delete_queue_item(item_id=item_id, profile_id=profile)
        if not deleted:
            raise KeyError(f"队列项不存在: {item_id}")
        return {"ok": True, "deleted": item_id}
    except Exception as exc:
        raise _map_error(exc)


@router.get("/risk")
async def api_leads_risk(profile: str | None = None):
    try:
        svc = get_service()
        pid = svc.resolve_profile_id(profile)
        return svc.risk.get_risk_state(pid)
    except Exception as exc:
        raise _map_error(exc)
