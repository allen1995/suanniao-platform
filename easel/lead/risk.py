"""Anticrawl policy tier resolution and daily risk cap guard."""
from __future__ import annotations

import time
from typing import Any

from .models import POLICY_TIERS, PolicyTierName, local_today_str
from .storage import LeadStorage


class RiskLimitError(RuntimeError):
    """Raised when a crawl or reply action exceeds configured risk limits."""


class RiskGuard:
    """Tracks daily platform quotas, cooldowns, and anticrawl tier parameters."""

    def __init__(self, storage: LeadStorage) -> None:
        self.storage = storage

    def _normalized_state(self, profile_id: str) -> dict[str, Any]:
        today = local_today_str()
        raw = self.storage.read_risk_state(profile_id)
        if raw.get("date") != today:
            raw = {
                "date": today,
                "today_crawled": 0,
                "today_replied": 0,
                "by_platform": {},
                "cooldowns": {},
            }
            self.storage.write_risk_state(raw, profile_id)
        raw.setdefault("today_crawled", 0)
        raw.setdefault("today_replied", 0)
        raw.setdefault("by_platform", {})
        raw.setdefault("cooldowns", {})
        return raw

    def get_active_policy(self, profile_id: str) -> dict[str, Any]:
        """Resolve effective anticrawl policy parameters from selected tier + file overrides."""
        channels_cfg = self.storage.read_channels(profile_id)
        policy_doc = self.storage.read_anticrawl_policy(profile_id)
        tier_name: PolicyTierName = channels_cfg.policy_tier
        tiers_doc = policy_doc.get("tiers") if isinstance(policy_doc.get("tiers"), dict) else {}
        base_tier = dict(POLICY_TIERS.get(tier_name, POLICY_TIERS["standard"]))
        override_tier = tiers_doc.get(tier_name)
        if isinstance(override_tier, dict):
            base_tier.update(override_tier)
        platform_overrides = policy_doc.get("platform_overrides")
        return {
            "tier": tier_name,
            "config": base_tier,
            "platform_overrides": platform_overrides if isinstance(platform_overrides, dict) else {},
        }

    def _platform_caps(self, policy: dict[str, Any], platform: str) -> dict[str, Any]:
        cfg = dict(policy["config"])
        ov = policy.get("platform_overrides", {}).get(platform)
        if isinstance(ov, dict):
            cfg.update(ov)
        return cfg

    def get_risk_state(self, profile_id: str) -> dict[str, Any]:
        """Return explicit risk status, active tier limits, and remaining daily caps."""
        state = self._normalized_state(profile_id)
        policy = self.get_active_policy(profile_id)
        cfg = policy["config"]
        now = time.time()
        active_cooldowns = {
            plat: int(until - now)
            for plat, until in (state.get("cooldowns") or {}).items()
            if isinstance(until, (int, float)) and until > now
        }
        crawled = int(state.get("today_crawled") or 0)
        replied = int(state.get("today_replied") or 0)
        daily_crawl_cap = int(cfg["daily_crawl_cap"])
        daily_reply_cap = int(cfg["daily_reply_cap"])
        return {
            "profile_id": profile_id,
            "date": state["date"],
            "policy_tier": policy["tier"],
            "policy_label": cfg.get("label", policy["tier"]),
            "per_run_cap": int(cfg["per_run_cap"]),
            "daily_crawl_cap": daily_crawl_cap,
            "daily_platform_crawl_cap": int(cfg["daily_platform_crawl_cap"]),
            "daily_reply_cap": daily_reply_cap,
            "daily_platform_reply_cap": int(cfg["daily_platform_reply_cap"]),
            "interval_min_sec": float(cfg["interval_min_sec"]),
            "interval_max_sec": float(cfg["interval_max_sec"]),
            "jitter_sec": float(cfg["jitter_sec"]),
            "max_pages": int(cfg["max_pages"]),
            "cooldown_sec": int(cfg["cooldown_sec"]),
            "today_crawled": crawled,
            "today_replied": replied,
            "remaining_crawl": max(0, daily_crawl_cap - crawled),
            "remaining_reply": max(0, daily_reply_cap - replied),
            "by_platform": state.get("by_platform") or {},
            "active_cooldowns_sec": active_cooldowns,
        }

    def check_crawl_quota(self, profile_id: str, platform: str, requested_count: int) -> tuple[int, str]:
        """Return how many items may be crawled for `platform` and an optional reason."""
        state = self._normalized_state(profile_id)
        policy = self.get_active_policy(profile_id)
        cfg = self._platform_caps(policy, platform)

        now = time.time()
        until = (state.get("cooldowns") or {}).get(platform)
        if isinstance(until, (int, float)) and until > now:
            return 0, f"{platform} 处于冷却中（剩余 {int(until - now)} 秒）"

        total_rem = max(0, int(cfg["daily_crawl_cap"]) - int(state.get("today_crawled") or 0))
        plat_stats = (state.get("by_platform") or {}).get(platform) or {}
        plat_crawled = int(plat_stats.get("crawled") or 0)
        plat_rem = max(0, int(cfg["daily_platform_crawl_cap"]) - plat_crawled)
        run_cap = int(cfg["per_run_cap"])

        allowed = min(max(0, int(requested_count)), run_cap, total_rem, plat_rem)
        if allowed <= 0:
            return 0, f"{platform} 已达今日采集上限（总剩余 {total_rem}，平台剩余 {plat_rem}）"
        return allowed, ""

    def record_crawl(self, profile_id: str, platform: str, count: int) -> dict[str, Any]:
        """Increment crawl counters for `platform` and persist `risk_state.json`."""
        n = max(0, int(count))
        state = self._normalized_state(profile_id)
        state["today_crawled"] = int(state.get("today_crawled") or 0) + n
        by_plat = dict(state.get("by_platform") or {})
        entry = dict(by_plat.get(platform) or {"crawled": 0, "replied": 0})
        entry["crawled"] = int(entry.get("crawled") or 0) + n
        by_plat[platform] = entry
        state["by_platform"] = by_plat
        return self.storage.write_risk_state(state, profile_id)

    def check_reply_quota(self, profile_id: str, platform: str) -> tuple[bool, str]:
        """Verify whether sending one reply on `platform` is within daily risk caps."""
        state = self._normalized_state(profile_id)
        policy = self.get_active_policy(profile_id)
        cfg = self._platform_caps(policy, platform)

        now = time.time()
        until = (state.get("cooldowns") or {}).get(platform)
        if isinstance(until, (int, float)) and until > now:
            return False, f"{platform} 处于风控冷却期（剩余 {int(until - now)} 秒）"

        total_replied = int(state.get("today_replied") or 0)
        if total_replied >= int(cfg["daily_reply_cap"]):
            return False, f"今日总回复次数已达上限（{cfg['daily_reply_cap']}）"

        plat_stats = (state.get("by_platform") or {}).get(platform) or {}
        plat_replied = int(plat_stats.get("replied") or 0)
        if plat_replied >= int(cfg["daily_platform_reply_cap"]):
            return False, f"{platform} 今日回复次数已达上限（{cfg['daily_platform_reply_cap']}）"

        return True, ""

    def record_reply(self, profile_id: str, platform: str, count: int = 1) -> dict[str, Any]:
        """Increment reply counters for `platform` and persist `risk_state.json`."""
        n = max(1, int(count))
        state = self._normalized_state(profile_id)
        state["today_replied"] = int(state.get("today_replied") or 0) + n
        by_plat = dict(state.get("by_platform") or {})
        entry = dict(by_plat.get(platform) or {"crawled": 0, "replied": 0})
        entry["replied"] = int(entry.get("replied") or 0) + n
        by_plat[platform] = entry
        state["by_platform"] = by_plat
        return self.storage.write_risk_state(state, profile_id)

    def set_cooldown(self, profile_id: str, platform: str, seconds: int | None = None) -> dict[str, Any]:
        """Record a temporary cooldown on `platform` (e.g. after rate limiting)."""
        state = self._normalized_state(profile_id)
        policy = self.get_active_policy(profile_id)
        dur = int(seconds) if seconds is not None else int(policy["config"]["cooldown_sec"])
        cooldowns = dict(state.get("cooldowns") or {})
        cooldowns[platform] = time.time() + max(1, dur)
        state["cooldowns"] = cooldowns
        return self.storage.write_risk_state(state, profile_id)
