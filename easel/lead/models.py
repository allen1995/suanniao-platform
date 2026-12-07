"""Data models, platform catalog, and risk policy tiers for Easel lead hunting."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

PROFILE_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")

PolicyTierName = Literal["conservative", "standard", "aggressive"]
ToneName = Literal["professional", "friendly", "local"]
QueueStatus = Literal["pending", "approved", "sent", "failed"]
LeadTier = Literal["S", "A", "B", "C"]
CrawlStage = Literal["discover", "fetch", "funnel", "score"]

TONES: tuple[ToneName, ...] = ("professional", "friendly", "local")
CRAWL_STAGES: tuple[CrawlStage, ...] = ("discover", "fetch", "funnel", "score")

PLATFORMS: list[dict[str, Any]] = [
    {
        "id": "xiaohongshu",
        "name": "小红书",
        "category": "lifestyle",
        "login_url": "https://creator.xiaohongshu.com/new/home",
        "supports_ego": True,
        "default_daily_cap": 60,
    },
    {
        "id": "douyin",
        "name": "抖音",
        "category": "short_video",
        "login_url": "https://creator.douyin.com/creator-micro/home",
        "supports_ego": True,
        "default_daily_cap": 60,
    },
    {
        "id": "kuaishou",
        "name": "快手",
        "category": "short_video",
        "login_url": "https://cp.kuaishou.com/article/publish/video",
        "supports_ego": True,
        "default_daily_cap": 50,
    },
    {
        "id": "bilibili",
        "name": "B站",
        "category": "video",
        "login_url": "https://member.bilibili.com/",
        "supports_ego": True,
        "default_daily_cap": 50,
    },
    {
        "id": "zhihu",
        "name": "知乎",
        "category": "qa",
        "login_url": "https://www.zhihu.com/",
        "supports_ego": True,
        "default_daily_cap": 50,
    },
    {
        "id": "weibo",
        "name": "微博",
        "category": "social",
        "login_url": "https://weibo.com/",
        "supports_ego": True,
        "default_daily_cap": 50,
    },
    {
        "id": "weixin-channels",
        "name": "微信视频号",
        "category": "short_video",
        "login_url": "https://channels.weixin.qq.com/",
        "supports_ego": True,
        "default_daily_cap": 40,
    },
    {
        "id": "wechat-oa",
        "name": "微信公众号",
        "category": "article",
        "login_url": "https://mp.weixin.qq.com/",
        "supports_ego": True,
        "default_daily_cap": 30,
    },
    {
        "id": "toutiao",
        "name": "今日头条",
        "category": "news",
        "login_url": "https://mp.toutiao.com/profile_v4/index",
        "supports_ego": True,
        "default_daily_cap": 50,
    },
    {
        "id": "tieba",
        "name": "百度贴吧",
        "category": "community",
        "login_url": "https://tieba.baidu.com/",
        "supports_ego": True,
        "default_daily_cap": 40,
    },
    {
        "id": "juejin",
        "name": "掘金",
        "category": "tech",
        "login_url": "https://juejin.cn/",
        "supports_ego": True,
        "default_daily_cap": 40,
    },
    {
        "id": "v2ex",
        "name": "V2EX",
        "category": "tech",
        "login_url": "https://www.v2ex.com/",
        "supports_ego": True,
        "default_daily_cap": 30,
    },
    {
        "id": "xianyu",
        "name": "闲鱼",
        "category": "marketplace",
        "login_url": "https://www.goofish.com/",
        "supports_ego": True,
        "default_daily_cap": 40,
    },
    {
        "id": "taobao",
        "name": "淘宝逛逛",
        "category": "ecommerce",
        "login_url": "https://www.taobao.com/",
        "supports_ego": True,
        "default_daily_cap": 30,
    },
    {
        "id": "meituan",
        "name": "美团点评",
        "category": "local_life",
        "login_url": "https://www.dianping.com/",
        "supports_ego": True,
        "default_daily_cap": 30,
    },
    {
        "id": "twitter-x",
        "name": "推特 X",
        "category": "social",
        "login_url": "https://x.com/",
        "supports_ego": True,
        "default_daily_cap": 40,
    },
]

PLATFORM_IDS: set[str] = {p["id"] for p in PLATFORMS}
PLATFORM_MAP: dict[str, dict[str, Any]] = {p["id"]: p for p in PLATFORMS}

POLICY_TIERS: dict[PolicyTierName, dict[str, Any]] = {
    "conservative": {
        "tier": "conservative",
        "label": "保守",
        "description": "低频慢采，最大化保护账号安全，适合新号或敏感期",
        "per_run_cap": 20,
        "daily_crawl_cap": 120,
        "daily_platform_crawl_cap": 40,
        "daily_reply_cap": 20,
        "daily_platform_reply_cap": 8,
        "interval_min_sec": 8.0,
        "interval_max_sec": 15.0,
        "jitter_sec": 3.0,
        "max_pages": 2,
        "cooldown_sec": 1800,
    },
    "standard": {
        "tier": "standard",
        "label": "标准",
        "description": "兼顾采集效率与反爬安全，日常获客默认档位",
        "per_run_cap": 50,
        "daily_crawl_cap": 360,
        "daily_platform_crawl_cap": 100,
        "daily_reply_cap": 50,
        "daily_platform_reply_cap": 20,
        "interval_min_sec": 4.0,
        "interval_max_sec": 8.0,
        "jitter_sec": 2.0,
        "max_pages": 5,
        "cooldown_sec": 900,
    },
    "aggressive": {
        "tier": "aggressive",
        "label": "激进",
        "description": "高并发快速扫榜，需配合稳定登录态与代理池使用",
        "per_run_cap": 100,
        "daily_crawl_cap": 800,
        "daily_platform_crawl_cap": 220,
        "daily_reply_cap": 120,
        "daily_platform_reply_cap": 40,
        "interval_min_sec": 1.5,
        "interval_max_sec": 3.5,
        "jitter_sec": 1.0,
        "max_pages": 10,
        "cooldown_sec": 300,
    },
}

DEFAULT_ANTICRAWL_POLICY: dict[str, Any] = {
    "version": 1,
    "default_tier": "standard",
    "tiers": POLICY_TIERS,
    "platform_overrides": {
        "xiaohongshu": {"interval_min_sec": 5.0, "daily_platform_reply_cap": 15},
        "douyin": {"interval_min_sec": 4.5, "daily_platform_reply_cap": 20},
        "weixin-channels": {"interval_min_sec": 6.0, "daily_platform_reply_cap": 12},
    },
}


def utc_now_iso() -> str:
    """Return an ISO-8601 UTC timestamp string."""
    return datetime.now(timezone.utc).isoformat()


def local_today_str() -> str:
    """Return today's local date in YYYY-MM-DD format."""
    return datetime.now().strftime("%Y-%m-%d")


