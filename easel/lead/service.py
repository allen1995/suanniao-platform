"""Facade service combining storage, risk guard, crawl manager, scoring, queue, and reply."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from .crawl import CollectorFn, CrawlManager
from .models import (
    BusinessProfile,
    ChannelPolicyConfig,
    EgoConfig,
    PLATFORMS,
    POLICY_TIERS,
    PolicyTierName,
    QueueItem,
    QueueStatus,
    ScoredLead,
    ToneName,
    validate_profile_id,
)
from .queue_db import QueueDB
from .reply import ReplySender, dispatch_reply
from .risk import RiskGuard
from .score import score_batch
from .storage import LeadStorage


class LeadService:
    """High-level coordinator for all `/api/leads/*` operations."""

    def __init__(
        self,
        leads_root: Path,
        collector: CollectorFn | None = None,
        sender: ReplySender | None = None,
    ) -> None:
        self.storage = LeadStorage(leads_root)
        self.risk = RiskGuard(self.storage)
        self.queue = QueueDB(self.storage)
        self.crawl = CrawlManager(self.storage, self.risk, collector=collector)
        self.sender = sender

    def resolve_profile_id(self, profile_id: str | None = None) -> str:
        if profile_id and profile_id.strip():
            pid = validate_profile_id(profile_id)
            self.storage.ensure_profile(pid)
            return pid
        return self.storage.get_active_profile_id()

    # ---- Profiles ----

    def list_profiles(self) -> dict[str, Any]:
        active_id = self.storage.get_active_profile_id()
        profiles = self.storage.list_profiles()
        return {"active_profile": active_id, "profiles": profiles}

    def switch_profile(self, profile_id: str) -> dict[str, Any]:
        active_id = self.storage.set_active_profile_id(profile_id)
        return {
            "active_profile": active_id,
            "profile": self.storage.read_profile(active_id).model_dump(),
        }

    def get_profile(self, profile_id: str | None = None) -> dict[str, Any]:
        pid = self.resolve_profile_id(profile_id)
        prof = self.storage.read_profile(pid)
        return {
            **prof.model_dump(),
            "active": pid == self.storage.get_active_profile_id(),
        }

    def save_profile(
        self,
        payload: dict[str, Any],
        profile_id: str | None = None,
        activate: bool = True,
    ) -> dict[str, Any]:
        target_id = validate_profile_id(str(payload.get("profile_id") or profile_id or self.storage.get_active_profile_id()))
        existing = self.storage.read_profile(target_id)
        merged = {**existing.model_dump(), **payload, "profile_id": target_id}
        saved = self.storage.write_profile(BusinessProfile.model_validate(merged))
        if activate:
            self.storage.set_active_profile_id(target_id)
        return {
            **saved.model_dump(),
            "active": target_id == self.storage.get_active_profile_id(),
        }

    # ---- EGO Config ----

    def get_ego(self, profile_id: str | None = None) -> dict[str, Any]:
        pid = self.resolve_profile_id(profile_id)
        ego = self.storage.read_ego(pid)
        return {
            "profile_id": pid,
            **ego.model_dump(),
            "yaml_preview": ego.to_yaml_preview(),
        }

    def save_ego(self, payload: dict[str, Any], profile_id: str | None = None) -> dict[str, Any]:
        pid = self.resolve_profile_id(profile_id)
        existing = self.storage.read_ego(pid)
        merged = {**existing.model_dump(), **payload}
        saved = self.storage.write_ego(EgoConfig.model_validate(merged), pid)
        return {
            "profile_id": pid,
            **saved.model_dump(),
            "yaml_preview": saved.to_yaml_preview(),
        }

    # ---- Channels & Risk Policy Tiers ----

    def get_channels_and_policy(self, profile_id: str | None = None) -> dict[str, Any]:
        pid = self.resolve_profile_id(profile_id)
        cfg = self.storage.read_channels(pid)
        ego = self.storage.read_ego(pid)
        risk_state = self.risk.get_risk_state(pid)
        by_plat = risk_state.get("by_platform") or {}

        channels: list[dict[str, Any]] = []
        for plat in PLATFORMS:
            plat_id = plat["id"]
            pstats = by_plat.get(plat_id) or {}
            channels.append({
                **plat,
                "enabled": plat_id in cfg.enabled_channels,
                "today_crawled": int(pstats.get("crawled") or 0),
                "today_replied": int(pstats.get("replied") or 0),
                "login_status": "ego_ready" if (ego.enabled and plat["supports_ego"]) else "unknown",
            })

        return {
            "profile_id": pid,
            "enabled_channels": cfg.enabled_channels,
            "policy_tier": cfg.policy_tier,
            "policy_tiers": list(POLICY_TIERS.values()),
            "active_policy": self.risk.get_active_policy(pid),
            "channels": channels,
        }

    def save_channels_and_policy(
        self,
        enabled_channels: list[str] | None = None,
        policy_tier: PolicyTierName | None = None,
        profile_id: str | None = None,
    ) -> dict[str, Any]:
        pid = self.resolve_profile_id(profile_id)
        existing = self.storage.read_channels(pid)
        next_channels = existing.enabled_channels if enabled_channels is None else enabled_channels
        next_tier = existing.policy_tier if policy_tier is None else policy_tier
        if next_tier not in POLICY_TIERS:
            raise ValueError(f"非法风控档位: {next_tier!r}，可选 conservative / standard / aggressive")
        cfg = ChannelPolicyConfig(enabled_channels=next_channels, policy_tier=next_tier)
        self.storage.write_channels(cfg, pid)
        return self.get_channels_and_policy(pid)

    # ---- Scoring & Leads ----

    def score_leads(
        self,
        profile_id: str | None = None,
        run_id: str | None = None,
        items: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        pid = self.resolve_profile_id(profile_id)
        profile = self.storage.read_profile(pid)
        target_run_id = run_id or ""
        if items is not None:
            raw_items = [dict(it) for it in items]
            if not target_run_id:
                target_run_id = f"manual-{len(raw_items)}"
        elif run_id:
            raw_items = self.storage.read_raw_run(pid, run_id)
        else:
            runs = self.storage.list_batch_runs(pid, limit=1)
            if not runs:
                return {"profile_id": pid, "run_id": "", "count": 0, "items": []}
            target_run_id = str(runs[0]["run_id"])
            raw_items = self.storage.read_raw_run(pid, target_run_id)

        scored = score_batch(raw_items, profile, run_id=target_run_id)
        if target_run_id:
            self.storage.write_scored_run(pid, target_run_id, scored)
        return {
            "profile_id": pid,
            "run_id": target_run_id,
            "count": len(scored),
            "items": [it.model_dump() for it in scored],
        }

    def list_leads(
        self,
        profile_id: str | None = None,
        platform: str | None = None,
        min_score: int = 0,
        tier: str | None = None,
        q: str | None = None,
        run_id: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        pid = self.resolve_profile_id(profile_id)
        leads = self.storage.list_all_scored_leads(pid, run_id=run_id)
        if platform:
            leads = [it for it in leads if it.platform == platform]
        if min_score > 0:
            leads = [it for it in leads if it.total_score >= min_score]
        if tier:
            leads = [it for it in leads if it.tier == tier]
        if q and q.strip():
            needle = q.strip().lower()
            leads = [
                it for it in leads
                if needle in it.comment.lower()
                or needle in it.post_title.lower()
                or needle in it.author.lower()
            ]
        leads.sort(key=lambda it: it.total_score, reverse=True)
        total = len(leads)
        p = max(1, int(page))
        ps = max(1, min(int(page_size), 100))
        start = (p - 1) * ps
        sliced = leads[start : start + ps]
        return {
            "profile_id": pid,
            "total": total,
            "page": p,
            "page_size": ps,
            "items": [it.model_dump() for it in sliced],
        }

    def get_lead_detail(self, lead_id: str, profile_id: str | None = None) -> ScoredLead:
        pid = self.resolve_profile_id(profile_id)
        for lead in self.storage.list_all_scored_leads(pid):
            if lead.lead_id == lead_id:
                return lead
        raise KeyError(f"线索不存在: {lead_id}")

    # ---- Queue & Reply ----

    def list_queue(
        self,
        profile_id: str | None = None,
        status: QueueStatus | None = None,
        platform: str | None = None,
    ) -> dict[str, Any]:
        pid = self.resolve_profile_id(profile_id)
        items = self.queue.list_items(pid, status=status, platform=platform)
        return {"profile_id": pid, "total": len(items), "items": [it.model_dump() for it in items]}

    def add_to_queue(
        self,
        lead_id: str,
        profile_id: str | None = None,
        tone: ToneName | None = None,
        draft: str | None = None,
        confirm: bool = False,
        lead_payload: dict[str, Any] | None = None,
    ) -> QueueItem:
        pid = self.resolve_profile_id(profile_id)
        profile = self.storage.read_profile(pid)
        chosen_tone: ToneName = tone or profile.tone_default
        lead_obj: ScoredLead | dict[str, Any]
        try:
            lead_obj = self.get_lead_detail(lead_id, pid)
        except KeyError:
            if lead_payload:
                lead_obj = {**lead_payload, "lead_id": lead_id}
            else:
                raise
        return self.queue.add_item(
            pid,
            lead_obj,
            profile,
            tone=chosen_tone,
            draft=draft,
            confirm=confirm,
        )

    def update_queue_item(
        self,
        item_id: str,
        profile_id: str | None = None,
        tone: ToneName | None = None,
        draft: str | None = None,
        status: QueueStatus | None = None,
    ) -> QueueItem:
        pid = self.resolve_profile_id(profile_id)
        profile = self.storage.read_profile(pid)
        return self.queue.update_item(pid, item_id, tone=tone, draft=draft, status=status, profile=profile)

    def send_queue_reply(
        self,
        item_id: str,
        profile_id: str | None = None,
        confirm: bool = False,
        draft: str | None = None,
        tone: ToneName | None = None,
    ) -> dict[str, Any]:
        pid = self.resolve_profile_id(profile_id)
        item = self.queue.get_item(pid, item_id)
        if item is None:
            raise KeyError(f"队列项不存在: {item_id}")
        if draft is not None or tone is not None:
            profile = self.storage.read_profile(pid)
            item = self.queue.update_item(pid, item_id, tone=tone, draft=draft, profile=profile)
        ego = self.storage.read_ego(pid)
        sent_item, receipt = dispatch_reply(
            item,
            ego,
            self.risk,
            pid,
            confirm=confirm,
            sender=self.sender,
        )
        self.queue.save_item(pid, sent_item)
        return {
            "ok": True,
            "item": sent_item.model_dump(),
            "receipt": receipt,
            "risk": self.risk.get_risk_state(pid),
        }

    def delete_queue_item(self, item_id: str, profile_id: str | None = None) -> bool:
        pid = self.resolve_profile_id(profile_id)
        return self.queue.delete_item(pid, item_id)
