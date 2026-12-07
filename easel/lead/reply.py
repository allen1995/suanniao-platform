"""Reply draft generation (3 tones) and confirmation-gated reply dispatch."""
from __future__ import annotations

import os
import shlex
import subprocess
import uuid
from typing import Any, Callable

from .models import BusinessProfile, EgoConfig, QueueItem, ScoredLead, TONES, ToneName, utc_now_iso
from .risk import RiskGuard, RiskLimitError


class ConfirmationRequiredError(ValueError):
    """Raised when a mutating lead operation lacks explicit confirmation (`confirm=true`)."""


def _lead_field(lead: ScoredLead | dict[str, Any], name: str, default: str = "") -> str:
    if isinstance(lead, ScoredLead):
        return str(getattr(lead, name, default) or default)
    return str(lead.get(name) or default)


def generate_draft(lead: ScoredLead | dict[str, Any], profile: BusinessProfile, tone: ToneName = "friendly") -> str:
    """Generate a reply draft in `professional`, `friendly`, or `local` tone."""
    if tone not in TONES:
        raise ValueError(f"不支持的语气档位: {tone!r}，可选 {TONES}")

    author = _lead_field(lead, "author", "朋友")
    comment = _lead_field(lead, "comment", "").strip()
    snippet = comment[:28] + ("…" if len(comment) > 28 else "")
    what = profile.what.strip() or "我们的方案"
    region = profile.region.strip()
    ticket = profile.ticket_size.strip()

    if tone == "professional":
        parts = [f"@{author} 您好，看到您提到「{snippet or '相关需求'}」。"]
        parts.append(f"我们专注提供{what}。")
        if ticket:
            parts.append(f"常见交付区间在{ticket}，可按您的具体需求做分项评估。")
        if region:
            parts.append(f"服务覆盖{region}。")
        parts.append("如需详细方案对比与过往案例，欢迎私信发我您的具体场景。")
        return "".join(parts)

    if tone == "local":
        loc_tag = f"{region}本地" if region else "本地"
        parts = [f"{author}，看你在问「{snippet or '这个'}」，咱们{loc_tag}这边正好做了不少{what}。"]
        if ticket:
            parts.append(f"一般行情{ticket}左右，透明报价不踩坑。")
        parts.append("方便的话私信留个大概要求，我先给你发一份参考清单对一对。")
        return "".join(parts)

    # friendly (default)
    parts = [f"哈喽 {author}～看到你评论说的「{snippet or '这个情况'}」，确实很多人一开始都会纠结这块。"]
    parts.append(f"我们平时主要在做{what}，可以先把避坑要点和大概预算拆给你参考")
    if region:
        parts.append(f"（{region}都可以直接对接）")
    parts.append("，有需要的话随时私信聊～")
    return "".join(parts)


def generate_all_drafts(lead: ScoredLead | dict[str, Any], profile: BusinessProfile) -> dict[str, str]:
    """Generate reply drafts for all three supported tone tiers."""
    return {tone: generate_draft(lead, profile, tone) for tone in TONES}


ReplySender = Callable[[QueueItem, EgoConfig], dict[str, Any]]


def _default_sender(item: QueueItem, ego: EgoConfig) -> dict[str, Any]:
    """Dispatch reply via optional EASEL_LEAD_REPLY_CMD subprocess or local dry-dispatch."""
    cmd_tpl = os.environ.get("EASEL_LEAD_REPLY_CMD", "").strip()
    if cmd_tpl:
        args = shlex.split(cmd_tpl)
        env = dict(os.environ)
        env.update({
            "LEAD_QUEUE_ID": item.id,
            "LEAD_PLATFORM": item.platform,
            "LEAD_POST_URL": item.post_url,
            "LEAD_AUTHOR": item.author,
            "LEAD_DRAFT": item.draft,
            "EGO_PORT": str(ego.port),
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUTF8": "1",
        })
        proc = subprocess.run(
            args,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=max(5, ego.timeout_sec),
        )
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.strip() or proc.stdout.strip() or "回复执行子进程失败")
        return {"ok": True, "mode": "subprocess", "detail": proc.stdout.strip()[:200]}

    return {
        "ok": True,
        "mode": "ego_ready" if ego.enabled else "manual_queue",
        "message_id": f"reply-{uuid.uuid4().hex[:10]}",
    }


def dispatch_reply(
    item: QueueItem,
    ego_config: EgoConfig,
    risk_guard: RiskGuard,
    profile_id: str,
    confirm: bool = False,
    sender: ReplySender | None = None,
) -> tuple[QueueItem, dict[str, Any]]:
    """Validate confirmation gate & daily risk cap, then send reply and update item."""
    if confirm is not True:
        raise ConfirmationRequiredError("发送回复必须显式确认（confirm=true / --yes）")

    if not item.draft.strip():
        raise ValueError("回复草稿不能为空")

    allowed, reason = risk_guard.check_reply_quota(profile_id, item.platform)
    if not allowed:
        raise RiskLimitError(reason)

    fn = sender or _default_sender
    now = utc_now_iso()
    try:
        receipt = fn(item, ego_config)
    except Exception as exc:
        failed = item.model_copy(update={
            "status": "failed",
            "error": str(exc)[:300],
            "updated_at": now,
        })
        raise RuntimeError(str(exc)) from exc

    risk_guard.record_reply(profile_id, item.platform, 1)
    sent_item = item.model_copy(update={
        "status": "sent",
        "confirmed": True,
        "confirmed_at": item.confirmed_at or now,
        "sent_at": now,
        "error": "",
        "updated_at": now,
    })
    return sent_item, receipt