def validate_profile_id(profile_id: str) -> str:
    """Validate and normalize a profile identifier, rejecting path traversal."""
    cleaned = (profile_id or "").strip()
    if not PROFILE_ID_RE.fullmatch(cleaned):
        raise ValueError(f"非法画像 ID: {profile_id!r}（仅允许字母、数字、下划线和短横线，长度 1-64）")
    return cleaned


class BusinessProfile(BaseModel):
    """Structured business profile for lead discovery, scoring, and reply drafting."""

    profile_id: str = "default"
    name: str = "默认获客画像"
    what: str = ""
    who: str = ""
    ticket_size: str = ""
    region: str = ""
    excluded_customers: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)
    pain_points: list[str] = Field(default_factory=list)
    tone_default: ToneName = "friendly"
    extra: dict[str, Any] = Field(default_factory=dict)
    updated_at: str = ""

    @field_validator("profile_id")
    @classmethod
    def _check_profile_id(cls, value: str) -> str:
        return validate_profile_id(value)


class EgoConfig(BaseModel):
    """EGO browser connection and concurrency settings."""

    enabled: bool = True
    port: int = Field(default=9222, ge=1024, le=65535)
    timeout_sec: int = Field(default=60, ge=5, le=600)
    concurrency: int = Field(default=2, ge=1, le=10)
    headless: bool = False
    use_playwright_fallback: bool = True
    updated_at: str = ""

    def to_yaml_preview(self) -> str:
        """Render a deterministic, read-only YAML preview of the EGO config."""
        return (
            "ego:\n"
            f"  enabled: {str(self.enabled).lower()}\n"
            f"  port: {self.port}\n"
            f"  timeout_sec: {self.timeout_sec}\n"
            f"  concurrency: {self.concurrency}\n"
            f"  headless: {str(self.headless).lower()}\n"
            f"  use_playwright_fallback: {str(self.use_playwright_fallback).lower()}\n"
        )


class ChannelPolicyConfig(BaseModel):
    """Enabled channels and selected anticrawl risk policy tier."""

    enabled_channels: list[str] = Field(default_factory=lambda: ["xiaohongshu", "douyin", "zhihu"])
    policy_tier: PolicyTierName = "standard"
    updated_at: str = ""

    @field_validator("enabled_channels")
    @classmethod
    def _check_channels(cls, value: list[str]) -> list[str]:
        seen: list[str] = []
        for item in value:
            cid = str(item or "").strip()
            if cid not in PLATFORM_IDS:
                raise ValueError(f"未知渠道平台: {cid!r}")
            if cid not in seen:
                seen.append(cid)
        return seen


class ScoreDimensions(BaseModel):
    """Five-dimension lead intent score (each 0-20, total 0-100)."""

    intent: int = Field(ge=0, le=20)
    budget_fit: int = Field(ge=0, le=20)
    region_fit: int = Field(ge=0, le=20)
    urgency: int = Field(ge=0, le=20)
    trust_reach: int = Field(ge=0, le=20)


class ScoredLead(BaseModel):
    """Lead item with post/comment context, 5D score, and explainability."""

    lead_id: str
    run_id: str = ""
    platform: str
    author: str = ""
    author_id: str = ""
    post_id: str = ""
    post_title: str = ""
    post_url: str = ""
    comment: str = ""
    prev_comment: str = ""
    next_comment: str = ""
    comment_time: str = ""
    captured_at: str = ""
    keyword_hits: list[str] = Field(default_factory=list)
    dimensions: ScoreDimensions
    total_score: int = Field(ge=0, le=100)
    tier: LeadTier
    positive_reasons: list[str] = Field(default_factory=list)
    negative_reasons: list[str] = Field(default_factory=list)
    summary_reason: str = ""
    suggested_drafts: dict[str, str] = Field(default_factory=dict)


class QueueItem(BaseModel):
    """Reply queue record persisted in queue.jsonl."""

    id: str
    lead_id: str
    platform: str
    author: str = ""
    post_title: str = ""
    post_url: str = ""
    comment: str = ""
    score: int = 0
    tone: ToneName = "friendly"
    draft: str = ""
    status: QueueStatus = "pending"
    confirmed: bool = False
    confirmed_at: str = ""
    sent_at: str = ""
    error: str = ""
    created_at: str = ""
    updated_at: str = ""
